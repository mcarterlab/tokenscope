"""A stand-in model, served over real HTTP with the real wire format.

Why this exists: every measurement in tokenscope is only worth what its test can
reproduce. A test suite that needs a 3 GB of weights, a GPU and a specific laptop
is a test suite that runs on one machine. This server speaks the same
OpenAI-compatible SSE dialect - chunk objects, a usage chunk, ``[DONE]`` - and
chooses its behaviour from the model name, so a check can be exercised against a
model that is fast, slow, flaky, non-deterministic, or lying.

Behaviours (the last colon-separated segment of the model name):

    echo       deterministic sentence, server-reported usage
    nousage    same, but never sends a usage chunk (forces the counted path)
    nondet     different text on every call
    slow       the same answer, 50 ms between chunks
    hang       never answers inside a test's timeout
    fail500    HTTP 500 with a JSON error body
    truncate   three chunks, then the socket closes with no [DONE]
    haystack   echoes a CODE-XXXXXX found in the prompt, else says it cannot
    json       a valid JSON object
    jsonbad    prose where JSON was asked for
"""

from __future__ import annotations

import http.server
import json
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler

ECHO_TEXT = "The answer is a fixed sentence of exactly twelve short words."

CODE_RE = re.compile(r"CODE-[A-Z0-9]{6}")


def _words(text):
    return text.split()


