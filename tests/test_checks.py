"""The checks: framework behaviour, then each check against a good and a bad model."""

import unittest

from tests.fake_server import FakeServer
from tokenscope.checks import FAIL, PASS, UNMEASURED, Context, Result, get, judge, names
from tokenscope.checks import context as context_check
from tokenscope.checks import determinism as determinism_check
from tokenscope.checks import structure as structure_check
from tokenscope.checks import throughput as throughput_check
from tokenscope.client import Client
from tokenscope.config import Settings


def fixture_result():
    return Result("sample", PASS, "a headline", "a gate", value=1.5, unit="tokens/s",
                  figures={"a": 1}, notes=["n"], samples=[{"x": 1}], elapsed_s=0.5)


class FrameworkTest(unittest.TestCase):
    def test_checks_register_in_run_order(self):
        self.assertEqual(names(), ["throughput", "determinism", "context", "structure"])

    def test_unknown_check_names_the_ones_that_exist(self):
        with self.assertRaises(KeyError) as caught:
            get("nope")
        self.assertIn("throughput", str(caught.exception))

    def test_judge_respects_a_floor_and_a_ceiling(self):
        self.assertEqual(judge(25, minimum=20), PASS)
        self.assertEqual(judge(19.9, minimum=20), FAIL)
        self.assertEqual(judge(1.2, maximum=1.0), FAIL)
        self.assertEqual(judge(None, minimum=1), UNMEASURED)

    def test_result_rejects_an_unknown_verdict(self):
        with self.assertRaises(ValueError):
            Result("x", "excellent", "h", "g")

    def test_result_serialises_what_it_reports(self):
        payload = fixture_result().to_dict()
        for key in ("name", "verdict", "headline", "gate", "value", "unit",
                    "provenance", "figures", "notes", "samples", "elapsed_s"):
            self.assertIn(key, payload)
        self.assertEqual(payload["verdict"], PASS)


class SettingsTest(unittest.TestCase):
    def test_defaults_are_the_documented_ones(self):
        settings = Settings()
        self.assertEqual(settings.reps, 3)
        self.assertEqual(settings.determinism_runs, 5)
        self.assertEqual(settings.min_context_tokens, 2048)

    def test_a_single_determinism_run_cannot_repeat(self):
        with self.assertRaises(ValueError):
            Settings(determinism_runs=1)

    def test_zero_reps_is_rejected(self):
        with self.assertRaises(ValueError):
            Settings(reps=0)

    def test_a_tiny_context_size_measures_nothing(self):
        with self.assertRaises(ValueError):
            Settings(context_sizes=(16,))

    def test_settings_serialise(self):
        self.assertEqual(Settings(reps=2).as_dict()["reps"], 2)

    def test_one_structure_attempt_is_the_floor(self):
        self.assertEqual(Settings(structure_runs=1).structure_runs, 1)
        with self.assertRaises(ValueError):
            Settings(structure_runs=0)


class CheckCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FakeServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def context(self, model="fake:echo", **settings_kw):
        client = Client(self.server.base_url, model=model, timeout=10.0)
        return Context(client, Settings(**settings_kw))

    def run_check(self, fn, model="fake:echo", **settings_kw):
        return fn(self.context(model=model, **settings_kw))


class ThroughputCheckTest(CheckCase):
    def test_a_working_endpoint_passes_and_reports_the_figures(self):
        result = self.run_check(throughput_check.run, reps=2, min_tokens_per_s=1.0)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertGreater(result.value, 0.0)
        self.assertEqual(result.unit, "tokens/s")
        self.assertEqual(len(result.samples), 2)
        self.assertIn("cold_start_ttft_ms", result.figures)
        self.assertIn("tokens/s", result.gate)

    def test_an_impossible_bar_fails_with_the_number_that_missed_it(self):
        result = self.run_check(throughput_check.run, reps=1, min_tokens_per_s=1e6)
        self.assertEqual(result.verdict, FAIL)
        self.assertLess(result.value, 1e6)

    def test_no_content_at_all_is_unmeasured_not_zero(self):
        result = self.run_check(throughput_check.run, model="fake:empty", reps=1,
                                min_tokens_per_s=1.0)
        self.assertEqual(result.verdict, UNMEASURED)
        self.assertIsNone(result.value)
        self.assertEqual(result.provenance, "unmeasured")


    def test_a_truncated_stream_is_unmeasured_and_says_why(self):
        result = self.run_check(throughput_check.run, model="fake:truncate",
                                reps=2, min_tokens_per_s=1.0)
        self.assertEqual(result.verdict, UNMEASURED)
        self.assertIsNone(result.value)
        self.assertTrue(any("mid-stream" in note for note in result.notes))

    def test_a_cold_start_is_called_out_as_a_different_cost(self):
        self.server._httpd.first_request_done = False
        result = self.run_check(throughput_check.run, model="fake:coldstart",
                                reps=2, min_tokens_per_s=1.0)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertTrue(any("cold start" in note for note in result.notes),
                        result.notes)
        self.assertGreater(result.figures["cold_start_ttft_ms"],
                          result.figures["worst_ttft_ms"] * 2)

    def test_a_thinking_model_gets_a_note_about_what_the_rate_measures(self):
        result = self.run_check(throughput_check.run, model="fake:reasoning",
                                reps=1, min_tokens_per_s=1.0)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertTrue(any("reasoning" in note for note in result.notes),
                        result.notes)
        self.assertEqual(result.provenance, "derived")


    def test_the_latency_bar_is_judged_on_first_output_not_first_answer(self):
        # The answer waits 300 ms behind a thought; the bar is 200 ms. A user sees
        # output immediately, so the model passes - but worst_ttft_ms still says 300.
        result = self.run_check(throughput_check.run, model="fake:reasoningslow",
                                reps=1, min_tokens_per_s=1.0, max_ttft_s=0.2)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertGreater(result.figures["worst_ttft_ms"], 200)
        self.assertLess(result.figures["first_output_ms"], 200)


