"""The gates: what has to be true before this repository is worth anything.

Each gate answers a question a reader would otherwise have to take on trust. Run
them all with:

    python tools/check.py          # fast gates, no network, no model
    python tools/check.py --full   # adds the packaging gate (builds a wheel)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILURES = []
CHECKS = []


def gate(name):
    def register(fn):
        CHECKS.append((name, fn))
        return fn
    return register


def fail(message):
    raise AssertionError(message)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def sources():
    for base, dirs, files in os.walk(os.path.join(ROOT, "tokenscope")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith(".py"):
                yield os.path.join(base, name)


def test_files():
    base = os.path.join(ROOT, "tests")
    for name in sorted(os.listdir(base)):
        if name.endswith(".py"):
            yield os.path.join(base, name)


# -- syntax -------------------------------------------------------------
@gate("syntax: every module compiles")
def _syntax():
    for path in list(sources()) + list(test_files()):
        with open(path, encoding="utf-8") as fh:
            source = fh.read()
        try:
            compile(source, path, "exec")
        except SyntaxError as exc:
            fail("%s:%s: %s" % (os.path.basename(path), exc.lineno, exc.msg))


# -- the suite ----------------------------------------------------------
@gate("tests: the whole suite passes")
def _tests():
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-q"],
        cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        fail((result.stderr or result.stdout).strip().splitlines()[-1])


@gate("tests: no test reaches the network or a real port")
def _offline():
    for path in test_files():
        text = read("tests", os.path.basename(path))
        for token in ("11434", "ollama", "openai.com", "huggingface"):
            if token in text.lower():
                fail("%s names %r; the suite must run with no service anywhere"
                     % (os.path.basename(path), token))
        for url in re.findall(r"https?://[^\s\"']+", text):
            host = url.split("//", 1)[1].split("/")[0].split(":")[0]
            # Loopback, and single-label placeholder hosts like http://h:1, are
            # the two things a test is allowed to name.
            if host in ("127.0.0.1", "localhost") or "." not in host:
                continue
            fail("%s points at %s" % (os.path.basename(path), url))


# -- the package --------------------------------------------------------
@gate("package: no runtime dependencies, version in one place")
def _package():
    text = read("pyproject.toml")
    dependencies = re.search(r"^dependencies\s*=\s*(\[[^\]]*\])", text, re.MULTILINE)
    if not dependencies or dependencies.group(1).strip() != "[]":
        fail("pyproject declares runtime dependencies; tokenscope ships with none")
    version = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    import tokenscope
    if not version or version.group(1) != tokenscope.__version__:
        fail("pyproject version and tokenscope.__version__ disagree")
    console = re.search(r'^tokenscope\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not console or console.group(1) != "tokenscope.cli:main":
        fail("the console entry point is not tokenscope.cli:main")


@gate("package: importing it imports no network library")
def _imports():
    banned = ("requests", "httpx", "urllib3", "aiohttp", "numpy", "pandas")
    for path in sources():
        text = open(path, encoding="utf-8").read()
        for module in banned:
            if re.search(r"^\s*(import|from)\s+%s\b" % module, text, re.MULTILINE):
                fail("%s imports %s" % (os.path.basename(path), module))


@gate("cli: --list-checks runs and lists four checks")
def _cli():
    result = subprocess.run([sys.executable, "-m", "tokenscope", "--list-checks"],
                            cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        fail("--list-checks exited %d: %s" % (result.returncode, result.stderr.strip()))
    named = [line.split()[0] for line in result.stdout.strip().splitlines() if line.strip()]
    if named != ["throughput", "determinism", "context", "structure"]:
        fail("checks listed as %r" % (named,))


@gate("cli: a bad command line exits 64, not 1 or 2")
def _exit_codes():
    result = subprocess.run([sys.executable, "-m", "tokenscope", "--checks", "vibes"],
                            cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 64:
        fail("usage error exited %d" % result.returncode)


# -- the report ---------------------------------------------------------
@gate("report: the HTML is one file with nothing external")
def _html():
    from tokenscope.checks import PASS, Result
    from tokenscope.config import Settings
    from tokenscope.report import html, json_out
    from tokenscope.runner import RunReport

    results = [
        Result("throughput", PASS, "41.2 tokens/s median over 3 runs", ">= 20 tokens/s",
               value=41.2, unit="tokens/s", samples=[{"rep": 1, "tokens_per_s": 41.2}]),
        Result("context", PASS, "recalled the code at every size up to 8192 tokens",
               ">= 2048 tokens", value=8192, unit="tokens", provenance="mixed",
               notes=["floor, not a ceiling"]),
    ]
    report = RunReport("http://127.0.0.1:11434/v1", "model", Settings(reps=1), results)
    page = html.render(report)
    lowered = page.lower()
    for forbidden in ("<script", "<link", "src=", "@import", "url("):
        if forbidden in lowered:
            fail("the page contains %r" % forbidden)
    if not lowered.startswith("<!doctype html>"):
        fail("the page is not a whole document")
    if len(page.encode("utf-8")) > 120 * 1024:
        fail("the page grew past 120 KB")
    payload = json.loads(json_out.render(report))
    if len(payload["results"]) != 2:
        fail("the JSON lost a result")
    for result, result_json in zip(results, payload["results"], strict=False):
        if result.headline != result_json["headline"]:
            fail("the JSON and the page disagree about %s" % result.name)


@gate("docs: the strip is generated from the committed report")
def _strip():
    report_path = os.path.join(ROOT, "docs", "example-report.json")
    svg_path = os.path.join(ROOT, "docs", "strip.svg")
    for path in (report_path, svg_path):
        if not os.path.exists(path):
            fail("%s is missing" % os.path.basename(path))
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import make_strip  # the same code that drew the committed file
    with open(report_path, encoding="utf-8") as fh:
        payload = json.load(fh)
    expected = make_strip.render(payload)
    with open(svg_path, encoding="utf-8") as fh:
        committed = fh.read()
    if committed != expected:
        fail("docs/strip.svg is not what the committed report draws - regenerate it")


@gate("docs: the example page is what the committed report renders")
def _example_page():
    report_path = os.path.join(ROOT, "docs", "example-report.json")
    html_path = os.path.join(ROOT, "docs", "example-report.html")
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import render_docs
    with open(report_path, encoding="utf-8") as fh:
        payload = json.load(fh)
    expected = render_docs.render(payload)
    with open(html_path, encoding="utf-8") as fh:
        committed = fh.read()
    if committed != expected:
        fail("docs/example-report.html is not what the committed JSON renders - "
             "run tools/render_docs.py")


@gate("docs: the console example is what the committed report renders")
def _example_console():
    report_path = os.path.join(ROOT, "docs", "example-report.json")
    text_path = os.path.join(ROOT, "docs", "example-output.txt")
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import render_docs
    with open(report_path, encoding="utf-8") as fh:
        payload = json.load(fh)
    expected = render_docs.render_console(payload)
    with open(text_path, encoding="utf-8") as fh:
        committed = fh.read()
    if committed != expected:
        fail("docs/example-output.txt is not what the committed JSON renders - "
             "run tools/render_docs.py --console")


@gate("docs: the landing page links only to itself and the repo")
def _landing():
    text = read("docs", "index.html")
    for expected in ("strip.svg", "example-report.html"):
        if expected not in text:
            fail("the landing page no longer links to %s" % expected)
    if "<script" in text.lower():
        fail("the landing page loads a script; it is a printed sheet, not an app")
    urls = re.findall(r"https?://[^\s\"'<>]+", text)
    allowed = {"https://github.com/mcarterlab/tokenscope",
               "http://www.w3.org/2000/svg"}
    for url in urls:
        if url not in allowed:
            fail("the landing page points at %s" % url)


@gate("release: the workflow builds an artifact and publishes nothing")
def _release():
    text = read(".github", "workflows", "build.yml")
    for expected in ("workflow_dispatch:", "python -m build", "upload-artifact"):
        if expected not in text:
            fail("the build workflow is missing %r" % expected)
    for forbidden in ("pypi-publish", "id-token", "PYPI_API_TOKEN", "TWINE_PASSWORD",
                      "password:", "tags:"):
        if forbidden.lower() in text.lower():
            fail("the build workflow contains %r; it must not publish anything"
                 % forbidden)


@gate("docs: the README names every check and every exit code")
def _docs():
    text = read("README.md")
    for name in ("throughput", "determinism", "context", "structure"):
        if name not in text:
            fail("README never mentions the %s check" % name)
    for code in ("0", "1", "2", "64"):
        if not re.search(r"^\s*\|?\s*%s\b" % code, text, re.MULTILINE) and \
                ("exit %s" % code) not in text:
            fail("README never states exit code %s" % code)


@gate("packaging: a wheel is built and contains the code")
def _build():
    out = os.path.join(ROOT, "dist")
    if shutil.which("uv"):
        command = ["uv", "build", "--out-dir", out]
    else:
        command = [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "-w", out]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        fail("%s failed: %s" % (command[0], (result.stderr or result.stdout).strip()[-300:]))
    wheels = [name for name in os.listdir(out) if name.endswith(".whl")]
    if not wheels:
        fail("no wheel was produced")
    import zipfile
    with zipfile.ZipFile(os.path.join(out, wheels[0])) as archive:
        names = archive.namelist()
    for expected in ("tokenscope/__init__.py", "tokenscope/cli.py",
                     "tokenscope/report/html.py"):
        if expected not in names:
            fail("the wheel is missing %s" % expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the gates.")
    parser.add_argument("--full", action="store_true",
                        help="also build a wheel and inspect it")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)

    selected = [(name, fn) for name, fn in CHECKS if args.full or fn is not _build]
    failed = 0
    for name, fn in selected:
        started = time.perf_counter()
        try:
            fn()
        except AssertionError as exc:
            failed += 1
            print("FAIL  %s\n      %s" % (name, exc))
            FAILURES.append(name)
            continue
        if not args.quiet:
            print("ok    %s (%.2fs)" % (name, time.perf_counter() - started))

    if failed:
        print("\n%d of %d gates FAILED" % (failed, len(selected)))
        return 1
    print("\nALL PASS (%d checks)" % len(selected))
    return 0


if __name__ == "__main__":
    sys.exit(main())
