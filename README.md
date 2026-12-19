# tokenscope

[![gates](https://github.com/mcarterlab/tokenscope/actions/workflows/gates.yml/badge.svg)](https://github.com/mcarterlab/tokenscope/actions/workflows/gates.yml)

Ask a model served behind an OpenAI-compatible endpoint a few hard questions,
get numbers back, and get a verdict you can act on.

    tokenscope --model qwen2.5-coder:3b

    tokenscope 0.1.0   endpoint http://127.0.0.1:11434/v1   model qwen2.5-coder:3b
    started 2026-12-18T22:27:49-05:00   took 3.0 s
    host    Windows-11-10.0.26300-SP0, python 3.14.7, 16 cpus
    ------------------------------------------------------------------------------

      throughput          PASS 228.8 tokens/s median over 3 runs, 17 ms to first
                               token
                               bar: >= 20.0 tokens/s and <= 2000 ms to first token
                               value: 229 tokens/s
                               figures: median_tokens_per_s=229,
                               min_tokens_per_s=227, max_tokens_per_s=229,
                               stdev_tokens_per_s=1.36, worst_ttft_ms=16.9,
                               cold_start_ttft_ms=196, runs=3, truncated=0
                               took 1.3 s provenance: measured

      determinism         PASS 4 of 4 runs byte-identical

        ... two more checks, then the verdict ...

    VERDICT: TRUSTED for this role - every check met its bar (exit 0)

**Live demo:** <https://mcarterlab.github.io/tokenscope/> - the landing page with a
real report one click from it, and nothing to install.

Most benchmark tools tell you how fast a model is. That is the easy half. The
question that decides whether you can build on it is: **does it do the thing
every time, and does it still do it when the prompt gets long?** So every check
here is a question with a bar attached, and the run ends in one of three
verdicts: *trusted*, *not trusted*, or *cannot say*.

![a real run, drawn from its own JSON](docs/strip.svg)

*That strip is not a screenshot. `tools/make_strip.py` draws it from
`docs/example-report.json`, the report a real run wrote, and a gate in CI
regenerates it byte for byte - an image in a README is a claim about a run, so it
gets the same treatment as every other claim here.*

There are no runtime dependencies. It is the standard library and an HTTP
socket - no `requests`, no `numpy`, no plotting stack. It runs on a laptop with
Ollama, on a server running vLLM, or against a hosted endpoint, without an
install step that can fail.

## Quickstart

With [Ollama](https://ollama.com) (no account, runs on your machine):

    ollama pull qwen2.5-coder:3b
    git clone https://github.com/mcarterlab/tokenscope
    cd tokenscope && pip install .        # or: uv tool install .
    tokenscope --model qwen2.5-coder:3b

Requires Python 3.10 or newer, and nothing else: no runtime dependencies,
so there is no install step that can fail on a missing wheel.

There is no `pip install tokenscope`: that name on PyPI belongs to another active
project, and a package under it would fight that one for files. See
[Installing without an index](#installing-without-an-index) for the one-liner.

Against anything else that speaks `/v1/chat/completions`:

    tokenscope --base-url http://127.0.0.1:8080/v1 --model my-model
    tokenscope --base-url https://api.example.com/v1 --model some-model --api-key sk-...

From the source tree, with no install at all:

    python -m tokenscope --model qwen2.5-coder:3b

Environment variables, if you would rather not repeat yourself:
`TOKENSCOPE_BASE_URL`, `TOKENSCOPE_MODEL`, `TOKENSCOPE_API_KEY`.

## The four checks

| check | the question it answers | how it answers it | default bar |
|---|---|---|---|
| **throughput** | How fast does it generate, and how long does a user wait for the first token? | A warm-up request, then N identical requests, streaming, timed around the first content chunk and the last. Median, min, max and spread are all reported. | >= 20 tokens/s, <= 2000 ms to first token |
| **determinism** | Does the same request give the same answer? | The same prompt, temperature 0, a fixed seed, N times; answers are compared byte for byte, and where two diverge the character is shown. | one distinct answer across all runs |
| **context** | Does it still find a fact buried in a long prompt? | A unique code is placed at 40% depth in a document, sizes walk up from 512 tokens, and the largest size it still recalls is the usable window. | >= 2048 tokens of usable context |
| **structure** | Will it give you JSON you can parse - every time? | A small schema is requested N times (default 2, `--structure-runs` for more); the answer is parsed and every field type-checked. A fenced answer counts, and is reported as fenced. | every attempt parses with the right types |

Run a subset with `--checks determinism,structure`; list them with
`--list-checks`.

## The verdict, and the exit codes

    exit 0    every check met its bar            VERDICT: TRUSTED
    exit 1    at least one check missed its bar  VERDICT: NOT TRUSTED
    exit 2    nothing failed, something could not be measured   VERDICT: CANNOT SAY
    exit 64   the command line itself was wrong

Exit 2 exists because "the endpoint never answered" is not the same fact as
"the model is slow", and a pipeline should not have to guess which one it got.

## Every number says where it came from

This is the part most benchmark output gets wrong. A token count is either the
server's own report or tokenscope counting chunks, and those are different facts:

| provenance | meaning |
|---|---|
| **measured** | the server reported it, or a clock on this machine measured it |
| **derived** | tokenscope counted what arrived, because the server did not say |
| **mixed** | part measured, part estimated - the notes say which is which |
| **unmeasured** | the check could not establish the fact at all |

Context sizes are the standing example: recall is exact, the size it happened at
is estimated at four characters per token, and the check says so in its notes
rather than quietly presenting an estimate as a measurement. A check that
cannot measure anything returns `unmeasured` - never a zero, which would read as
a failure the model did not commit.

## Reasoning and thinking models

Models that emit `reasoning_content` (DeepSeek-R1, vLLM's `--reasoning-parser`, many
Qwen3 setups) are handled explicitly, because two of the four checks measure different
things if the thinking is counted as the answer:

* thinking deltas are **counted separately** (`reasoning_deltas`, `reasoning_chars`) and
  never enter the answer text the checks read;
* **first-token time is the first ANSWER token**, not the first thought, and that is
  reported as `worst_ttft_ms` - the number a user waiting for output actually
  experiences is the first sign of anything, recorded as `first_output_ms`, and the
  <= 2000 ms ceiling is judged against that so a thinking model is not failed for
  thinking;
* the **rate counts answer tokens**, not the server's `completion_tokens`: the server
  bills the thinking too, but those tokens were emitted before the timed window, so
  dividing them by the answer's duration inflates the number. When reasoning was
  streamed, the rate is labelled `derived` and counted from streamed answer chunks.

What it does **not** do: parse `thinking` out of the `content` field. Some stacks
(llama.cpp, some Ollama templates) inline the model's reasoning into ordinary content
either with or without a `thinking` flag:

    <|channel>thought
    We need to answer with only a JSON object...
    <channel|>

tokenscope passes that through as answer text. So on those setups the `structure` check
will fail - correctly, because a parser downstream would hit the same preamble. If you
want the thinking separated, ask the server to do it (`think: false` on Ollama's API,
`--reasoning-format deepseek` on llama.cpp, or a chat template without the thinking
channel) and re-run.

## The thresholds are the argument

"Is this model fast enough" is not a question about the model, it is a question
about the job. So the bars are flags:

    --min-tokens-per-s 40      a chat UI needs far less than a batch pipeline
    --max-ttft-ms 800          what a user will tolerate before the first word
    --min-context 8192         what your longest real prompt actually needs
    --reps 5                   more samples, a median you can trust
    --determinism-runs 10
    --structure-runs 10        two attempts is a smoke test; a model that misses
                               one JSON answer in ten needs ten tries to show it
    --context-sizes 512,1024,2048,4096,8192,16384
    --timeout 300

The report prints the bar next to every verdict, so a reader can disagree with
the verdict and still use the number.

## Reports

* console - the default, one page wide, every headline on one line
* `--json report.json` - a stable schema (`"schema": 1`) with the raw samples, so
  a consumer can re-derive a median instead of trusting one
* `--json -` - the JSON on stdout, for a pipeline
* `--html report.html` - a single self-contained page: no scripts, no fonts, no
  stylesheets, no network. Safe to email, safe to open from a USB stick.

Nothing on the page exists only on the page: every figure is in the JSON.

A real one is committed, so you can look before you install anything:
`docs/example-report.html` (open it in a browser) and the console text it came
from in `docs/example-output.txt`.

## What it does not measure

Stated plainly, because a benchmark that hides its edges is a brochure:

* **Speed is one machine's speed.** The timings are `perf_counter` on the host
  that ran the check. They are comparable across runs on that host, and are not
  a claim about any other hardware.
* **Context sizes are estimated** from character count. The recall verdicts are
  exact; the token sizes are approximate.
* **One needle is not a context window.** A single low-difficulty retrieval at a
  handful of sizes finds cliffs and gives a floor. It does not prove quality at
  long range, and a failure may be a decode quirk rather than a window limit.
* **No quality benchmark.** Nothing here measures whether the answers are good,
  only whether they are fast, repeatable, retrievable and parseable.
* **No GPU, cost or energy figures.** It sees the HTTP surface, not the machine
  behind it.
* **Streaming only for timing.** Non-streamed requests work for correctness but
  report no first-token time.

## Tests without a model

The suite runs with no model, no GPU, no network and no account:
`tests/fake_server.py` is a real HTTP server speaking the same SSE dialect, and
it can be told - by the model name - to be fast, slow, non-deterministic,
truncating, lying about usage, or made of prose where JSON was requested.

    python -m unittest discover -v

    python tools/check.py           # the gates: syntax, suite, offline, packaging
    python tools/check.py --full    # also builds a wheel and inspects it

The gates include the claims in this file: no runtime dependencies, no network
in the tests, a bad command line exits 64, the HTML references nothing external,
and the README names every check and every exit code.

## Repository map

    tokenscope/
      client.py          one request, streamed, timed, labelled; no retries
      checks/            one module per question; each returns a Result
      runner.py          order, verdict, exit code
      report/            console.py, json_out.py, html.py
      config.py          the bars, in one place
      cli.py             arguments, progress on stderr, report on stdout
    tests/               the suite, driven by a fake model over a real socket
    tools/check.py       the gates
    tools/make_strip.py  draws docs/strip.svg from the committed report
    docs/example-output.txt    a captured run, as it printed
    docs/example-report.html   the page that run wrote
    docs/example-report.json   the same run as data, and the source of the strip

## Installing without an index

There is no `pip install tokenscope` and there will not be one. `tokenscope` on PyPI
is TokenScope by Carlos Gaete - an active project that ships both a `tokenscope`
module and a `tokenscope` command. A package under that name would overwrite the
other's files on any machine that had both, so PyPI correctly refuses it, and
renaming the tool to win the index is not worth the friction it would save.

Install from the repository instead; it is one command and needs no clone:

    uv tool install git+https://github.com/mcarterlab/tokenscope

or run it once without installing anything:

    uvx --from git+https://github.com/mcarterlab/tokenscope tokenscope --model qwen2.5-coder:3b

or with pipx:

    pipx install git+https://github.com/mcarterlab/tokenscope

A wheel and an sdist build on demand (Actions -> build -> run workflow), and the
gates check the artifact, so the day a name is free the release is an hour's work.

## Licence

MIT. Copyright (c) 2026 Matthew Carter.
