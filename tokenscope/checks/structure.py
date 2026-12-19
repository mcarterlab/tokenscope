"""Will the model give you JSON you can parse, twice in a row?

Most production uses of a model end in machine reading its output. A model that
emits a lovely object nine times in ten is a model that pages you at 3am, so the
bar here is every attempt, not the average.
"""

from __future__ import annotations

import json
import time

from . import FAIL, PASS, Result, check

PROMPT = ("Answer with a single JSON object and nothing else. The keys are "
          "planet (a string), moons (an integer) and habitable (a boolean). "
          "Answer for Mars.")
EXPECTED = ("planet", "moons", "habitable")


def _attempts(ctx):
    """How many times to ask.

    Two is a smoke test; a flaky quantised model often misses JSON one time in
    ten rather than one in two, and a check that only samples twice cannot see
    that. --structure-runs makes the sample size the operator's call.
    """
    return max(1, int(ctx.settings.structure_runs))


def _strip_fence(text):
    """Remove a ```json ... ``` wrapper. Returns (body, was_fenced)."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped, False
    body = stripped[3:]
    if body[:4].lower() == "json":
        body = body[4:]
    if body.endswith("```"):
        body = body[:-3]
    return body.strip(), True


def _types_match(payload):
    if not isinstance(payload, dict):
        return []
    ok = []
    if isinstance(payload.get("planet"), str):
        ok.append("planet")
    moons = payload.get("moons")
    if isinstance(moons, int) and not isinstance(moons, bool):
        ok.append("moons")
    if isinstance(payload.get("habitable"), bool):
        ok.append("habitable")
    return ok


@check("structure", "machine-readable output on every attempt")
def run(ctx):
    started = time.perf_counter()
    attempts = _attempts(ctx)
    gate = "a parseable JSON object with %s on all %d attempts" % (
        "/".join(EXPECTED), attempts)

    samples = []
    good = 0
    budget = max(96, ctx.settings.max_answer_tokens)
    for attempt in range(attempts):
        done = ctx.client.chat(
            [{"role": "user", "content": PROMPT}],
            temperature=0.0, max_tokens=budget)
        body, fenced = _strip_fence(done.text)
        parsed = True
        payload = None
        try:
            payload = json.loads(body)
        except ValueError:
            parsed = False
        fields = _types_match(payload) if parsed else []
        complete = parsed and len(fields) == len(EXPECTED)
        good += 1 if complete else 0
        samples.append({
            "attempt": attempt + 1,
            "parsed": parsed,
            "fenced": fenced,
            "fields_ok": len(fields),
            "reasoning": done.reasoning_deltas,
            "answer": done.text.strip()[:90],
        })
        ctx.log("attempt %d: %s%s" % (
            attempt + 1,
            "json" if parsed else "not json",
            "" if not parsed else " (%d/%d fields)" % (len(fields), len(EXPECTED))))

    elapsed = time.perf_counter() - started
    verdict = PASS if good == attempts else FAIL
    if good == attempts:
        headline = "%d of %d attempts a complete JSON object with the right types" % (
            good, attempts)
    elif good:
        headline = "%d of %d attempts a complete JSON object" % (good, attempts)
    else:
        headline = "no attempt produced a parseable object with the requested fields"

    notes = []
    if any(sample["reasoning"] for sample in samples):
        notes.append("the model streamed reasoning before its answer; the answer was "
                     "parsed on its own, so a separated thinking block does not break "
                     "the check - thinking left inside the content would")
    if any(sample["reasoning"] and not sample["answer"] for sample in samples):
        notes.append("at least one attempt never produced an answer at all, which is "
                     "what a thinking model does when the token budget runs out mid-"
                     "thought; raise --max-answer-tokens for those")
    if any(s["fenced"] for s in samples):
        notes.append("the answer arrived inside a ``` fence; a strict json.loads on the "
                     "raw text would have failed, so the caller must strip it")
    if any(not s["parsed"] for s in samples):
        notes.append("a strict pipeline would have raised on at least one attempt; "
                     "a schema library with a retry loop is the usual mitigation")
    if all(s["parsed"] for s in samples) and good < attempts:
        notes.append("all %d answers parsed, but at least one had a value with the "
                     "wrong type; valid JSON is not the same as a usable answer"
                     % attempts)
    if attempts < 10:
        notes.append("%d attempts is a smoke test; a model that misses one answer in "
                     "ten needs --structure-runs 10 to show it" % attempts)

    return Result(
        "structure", verdict, headline, gate=gate,
        value=float(good), unit="good attempts", provenance="measured",
        figures={
            "attempts": attempts,
            "good": good,
            "fenced": sum(1 for s in samples if s["fenced"]),
            "unparseable": sum(1 for s in samples if not s["parsed"]),
        },
        notes=notes, samples=samples, elapsed_s=round(elapsed, 2),
    )
