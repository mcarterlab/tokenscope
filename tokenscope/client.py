"""A chat client for any OpenAI-compatible endpoint, on the standard library.

Three things this module refuses to do, because a benchmark that does them is
reporting something other than what happened:

* retry a request it does not understand - a failure is a measurement too;
* guess whether a stream ended - ``[DONE]`` or the socket closing decides;
* call a counted chunk a server-reported token - the two are labelled
  differently everywhere they surface (``PROVENANCE_*``).
"""

from __future__ import annotations

import http.client
import json
import socket
import time
import urllib.error
import urllib.request

PROVENANCE_USAGE = "usage"      # the server told us how many tokens it made
PROVENANCE_COUNTED = "counted"  # we counted content chunks ourselves

DEFAULT_TIMEOUT_S = 120.0


class EndpointError(RuntimeError):
    """A request that did not produce a usable completion.

    ``kind`` is one of: unreachable, http, timeout, protocol. Each one a caller
    can act on differently, and each one a report has to be able to print
    honestly instead of as a zero.
    """

    def __init__(self, kind, message, status=None, detail=""):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.detail = detail


def classify_reason(reason):
    """Map a transport failure onto an ``EndpointError`` kind.

    Deliberately dumb and platform-independent: a socket that timed out did not
    answer; everything else that never got a response could not be reached. Note
    that some Windows loopback configurations report a closed local port as a
    connect timeout rather than a refusal, so "timeout" here is not proof the
    host is listening.
    """
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "timeout"
    return "unreachable"


class Completion(object):
    """One request's worth of measurement.

    Times are seconds, taken from ``time.perf_counter`` on this machine, so they
    are comparable with each other and with nothing else.
    """

    __slots__ = (
        "text", "model", "usage", "ttft_s", "wall_s", "gen_s", "chunk_count",
        "completion_tokens", "token_provenance", "finish_reason", "streamed",
        "request_id", "terminated", "reasoning_deltas", "reasoning_chars",
        "first_any_s", "reasoning_text",
    )

    def __init__(self, text, model=None, usage=None, ttft_s=None, wall_s=None,
                 gen_s=None, chunk_count=0, completion_tokens=None,
                 token_provenance=None, finish_reason=None, streamed=True,
                 request_id=None, terminated=True, reasoning_deltas=0,
                 reasoning_chars=0, first_any_s=None, reasoning_text=""):
        self.text = text
        self.model = model
        self.usage = usage or {}
        self.ttft_s = ttft_s
        self.wall_s = wall_s
        self.gen_s = gen_s
        self.chunk_count = chunk_count
        self.completion_tokens = completion_tokens
        self.token_provenance = token_provenance
        self.finish_reason = finish_reason
        self.streamed = streamed
        self.request_id = request_id
        # True only when the server said the answer was finished: [DONE], or a
        # finish_reason. A socket that just closes leaves this False, and a check
        # that needs a whole answer can refuse the sample instead of guessing.
        self.terminated = terminated
        # Reasoning models stream a separate delta field before the answer. Those
        # chunks are not the answer: they are counted here, kept out of `text`, and
        # kept out of the rate (the server's own token count includes them).
        self.reasoning_deltas = reasoning_deltas
        self.reasoning_chars = reasoning_chars
        self.reasoning_text = reasoning_text
        self.first_any_s = first_any_s

    @property
    def rate_tokens(self):
        """The token count a rate should be computed from.

        When a model thinks out loud, the server's completion_tokens counts the
        thinking, but those tokens were emitted BEFORE the window we timed, so
        dividing them by the answer's duration inflates the rate. The counted
        answer chunks are the honest numerator there.
        """
        if self.reasoning_deltas and self.chunk_count > 1:
            return self.chunk_count
        return self.completion_tokens

    @property
    def rate_provenance(self):
        if self.reasoning_deltas and self.chunk_count > 1:
            return PROVENANCE_COUNTED
        return self.token_provenance

    @property
    def budget_exhausted(self):
        """The server stopped at max_tokens rather than at the end of an answer."""
        return self.finish_reason == "length"

    @property
    def thoughts_only(self):
        """Reasoning arrived and no answer did: the budget went on thinking."""
        return bool(self.reasoning_deltas) and not self.text.strip()

    @property
    def tokens_per_s(self):
        """Generation rate: tokens emitted divided by the time spent emitting them.

        Both halves are real or the answer is None. A rate computed over the whole
        request would fold first-token latency into it and flatter the model.
        """
        if not self.rate_tokens or not self.gen_s or self.gen_s <= 0:
            return None
        return self.rate_tokens / self.gen_s

    def as_dict(self):
        return {
            "text": self.text,
            "model": self.model,
            "ttft_s": self.ttft_s,
            "wall_s": self.wall_s,
            "gen_s": self.gen_s,
            "chunk_count": self.chunk_count,
            "completion_tokens": self.completion_tokens,
            "token_provenance": self.token_provenance,
            "tokens_per_s": self.tokens_per_s,
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "terminated": self.terminated,
            "reasoning_deltas": self.reasoning_deltas,
            "reasoning_chars": self.reasoning_chars,
            "first_any_s": self.first_any_s,
            "rate_provenance": self.rate_provenance,
        }

    def __repr__(self):
        return "<Completion %d chars ttft=%s tokens=%s %s>" % (
            len(self.text),
            "%.3fs" % self.ttft_s if self.ttft_s is not None else "?",
            self.completion_tokens,
            self.token_provenance or "?",
        )


