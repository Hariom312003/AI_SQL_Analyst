"""Self-contained HTML report and a Markdown summary for CI."""
from __future__ import annotations

import html
import json

from evals.case_loader import CATEGORIES
from evals.gate import GateResult

_CSS = """
:root{--bg:#fff;--fg:#1a1a1a;--muted:#6b6b6b;--line:#e3e3e3;--soft:#f6f6f5;--good:#1a7f37;--bad:#b42318;--warn:#9a6700}
@media (prefers-color-scheme:dark){:root{--bg:#161616;--fg:#ececec;--muted:#a0a0a0;--line:#333;--soft:#1f1f1f;--good:#57c26f;--bad:#f97066;--warn:#e0b341}}
*{box-sizing:border-box}body{margin:0;padding:24px 16px;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif}
main{max-width:1080px;margin:0 auto}h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 8px}
.muted{color:var(--muted)}.tiles{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}
.tile{background:var(--soft);border:1px solid var(--line);border-radius:8px;padding:10px 14px;min-width:140px}
.tile b{display:block;font-size:20px}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid var(--line);padding:6px 10px;text-align:left;vertical-align:top}th{color:var(--muted);font-weight:600}
.pass{color:var(--good)}.fail{color:var(--bad)}.api_error{color:var(--warn)}
details{border:1px solid var(--line);border-radius:8px;margin:6px 0;padding:8px 12px}summary{cursor:pointer}
pre{background:var(--soft);padding:8px;border-radius:6px;white-space:pre-wrap;word-break:break-word;margin:4px 0 10px}
.banner{border:1px solid var(--line);border-left:6px solid var(--warn);border-radius:6px;padding:10px 14px;margin:12px 0}
"""


def _e(value) -> str:
    return html.escape("" if value is None else str(value))


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><tr>{head}</tr>{body}</table></div>'


def _rows_text(columns: list, rows: list, count: int) -> str:
    lines = [" | ".join(str(c) for c in columns)]
    lines += [" | ".join("NULL" if v is None else str(v) for v in row) for row in rows]
    if count > len(rows):
        lines.append(f"... {count} rows in total")
    return "\n".join(lines)


def _case_block(r: dict, broken: set) -> str:
    flag = " <b class='fail'>newly broken</b>" if r["id"] in broken else ""
    label = f" &middot; {_e(r['label'])}" if r.get("label") else ""
    parts = [
        f"<details><summary><b class='{r['status']}'>{r['status'].upper()}</b> {_e(r['id'])}{label}{flag} "
        f"<span class='muted'>{_e(r['question'])}</span></summary>"
    ]
    if r.get("detail"):
        parts.append(f"<p>{_e(r['detail'])}</p>")
    if r.get("gold_sql"):
        parts.append(f"<b>Gold SQL</b><pre>{_e(r['gold_sql'])}</pre>")
        parts.append(f"<b>Expected</b><pre>{_e(_rows_text(r['gold_columns'], r['gold_preview'], r['gold_row_count']))}</pre>")
    parts.append(f"<b>Agent SQL</b><pre>{_e(r.get('sql') or '(none)')}</pre>")
    parts.append(f"<b>Returned</b><pre>{_e(_rows_text(r['columns'], r['rows'], r['row_count']))}</pre>")
    for sql, errors in r.get("rejected_sql", []):
        parts.append(f"<b>Rejected by the validator</b> <span class='muted'>{_e('; '.join(errors))}</span><pre>{_e(sql)}</pre>")
    parts.append(f"<b>Answer shown to the user</b><pre>{_e(r.get('explanation') or '(none)')}</pre>")
    parts.append(
        f"<p class='muted'>{r['llm_calls']} LLM calls ({r['cached_calls']} cached) &middot; "
        f"{r['input_tokens']} in / {r['output_tokens']} out tokens &middot; ${r['cost_usd']:.5f} &middot; "
        f"{r['latency_s']:.2f}s</p></details>"
    )
    return "".join(parts)


