"use client";
import { useState } from "react";
import { useSession } from "@/components/shell";
import { Alert, Title, useApi } from "@/components/ui";
import { api } from "@/lib/api";

export default function Settings() {
  const { me, reload } = useSession();
  const audit = useApi<{ at: string; user: string; action: string; detail: string }[]>("/audit?limit=50");
  const [note, setNote] = useState("");
  async function save(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    try { await api("/organization", "PATCH", Object.fromEntries(new FormData(e.currentTarget))); await reload(); setNote("Saved."); }
    catch (err) { setNote((err as Error).message); }
  }
  return (
    <>
      <Title hint={`Plan: ${me.organization.plan}`}>Organisation settings</Title>
      <Alert tone="info">{note}</Alert>
      <form onSubmit={save} className="card mb-6 max-w-lg space-y-3">
        <label className="block"><span className="label">Name</span><input className="input" name="name" defaultValue={me.organization.name} minLength={2} required /></label>
        <label className="block"><span className="label">Currency code</span><input className="input" name="currency" defaultValue={me.organization.currency} pattern="[A-Z]{3}" required /></label>
        <button className="btn">Save</button>
      </form>
      <section className="card overflow-x-auto">
        <h2 className="mb-2 font-semibold">Audit log</h2>
        <table className="table">
          <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Detail</th></tr></thead>
          <tbody>{audit.data?.map((a, i) => <tr key={i}><td className="whitespace-nowrap">{new Date(a.at).toLocaleString("en-IN")}</td><td>{a.user}</td><td>{a.action}</td><td>{a.detail}</td></tr>)}</tbody>
        </table>
      </section>
    </>
  );
}
