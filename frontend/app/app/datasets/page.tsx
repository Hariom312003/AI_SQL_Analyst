"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useSession } from "@/components/shell";
import { Alert, Loading, Status, Title, num, useApi } from "@/components/ui";
import { UploadForm } from "@/components/upload";
import { api } from "@/lib/api";
import type { Dataset } from "@/lib/types";

export default function Datasets() {
  const { can } = useSession();
  const { data, error, reload } = useApi<Dataset[]>("/datasets");
  const working = data?.some((d) => d.status === "queued" || d.status === "processing");

  useEffect(() => {
    if (!working) return;
    const timer = setInterval(reload, 1500);
    return () => clearInterval(timer);
  }, [working, reload]);

  async function remove(d: Dataset) {
    if (!confirm(`Delete "${d.name}" with its conversations and reports? This cannot be undone.`)) return;
    await api(`/datasets/${d.id}`, "DELETE");
    reload();
  }

  return (
    <>
      <Title hint="Each upload is checked and loaded in the background.">Datasets</Title>
      <Alert>{error}</Alert>
      {can("manager") && <UploadForm onDone={reload} />}
      {!data ? <Loading /> : data.length === 0 ? <p className="text-sm text-slate-500">No datasets yet.</p> : (
        <div className="card overflow-x-auto p-0">
          <table className="table">
            <thead><tr><th>Name</th><th>Status</th><th>Rows</th><th>Health</th><th>Version</th><th /></tr></thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.id}>
                  <td><Link className="font-medium text-indigo-700 underline" href={`/app/datasets/${d.id}`}>{d.name}</Link></td>
                  <td><Status value={d.status} />{d.status === "processing" && ` ${d.progress}%`}
                    {d.error && <p className="text-xs text-red-600">{d.error}</p>}</td>
                  <td>{num(d.row_count)}</td>
                  <td>{d.health_score ?? "—"}</td>
                  <td>{d.current_version || "—"}</td>
                  <td>{can("manager") && <button className="btn-light" onClick={() => remove(d)}>Delete</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