def to_html(document: dict, history: list[dict] | None = None, gate: GateResult | None = None) -> str:
    meta, s, results = document["meta"], document["summary"], document["results"]
    broken = set(gate.newly_broken) if gate else set()
    out = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>Eval report {_e(meta['run_id'])}</title><style>{_CSS}</style></head><body><main>",
        "<h1>AI SQL Analyst: evaluation report</h1>",
        f"<div class='muted'>Run {_e(meta['run_id'])} &middot; {_e(meta['model'])} ({_e(meta['mode'])}) &middot; "
        f"commit {_e(meta['git_commit'][:8])} &middot; prices checked {_e(meta['prices_checked_on'])}</div>",
    ]
    if not meta.get("complete"):
        reason = meta.get("stopped") or f"{s['api_errors']} API error(s)"
        out.append(f"<div class='banner'><b>Incomplete run.</b> {len(results)} of {meta['cases_selected']} cases. {_e(reason)}</div>")
    tiles = [
        ("Overall success", f"{s['overall_pct']:.1f}%", f"{s['passed']} of {s['scored']}"),
        ("Query accuracy", f"{s['query_accuracy_pct']:.1f}%", "easy, medium, hard"),
        ("Cost (list price)", f"${s['cost_usd']:.4f}", f"{s['input_tokens']:,} in / {s['output_tokens']:,} out"),
        ("Latency p50", f"{s['latency_p50_s']:.2f}s", f"p95 {s['latency_p95_s']:.2f}s"),
        ("LLM calls", f"{s['llm_calls']}", f"{s['cached_calls']} from cache"),
        ("API errors", f"{s['api_errors']}", "not scored"),
    ]
    out.append("<div class='tiles'>" + "".join(
        f"<div class='tile'><span class='muted'>{_e(a)}</span><b>{_e(b)}</b><span class='muted'>{_e(c)}</span></div>"
        for a, b, c in tiles) + "</div>")

    if gate:
        state = "<b class='pass'>PASSED</b>" if gate.passed else "<b class='fail'>FAILED</b>"
        out.append(f"<h2>Build gate: {state}</h2><ul>")
        out += [f"<li class='fail'>{_e(f)}</li>" for f in gate.failures]
        out += [f"<li class='muted'>{_e(n)}</li>" for n in gate.notes]
        out.append(f"<li>Newly broken vs baseline: {_e(', '.join(gate.newly_broken) or 'none')}</li>")
        out.append(f"<li>Newly fixed: {_e(', '.join(gate.newly_fixed) or 'none')}</li></ul>")

    out.append("<h2>Success by category</h2>")
    out.append(_table(["Category", "Passed", "Success"], [
        [_e(c), f"{v['passed']} / {v['total']}", f"{v['pct']:.1f}%"] for c, v in s["by_category"].items()]))
    if s["failure_labels"]:
        out.append("<h2>Why cases failed</h2>")
        out.append(_table(["Label", "Cases"], [[_e(k), str(v)] for k, v in s["failure_labels"].items()]))

    if history:
        out.append("<h2>Run history</h2>")
        out.append(_table(
            ["Run", "Model", "Commit", "Success", "Accuracy", "Cost", "p95"],
            [[_e(h["run_id"]), _e(h["model"]), _e(h["git_commit"]), f"{h['overall_pct']:.1f}%",
              f"{h['query_accuracy_pct']:.1f}%", f"${h['cost_usd']:.4f}", f"{h['latency_p95_s']:.2f}s"]
             for h in reversed(history[-20:])]))

    failed = [r for r in results if r["status"] != "pass"]
    out.append(f"<h2>Failed and unscored cases ({len(failed)})</h2>")
    out += [_case_block(r, broken) for r in failed] or ["<p>None.</p>"]
    passed = [r for r in results if r["status"] == "pass"]
    out.append(f"<h2>Passed cases ({len(passed)})</h2>")
    out += [_case_block(r, broken) for r in passed]
    out.append("</main></body></html>")
    return "".join(out)


def to_markdown(document: dict, gate: GateResult | None = None) -> str:
    meta, s = document["meta"], document["summary"]
    title = "## Agent eval"
    if gate:
        title += ": " + ("passed ✅" if gate.passed else "failed ❌")
    lines = [title, ""]
    if gate and gate.failures:
        lines += [f"- ❌ {f}" for f in gate.failures] + [""]
    if not meta.get("complete"):
        lines += [f"**Incomplete run:** {meta.get('stopped') or str(s['api_errors']) + ' API error(s)'}", ""]
    lines += [
        "| Metric | Value |", "| --- | --- |",
        f"| Overall success | {s['overall_pct']:.1f}% ({s['passed']}/{s['scored']}) |",
        f"| Query accuracy | {s['query_accuracy_pct']:.1f}% |",
        f"| Cost (list price) | ${s['cost_usd']:.4f} |",
        f"| Tokens in / out | {s['input_tokens']:,} / {s['output_tokens']:,} |",
        f"| Latency p50 / p95 | {s['latency_p50_s']:.2f}s / {s['latency_p95_s']:.2f}s |",
        f"| LLM calls (cached) | {s['llm_calls']} ({s['cached_calls']}) |",
        f"| Model | {meta['model']} |", "",
        "| Category | Passed |", "| --- | --- |",
    ]
    lines += [f"| {c} | {s['by_category'][c]['passed']}/{s['by_category'][c]['total']} |"
              for c in CATEGORIES if c in s["by_category"]]
    if gate:
        lines += ["", f"**Newly broken:** {', '.join(gate.newly_broken) or 'none'}  ",
                  f"**Newly fixed:** {', '.join(gate.newly_fixed) or 'none'}"]
        lines += [""] + [f"> {n}" for n in gate.notes]
    return "\n".join(lines) + "\n"


def load(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
