"""The command line end to end: arguments, output, and the exit codes."""

import io
import json
import os
import socket
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tests.fake_server import FakeServer
from tokenscope import __version__, cli


class CliCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = FakeServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def invoke(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as exc:  # argparse's own exits
                code = exc.code if isinstance(exc.code, int) else 1
        return code, out.getvalue(), err.getvalue()

    def base(self, *extra):
        return ["--base-url", self.server.base_url] + list(extra)


class UsageTest(CliCase):
    def test_no_model_is_a_usage_error_not_a_crash(self):
        code, _, err = self.invoke(*self.base())
        self.assertEqual(code, cli.EXIT_USAGE)
        self.assertIn("--model", err)

    def test_an_unknown_check_names_the_real_ones(self):
        code, _, err = self.invoke(*self.base("--model", "fake:echo", "--checks", "vibes"))
        self.assertEqual(code, cli.EXIT_USAGE)
        self.assertIn("throughput", err)

    def test_list_checks_prints_all_four_and_exits_zero(self):
        code, out, _ = self.invoke("--list-checks")
        self.assertEqual(code, 0)
        for name in ("throughput", "determinism", "context", "structure"):
            self.assertIn(name, out)

    def test_version_is_the_package_version(self):
        code, out, _ = self.invoke("--version")
        self.assertEqual(code, 0)
        self.assertIn(__version__, out)

    def test_the_model_can_come_from_the_environment(self):
        with mock.patch.dict(os.environ, {"TOKENSCOPE_MODEL": "qwen2.5-coder:3b-probe"}):
            args = cli.build_parser().parse_args([])
        self.assertEqual(args.model, "qwen2.5-coder:3b-probe")

    def test_an_empty_model_name_is_refused(self):
        code, _, err = self.invoke(*self.base("--model", "  "))
        self.assertEqual(code, cli.EXIT_USAGE)
        self.assertIn("--model", err)

    def test_a_timeout_on_every_request_is_cannot_say_not_a_crash(self):
        code, out, _ = self.invoke(
            *self.base("--model", "fake:hang", "--checks", "structure",
                       "--timeout", "0.3", "--quiet"))
        self.assertEqual(code, 2)
        self.assertIn("CANNOT SAY", out)
        self.assertIn("timeout", out.lower())


class RunTest(CliCase):
    def test_a_good_run_exits_zero_and_says_trusted(self):
        code, out, err = self.invoke(
            *self.base("--model", "fake:echo", "--checks", "determinism",
                       "--determinism-runs", "2"))
        self.assertEqual(code, 0)
        self.assertIn("VERDICT: TRUSTED", out)
        self.assertIn("[determinism] start", err)

    def test_a_missed_bar_exits_one(self):
        code, out, _ = self.invoke(
            *self.base("--model", "fake:echo", "--checks", "throughput",
                       "--reps", "1", "--min-tokens-per-s", "1000000"))
        self.assertEqual(code, 1)
        self.assertIn("NOT TRUSTED", out)
        self.assertIn("FAIL", out)

    def test_an_unreachable_endpoint_is_cannot_say(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        code, out, _ = self.invoke(
            "--base-url", "http://127.0.0.1:%d/v1" % port, "--model", "x",
            "--checks", "throughput", "--reps", "1", "--timeout", "0.5")
        self.assertEqual(code, 2)
        self.assertIn("CANNOT SAY", out)

    def test_json_report_is_written_and_well_formed(self):
        with self.subTest("file"):
            path = self._temp_path()
            try:
                code, _, _ = self.invoke(
                    *self.base("--model", "fake:json", "--checks", "structure",
                               "--quiet", "--json", path))
                self.assertEqual(code, 0)
                with open(path, encoding="utf-8") as fh:
                    payload = json.loads(fh.read())
                self.assertEqual(payload["schema"], 1)
                self.assertEqual(payload["summary"]["verdict"], "trusted")
                self.assertEqual(len(payload["results"]), 1)
            finally:
                os.unlink(path)

    def test_json_to_stdout_is_only_json(self):
        code, out, _ = self.invoke(
            *self.base("--model", "fake:echo", "--checks", "determinism",
                       "--determinism-runs", "2", "--quiet", "--json", "-"))
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["model"], "fake:echo")

    def test_structure_runs_reaches_the_check(self):
        code, out, _ = self.invoke(
            *self.base("--model", "fake:json", "--checks", "structure",
                       "--structure-runs", "3", "--quiet"))
        self.assertEqual(code, 0, out)
        self.assertIn("3 of 3 attempts", out)

    def test_html_report_is_written_self_contained(self):
        path = self._temp_path() + ".html"
        try:
            code, _, _ = self.invoke(
                *self.base("--model", "fake:echo", "--checks", "determinism",
                           "--determinism-runs", "2", "--quiet", "--html", path))
            self.assertEqual(code, 0)
            with open(path, encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn("<!doctype html>", html.lower())
            self.assertIn("fake:echo", html)
            self.assertNotIn("<script", html.lower())
        finally:
            os.remove(path)

    def _mkstemp(self, suffix):
        handle, path = tempfile.mkstemp(suffix=suffix)
        os.close(handle)
        return path

    def _temp_path(self):
        return self._mkstemp(".json")
