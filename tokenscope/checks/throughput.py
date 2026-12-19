"""How fast the model answers, and how long a user stares at nothing first."""

from __future__ import annotations

import time

from .. import stats
from . import FAIL, PASS, UNMEASURED, Result, check, judge

# Short, bounded, identical every run: comparable across reps and machines.
PROMPT = ("List the integers from 1 to 20 in order, separated by commas. "
          "Reply with the list only, no other words.")


def _ask(ctx):
    return ctx.client.chat(
        [{"role": "user", "content": PROMPT}],
        temperature=0.0,
        max_tokens=ctx.settings.max_answer_tokens,
    )


def _fmt(value, digits=1):
    return "-" if value is None else ("%.*f" % (digits, value))


def _sample(ctx, rep):
    done = _ask(ctx)
    return {
        "rep": rep,
        "ttft_s": done.ttft_s,
        "ttft_ms": round(done.ttft_s * 1000, 1) if done.ttft_s is not None else None,
        "tokens_per_s": round(done.tokens_per_s, 2) if done.tokens_per_s else None,
        "answer_tokens": done.completion_tokens,
        "wall_s": round(done.wall_s, 3),
        "usage": done.rate_provenance == "usage",
        "complete": done.terminated,
        "reasoning": done.reasoning_deltas,
        "first_any_s": done.first_any_s,
        "first_any_ms": round(done.first_any_s * 1000, 1) if done.first_any_s is not None else None,
    }


@check("throughput", "generation rate and time to first token")
def run(ctx):
    """Median tokens/s over N runs, plus the cold-start first-token time.

    The warm-up request is discarded for the rate figures and its first-token
    time is reported separately: on a local model that request is often dominated
    by loading weights off disk, which is a real cost but not the one a user pays
    on the second question.
    """
    started = time.perf_counter()
    settings = ctx.settings
    gate = ">= %.1f tokens/s and <= %d ms to first token" % (
        settings.min_tokens_per_s, round(settings.max_ttft_s * 1000))

    warm = _sample(ctx, 0)
    ctx.log("warm-up: ttft %s ms, %s tokens/s"
            % (_fmt(warm["ttft_ms"], 0), _fmt(warm["tokens_per_s"])))

    samples = []
    for index in range(settings.reps):
        sample = _sample(ctx, index + 1)
        samples.append(sample)
        if sample["reasoning"] and sample["first_any_ms"] is not None:
            ctx.log("run %d: %s tokens/s, output at %s ms, answer at %s ms"
                    % (sample["rep"], _fmt(sample["tokens_per_s"]),
                       _fmt(sample["first_any_ms"], 0), _fmt(sample["ttft_ms"], 0)))
        else:
            ctx.log("run %d: %s tokens/s, %s ms to first token"
                    % (sample["rep"], _fmt(sample["tokens_per_s"]),
                       _fmt(sample["ttft_ms"], 0)))

    elapsed = time.perf_counter() - started
    reached = [s for s in samples if s["ttft_s"] is not None]
    counted = [s for s in reached if s["complete"]]
    dropped = len(reached) - len(counted)
    rates = [s["tokens_per_s"] for s in counted if s["tokens_per_s"]]
    ttfts = [s["ttft_s"] for s in counted]
    from_usage = bool(counted) and all(s["usage"] for s in counted)

    if not rates:
        notes = ["no content chunks arrived, so there is no first token to wait for"]
        if dropped:
            notes = ["%d of %d answers stopped mid-stream and were not timed; a rate "
                     "computed from a truncated answer is not the model's rate"
                     % (dropped, len(reached))]
        return Result(
            "throughput", UNMEASURED, "no complete answer to time", gate,
            provenance="unmeasured", samples=samples, elapsed_s=round(elapsed, 2),
            notes=notes)

    median_rate = stats.median(rates)
    spread = stats.stdev(rates)
    worst_ttft = max(ttfts) if ttfts else None
    # A thinking model is not idle while it thinks: the first token of ANY kind is
    # when the user stops staring at nothing, so that is what the ceiling is judged
    # against, while the answer's own first token is still reported beside it.
    liveness = [s["first_any_s"] or s["ttft_s"] for s in counted]
    worst_live = max(liveness) if liveness else None
    reasoned = [s for s in counted if s["reasoning"]]
    verdict = judge(median_rate, minimum=settings.min_tokens_per_s)
    if verdict == PASS and worst_live is not None and worst_live > settings.max_ttft_s:
        verdict = FAIL
    if verdict == PASS and worst_live is None:
        verdict = UNMEASURED  # a rate with no first-token time is half the answer

    if worst_live is None:
        headline = "%s tokens/s median over %d runs, first-token time unmeasured" % (
            _fmt(median_rate), len(rates))
    elif reasoned and worst_ttft is not None:
        headline = "%s tokens/s median over %d runs, output at %d ms, answer at %d ms" % (
            _fmt(median_rate), len(rates), round(worst_live * 1000),
            round(worst_ttft * 1000))
    else:
        headline = "%s tokens/s median over %d runs, %d ms to first token" % (
            _fmt(median_rate), len(rates), round(worst_live * 1000))

    notes = []
    if reasoned:
        notes.append("the model streamed reasoning before its answer in %d of %d runs; "
                     "the rate counts answer tokens only, and the first-token bar is "
                     "judged on the first sign of output, not the first answer token"
                     % (len(reasoned), len(counted)))
    cold = warm["ttft_ms"]
    if cold is not None and worst_ttft is not None and cold > 2000 * worst_ttft:
        notes.append("the first request after idle waited %d ms for its first token, "
                     "against %d ms once warm: a cold start is a different cost from "
                     "a slow model" % (round(cold), round(worst_ttft * 1000)))
    if dropped:
        notes.append("%d of %d answers ended without a terminator and are excluded "
                     "from the rate" % (dropped, len(reached)))
    if median_rate and spread / median_rate > 0.2:
        notes.append("rates spread %s to %s tokens/s between identical runs; the median "
                     "hides a machine whose load is changing"
                     % (_fmt(min(rates)), _fmt(max(rates))))
    if not from_usage:
        notes.append("the server sent no usage block, so tokens are counted streamed "
                     "chunks rather than the server's own token count")

    return Result(
        "throughput", verdict, headline, gate=gate,
        value=round(median_rate, 2), unit="tokens/s",
        provenance="measured" if from_usage else "derived",
        figures={
            "median_tokens_per_s": round(median_rate, 2),
            "min_tokens_per_s": round(min(rates), 2),
            "max_tokens_per_s": round(max(rates), 2),
            "stdev_tokens_per_s": round(spread, 2),
            "worst_ttft_ms": round(worst_ttft * 1000, 1) if worst_ttft is not None else None,
            "first_output_ms": round(worst_live * 1000, 1) if worst_live is not None else None,
            "cold_start_ttft_ms": warm["ttft_ms"],
            "runs": len(rates),
            "truncated": dropped,
        },
        notes=notes, samples=samples, elapsed_s=round(elapsed, 2),
    )
