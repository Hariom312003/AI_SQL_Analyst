"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const reload = useCallback(async () => {
    if (!path) return;
    try { setData(await api<T>(path)); setError(""); }
    catch (e) { setError((e as Error).message); }
  }, [path]);
  useEffect(() => { setData(null); reload(); }, [reload]);
  return { data, error, reload };
}

export const Title = ({ children, hint }: { children: React.ReactNode; hint?: string }) => (
  <header className="mb-6">
    <h1 className="text-2xl font-semibold tracking-tight">{children}</h1>
    {hint && <p className="mt-1 text-sm text-slate-500">{hint}</p>}
  </header>
);

export const Alert = ({ children, tone = "error" }: { children: React.ReactNode; tone?: "error" | "info" }) =>
  children ? (
    <p role="alert" className={`mb-4 rounded-lg px-4 py-3 text-sm ${tone === "error" ? "bg-red-50 text-red-700" : "bg-indigo-50 text-indigo-800"}`}>
      {children}
    </p>
  ) : null;

export const Loading = () => <p className="animate-pulse text-sm text-slate-500">Loading…</p>;

export const Stat = ({ label, value, note }: { label: string; value: React.ReactNode; note?: string }) => (
  <div className="card">
    <p className="text-sm text-slate-500">{label}</p>
    <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
    {note && <p className="mt-1 text-xs text-slate-400">{note}</p>}
  </div>
);

export const Status = ({ value }: { value: string }) => {
  const tone = { ready: "bg-emerald-100 text-emerald-700", ok: "bg-emerald-100 text-emerald-700",
    failed: "bg-red-100 text-red-700" }[value] ?? "bg-amber-100 text-amber-700";
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${tone}`}>{value}</span>;
};

export const num = (v: number) => new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(v);

export function DataTable({ columns, rows }: { columns: string[]; rows: Record<string, unknown>[] }) {
  const [page, setPage] = useState(0);
  const size = 20;
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const current = Math.min(page, pages - 1);
  return (
    <div>
      <div className="overflow-x-auto">
        <table className="table">
          <thead><tr>{columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>
            {rows.slice(current * size, (current + 1) * size).map((row, i) => (
              <tr key={i}>{columns.map((c) => <td key={c} className="whitespace-nowrap">{row[c] === null ? "—" : String(row[c])}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="mt-2 flex items-center gap-2 text-sm">
          <button className="btn-light" disabled={current === 0} onClick={() => setPage(current - 1)}>Previous</button>
          <span>Page {current + 1} of {pages}</span>
          <button className="btn-light" disabled={current === pages - 1} onClick={() => setPage(current + 1)}>Next</button>
        </div>
      )}
    </div>
  );
}
