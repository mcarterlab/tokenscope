"""The client against a real socket: streaming, labels, and every failure mode."""

import socket
import unittest

from tests.fake_server import ECHO_TEXT, FakeServer
from tokenscope.client import (
    PROVENANCE_COUNTED,
    PROVENANCE_USAGE,
    Client,
    EndpointError,
    classify_reason,
)

MESSAGES = [{"role": "user", "content": "Say something."}]
WORDS = len(ECHO_TEXT.split())


class ServerCase(unittest.TestCase):
    """Shares one fake server: it is a socket, not a model, so it is cheap."""

    @classmethod
    def setUpClass(cls):
        cls.server = FakeServer().start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def client(self, model="fake:echo", **kw):
        kw.setdefault("timeout", 10.0)
        return Client(self.server.base_url, model=model, **kw)

    def last_payload(self):
        return self.server.requests[-1]["payload"]


class StreamingTest(ServerCase):
    def test_streamed_text_is_the_whole_answer(self):
        done = self.client().chat(MESSAGES)
        self.assertEqual(done.text.strip(), ECHO_TEXT.strip())

    def test_server_reported_usage_is_labelled_usage(self):
        done = self.client().chat(MESSAGES)
        self.assertEqual(done.token_provenance, PROVENANCE_USAGE)
        self.assertEqual(done.completion_tokens, WORDS)

    def test_server_without_usage_falls_back_to_a_count_and_says_so(self):
        done = self.client("fake:nousage").chat(MESSAGES)
        self.assertEqual(done.token_provenance, PROVENANCE_COUNTED)
        self.assertEqual(done.completion_tokens, done.chunk_count)
        self.assertEqual(done.completion_tokens, WORDS)

    def test_timings_order_themselves(self):
        done = self.client().chat(MESSAGES)
        self.assertIsNotNone(done.ttft_s)
        self.assertGreater(done.ttft_s, 0.0)
        self.assertGreaterEqual(done.wall_s, done.ttft_s)
        self.assertGreater(done.gen_s, 0.0)

    def test_rate_excludes_first_token_latency(self):
        done = self.client().chat(MESSAGES)
        self.assertGreater(done.tokens_per_s, 0.0)
        self.assertAlmostEqual(done.tokens_per_s, done.completion_tokens / done.gen_s, places=6)
        self.assertLess(done.completion_tokens / done.wall_s, done.tokens_per_s)

    def test_truncated_stream_returns_the_partial_answer(self):
        result = self.client("fake:truncate").chat(MESSAGES)
        self.assertTrue(result.text.strip())
        self.assertIsNone(result.finish_reason)

    def test_request_carries_stream_usage_and_seed(self):
        self.client().chat(MESSAGES, seed=7)
        payload = self.last_payload()
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["seed"], 7)
        self.assertEqual(payload["stream_options"], {"include_usage": True})
        self.assertEqual(payload["temperature"], 0.0)

    def test_max_tokens_is_forwarded(self):
        self.client().chat(MESSAGES, max_tokens=32)
        self.assertEqual(self.last_payload()["max_tokens"], 32)


class BodyTest(ServerCase):
    def test_non_streamed_request_reads_the_message(self):
        done = self.client().chat(MESSAGES, stream=False)
        self.assertEqual(done.text.strip(), ECHO_TEXT.strip())
        self.assertFalse(done.streamed)
        self.assertEqual(done.token_provenance, PROVENANCE_USAGE)
        self.assertIsNone(done.ttft_s)


class BrokenStreamTest(ServerCase):
    """The stream can die in the middle, and that is not a traceback."""

    def test_a_stall_mid_stream_is_a_timeout(self):
        with self.assertRaises(EndpointError) as caught:
            self.client("fake:stall", timeout=0.4).chat(MESSAGES)
        self.assertEqual(caught.exception.kind, "timeout")
        self.assertIn("mid-stream", str(caught.exception))

    def test_a_dropped_connection_is_never_reported_as_a_clean_finish(self):
        # A hard socket reset is not always distinguishable from a clean close at
        # this layer, so either outcome is acceptable - a partial marked
        # unterminated, or an honest transport error. A clean finish is not.
        try:
            done = self.client("fake:reset").chat(MESSAGES)
        except EndpointError as exc:
            self.assertIn(exc.kind, ("protocol", "timeout", "unreachable"))
        else:
            self.assertFalse(done.terminated)

    def test_a_clean_close_without_done_is_a_partial_answer(self):
        done = self.client("fake:truncate").chat(MESSAGES)
        self.assertTrue(done.text.strip())
        self.assertFalse(done.terminated)


