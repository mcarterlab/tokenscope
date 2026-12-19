"""Run the checks in order and package what came back.

The runner owns three judgements the checks do not make:

* which checks run, and in what order;
* what an endpoint that stops answering means (UNMEASURED, never a zero);
* the single exit code a CI job or a shell can act on.
"""

from __future__ import annotations

import datetime
import os
import platform

from . import __version__, checks
from .checks import Context, Result, UNMEASURED
from .client import EndpointError

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_CANNOT_SAY = 2

VERDICT_TRUSTED = "trusted"
VERDICT_NOT_TRUSTED = "not trusted"
VERDICT_CANNOT_SAY = "cannot say"


def environment():
    """Facts about the machine that ran this, so a number can be compared later.

    The hostname is deliberately absent: a benchmark does not need it and a
    published report should not carry it.
    """
    return {
        "tokenscope": __version__,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cpus": os.cpu_count(),
    }


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


class RunReport(object):
    """Everything one invocation produced."""

    __slots__ = ("base_url", "model", "settings", "results", "started_at",
                 "finished_at", "environment")

    def __init__(self, base_url, model, settings, results, started_at=None,
                 finished_at=None, env=None):
        self.base_url = base_url
        self.model = model
        self.settings = settings
        self.results = list(results)
        self.started_at = started_at or _now()
        self.finished_at = finished_at or _now()
        self.environment = env or environment()

    # -- summary ---------------------------------------------------------
    @property
    def counts(self):
        counts = {"pass": 0, "fail": 0, "unmeasured": 0}
        for result in self.results:
            counts[result.verdict] = counts.get(result.verdict, 0) + 1
        return counts

    @property
    def verdict(self):
        counts = self.counts
        if counts["fail"]:
            return VERDICT_NOT_TRUSTED
        if counts["unmeasured"]:
            return VERDICT_CANNOT_SAY
        return VERDICT_TRUSTED

    @property
    def exit_code(self):
        counts = self.counts
        if counts["fail"]:
            return EXIT_FAILED
        if counts["unmeasured"]:
            return EXIT_CANNOT_SAY
        return EXIT_OK

    def to_dict(self):
        counts = self.counts
        return {
            "schema": 1,
            "tokenscope": __version__,
            "endpoint": self.base_url,
            "model": self.model,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "environment": self.environment,
            "settings": self.settings.as_dict(),
            "summary": {
                "verdict": self.verdict,
                "exit_code": self.exit_code,
                "checks": len(self.results),
                "passed": counts["pass"],
                "failed": counts["fail"],
                "unmeasured": counts["unmeasured"],
            },
            "results": [result.to_dict() for result in self.results],
        }

    @classmethod
    def from_dict(cls, payload):
        """Rebuild a report from its own JSON.

        This exists so a committed example can be re-rendered - to HTML, to the
        strip, to a new page - without re-running a model, and so the surfaces can
        be proven to agree with the data instead of with someone's memory of it.
        """
        if payload.get("schema") != 1:
            raise ValueError("unsupported report schema: %r" % (payload.get("schema"),))
        from .config import Settings

        known = set(Settings.__slots__)
        settings = Settings(**{
            key: value for key, value in (payload.get("settings") or {}).items()
            if key in known})
        results = [
            Result(
                name=item["name"],
                verdict=item["verdict"],
                headline=item["headline"],
                gate=item["gate"],
                value=item.get("value"),
                unit=item.get("unit", ""),
                provenance=item.get("provenance", "measured"),
                figures=dict(item.get("figures") or {}),
                notes=list(item.get("notes") or []),
                samples=list(item.get("samples") or []),
                elapsed_s=item.get("elapsed_s"),
            )
            for item in payload.get("results", [])
        ]
        return cls(payload["endpoint"], payload["model"], settings, results,
                   started_at=payload.get("started_at"),
                   finished_at=payload.get("finished_at"),
                   env=payload.get("environment"))

    def __repr__(self):
        return "<RunReport %s %s %s>" % (self.model, self.verdict, len(self.results))


def run(client, settings, only=None, log=None):
    """Run the selected checks against ``client`` and return a :class:`RunReport`.

    A check that cannot reach the endpoint becomes an UNMEASURED result carrying
    the transport error, and the run continues: one dead check must not hide the
    three that would still have told the truth.
    """
    emit = log or (lambda name, message: None)
    selected = list(only) if only else checks.names()
    if not selected:
        raise ValueError("no checks selected")
    for name in selected:
        checks.get(name)  # KeyError with the list of real names

    started_at = _now()
    results = []
    for name in selected:
        emit(name, "start")
        try:
            result = checks.get(name)(Context(client, settings,
                                              log=lambda m, n=name: emit(n, m)))
        except EndpointError as exc:
            detail = " ".join(str(exc).split())
            result = Result(
                name, UNMEASURED,
                "the endpoint did not answer (%s)" % exc.kind,
                gate="unreachable endpoint",
                provenance="unmeasured",
                notes=[detail] + ([exc.detail] if exc.detail else []),
            )
            emit(name, "failed: %s (%s)" % (exc.kind, detail))
        results.append(result)
        emit(name, "done: %s" % result.verdict)

    return RunReport(client.base_url, client.model, settings, results,
                     started_at=started_at)
