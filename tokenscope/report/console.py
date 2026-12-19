"""The report as text: what a person reads before deciding anything.

Layout rule: the headline of every check fits on one line at 78 columns, because
the first thing read is the number that matters, and a wrapped headline is a
number buried in prose.
"""

from __future__ import annotations

import re
import textwrap

WIDTH = 78
NAME_WIDTH = 12
VERDICT_WIDTH = 11

RULE = "-" * 78


def _num(value):
    """A number a human can read: no trailing .0, no false precision."""
    if value is None:
        return "-"
    if isinstance(value, float):
        if abs(value) >= 100:
            return "%.0f" % value
        if abs(value) >= 10:
            return "%.1f" % value
        return ("%.2f" % value).rstrip("0").rstrip(".")
    return str(value)


def _unit(value, unit):
    """'1 distinct answer', not '1 distinct answers'; rates keep their shape."""
    if value == 1 and unit.replace(" ", "").isalpha() and unit.endswith("s"):
        return unit[:-1]
    return unit


def _wrap(text, indent, width=WIDTH):
    """Wrap to ``width`` total columns, with every line starting at ``indent``.

    textwrap counts the indent inside the width, so the width is not reduced
    first: the bug that produced 26-column prose was exactly that subtraction.
    """
    return textwrap.wrap(
        re.sub(r"\s+", " ", text).strip(),
        width=width,
        initial_indent=" " * indent,
        subsequent_indent=" " * indent,
        break_long_words=True,
        break_on_hyphens=False,
    ) or [" " * indent]


def _figures(result):
    pairs = []
    for key, value in result.figures.items():
        pairs.append("%s=%s" % (key, _num(value)))
    return ", ".join(pairs)


def header(report, elapsed_s=None):
    lines = [
        "tokenscope %s   endpoint %s   model %s" % (
            report.environment.get("tokenscope", "?"), report.base_url, report.model),
        "started %s%s" % (
            report.started_at,
            "" if elapsed_s is None else "   took %.1f s" % elapsed_s),
        "host    %s, python %s, %s cpus" % (
            report.environment.get("platform", "?"),
            report.environment.get("python", "?"),
            report.environment.get("cpus", "?")),
        RULE,
    ]
    return lines


HEAD = 27  # column where the headline and every detail line starts


def check_block(result):
    lines = [""]
    head = _wrap(result.headline, HEAD)
    first = head[0][HEAD:] if head else ""
    # The verdict is right-aligned inside its column: left-aligned, a four-letter
    # PASS leaves eight columns of dead space before the number a reader came for.
    lines.append("  %-*s %*s %s" % (
        NAME_WIDTH, result.name, VERDICT_WIDTH, result.verdict.upper(), first))
    lines.extend(head[1:])
    lines.extend(_wrap("bar: " + result.gate, HEAD))
    if result.value is not None:
        lines.extend(_wrap("value: %s %s" % (_num(result.value),
                                            _unit(result.value, result.unit)), HEAD))
    figures = _figures(result)
    if figures:
        lines.extend(_wrap("figures: " + figures, HEAD))
    provenance = "provenance: %s" % result.provenance
    if result.elapsed_s is not None:
        provenance = "took %.1f s   %s" % (result.elapsed_s, provenance)
    lines.extend(_wrap(provenance, HEAD))
    for note in result.notes:
        lines.extend(_wrap("note: " + note, HEAD))
    return lines


def footer(report):
    counts = report.counts
    total = len(report.results)
    summary = "%d %s: %d passed, %d failed, %d unmeasured" % (
        total, "check" if total == 1 else "checks",
        counts["pass"], counts["fail"], counts["unmeasured"])
    if report.verdict == "trusted":
        line = "VERDICT: TRUSTED for this role - every check met its bar (exit %d)" % (
            report.exit_code)
    elif report.verdict == "not trusted":
        line = "VERDICT: NOT TRUSTED - %d %s missed the bar (exit %d)" % (
            counts["fail"], "check" if counts["fail"] == 1 else "checks",
            report.exit_code)
    else:
        line = "VERDICT: CANNOT SAY - nothing failed, %d %s unmeasured (exit %d)" % (
            counts["unmeasured"],
            "check" if counts["unmeasured"] == 1 else "checks",
            report.exit_code)
    return ["", RULE] + _wrap(summary, 0) + [line, ""]


def render(report, elapsed_s=None):
    lines = header(report, elapsed_s=elapsed_s)
    for result in report.results:
        lines.extend(check_block(result))
    lines.extend(footer(report))
    return "\n".join(lines) + "\n"
