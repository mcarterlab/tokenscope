"""Re-render the committed example page from the committed report.

The example in docs/ is a real run, and its JSON is the canonical copy: the HTML
page and the strip are both derived from it, so a change to how a page looks does
not require a model to re-run - and the two can be proven to agree.

    python tools/render_docs.py docs/example-report.json docs/example-report.html
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tokenscope.report import html  # noqa: E402
from tokenscope.runner import RunReport  # noqa: E402


def render(payload):
    return html.render(RunReport.from_dict(payload))


def render_console(payload):
    """The console text for a stored report; wall time comes from its timestamps."""
    import datetime

    from tokenscope.report import console

    report = RunReport.from_dict(payload)
    elapsed = None
    try:
        elapsed = (datetime.datetime.fromisoformat(report.finished_at)
                   - datetime.datetime.fromisoformat(report.started_at)).total_seconds()
    except ValueError:
        pass
    return console.render(report, elapsed_s=elapsed)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Re-render the committed example page from the committed report.")
    parser.add_argument("report", help="the report JSON to read")
    parser.add_argument("output", help="where to write the HTML")
    parser.add_argument("--console", metavar="PATH",
                        help="also write the console report as text")
    args = parser.parse_args(argv)

    with open(args.report, encoding="utf-8") as fh:
        payload = json.load(fh)
    with open(args.output, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(payload))
    if args.console:
        with open(args.console, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(render_console(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
