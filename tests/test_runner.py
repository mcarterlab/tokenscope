"""The runner's judgements: order, exit codes, and a dead endpoint."""

import json
import socket
import unittest

from tests.fake_server import FakeServer
from tokenscope import runner
from tokenscope.checks import FAIL, PASS, UNMEASURED, Result
from tokenscope.client import Client
from tokenscope.config import Settings


def result(name, verdict):
    return Result(name, verdict, "headline", "gate", value=1.0)


class ReportTest(unittest.TestCase):
    def report(self, *verdicts):
        results = [result("check%d" % index, verdict)
                   for index, verdict in enumerate(verdicts)]
        return runner.RunReport("http://h:1/v1", "model", Settings(reps=1), results)

    def test_all_passing_is_trusted_and_exits_zero(self):
        report = self.report(PASS, PASS)
        self.assertEqual(report.verdict, runner.VERDICT_TRUSTED)
        self.assertEqual(report.exit_code, 0)

    def test_any_failure_is_not_trusted_and_exits_one(self):
        report = self.report(PASS, FAIL, PASS)
        self.assertEqual(report.verdict, runner.VERDICT_NOT_TRUSTED)
        self.assertEqual(report.exit_code, 1)

    def test_a_failure_outranks_an_unmeasured(self):
        report = self.report(UNMEASURED, FAIL)
        self.assertEqual(report.verdict, runner.VERDICT_NOT_TRUSTED)
        self.assertEqual(report.exit_code, 1)

    def test_only_unmeasured_is_cannot_say_and_exits_two(self):
        report = self.report(PASS, UNMEASURED)
        self.assertEqual(report.verdict, runner.VERDICT_CANNOT_SAY)
        self.assertEqual(report.exit_code, 2)

    def test_schema_carries_the_summary_and_the_settings(self):
        payload = self.report(PASS).to_dict()
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(payload["summary"]["passed"], 1)
        self.assertEqual(payload["summary"]["failed"], 0)
        self.assertEqual(payload["endpoint"], "http://h:1/v1")
        self.assertIn("min_tokens_per_s", payload["settings"])

    def test_the_environment_does_not_name_the_host(self):
        environment = runner.environment()
        for key in ("tokenscope", "python", "platform"):
            self.assertIn(key, environment)
        self.assertNotIn("hostname", environment)
        self.assertNotIn("node", environment)

    def test_a_report_survives_a_round_trip_through_its_own_json(self):
        original = self.report(PASS, FAIL)
        payload = json.loads(json.dumps(original.to_dict()))
        rebuilt = runner.RunReport.from_dict(payload)
        self.assertEqual(rebuilt.to_dict(), original.to_dict())

    def test_a_future_schema_is_refused_rather_than_guessed(self):
        payload = {"schema": 99}
        with self.assertRaises(ValueError):
            runner.RunReport.from_dict(payload)


class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FakeServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def test_only_runs_the_checks_asked_for_in_registry_order(self):
        client = Client(self.server.base_url, model="fake:echo", timeout=10.0)
        report = runner.run(client, Settings(reps=1), only=["determinism", "throughput"])
        self.assertEqual([r.name for r in report.results], ["determinism", "throughput"])

    def test_an_unknown_check_is_refused_before_anything_is_sent(self):
        client = Client(self.server.base_url, model="fake:echo", timeout=10.0)
        before = len(self.server.requests)
        with self.assertRaises(KeyError):
            runner.run(client, Settings(reps=1), only=["throughput", "nope"])
        self.assertEqual(len(self.server.requests), before)

    def test_a_dead_endpoint_is_unmeasured_and_does_not_stop_the_run(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        client = Client("http://127.0.0.1:%d/v1" % port, model="x", timeout=0.5)
        report = runner.run(client, Settings(reps=1),
                            only=["throughput", "structure"])
        self.assertEqual(len(report.results), 2)
        self.assertTrue(all(r.verdict == UNMEASURED for r in report.results))
        self.assertEqual(report.exit_code, runner.EXIT_CANNOT_SAY)
        self.assertTrue(all(r.notes for r in report.results))

    def test_progress_messages_are_emitted_per_check(self):
        client = Client(self.server.base_url, model="fake:echo", timeout=10.0)
        seen = []
        runner.run(client, Settings(reps=1, determinism_runs=2),
                   only=["determinism"], log=lambda name, message: seen.append((name, message)))
        self.assertEqual(seen[0], ("determinism", "start"))
        self.assertEqual(seen[-1], ("determinism", "done: pass"))


if __name__ == "__main__":
    unittest.main()
