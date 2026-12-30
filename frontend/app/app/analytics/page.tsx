"use client";
import { useState } from "react";
import { Chart } from "@/components/chart";
import { Alert, Loading, Stat, Title, num, useApi } from "@/components/ui";
import type { Dataset } from "@/lib/types";

type Data = { kpis: { label: string; value: number }[]; charts: { type: string; title: string; data: { label: string; value: number }[] }[] };

export default function Analytics() {
  const datasets = useApi<Dataset[]>("/datasets");
  const ready = datasets.data?.filter((d) => d.current_version) ?? [];
  const [id, setId] = useState("");
  const selected = id || ready[0]?.id;
  const { data, error } = useApi<Data>(selected ? `/analytics/${selected}` : null);
  return (
    <>
      <Title>Analytics</Title>
      <label className="mb-4 block max-w-sm"><span className="label">Dataset</span>
        <select className="input" value={selected ?? ""} onChange={(e) => setId(e.target.value)}>
          {ready.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
        </select></label>
      <Alert>{error}</Alert>
      {datasets.data && !ready.length ? <Alert tone="info">Upload a dataset first.</Alert> : !data ? <Loading /> : (
        <>
          <div className="mb-4 grid gap-4 sm:grid-cols-3">{data.kpis.map((k) => <Stat key={k.label} label={k.label} value={num(k.value)} />)}</div>
          <div className="grid gap-4 xl:grid-cols-2">
            {data.charts.map((c) => <section key={c.title} className="card"><h2 className="mb-2 font-semibold">{c.title}</h2><Chart type={c.type} data={c.data} x="label" y="value" /></section>)}
          </div>
        </>
      )}
    </>
  );
}
