"use client";
import { useState } from "react";
import { useSession } from "@/components/shell";
import { Alert, Title } from "@/components/ui";
import { api } from "@/lib/api";

export default function Profile() {
  const { me, reload } = useSession();
  const [note, setNote] = useState("");
  async function save(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    const body = Object.fromEntries([...new FormData(form)].filter(([, v]) => v !== ""));
    try {
      await api("/auth/me", "PATCH", body);
      if (body.new_password) window.location.assign("/login");
      else { await reload(); setNote("Saved."); }
    } catch (err) { setNote((err as Error).message); }
  }
  return (
    <>
      <Title hint={me.email}>Your profile</Title>
      <Alert tone="info">{note}</Alert>
      <form method="post" onSubmit={save} className="card max-w-lg space-y-3">
        <label className="block"><span className="label">Name</span><input className="input" name="name" defaultValue={me.name} required /></label>
        <label className="block"><span className="label">Current password</span><input className="input" type="password" name="current_password" autoComplete="current-password" /></label>
        <label className="block"><span className="label">New password (signs you out everywhere)</span><input className="input" type="password" name="new_password" minLength={10} autoComplete="new-password" /></label>
        <button className="btn">Save</button>
      </form>
    </>
  );
}
