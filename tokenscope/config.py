"""What a run is judged against.

The thresholds are the whole point of the tool: "is this model fast enough" is not
a question about the model, it is a question about the job. So they are explicit,
they are on the command line, they are printed in the report, and a run that does
not meet them says so.
"""

from __future__ import annotations

DEFAULT_CONTEXT_SIZES = (512, 1024, 2048, 4096, 8192)


class Settings(object):
    """Every bar a check is measured against, in one place."""

    __slots__ = (
        "min_tokens_per_s", "max_ttft_s", "reps", "determinism_runs",
        "structure_runs", "context_sizes", "min_context_tokens",
        "max_answer_tokens", "request_timeout_s",
    )

    def __init__(self, min_tokens_per_s=20.0, max_ttft_s=2.0, reps=3,
                 determinism_runs=5, structure_runs=2,
                 context_sizes=DEFAULT_CONTEXT_SIZES,
                 min_context_tokens=2048, max_answer_tokens=256,
                 request_timeout_s=120.0):
        self.min_tokens_per_s = float(min_tokens_per_s)
        self.max_ttft_s = float(max_ttft_s)
        self.reps = int(reps)
        self.determinism_runs = int(determinism_runs)
        self.structure_runs = int(structure_runs)
        self.context_sizes = tuple(int(s) for s in context_sizes)
        self.min_context_tokens = int(min_context_tokens)
        self.max_answer_tokens = int(max_answer_tokens)
        self.request_timeout_s = float(request_timeout_s)
        self.validate()

    def validate(self):
        if self.reps < 1:
            raise ValueError("reps must be at least 1")
        if self.determinism_runs < 2:
            raise ValueError("determinism_runs must be at least 2; one run cannot repeat")
        if self.structure_runs < 1:
            raise ValueError("structure_runs must be at least 1")
        if any(size < 64 for size in self.context_sizes):
            raise ValueError("context sizes below 64 tokens measure nothing")
        if self.min_context_tokens < 64:
            raise ValueError("min_context_tokens below 64 measures nothing")
        for name in ("min_tokens_per_s", "max_ttft_s", "request_timeout_s"):
            if getattr(self, name) <= 0:
                raise ValueError("%s must be positive" % name)
        return self

    def as_dict(self):
        return {name: getattr(self, name) for name in self.__slots__}

    def __repr__(self):
        return "<Settings %s>" % ", ".join(
            "%s=%s" % (k, v) for k, v in self.as_dict().items())
