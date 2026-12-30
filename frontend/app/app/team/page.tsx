"use client";
import { useState } from "react";
import { useSession } from "@/components/shell";
import { Alert, Loading, Title, useApi } from "@/components/ui";
import { api } from "@/lib/api";

type Team = { members: { id: string; name: string; email: string; role: string }[]; invitations: { id: string; email: string; role: string }[] };
const ROLES = ["viewer", "analyst", "manager", "admin"];

export default function TeamPage() {
  const { can } = useSession();
  const { data, error, reload } = useApi<Team>("/team");
  const [link, setLink] = useState("");
  const [failure, setFailure] = useState("");
  const admin = can("admin");

  const run = (p: Promise<unknown>) => p.then(() => { setFailure(""); reload(); }).catch((e) => { setFailure(e.message); reload(); });

  async function invite(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    try {
      const r = await api<{ token: string }>("/team/invitations", "POST", Object.fromEntries(new FormData(form)));
      setLink(`${window.location.origin}/invite#${r.token}`); setFailure(""); form.reset(); reload();
    } catch (err) { setFailure((err as Error).message); }
  }

  return (
    <>
      <Title>Team</Title>
      <Alert>{error || failure}</Alert>
      {admin && (
        <form onSubmit={invite} className="card mb-4 flex flex-col gap-3 sm:flex-row sm:items-end">
          <label className="flex-1"><span className="label">Email</span><input className="input" name="email" type="email" required /></label>
          <label><span className="label">Role</span><select className="input" name="role" defaultValue="analyst" aria-label="Role">{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
          <button className="btn">Invite</button>
        </form>
      )}
      {link && <Alert tone="info">Send this link to the person. It works once, for 7 days: <code className="break-all">{link}</code></Alert>}
      {!data ? <Loading /> : (
        <div className="card overflow-x-auto p-0">
          <table className="table">
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th /></tr></thead>
            <tbody>
              {data.members.map((m) => (
                <tr key={m.id}>
                  <td>{m.name}</td><td>{m.email}</td>
                  <td>{admin ? <select className="input w-32" value={m.role} aria-label={`Role of ${m.email}`} onChange={(e) => run(api(`/team/members/${m.id}`, "PATCH", { role: e.target.value }))}>{ROLES.map((r) => <option key={r}>{r}</option>)}</select> : m.role}</td>
                  <td>{admin && <button className="btn-light" onClick={() => confirm(`Remove ${m.email}?`) && run(api(`/team/members/${m.id}`, "DELETE"))}>Remove</button>}</td>
                </tr>
              ))}
              {data.invitations.map((i) => (
                <tr key={i.id} className="text-slate-500">
                  <td>Invited</td><td>{i.email}</td><td>{i.role}</td>
                  <td>{admin && <button className="btn-light" onClick={() => run(api(`/team/invitations/${i.id}`, "DELETE"))}>Revoke</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
