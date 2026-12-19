"""The HTML report: one file, nothing external, and untrusted text escaped."""

import os
import tempfile
import unittest

from tokenscope.checks import FAIL, PASS, Result
from tokenscope.config import Settings
from tokenscope.report import html
from tokenscope.runner import RunReport


def report_with(*results, model="qwen2.5-coder:3b"):
    results = results or (
        Result("throughput", PASS, "41.2 tokens/s median over 3 runs",
               ">= 20.0 tokens/s", value=41.2, unit="tokens/s",
               figures={"worst_ttft_ms": 412.0},
               samples=[{"rep": 1, "tokens_per_s": 41.2, "ttft_ms": 401.0}],
               notes=["warm-up excluded"], elapsed_s=1.0),
        Result("structure", FAIL, "1 of 2 attempts a complete JSON object",
               "a parseable object on all 2 attempts", value=1.0, unit="good attempts",
               provenance="measured", elapsed_s=0.4),
    )
    return RunReport("http://127.0.0.1:11434/v1", model, Settings(reps=1), results)


class HtmlTest(unittest.TestCase):
    def render(self, report=None):
        return html.render(report or report_with())

    def test_it_is_a_whole_document(self):
        text = self.render()
        self.assertTrue(text.startswith("<!doctype html>"))
        self.assertIn("<title>", text)
        self.assertTrue(text.rstrip().endswith("</html>"))

    def test_it_references_nothing_outside_itself(self):
        text = self.render()
        for forbidden in ("<script", "<link", "src=", "@import", "url(", "<img"):
            self.assertNotIn(forbidden, text.lower())

    def test_it_names_the_model_the_endpoint_and_the_verdict(self):
        text = self.render()
        self.assertIn("qwen2.5-coder:3b", text)
        self.assertIn("http://127.0.0.1:11434/v1", text)
        self.assertIn("NOT TRUSTED", text)

    def test_every_check_is_on_the_page(self):
        text = self.render()
        self.assertIn(">throughput<", text)
        self.assertIn(">structure<", text)
        self.assertIn('class="pill pass"', text)
        self.assertIn('class="pill fail"', text)

    def test_the_samples_are_shown_behind_a_details_element(self):
        text = self.render()
        self.assertIn("<details>", text)
        self.assertIn("1 samples", text)
        self.assertIn("41.2", text)

    def test_text_from_a_server_is_escaped_not_executed(self):
        hostile = Result("context", FAIL,
                         "<script>alert('x')</script>", "<img onerror=alert(1)>",
                         value=0, unit="tokens",
                         notes=["<b>sample answer</b>"],
                         samples=[{"answer": "<svg onload=alert(1)>"}])
        text = self.render(report_with(Result("throughput", PASS, "fine", ">= 1"),
                                       hostile,
                                       model="<script>alert('m')</script>"))
        self.assertNotIn("<script>alert", text)
        self.assertNotIn("<img", text.lower())
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("&lt;img", text)

    def test_the_reproduce_command_is_on_the_page(self):
        text = self.render()
        self.assertIn("--model", text)
        self.assertIn("--min-tokens-per-s", text)

    def test_the_page_stays_small_enough_to_email(self):
        text = self.render()
        self.assertLess(len(text.encode("utf-8")), 80 * 1024)

    def test_it_writes_lf_endings(self):
        handle, path = tempfile.mkstemp(suffix=".html")
        os.close(handle)
        try:
            html.write(report_with(), path)
            with open(path, "rb") as fh:
                raw = fh.read()
            self.assertNotIn(b"\r\n", raw)
            self.assertIn(b"<!doctype html>", raw)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
