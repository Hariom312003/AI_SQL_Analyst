"use client";
import { useState } from "react";
import { useSession } from "@/components/shell";
import { Alert, Loading, Title, useApi } from "@/components/ui";
import { api, download } from "@/lib/api";

type Report = { run_id: string; question: string; asked_at: string; shared: boolean; mine: boolean };

export default function Reports() {
  const { can } = useSession();
  const [page, setPage] = useState(0);
  const { data, error, reload } = useApi<Report[]>(`/reports?limit=20&offset=${page * 20}`);
  return (
    <>
      <Title hint="Share a report to let others in your organisation, including viewers, open it.">Reports</Title>
      <Alert>{error}</Alert>
      {!data ? <Loading /> : (
        <div className="card overflow-x-auto p-0">
          <table className="table">
            <thead><tr><th>Question</th><th>Date</th><th>Download</th><th>Shared</th></tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.run_id}>
                  <td>{r.question}</td>
                  <td className="whitespace-nowrap">{new Date(r.asked_at).toLocaleDateString("en-IN")}</td>
                  <td className="whitespace-nowrap">{(["pdf", "xlsx", "csv"] as const).map((f) => <button key={f} className="btn-light mr-1" onClick={() => download(`/reports/${r.run_id}.${f}`, `report.${f}`)}>{f.toUpperCase()}</button>)}</td>
                  <td><input type="checkbox" aria-label="Shared" checked={r.shared} disabled={!can("analyst") || (!r.mine && !can("manager"))}
                    onChange={(e) => api(`/reports/${r.run_id}`, "PATCH", { shared: e.target.checked }).then(reload)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-3 flex gap-2">
        <button className="btn-light" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
        <button className="btn-light" disabled={(data?.length ?? 0) < 20} onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </>
  );
}
