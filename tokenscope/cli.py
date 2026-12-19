"""The command line: parse, run, print, exit. No decisions live here.

Exit codes, because a benchmark that only prints is a benchmark no pipeline can
use:

    0   every check met its bar
    1   at least one check missed its bar
    2   nothing failed, but at least one check could not be measured
    64  the command line itself was wrong (EX_USAGE)
    130 interrupted
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from . import __version__, checks
from .checks import names
from .client import Client
from .config import Settings
from .report import console, json_out
from .report import html as html_out
from .runner import run

EXIT_USAGE = 64
EXIT_INTERRUPTED = 130

EPILOG = """\
examples:
  tokenscope --model qwen2.5-coder:3b
  tokenscope --base-url http://127.0.0.1:8080/v1 --model local --min-tokens-per-s 40
  tokenscope --model m --checks determinism,structure --json report.json

The thresholds are the point: --min-tokens-per-s, --max-ttft-ms and
--min-context are what the model is judged against, so set them for the job.
"""


class Parser(argparse.ArgumentParser):
    """argparse exits 2 on a bad flag; 2 already means "cannot say" here."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, "%s: error: %s\n" % (self.prog, message))


def build_parser():
    parser = Parser(
        prog="tokenscope",
        description="Measure a model served over an OpenAI-compatible endpoint and "
                    "decide whether to trust it for a specific job.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url",
                        default=os.environ.get("TOKENSCOPE_BASE_URL",
                                               "http://127.0.0.1:11434/v1"),
                        help="OpenAI-compatible base URL (default: %(default)s)")
    parser.add_argument("--model", default=os.environ.get("TOKENSCOPE_MODEL"),
                        help="model name as the endpoint knows it (or TOKENSCOPE_MODEL)")
    parser.add_argument("--api-key", default=os.environ.get("TOKENSCOPE_API_KEY"),
                        help="sent as a bearer token when given (or TOKENSCOPE_API_KEY)")
    parser.add_argument("--checks", default=",".join(names()),
                        help="comma-separated subset of: %s" % ", ".join(names()))
    parser.add_argument("--reps", type=int, help="timed runs for throughput")
    parser.add_argument("--determinism-runs", type=int, help="repeats for determinism")
    parser.add_argument("--structure-runs", type=int,
                        help="attempts for the JSON check (default 2; 10 to catch a "
                             "one-in-ten miss)")
    parser.add_argument("--min-tokens-per-s", type=float, help="throughput floor")
    parser.add_argument("--max-ttft-ms", type=float, help="first-token ceiling, ms")
    parser.add_argument("--min-context", type=int, help="usable-context floor, tokens")
    parser.add_argument("--context-sizes", help="comma-separated prompt sizes to try")
    parser.add_argument("--max-answer-tokens", type=int,
                        help="cap on generated tokens per probe")
    parser.add_argument("--timeout", type=float, help="per-request timeout, seconds")
    parser.add_argument("--json", metavar="PATH",
                        help="write the report as JSON ('-' for stdout)")
    parser.add_argument("--html", metavar="PATH",
                        help="write a self-contained HTML report")
    parser.add_argument("--quiet", action="store_true", help="no progress on stderr")
    parser.add_argument("--list-checks", action="store_true",
                        help="print the checks and what each asks, then exit")
    parser.add_argument("--version", action="version", version="tokenscope %s" % __version__)
    return parser


def settings_from(args):
    """Only override what the operator actually said; defaults stay visible."""
    overrides = {}
    if args.reps is not None:
        overrides["reps"] = args.reps
    if args.determinism_runs is not None:
        overrides["determinism_runs"] = args.determinism_runs
    if args.structure_runs is not None:
        overrides["structure_runs"] = args.structure_runs
    if args.min_tokens_per_s is not None:
        overrides["min_tokens_per_s"] = args.min_tokens_per_s
    if args.max_ttft_ms is not None:
        overrides["max_ttft_s"] = args.max_ttft_ms / 1000.0
    if args.min_context is not None:
        overrides["min_context_tokens"] = args.min_context
    if args.max_answer_tokens is not None:
        overrides["max_answer_tokens"] = args.max_answer_tokens
    if args.timeout is not None:
        overrides["request_timeout_s"] = args.timeout
    if args.context_sizes:
        overrides["context_sizes"] = tuple(
            int(part) for part in args.context_sizes.replace(",", " ").split())
    return Settings(**overrides)


def selected_checks(raw):
    chosen = [name.strip() for name in raw.replace(" ", ",").split(",") if name.strip()]
    unknown = [name for name in chosen if name not in names()]
    if unknown:
        raise ValueError("unknown check(s): %s (have: %s)"
                         % (", ".join(unknown), ", ".join(names())))
    return chosen


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_checks:
        for name in names():
            print("%-12s %s" % (name, checks.get(name).check_summary))
        return 0

    if not args.model or not args.model.strip():
        parser.error("--model is required (or set TOKENSCOPE_MODEL)")

    try:
        settings = settings_from(args)
        chosen = selected_checks(args.checks)
        client = Client(args.base_url, model=args.model, api_key=args.api_key,
                        timeout=settings.request_timeout_s)
    except ValueError as exc:
        parser.error(str(exc))

    def log(name, message):
        if not args.quiet:
            sys.stderr.write("[%s] %s\n" % (name, message))
            sys.stderr.flush()

    started = time.time()
    try:
        report = run(client, settings, only=chosen, log=log)
    except KeyboardInterrupt:
        sys.stderr.write("\ninterrupted\n")
        return EXIT_INTERRUPTED

    if args.json == "-":
        sys.stdout.write(json_out.render(report))
    else:
        elapsed = time.time() - started
        sys.stdout.write(console.render(report, elapsed_s=elapsed))
        if args.json:
            json_out.write(report, args.json)
            if not args.quiet:
                sys.stderr.write("wrote %s\n" % args.json)
        if args.html:
            html_out.write(report, args.html)
            if not args.quiet:
                sys.stderr.write("wrote %s\n" % args.html)
    sys.stdout.flush()
    return report.exit_code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