class _Server(http.server.ThreadingHTTPServer):
    """Swallows the one error that is normal here: the client hung up on purpose."""

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, BrokenPipeError, OSError)):
            return  # a dropped connection is a behaviour under test, not a crash
        http.server.ThreadingHTTPServer.handle_error(self, request, client_address)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep test output clean
        pass

    # -- helpers ---------------------------------------------------------
    def _send_json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.send_header("x-request-id", uuid.uuid4().hex)
        self.end_headers()
        self.wfile.write(body)

    def _write_event(self, event):
        self.wfile.write(b"data: " + json.dumps(event).encode("utf-8") + b"\n\n")
        self.wfile.flush()

    def _chunk(self, model, piece, finish=None):
        return {
            "id": "chatcmpl-fake",
            "object": "chat.completion.chunk",
            "model": model,
            "choices": [{"index": 0, "delta": ({"content": piece} if piece else {}),
                         "finish_reason": finish}],
        }

    # -- routes ----------------------------------------------------------
    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._send_json(200, {"object": "list", "data": [
                {"id": name, "object": "model"} for name in sorted(self.server.known_models)
            ]})
            return
        self._send_json(404, {"error": {"message": "no route %s" % self.path}})

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._send_json(400, {"error": {"message": "body is not JSON"}})
            return
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json(404, {"error": {"message": "no route %s" % self.path}})
            return

        self.server.requests.append({
            "path": self.path,
            "payload": payload,
            "headers": {k.lower(): v for k, v in self.headers.items()},
        })

        model = payload.get("model") or ""
        behaviour = model.split(":")[-1] or "echo"
        prompt = " ".join(
            m.get("content") or "" for m in payload.get("messages") or []
            if isinstance(m, dict)
        )

        if behaviour == "fail500":
            self._send_json(500, {"error": {"message": "the model fell over"}})
            return
        if behaviour == "hang":
            time.sleep(0.6)
            self._send_json(200, {"choices": []})
            return

        text = self._answer(behaviour, prompt)
        if payload.get("stream"):
            self._stream(model, behaviour, text, payload)
        else:
            self._send_json(200, {
                "id": "chatcmpl-fake",
                "object": "chat.completion",
                "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": len(_words(prompt)),
                          "completion_tokens": len(_words(text)),
                          "total_tokens": len(_words(prompt)) + len(_words(text))},
            })

    # -- behaviours ------------------------------------------------------
    def _answer(self, behaviour, prompt):
        if behaviour == "nondet":
            return "The answer is %s and it changes every time." % uuid.uuid4().hex[:8]
        if behaviour == "haystack":
            found = CODE_RE.search(prompt)
            return ("CODE-%s" % found.group(0)[5:]) if found else "I could not find a code in the document."
        if behaviour == "ctxfail":
            return "I could not find a code in the document."
        if behaviour == "empty":
            return ""
        if behaviour == "json":
            return '{"planet": "Mars", "moons": 2, "habitable": false}'
        if behaviour == "jsonfence":
            return '```json\n{"planet": "Mars", "moons": 2, "habitable": false}\n```'
        if behaviour == "jsonwrongtype":
            return '{"planet": "Mars", "moons": "two", "habitable": "no"}'
        if behaviour == "jsonbad":
            return "Sure! Mars has two moons and you would not want to live there."
        return ECHO_TEXT

    def _stream(self, model, behaviour, text, payload):
        delay = 0.05 if behaviour == "slow" else self.server.chunk_delay
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("x-request-id", uuid.uuid4().hex)
        self.end_headers()

        if behaviour == "coldstart" and not self.server.first_request_done:
            self.server.first_request_done = True
            time.sleep(0.25)  # the first answer after idle is slow to start

        words = _words(text)
        if behaviour in ("truncate", "stall", "reset"):
            words = words[:3]
        if behaviour == "reasoning":
            for thought in ("Let me think about this. ", "Counting. ", "Checking. "):
                self._write_event({
                    "id": "chatcmpl-fake", "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {"reasoning_content": thought},
                                 "finish_reason": None}],
                })
                if self.server.chunk_delay:
                    time.sleep(self.server.chunk_delay)
        if behaviour == "reasoningslow":
            self._write_event({
                "id": "chatcmpl-fake", "object": "chat.completion.chunk",
                "model": model,
                "choices": [{"index": 0, "delta": {"reasoning": "Thinking. "},
                             "finish_reason": None}],
            })
            time.sleep(0.3)  # output starts at once; the answer takes a while
        for index, word in enumerate(words):
            self._write_event(self._chunk(model, word + " "))
            if behaviour == "stall" and index == 1:
                time.sleep(5.0)  # a model that stops generating mid-answer
            if behaviour == "reset" and index == 1:
                self.connection.close()  # the socket dies, not a clean close
                return
            if delay:
                time.sleep(delay)
        if behaviour == "truncate":
            return  # no finish chunk, no [DONE]: the socket just closes

        self._write_event(self._chunk(model, "", finish="stop"))
        include_usage = (payload.get("stream_options") or {}).get("include_usage")
        if include_usage and behaviour != "nousage":
            billed = len(words) + (3 if behaviour == "reasoning" else 0)
            self._write_event({
                "id": "chatcmpl-fake",
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [],
                "usage": {"prompt_tokens": 1, "completion_tokens": billed,
                          "total_tokens": 1 + billed},
            })
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


class FakeServer(object):
    """A threaded HTTP server on a free loopback port. No model, no GPU."""

    def __init__(self, chunk_delay=0.002):
        self.chunk_delay = chunk_delay
        self._httpd = _Server(("127.0.0.1", 0), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.chunk_delay = chunk_delay
        self._httpd.requests = []
        self._httpd.known_models = set()
        self._httpd.first_request_done = False
        self._thread = None

    @property
    def requests(self):
        """Every request the server received, in order: payload plus headers."""
        return self._httpd.requests

    @property
    def known_models(self):
        return self._httpd.known_models

    @known_models.setter
    def known_models(self, names):
        self._httpd.known_models = set(names)

    @property
    def payloads(self):
        return [record["payload"] for record in self._httpd.requests]

    @property
    def base_url(self):
        host, port = self._httpd.server_address
        return "http://%s:%d/v1" % (host, port)

    @property
    def port(self):
        return self._httpd.server_address[1]

    def start(self):
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread:
            self._thread.join(timeout=5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False