class DeterminismCheckTest(CheckCase):
    def test_a_repeating_model_is_identical_every_run(self):
        result = self.run_check(determinism_check.run, determinism_runs=3)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertEqual(result.value, 1)

    def test_a_wandering_model_is_caught_and_the_divergence_shown(self):
        result = self.run_check(determinism_check.run, model="fake:nondet",
                                determinism_runs=4)
        self.assertEqual(result.verdict, FAIL)
        self.assertEqual(result.value, 4)
        self.assertTrue(any("diverge" in note for note in result.notes))


class ContextCheckTest(CheckCase):
    def test_a_model_that_reads_the_document_passes(self):
        result = self.run_check(context_check.run, model="fake:haystack",
                                context_sizes=(128, 256), min_context_tokens=128)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertGreater(result.value, 0)
        self.assertEqual(result.provenance, "mixed")

    def test_a_model_that_misses_the_code_fails(self):
        result = self.run_check(context_check.run, model="fake:ctxfail",
                                context_sizes=(128,), min_context_tokens=128)
        self.assertEqual(result.verdict, FAIL)
        self.assertEqual(result.value, 0)
        self.assertFalse(result.samples[0]["recalled"])

    def test_a_clean_sweep_is_reported_as_a_floor_not_a_ceiling(self):
        result = self.run_check(context_check.run, model="fake:haystack",
                                context_sizes=(128,), min_context_tokens=64)
        self.assertTrue(any("floor, not the model's ceiling" in note
                            for note in result.notes))

    def test_every_size_is_attempted_even_after_a_failure(self):
        result = self.run_check(context_check.run, model="fake:ctxfail",
                                context_sizes=(64, 128), min_context_tokens=128)
        self.assertEqual(len(result.samples), 2)


class StructureCheckTest(CheckCase):
    def test_the_attempt_count_is_a_setting(self):
        result = self.run_check(structure_check.run, model="fake:json", structure_runs=5)
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertEqual(len(result.samples), 5)
        self.assertEqual(result.figures["attempts"], 5)

    def test_a_small_sample_says_that_it_is_a_smoke_test(self):
        result = self.run_check(structure_check.run, model="fake:json", structure_runs=2)
        self.assertTrue(any("smoke test" in note for note in result.notes))
    def test_a_clean_json_answer_passes(self):
        result = self.run_check(structure_check.run, model="fake:json")
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertEqual(result.value, 2.0)

    def test_prose_where_json_was_asked_for_fails(self):
        result = self.run_check(structure_check.run, model="fake:jsonbad")
        self.assertEqual(result.verdict, FAIL)
        self.assertEqual(result.value, 0.0)
        self.assertFalse(result.samples[0]["parsed"])

    def test_a_fenced_answer_still_counts_and_says_it_was_fenced(self):
        result = self.run_check(structure_check.run, model="fake:jsonfence")
        self.assertEqual(result.verdict, PASS, result.headline)
        self.assertTrue(result.samples[0]["fenced"])
        self.assertTrue(any("fence" in note for note in result.notes))

    def test_valid_json_with_the_wrong_types_is_not_usable(self):
        result = self.run_check(structure_check.run, model="fake:jsonwrongtype")
        self.assertEqual(result.verdict, FAIL)
        self.assertTrue(all(sample["parsed"] for sample in result.samples))
        self.assertTrue(any("wrong type" in note for note in result.notes))


if __name__ == "__main__":
    unittest.main()
