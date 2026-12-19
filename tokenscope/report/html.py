"""The report as one self-contained HTML file.

Rules this renderer holds itself to, because a report is an artifact someone
keeps:

* one file: no fonts, no scripts, no stylesheets, no images, no network at all;
* every string that came from a server or a model is escaped - a sample answer
  is untrusted text and is treated as such;
* nothing is claimed that the JSON does not also carry.
"""

from __future__ import annotations

import html

from .. import __version__

VERDICT_STYLE = {
    "trusted": ("trusted", "every check met its bar"),
    "not trusted": ("failed", "at least one check missed its bar"),
    "cannot say": ("unknown", "something could not be measured"),
}

PROVENANCE_HELP = {
    "measured": "the server reported it, or a clock on this machine measured it",
    "derived": "tokenscope counted what arrived, because the server did not say",
    "mixed": "part measured, part estimated - the notes say which is which",
    "unmeasured": "the check could not establish the fact at all",
}

CSS = """
:root {
  --bg: #0d1117; --panel: #161b22; --panel-2: #1c2129; --line: #2a3140;
  --ink: #e6edf3; --muted: #a9b4c0; --dim: #8b949e;
  --pass: #3fb950; --fail: #f85149; --unknown: #d29922; --accent: #58a6ff;
  --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
}
* { box-sizing: border-box; }
body {
  margin: 0; padding: 32px 20px 64px; background: var(--bg); color: var(--ink);
  font: 15px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 940px; margin: 0 auto; }
header { border-bottom: 1px solid var(--line); padding-bottom: 18px; margin-bottom: 24px; }
.brand { font-family: var(--mono); font-size: 13px; letter-spacing: .08em;
  text-transform: uppercase; color: var(--muted); }
h1 { font-size: 22px; margin: 6px 0 10px; font-weight: 600; letter-spacing: -.01em; }
h1 code { font-family: var(--mono); font-size: 20px; color: var(--accent); }
.meta { font-family: var(--mono); font-size: 12.5px; color: var(--muted);
  display: grid; grid-template-columns: max-content 1fr; gap: 2px 14px; }
.meta span:first-child { color: var(--dim); }
.banner { border: 1px solid var(--line); border-left-width: 4px; border-radius: 6px;
  padding: 16px 18px; margin: 0 0 26px; background: var(--panel); }
.banner .verdict { font-family: var(--mono); font-size: 13px; letter-spacing: .1em;
  text-transform: uppercase; }
.banner .why { color: var(--muted); font-size: 14px; margin-top: 4px; }
.banner .counts { margin-top: 10px; font-family: var(--mono); font-size: 13px; color: var(--muted); }
.trusted { border-left-color: var(--pass); } .trusted .verdict { color: var(--pass); }
.failed { border-left-color: var(--fail); } .failed .verdict { color: var(--fail); }
.unknown { border-left-color: var(--unknown); } .unknown .verdict { color: var(--unknown); }
section.check { background: var(--panel); border: 1px solid var(--line);
  border-radius: 8px; padding: 18px 20px; margin-bottom: 16px; }
.head { display: flex; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.name { font-family: var(--mono); font-size: 15px; font-weight: 600; }
.pill { font-family: var(--mono); font-size: 11px; letter-spacing: .09em;
  text-transform: uppercase; padding: 3px 8px; border-radius: 999px;
  border: 1px solid currentColor; }
.pill.pass { color: var(--pass); } .pill.fail { color: var(--fail); }
.pill.unmeasured { color: var(--unknown); }
.headline { font-size: 15.5px; color: var(--ink); }
.big { margin: 16px 0 2px; font-family: var(--mono); font-size: 30px;
  line-height: 1.15; letter-spacing: -.02em; }
.big .unit { font-size: 14px; color: var(--muted); margin-left: 6px; letter-spacing: 0; }
dl { display: grid; grid-template-columns: max-content 1fr; gap: 3px 16px;
  margin: 14px 0 0; font-size: 13.5px; }
dt { color: var(--muted); font-family: var(--mono); font-size: 12px;
  text-transform: uppercase; letter-spacing: .06em; padding-top: 2px; }
dd { margin: 0; color: var(--ink); }
dd .k { font-family: var(--mono); font-size: 12.5px; color: var(--dim); }
.figs { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
  gap: 2px 18px; font-family: var(--mono); font-size: 12.5px; color: var(--ink); }
.figs span { white-space: nowrap; }
.figs i { color: var(--dim); font-style: normal; }
.figs i::after { content: " "; }
ul.notes { margin: 12px 0 0; padding-left: 18px; color: #c9d1d9; font-size: 13.5px; }
ul.notes li { margin: 4px 0; }
details { margin-top: 12px; }
summary { cursor: pointer; font-family: var(--mono); font-size: 12px;
  text-transform: uppercase; letter-spacing: .07em; color: var(--muted); }
summary:hover { color: var(--accent); }
table { border-collapse: collapse; width: 100%; margin-top: 10px;
  font-family: var(--mono); font-size: 12.5px; }
th, td { text-align: left; padding: 5px 10px 5px 0; border-bottom: 1px solid var(--line);
  vertical-align: top; }
th { color: var(--dim); font-weight: 500; text-transform: uppercase;
  font-size: 11px; letter-spacing: .06em; }
td { color: #c9d1d9; }
footer { margin-top: 32px; border-top: 1px solid var(--line); padding-top: 18px;
  color: var(--muted); font-size: 13px; }
footer code { font-family: var(--mono); font-size: 12.5px; color: var(--ink);
  background: var(--panel-2); padding: 1px 5px; border-radius: 4px; }
.legend { display: grid; grid-template-columns: max-content 1fr; gap: 4px 14px;
  margin: 12px 0 0; font-size: 12.5px; }
.legend b { font-family: var(--mono); font-size: 12px; color: var(--accent);
  font-weight: 500; text-transform: uppercase; letter-spacing: .06em; }
@media (max-width: 620px) {
  .meta, dl { grid-template-columns: 1fr; }
  dt { padding-top: 8px; }
}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def _num(value):
    if value is None:
        return "&ndash;"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if abs(value) >= 100:
            return esc("%.0f" % value)
        if abs(value) >= 10:
            return esc("%.1f" % value)
        return esc(("%.2f" % value).rstrip("0").rstrip("."))
    return esc(value)


def _hero(value):
    """The big number: one decimal below 1000, none above, so it matches the prose."""
    if isinstance(value, float) and abs(value) < 1000:
        return esc(("%.1f" % value).rstrip("0").rstrip("."))
    return _num(value)


def _unit(value, unit):
    """'1 distinct answer', not '1 distinct answers'; rates keep their shape."""
    if value == 1 and unit.replace(" ", "").isalpha() and unit.endswith("s"):
        return unit[:-1]
    return unit


def _table(samples):
    if not samples:
        return ""
    columns = list(samples[0].keys())
    head = "".join("<th>%s</th>" % esc(column.replace("_", " ")) for column in columns)
    rows = []
    for sample in samples:
        cells = "".join("<td>%s</td>" % _num(sample.get(column)) for column in columns)
        rows.append("<tr>%s</tr>" % cells)
    return ('<details><summary>%d samples</summary><table><thead><tr>%s</tr></thead>'
            '<tbody>%s</tbody></table></details>' % (len(samples), head, "".join(rows)))


def _check(result):
    parts = ['<section class="check">']
    parts.append('<div class="head"><span class="name">%s</span>'
                 '<span class="pill %s">%s</span></div>' % (
                     esc(result.name), esc(result.verdict), esc(result.verdict)))
    parts.append('<p class="headline">%s</p>' % esc(result.headline))
    if result.value is not None:
        parts.append('<div class="big">%s<span class="unit">%s</span></div>' % (
            _hero(result.value), esc(_unit(result.value, result.unit))))
    parts.append("<dl>")
    parts.append("<dt>bar</dt><dd>%s</dd>" % esc(result.gate))
    if result.figures:
        cells = "".join("<span><i>%s</i>%s</span>" % (esc(key), _num(value))
                        for key, value in result.figures.items())
        parts.append('<dt>figures</dt><dd class="figs">%s</dd>' % cells)
    parts.append("<dt>provenance</dt><dd>%s &ndash; %s</dd>" % (
        esc(result.provenance), esc(PROVENANCE_HELP.get(result.provenance, ""))))
    if result.elapsed_s is not None:
        parts.append("<dt>took</dt><dd>%.1f s</dd>" % result.elapsed_s)
    parts.append("</dl>")
    if result.notes:
        parts.append('<ul class="notes">%s</ul>' % "".join(
            "<li>%s</li>" % esc(note) for note in result.notes))
    parts.append(_table(result.samples))
    parts.append("</section>")
    return "".join(parts)


def _reproduce(report):
    arguments = ["tokenscope",
                 "--base-url", report.base_url,
                 "--model", report.model,
                 "--min-tokens-per-s", "%g" % report.settings.min_tokens_per_s,
                 "--max-ttft-ms", "%g" % round(report.settings.max_ttft_s * 1000),
                 "--min-context", str(report.settings.min_context_tokens),
                 "--reps", str(report.settings.reps),
                 "--determinism-runs", str(report.settings.determinism_runs),
                 "--structure-runs", str(report.settings.structure_runs)]
    return " ".join(arguments)


def render(report):
    style, blurb = VERDICT_STYLE.get(report.verdict, ("unknown", ""))
    counts = report.counts
    parts = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>tokenscope %s &middot; %s</title>" % (esc(report.model), esc(report.verdict)),
        "<style>%s</style></head><body><div class=\"wrap\">" % CSS,
        "<header>",
        '<div class="brand">tokenscope %s</div>' % esc(__version__),
        "<h1>Is <code>%s</code> fit for this job?</h1>" % esc(report.model),
        '<div class="meta">',
        "<span>endpoint</span><span>%s</span>" % esc(report.base_url),
        "<span>model</span><span>%s</span>" % esc(report.model),
        "<span>started</span><span>%s</span>" % esc(report.started_at),
        "<span>finished</span><span>%s</span>" % esc(report.finished_at),
        "<span>host</span><span>%s</span>" % esc(report.environment.get("platform", "")),
        "<span>python</span><span>%s (%s cpus)</span>" % (
            esc(report.environment.get("python", "")),
            esc(report.environment.get("cpus", ""))),
        "</div></header>",
        '<div class="banner %s"><div class="verdict">%s</div>'
        '<div class="why">%s</div><div class="counts">%d %s &middot; %d passed '
        '&middot; %d failed &middot; %d unmeasured &middot; exit %d</div></div>' % (
            esc(style), esc(report.verdict.upper()), esc(blurb),
            len(report.results), "check" if len(report.results) == 1 else "checks",
            counts["pass"], counts["fail"], counts["unmeasured"],
            report.exit_code),
    ]
    for result in report.results:
        parts.append(_check(result))
    parts.append("<footer>")
    parts.append("<p>Reproduce this with one command:</p><p><code>%s</code></p>" %
                 esc(_reproduce(report)))
    parts.append('<div class="legend">')
    for key in ("measured", "derived", "mixed", "unmeasured"):
        parts.append("<b>%s</b><span>%s</span>" % (esc(key), esc(PROVENANCE_HELP[key])))
    parts.append("</div>")
    parts.append("<p>This page is one file with no external references. Every number "
                 "in it is also in the JSON report; no figure here exists only here.</p>")
    parts.append("</footer></div></body></html>")
    return "\n".join(parts) + "\n"


def write(report, path):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(report))
    return path
