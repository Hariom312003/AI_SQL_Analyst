"use client";
import { download } from "@/lib/api";
import type { Answer } from "@/lib/types";
import { Chart } from "./chart";
import { DataTable, Stat, num } from "./ui";

export function AnswerCard({ answer }: { answer: Answer }) {
  const { analysis, chart } = answer;
  return (
    <article className="card space-y-4">
      <p className="rounded-lg bg-indigo-50 px-3 py-2 text-sm font-medium">{answer.question}</p>
      <p className="whitespace-pre-wrap" data-testid="explanation">{answer.explanation}</p>
      {!answer.grounded && <p className="text-xs text-amber-700">The written summary contained figures that did not match the results, so it was replaced with a plain one.</p>}
      {answer.truncated && <p className="text-xs text-amber-700">Only the first {answer.row_count} rows are shown.</p>}
      {chart.type === "kpi" && answer.rows[0] && (
        <div className="max-w-xs"><Stat label={answer.columns[0]} value={typeof answer.rows[0][answer.columns[0]] === "number" ? num(answer.rows[0][answer.columns[0]] as number) : String(answer.rows[0][answer.columns[0]])} /></div>
      )}
      {chart.data && <Chart type={chart.type} data={chart.data} x={chart.x!} y={chart.y!} series={chart.series} />}
      {analysis.insights.length > 0 && <ul className="list-disc pl-5 text-sm">{analysis.insights.map((i) => <li key={i}>{i}</li>)}</ul>}
      {analysis.recommendations.length > 0 && <p className="text-sm"><b>Suggestion:</b> {analysis.recommendations.join(" ")}</p>}
      {answer.rows.length > 0 && <DataTable columns={answer.columns} rows={answer.rows} />}
      {answer.sql && <details className="text-sm"><summary className="cursor-pointer text-slate-600">SQL used</summary><pre className="mt-2 overflow-x-auto rounded-lg bg-slate-900 p-3 text-slate-100">{answer.sql}</pre></details>}
      <div className="flex flex-wrap items-center gap-2">
        {answer.status === "ok" && (["pdf", "xlsx", "csv"] as const).map((f) => (
          <button key={f} className="btn-light" onClick={() => download(`/reports/${answer.run_id}.${f}`, `report.${f}`)}>Download {f.toUpperCase()}</button>
        ))}
        <span className="text-xs text-slate-400">{answer.cached ? "From cache" : `${num(answer.timings.total_ms / 1000)} s`}</span>
      </div>
    </article>
  );
}
