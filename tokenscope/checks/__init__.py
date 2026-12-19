"""Checks: one question each, answered with a number and a verdict.

A check never returns a bare number. It returns a :class:`Result` carrying the
bar it was judged against, the figures behind the verdict, and the provenance of
each - so a reader can disagree with the verdict and still use the measurement.
"""

from __future__ import annotations

PASS = "pass"
FAIL = "fail"
UNMEASURED = "unmeasured"

VERDICTS = (PASS, FAIL, UNMEASURED)


class Result(object):
    """One check's answer.

    ``value`` is the number the verdict is about, in ``unit``; the secondary
    numbers live in ``figures``. ``gate`` is the requirement in words, because a
    PASS with no stated bar is a claim nobody can check.
    """

    __slots__ = ("name", "verdict", "headline", "gate", "value", "unit",
                 "provenance", "figures", "notes", "samples", "elapsed_s")

    def __init__(self, name, verdict, headline, gate, value=None, unit="",
                 provenance="measured", figures=None, notes=None, samples=None,
                 elapsed_s=None):
        if verdict not in VERDICTS:
            raise ValueError("unknown verdict %r" % (verdict,))
        self.name = name
        self.verdict = verdict
        self.headline = headline
        self.gate = gate
        self.value = value
        self.unit = unit
        self.provenance = provenance
        self.figures = figures or {}
        self.notes = notes or []
        self.samples = samples or []
        self.elapsed_s = elapsed_s

    def to_dict(self):
        return {
            "name": self.name,
            "verdict": self.verdict,
            "headline": self.headline,
            "gate": self.gate,
            "value": self.value,
            "unit": self.unit,
            "provenance": self.provenance,
            "figures": self.figures,
            "notes": list(self.notes),
            "samples": list(self.samples),
            "elapsed_s": self.elapsed_s,
        }

    def __repr__(self):
        return "<Result %s %s %r>" % (self.name, self.verdict, self.headline)


class Context(object):
    """What a check is handed: a client, the settings, and a way to say it is alive."""

    __slots__ = ("client", "settings", "log")

    def __init__(self, client, settings, log=None):
        self.client = client
        self.settings = settings
        self.log = log or (lambda message: None)


REGISTRY = {}
ORDER = []


def check(name, summary):
    """Register a check. Registration order is the order checks run in."""
    def register(fn):
        if name in REGISTRY:
            raise ValueError("duplicate check name %r" % (name,))
        fn.check_name = name
        fn.check_summary = summary
        REGISTRY[name] = fn
        ORDER.append(name)
        return fn
    return register


def names():
    return list(ORDER)


def get(name):
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError("no such check: %r (have: %s)" % (name, ", ".join(ORDER))) from None


def judge(value, minimum=None, maximum=None):
    """PASS when the value is inside the bar, FAIL when it is not, UNMEASURED when absent."""
    if value is None:
        return UNMEASURED
    if minimum is not None and value < minimum:
        return FAIL
    if maximum is not None and value > maximum:
        return FAIL
    return PASS


# The check modules register themselves on import; this list is the run order.
from . import throughput, determinism, context, structure  # noqa: E402,F401
