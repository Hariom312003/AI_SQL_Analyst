"use client";
import Link from "next/link";
import { useSession } from "@/components/shell";
import { Alert, Loading, Stat, Status, Title, num, useApi } from "@/components/ui";

type Board = {
  datasets: number; records: number;
  revenue: { dataset: string; column: string; total: number }[];
  health: { dataset: string; score: number; warnings: number }[];
  queries: { total: number; failed: number; cached: number; avg_ms: number; p95_ms: number; avg_llm_ms: number; avg_sql_ms: number };
  recent_queries: { question: string; status: string; at: string }[];
  recent_uploads: { dataset: string; version: number; status: string; at: string }[];
};

export default function Dashboard() {
  const { me } = useSession();
  const { data, error } = useApi<Board>("/dashboard");
  if (error) return <Alert>{error}</Alert>;
  if (!data) return <Loading />;
  const q = data.queries;
  return (
    <>
      <Title>Dashboard</Title>
      {!data.datasets && <Alert tone="info">Start by <Link className="underline" href="/app/datasets">uploading a CSV</Link>.</Alert>}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Datasets" value={data.datasets} />
        <Stat label="Records" value={num(data.records)} />
        <Stat label="Questions asked" value={q.total} note={`${q.failed} failed, ${q.cached} from cache`} />
        <Stat label="Answer time (p95)" value={`${num(q.p95_ms / 1000)} s`} note={`model ${q.avg_llm_ms} ms, query ${q.avg_sql_ms} ms on average`} />
        {data.revenue.map((r) => (
          <Stat key={r.dataset} label={`${r.dataset}: total ${r.column}`} value={`${me.organization.currency} ${num(r.total)}`} />
        ))}
      </div>
      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        <section className="card">
          <h2 className="mb-2 font-semibold">Dataset health</h2>
          {data.health.map((h) => <p key={h.dataset} className="flex justify-between py-1 text-sm"><span>{h.dataset}</span><span>{h.score}/100{h.warnings ? ` · ${h.warnings} warning(s)` : ""}</span></p>)}
        </section>
        <section className="card">
          <h2 className="mb-2 font-semibold">Recent questions</h2>
          {data.recent_queries.map((r, i) => <p key={i} className="flex justify-between gap-2 py-1 text-sm"><span className="truncate">{r.question}</span><Status value={r.status} /></p>)}
        </section>
        <section className="card">
          <h2 className="mb-2 font-semibold">Recent uploads</h2>
          {data.recent_uploads.map((u, i) => <p key={i} className="flex justify-between gap-2 py-1 text-sm"><span className="truncate">{u.dataset} v{u.version}</span><Status value={u.status} /></p>)}
        </section>
      </div>
    </>
  );
}
