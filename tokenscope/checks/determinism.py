"""Does the same request give the same answer?

A model that answers differently every time at temperature 0 is not a defect in
the model - it is a fact about the serving stack (batching, quantised kernels, a
server that ignores the seed). It matters anyway: a cache keyed on the prompt, a
test suite that pins an answer, or a reproducible benchmark all assume it.
"""

from __future__ import annotations

import time

from . import FAIL, PASS, Result, check

PROMPT = "Write one sentence about the sea. Reply with the sentence only."
SEED = 12345


def _first_difference(left, right):
    """Index of the first differing character, or the shorter length."""
    for index, (a, b) in enumerate(zip(left, right, strict=False)):
        if a != b:
            return index
    return min(len(left), len(right))


@check("determinism", "identical answers across identical requests")
def run(ctx):
    started = time.perf_counter()
    runs = ctx.settings.determinism_runs
    gate = "one distinct answer across %d runs at temperature 0, seed %d" % (runs, SEED)

    outputs = []
    samples = []
    for index in range(runs):
        done = ctx.client.chat(
            [{"role": "user", "content": PROMPT}],
            temperature=0.0, seed=SEED, max_tokens=64)
        normalised = " ".join(done.text.split())
        outputs.append(normalised)
        samples.append({
            "run": index + 1,
            "chars": len(normalised),
            "preview": normalised[:70],
        })
        ctx.log("run %d: %d chars" % (index + 1, len(normalised)))

    elapsed = time.perf_counter() - started
    distinct = sorted(set(outputs))
    verdict = PASS if len(distinct) == 1 else FAIL

    if len(distinct) == 1:
        headline = "%d of %d runs byte-identical" % (runs, runs)
    else:
        headline = "%d distinct answers in %d runs" % (len(distinct), runs)

    notes = []
    if len(distinct) > 1:
        at = _first_difference(distinct[0], distinct[1])
        notes.append("the first two distinct answers diverge at character %d: %r vs %r"
                     % (at, distinct[0][max(0, at - 20):at + 20],
                        distinct[1][max(0, at - 20):at + 20]))
        notes.append("this may mean the server ignores the seed, or that batching "
                     "changes the arithmetic between requests - the check cannot tell "
                     "which, only that the output moved")

    return Result(
        "determinism", verdict, headline, gate=gate,
        value=len(distinct), unit="distinct answers", provenance="measured",
        figures={
            "runs": runs,
            "distinct_answers": len(distinct),
            "matching_the_most_common": max(outputs.count(text) for text in distinct),
            "seed": SEED,
            "temperature": 0.0,
        },
        notes=notes, samples=samples, elapsed_s=round(elapsed, 2),
    )