class ReasoningTest(ServerCase):
    """A thinking model must not leak its thoughts into the answer or the rate."""

    def test_reasoning_is_counted_but_kept_out_of_the_answer(self):
        done = self.client("fake:reasoning").chat(MESSAGES)
        self.assertEqual(done.text.strip(), ECHO_TEXT.strip())
        self.assertNotIn("think", done.text.lower())
        self.assertEqual(done.reasoning_deltas, 3)
        self.assertGreater(done.reasoning_chars, 0)
        self.assertIn("think", done.reasoning_text.lower())

    def test_first_token_any_kind_precedes_the_first_answer_token(self):
        done = self.client("fake:reasoning").chat(MESSAGES)
        self.assertIsNotNone(done.first_any_s)
        self.assertLessEqual(done.first_any_s, done.ttft_s)

    def test_the_rate_uses_answer_chunks_not_the_inflated_server_count(self):
        done = self.client("fake:reasoning").chat(MESSAGES)
        self.assertEqual(done.rate_provenance, PROVENANCE_COUNTED)
        self.assertEqual(done.rate_tokens, done.chunk_count)
        self.assertGreater(done.completion_tokens, done.chunk_count)
        self.assertAlmostEqual(done.tokens_per_s, done.chunk_count / done.gen_s, places=6)
        self.assertLess(done.tokens_per_s, done.completion_tokens / done.gen_s)


class FailureTest(ServerCase):
    def test_http_error_carries_status_and_body(self):
        with self.assertRaises(EndpointError) as caught:
            self.client("fake:fail500").chat(MESSAGES)
        self.assertEqual(caught.exception.kind, "http")
        self.assertEqual(caught.exception.status, 500)
        self.assertIn("fell over", caught.exception.detail)

    def test_timeout_is_a_timeout_not_an_unreachable(self):
        with self.assertRaises(EndpointError) as caught:
            self.client("fake:hang", timeout=0.15).chat(MESSAGES)
        self.assertEqual(caught.exception.kind, "timeout")

    def test_closed_port_is_reported_as_no_answer(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        with self.assertRaises(EndpointError) as caught:
            Client("http://127.0.0.1:%d/v1" % port, timeout=1.0).chat(MESSAGES)
        # Windows often reports a closed loopback port as a connect timeout rather
        # than a refusal, so either kind is the truth here - but the URL must appear.
        self.assertIn(caught.exception.kind, ("unreachable", "timeout"))
        self.assertIn("127.0.0.1:%d" % port, str(caught.exception))

    def test_empty_messages_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            self.client().chat([])


class ClassificationTest(unittest.TestCase):
    """The error taxonomy, tested directly rather than through the OS."""

    def test_timeout_is_a_timeout(self):
        self.assertEqual(classify_reason(TimeoutError("timed out")), "timeout")

    def test_refusal_is_unreachable(self):
        self.assertEqual(classify_reason(ConnectionRefusedError(111, "refused")),
                         "unreachable")

    def test_dns_failure_is_unreachable(self):
        self.assertEqual(classify_reason(socket.gaierror(-2, "no such host")),
                         "unreachable")


class UrlTest(unittest.TestCase):
    def test_base_url_gets_the_route(self):
        self.assertEqual(Client("http://h:1/v1").chat_url, "http://h:1/v1/chat/completions")

    def test_trailing_slash_is_not_doubled(self):
        self.assertEqual(Client("http://h:1/v1/").chat_url, "http://h:1/v1/chat/completions")

    def test_a_full_route_is_left_alone(self):
        url = "http://h:1/v1/chat/completions"
        self.assertEqual(Client(url).chat_url, url)

    def test_missing_base_url_is_rejected(self):
        with self.assertRaises(ValueError):
            Client("")


if __name__ == "__main__":
    unittest.main()