class Client(object):
    """A minimal client for ``POST {base_url}/chat/completions``."""

    def __init__(self, base_url, model=None, api_key=None, timeout=DEFAULT_TIMEOUT_S,
                 user_agent=None):
        if not base_url or not isinstance(base_url, str):
            raise ValueError("base_url is required, e.g. http://127.0.0.1:11434/v1")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.user_agent = user_agent or "tokenscope"

    # -- urls ------------------------------------------------------------
    @property
    def chat_url(self):
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return self.base_url + "/chat/completions"

    # -- transport -------------------------------------------------------
    def _headers(self):
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
            "User-Agent": self.user_agent,
        }
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        return headers

    def _open(self, payload):
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.chat_url, data=body, headers=self._headers(), method="POST")
        started = time.perf_counter()
        try:
            response = urllib.request.urlopen(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:600]
            except Exception:  # pragma: no cover - reading an error body can fail
                pass
            raise EndpointError(
                "http", "HTTP %d from %s" % (exc.code, self.chat_url),
                status=exc.code, detail=detail) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise EndpointError("timeout", "no response within %.1fs from %s"
                                % (self.timeout, self.chat_url)) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            kind = classify_reason(reason)
            raise EndpointError(kind,
                                "cannot reach %s: %s" % (self.chat_url, reason)) from exc
        except (ConnectionError, OSError) as exc:
            raise EndpointError("unreachable",
                                "cannot reach %s: %s" % (self.chat_url, exc)) from exc
        return response, started

    # -- api -------------------------------------------------------------
    def chat(self, messages, temperature=0.0, seed=None, max_tokens=None,
             stream=True, want_usage=True, extra_body=None):
        """Send one chat request and return a :class:`Completion`.

        Raises :class:`EndpointError`; it never invents an empty completion.
        """
        if not messages:
            raise ValueError("messages must not be empty")
        payload = {
            "model": self.model,
            "messages": list(messages),
            "temperature": temperature,
            "stream": bool(stream),
        }
        if max_tokens is not None:
            payload["max_tokens"] = int(max_tokens)
        if seed is not None:
            payload["seed"] = int(seed)
        if stream and want_usage:
            payload["stream_options"] = {"include_usage": True}
        if extra_body:
            payload.update(extra_body)

        response, started = self._open(payload)
        if stream:
            return self._read_stream(response, started)
        return self._read_body(response, started)

    # -- readers ---------------------------------------------------------
    def _read_stream(self, response, started):
        request_id = response.headers.get("x-request-id")
        text_parts = []
        usage = {}
        model = None
        finish_reason = None
        chunk_count = 0
        reasoning_deltas = 0
        reasoning_chars = 0
        reasoning_parts = []
        first_at = None
        first_any_at = None
        last_at = None
        done = False
        try:
            for raw in response:
                if not raw:
                    continue
                line = raw.strip()
                if not line or line.startswith(b":"):
                    continue
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    done = True
                    break
                try:
                    event = json.loads(data.decode("utf-8"))
                except ValueError:
                    raise EndpointError(
                        "protocol", "stream chunk is not JSON: %r" % data[:120]) from None
                if not isinstance(event, dict):
                    raise EndpointError("protocol", "stream chunk is not an object")
                if event.get("error"):
                    raise EndpointError("protocol", "server reported an error in the stream",
                                        detail=json.dumps(event["error"])[:400])
                model = event.get("model") or model
                if event.get("usage"):
                    usage = event["usage"]
                choices = event.get("choices") or []
                if not choices:
                    continue
                choice = choices[0] or {}
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                delta = choice.get("delta") or {}
                # DeepSeek and vLLM style: a separate field. Ollama and llama.cpp put
                # thinking inside `content`, which this client deliberately does not
                # try to parse - see the README on reasoning models.
                thinking = delta.get("reasoning_content") or delta.get("reasoning")
                if isinstance(thinking, str) and thinking:
                    now = time.perf_counter()
                    if first_any_at is None:
                        first_any_at = now
                    reasoning_deltas += 1
                    reasoning_chars += len(thinking)
                    reasoning_parts.append(thinking)
                piece = delta.get("content")
                if piece:
                    now = time.perf_counter()
                    if first_any_at is None:
                        first_any_at = now
                    if first_at is None:
                        first_at = now
                    last_at = now
                    text_parts.append(piece)
                    chunk_count += 1
        except (TimeoutError, socket.timeout) as exc:
            # A model that stops generating mid-answer is a timeout, not a crash.
            raise EndpointError(
                "timeout",
                "the stream stopped sending mid-stream after %d chunk(s)" % chunk_count,
                detail="%d characters had arrived" % len("".join(text_parts)),
            ) from exc
        except (ConnectionError, http.client.HTTPException, OSError) as exc:
            raise EndpointError(
                "protocol",
                "the stream died after %d chunk(s) without a terminator" % chunk_count,
                detail=repr(exc),
            ) from exc
        finally:
            try:
                response.close()
            except Exception:  # pragma: no cover
                pass

        wall = time.perf_counter() - started
        text = "".join(text_parts)
        terminated = done or finish_reason is not None
        reported = usage.get("completion_tokens")
        if reported:
            tokens, provenance = int(reported), PROVENANCE_USAGE
        elif chunk_count:
            tokens, provenance = chunk_count, PROVENANCE_COUNTED
        else:
            tokens, provenance = None, None
        if not text and not terminated:
            raise EndpointError("protocol", "the stream closed without content or [DONE]")
        return Completion(
            text=text,
            model=model,
            usage=usage,
            ttft_s=(first_at - started) if first_at is not None else None,
            wall_s=wall,
            gen_s=(last_at - first_at) if (first_at is not None and last_at is not None) else None,
            chunk_count=chunk_count,
            completion_tokens=tokens,
            token_provenance=provenance,
            finish_reason=finish_reason,
            streamed=True,
            request_id=request_id,
            terminated=terminated,
            reasoning_deltas=reasoning_deltas,
            reasoning_chars=reasoning_chars,
            reasoning_text="".join(reasoning_parts),
            first_any_s=(first_any_at - started) if first_any_at is not None else None,
        )

    def _read_body(self, response, started):
        request_id = response.headers.get("x-request-id")
        try:
            body = response.read()
        except (TimeoutError, socket.timeout) as exc:
            raise EndpointError("timeout", "body read timed out") from exc
        finally:
            try:
                response.close()
            except Exception:  # pragma: no cover
                pass
        wall = time.perf_counter() - started
        try:
            payload = json.loads(body.decode("utf-8"))
        except ValueError:
            raise EndpointError("protocol", "response is not JSON: %r" % body[:200]) from None
        if payload.get("error"):
            raise EndpointError("protocol", "server reported an error",
                                detail=json.dumps(payload["error"])[:400])
        choices = payload.get("choices") or []
        if not choices:
            raise EndpointError("protocol", "response has no choices")
        choice = choices[0] or {}
        message = choice.get("message") or {}
        text = message.get("content") or ""
        usage = payload.get("usage") or {}
        reported = usage.get("completion_tokens")
        return Completion(
            text=text,
            model=payload.get("model"),
            usage=usage,
            ttft_s=None,
            wall_s=wall,
            gen_s=None,
            chunk_count=0,
            completion_tokens=int(reported) if reported else None,
            token_provenance=PROVENANCE_USAGE if reported else None,
            finish_reason=choice.get("finish_reason"),
            streamed=False,
            request_id=request_id,
            terminated=bool(choice.get("finish_reason")),
        )
