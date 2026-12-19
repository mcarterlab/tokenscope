"""Draw the verdict strip from a report JSON.

The picture is generated from the committed report, never hand-drawn, and a gate
regenerates it byte for byte: an image in a README is a claim about a run, so it
has the same rule as every other claim in this repository - it is derived from a
measurement that is also in the repository.

    python tools/make_strip.py docs/example-report.json docs/strip.svg
    python tools/make_strip.py docs/example-report.json --stdout
"""

from __future__ import annotations

import argparse
import json
import sys
from xml.sax.saxutils import escape

WIDTH = 940
ROW_HEIGHT = 34
HEAD = 132
PAD = 26

INK = "#e6edf3"
MUTED = "#8b949e"
DIM = "#6e7681"
LINE = "#2a3140"
BG = "#0d1117"
PANEL = "#161b22"
COLOR = {"pass": "#3fb950", "fail": "#f85149", "unmeasured": "#d29922"}
SYMBOL = {"pass": "PASS", "fail": "FAIL", "unmeasured": "UNMEASURED"}


def _num(value):
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if abs(value) >= 100:
            return "%.0f" % value
        if abs(value) >= 10:
            return "%.1f" % value
        return ("%.2f" % value).rstrip("0").rstrip(".")
    return str(value)


def _fit(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "\u2026"


def render(payload):
    results = payload["results"]
    summary = payload["summary"]
    verdict = payload["summary"]["verdict"]
    style = {"trusted": "pass", "not trusted": "fail"}.get(verdict, "unmeasured")
    colour = COLOR[style]
    height = HEAD + ROW_HEIGHT * len(results) + 58

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
        'viewBox="0 0 %d %d" role="img" '
        'aria-label="tokenscope verdict: %s">' % (
            WIDTH, height, WIDTH, height, escape(verdict)),
        "<title>tokenscope: %s</title>" % escape(
            "%s measured against %s" % (payload["model"], payload["endpoint"])),
        "<style>"
        "text{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif}"
        ".mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}"
        "</style>",
        '<rect x="0.5" y="0.5" width="%d" height="%d" rx="12" fill="%s" '
        'stroke="%s"/>' % (WIDTH - 1, height - 1, BG, LINE),
        '<rect x="0.5" y="0.5" width="%d" height="%d" rx="12" fill="none" '
        'stroke="%s" stroke-width="1"/>' % (WIDTH - 1, height - 1, LINE),
        # header
        '<text x="%d" y="34" class="mono" font-size="12" letter-spacing="1.6" '
        'fill="%s">TOKENSCOPE</text>' % (PAD, DIM),
        '<text x="%d" y="34" class="mono" font-size="12" letter-spacing="0.6" '
        'fill="%s" text-anchor="end">%s</text>' % (
            WIDTH - PAD, MUTED, escape(_fit(payload["model"], 46))),
        '<text x="%d" y="76" font-size="32" font-weight="600" fill="%s" '
        'letter-spacing="-0.5">%s</text>' % (PAD, colour, escape(verdict.upper())),
        '<text x="%d" y="103" font-size="13.5" fill="%s">%s</text>' % (
            PAD, MUTED,
            escape("%d checks, %d passed, %d failed, %d unmeasured - %s" % (
                summary["checks"], summary["passed"], summary["failed"],
                summary["unmeasured"], payload["started_at"][:19].replace("T", " ")))),
        '<line x1="%d" y1="120" x2="%d" y2="120" stroke="%s"/>' % (
            PAD, WIDTH - PAD, LINE),
    ]

    for index, result in enumerate(results):
        y = HEAD + index * ROW_HEIGHT + 8
        style = result["verdict"]
        dot = COLOR.get(style, DIM)
        parts.append(
            '<circle cx="%d" cy="%d" r="3.5" fill="%s"/>' % (PAD + 2, y - 4.5, dot))
        parts.append(
            '<text x="%d" y="%d" class="mono" font-size="13" fill="%s">%s</text>' % (
                PAD + 18, y, INK, escape(result["name"])))
        parts.append(
            '<text x="%d" y="%d" font-size="13" fill="%s">%s</text>' % (
                PAD + 132, y, MUTED, escape(_fit(result["headline"], 74))))
        parts.append(
            '<text x="%d" y="%d" class="mono" font-size="12" letter-spacing="0.8" '
            'fill="%s" text-anchor="end">%s</text>' % (
                WIDTH - PAD, y, dot, SYMBOL.get(style, style.upper())))

    footer_y = height - 26
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"/>' % (
        PAD, footer_y - 20, WIDTH - PAD, footer_y - 20, LINE))
    parts.append(
        '<text x="%d" y="%d" class="mono" font-size="11" fill="%s">%s</text>' % (
            PAD, footer_y, DIM,
            escape(_fit(payload["endpoint"], 60))))
    parts.append(
        '<text x="%d" y="%d" class="mono" font-size="11" fill="%s" '
        'text-anchor="end">%s</text>' % (
            WIDTH - PAD, footer_y, DIM,
            escape("tokenscope %s" % payload.get("tokenscope", ""))))
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Draw the verdict strip from a report.")
    parser.add_argument("report", help="a JSON report written by --json")
    parser.add_argument("output", nargs="?", help="where to write the SVG")
    parser.add_argument("--stdout", action="store_true", help="write to stdout")
    args = parser.parse_args(argv)

    with open(args.report, encoding="utf-8") as fh:
        payload = json.load(fh)
    svg = render(payload)
    if args.stdout or not args.output:
        sys.stdout.write(svg)
        return 0
    with open(args.output, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(svg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
