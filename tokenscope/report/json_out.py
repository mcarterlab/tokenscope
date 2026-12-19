"""The report as data: a stable schema a pipeline can read without parsing text.

Everything the console shows is here too, plus the raw samples - a consumer that
wants to re-derive a median instead of trusting one can.
"""

from __future__ import annotations

import json


def render(report):
    return json.dumps(report.to_dict(), indent=2, sort_keys=False, ensure_ascii=False) + "\n"


def write(report, path):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(report))
    return path
