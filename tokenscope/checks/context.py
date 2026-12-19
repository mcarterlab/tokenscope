"""Does the model still find the fact when the context is long?

The advertised context window is a capacity claim. This is the capability
question: put a unique code in the middle of a long document, ask for it, and
walk the sizes up until the model stops answering. The largest size it answered
is the one a real prompt can rely on.

Prompt sizes are ESTIMATED from character count (roughly four characters per
token). That is why the check is labelled 'mixed': the recall is measured, the
size it happened at is not.
"""

from __future__ import annotations

import random
import time

from . import FAIL, PASS, Result, check

WORDS = (
    "harbour lantern gravel meadow copper thistle willow marble signal hollow "
    "quarry timber prairie cobalt amber cistern bramble ferrous lattice meadow "
    "northern orchard pipework radiant sandstone trellis undercut valley wagon "
    "yarrow zinc anchor beacon cairn dolphin estuary furnace granite heather "
    "irrigation juniper kiln limestone mortar nugget oakum pillar quartz"
).split()

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

INSTRUCTIONS = (
    "Read the document below, then answer the question at the end.\n\n"
    "----- DOCUMENT -----\n"
)
QUESTION = (
    "\n----- END DOCUMENT -----\n\n"
    "Question: what is the reference code? Reply with the code only."
)


def _code(rng):
    return "CODE-" + "".join(rng.choice(CODE_ALPHABET) for _ in range(6))


def _document(size, code):
    """About ``size`` estimated tokens, with the code buried at 40% depth.

    Built from whole sentences rather than a word count, because a word count is
    not a token count: twelve random words make a sentence of a knowable length,
    and the document is filled until the estimate reaches the target.
    """
    rng = random.Random(size)
    sentences = []
    approx = 0
    while approx < size:
        sentence = " ".join(rng.choice(WORDS) for _ in range(12)) + "."
        sentences.append(sentence)
        approx += len(sentence) // 4 + 1
    at = max(0, int(len(sentences) * 0.4))
    sentences.insert(at, "The reference code is %s." % code)
    return INSTRUCTIONS + " ".join(sentences) + QUESTION


@check("context", "recall of a buried fact as the prompt grows")
def run(ctx):
    started = time.perf_counter()
    settings = ctx.settings
    sizes = list(settings.context_sizes)
    gate = ">= %d tokens of usable context" % settings.min_context_tokens

    samples = []
    usable = 0
    first_failure = None
    for size in sizes:
        rng = random.Random(size * 7919)
        code = _code(rng)
        prompt = _document(size, code)
        estimated = len(prompt) // 4
        done = ctx.client.chat(
            [{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=max(24, ctx.settings.max_answer_tokens))
        recalled = code.lower() in " ".join(done.text.split()).lower()
        samples.append({
            "target_tokens": size,
            "estimated_prompt_tokens": estimated,
            "recalled": recalled,
            "answer": done.text.strip()[:60],
        })
        ctx.log("%d tokens (est. %d): %s" % (size, estimated, "recalled" if recalled else "LOST the code"))
        if recalled:
            usable = estimated
        elif first_failure is None:
            first_failure = estimated

    elapsed = time.perf_counter() - started
    verdict = PASS if usable >= settings.min_context_tokens else FAIL

    if usable and first_failure is None:
        headline = "recalled the code at every size up to %d tokens (largest tested)" % usable
    elif usable:
        headline = "recalled the code up to %d tokens, lost it at %d" % (usable, first_failure)
    else:
        headline = "lost the code at the smallest size tested (%d tokens)" % (
            samples[0]["estimated_prompt_tokens"] if samples else 0)

    notes = []
    if usable and usable == max(s["estimated_prompt_tokens"] for s in samples):
        notes.append("the largest size tested was recalled; nothing above %d tokens was "
                     "tried, so this is a floor, not the model's ceiling" % usable)
    if first_failure is not None and usable:
        notes.append("the failure at %d tokens is a cliff to check by hand: one miss "
                     "can be a decode quirk rather than a window limit" % first_failure)
    notes.append("prompt sizes are estimated at four characters per token; the recall "
                 "verdicts are exact, the sizes are not")

    return Result(
        "context", verdict, headline, gate=gate,
        value=usable, unit="tokens", provenance="mixed",
        figures={
            "usable_tokens": usable,
            "first_failure_tokens": first_failure,
            "largest_tested_tokens": max((s["estimated_prompt_tokens"] for s in samples),
                                         default=None),
            "sizes_tested": len(samples),
        },
        notes=notes, samples=samples, elapsed_s=round(elapsed, 2),
    )
