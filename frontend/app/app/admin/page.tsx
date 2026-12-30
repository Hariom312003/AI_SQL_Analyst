"use client";
import { Alert, Loading, Status, Title, useApi } from "@/components/ui";
import { api } from "@/lib/api";

type Org = { id: string; name: string; plan: string; active: boolean; members: number; datasets: number; questions: number };

export default function Admin() {
  const { data, error, reload } = useApi<Org[]>("/admin/organizations");
  return (
    <>
      <Title hint="Usage counts only. Organisation data is not visible here.">Platform admin</Title>
      <Alert>{error}</Alert>
      {!data ? !error && <Loading /> : (
        <div className="card overflow-x-auto p-0">
          <table className="table">
            <thead><tr><th>Organisation</th><th>Plan</th><th>Members</th><th>Datasets</th><th>Questions</th><th>State</th><th /></tr></thead>
            <tbody>
              {data.map((o) => (
                <tr key={o.id}>
                  <td>{o.name}</td><td>{o.plan}</td><td>{o.members}</td><td>{o.datasets}</td><td>{o.questions}</td>
                  <td><Status value={o.active ? "ok" : "failed"} /></td>
                  <td><button className="btn-light" onClick={() => confirm(`${o.active ? "Suspend" : "Activate"} ${o.name}?`) && api(`/admin/organizations/${o.id}`, "PATCH", { active: !o.active }).then(reload)}>{o.active ? "Suspend" : "Activate"}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
