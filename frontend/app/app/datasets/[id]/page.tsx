"use client";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { useSession } from "@/components/shell";
import { Alert, DataTable, Loading, Status, Title, num, useApi } from "@/components/ui";
import { UploadForm } from "@/components/upload";
import { api } from "@/lib/api";
import type { Dataset, Row } from "@/lib/types";

export default function DatasetPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const { data, error, reload } = useApi<Dataset>(`/datasets/${id}`);
  const [page, setPage] = useState(1);
  const preview = useApi<{ columns: string[]; rows: Row[]; has_more: boolean }>(
    data?.current_version ? `/datasets/${id}/preview?page=${page}&v=${data.current_version}` : null);
  const working = data?.status === "queued" || data?.status === "processing";

  useEffect(() => {
    if (!working) return;
    const timer = setInterval(reload, 1500);
    return () => clearInterval(timer);
  }, [working, reload]);

  if (error) return <Alert>{error}</Alert>;
  if (!data) return <Loading />;
  const s = data.summary;
  return (
    <>
      <Title hint={`${num(data.row_count)} rows · table ${data.table_name}`}>{data.name} <Status value={data.status} /></Title>
      <Alert>{data.error}</Alert>
      {s?.warnings?.length ? <Alert tone="info">{s.warnings.join(" ")}</Alert> : null}
      {s && <p className="mb-4 text-sm text-slate-600">{s.duplicate_rows} duplicate rows · {s.malformed_rows} malformed rows skipped · {s.missing_cells} empty cells · possible keys: {s.primary_key_candidates?.join(", ") || "none"}</p>}
      {can("manager") && <UploadForm datasetId={data.id} onDone={reload} />}
      <section className="card mb-6 overflow-x-auto">
        <h2 className="mb-2 font-semibold">Columns</h2>
        <table className="table">
          <thead><tr><th>Column</th><th>Type</th><th>Empty</th><th>Distinct</th><th>Meaning (helps the AI)</th></tr></thead>
          <tbody>
            {data.columns?.map((c) => (
              <tr key={`${data.current_version}-${c.name}`}>
                <td className="font-medium">{c.name}</td><td>{c.type}</td><td>{c.missing}</td><td>{c.distinct}</td>
                <td><input className="input min-w-48" defaultValue={c.description} maxLength={300} disabled={!can("manager")}
                  aria-label={`Description of ${c.name}`}
                  onBlur={(e) => e.target.value !== c.description && api(`/datasets/${id}/columns/${c.name}`, "PATCH", { description: e.target.value }).then(reload)} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {preview.data && (
        <section className="card">
          <h2 className="mb-2 font-semibold">Preview</h2>
          <DataTable columns={preview.data.columns} rows={preview.data.rows} />
          <div className="mt-2 flex gap-2">
            <button className="btn-light" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous rows</button>
            <button className="btn-light" disabled={!preview.data.has_more} onClick={() => setPage(page + 1)}>Next rows</button>
          </div>
        </section>
      )}
    </>
  );
}
