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


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Re-render the committed example page from the committed report.")
    parser.add_argument("report", help="the report JSON to read")
    parser.add_argument("output", help="where to write the HTML")
    args = parser.parse_args(argv)

    with open(args.report, encoding="utf-8") as fh:
        payload = json.load(fh)
    with open(args.output, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(payload))
    return 0


if __name__ == "__main__":
    sys.exit(main())
