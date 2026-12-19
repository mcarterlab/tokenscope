"""The two text surfaces: the console layout and the JSON schema."""

import json
import os
import tempfile
import unittest

from tokenscope.checks import FAIL, PASS, UNMEASURED, Result
from tokenscope.config import Settings
from tokenscope.report import console, json_out
from tokenscope.runner import RunReport

LONG = ("recalled the code up to 8192 tokens, lost it at 16384, which is the point "
        "where the window stops being a window and starts being a brochure")


def sample_report(*results):
    results = results or (
        Result("throughput", PASS, "41.2 tokens/s median over 3 runs, 118 ms to first token",
               ">= 20.0 tokens/s and <= 2000 ms to first token",
               value=41.2, unit="tokens/s", figures={"median_tokens_per_s": 41.2},
               samples=[{"rep": 1, "tokens_per_s": 41.2}], elapsed_s=2.4),
        Result("context", FAIL, LONG, ">= 2048 tokens of usable context",
               value=8192, unit="tokens", provenance="mixed",
               notes=["the failure at 16384 tokens is a cliff to check by hand"]),
    )
    return RunReport("http://127.0.0.1:8080/v1", "qwen2.5-coder:3b", Settings(reps=1),
                     results)


class ConsoleTest(unittest.TestCase):
    def render(self, report=None):
        return console.render(report or sample_report(), elapsed_s=2.4)

    def test_header_names_the_endpoint_and_the_model(self):
        text = self.render()
        self.assertIn("http://127.0.0.1:8080/v1", text)
        self.assertIn("qwen2.5-coder:3b", text)

    def test_every_check_appears_with_its_verdict_and_bar(self):
        text = self.render()
        self.assertIn("throughput", text)
        self.assertIn("PASS", text)
        self.assertIn("FAIL", text)
        self.assertIn("bar: >=", text)

    def test_no_line_is_wider_than_the_page(self):
        for line in self.render().splitlines():
            self.assertLessEqual(len(line), 78, "over-wide line: %r" % line)

    def test_the_headline_starts_where_its_wrapped_lines_continue(self):
        text = self.render()
        for line in text.splitlines():
            if "tokens/s median" in line:
                self.assertEqual(len(line) - len(line.lstrip()), 2)
                column = line.index("41.2 tokens")
                break
        else:
            self.fail("no throughput headline in the render")
        continuation = [l for l in text.splitlines()
                        if l.startswith(" " * column) and l.strip() and
                        len(l) - len(l.lstrip()) == column]
        self.assertTrue(continuation, "no continuation line at column %d" % column)

    def test_a_short_verdict_does_not_leave_a_hole_before_the_number(self):
        text = self.render()
        row = [line for line in text.splitlines() if "throughput" in line][0]
        self.assertLessEqual(len(row.split("PASS")[1]) - len(
            row.split("PASS")[1].lstrip()), 1,
            "more than one space between the verdict and the number: %r" % row)

    def test_a_long_headline_wraps_rather_than_being_cut(self):
        text = self.render()
        self.assertIn("starts being a brochure", text)

    def test_the_provenance_and_notes_are_printed(self):
        text = self.render()
        self.assertIn("provenance: mixed", text)
        self.assertIn("note: the failure at 16384", text)

    def test_an_unmeasured_check_says_cannot_say_at_the_bottom(self):
        report = sample_report(
            Result("throughput", PASS, "fine", ">= 1"),
            Result("structure", UNMEASURED, "the endpoint did not answer (timeout)",
                   "unreachable endpoint", provenance="unmeasured"))
        text = self.render(report)
        self.assertIn("CANNOT SAY", text)
        self.assertIn("exit 2", text)

    def test_a_failed_run_counts_the_failures(self):
        text = self.render()
        self.assertIn("1 passed, 1 failed", text)
        self.assertIn("exit 1", text)


class JsonTest(unittest.TestCase):
    def test_the_document_parses_and_carries_the_summary(self):
        payload = json.loads(json_out.render(sample_report()))
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(payload["summary"]["checks"], 2)
        self.assertEqual(payload["summary"]["failed"], 1)
        self.assertEqual(payload["summary"]["verdict"], "not trusted")

    def test_every_result_keeps_its_samples(self):
        payload = json.loads(json_out.render(sample_report()))
        throughput = payload["results"][0]
        self.assertEqual(throughput["samples"], [{"rep": 1, "tokens_per_s": 41.2}])
        self.assertEqual(throughput["value"], 41.2)

    def test_the_file_is_written_with_lf_endings(self):
        handle, path = tempfile.mkstemp(suffix=".json")
        os.close(handle)
        try:
            json_out.write(sample_report(), path)
            with open(path, "rb") as fh:
                raw = fh.read()
            self.assertNotIn(b"\r\n", raw)
            self.assertEqual(json.loads(raw.decode("utf-8"))["schema"], 1)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
