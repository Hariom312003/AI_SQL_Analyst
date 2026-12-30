"use client";
import Link from "next/link";
import { useState } from "react";
import { api, setToken } from "@/lib/api";
import { Alert } from "./ui";

type Field = { name: string; label: string; type?: string; min?: number };

export function AuthForm({ title, fields, path, next, submit, extra = {}, footer }: {
  title: string; fields: Field[]; path: string; next: string; submit: string;
  extra?: Record<string, string>; footer?: React.ReactNode;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function send(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const body = { ...Object.fromEntries(new FormData(e.currentTarget)), ...extra };
      const result = await api<{ access_token: string }>(path, "POST", body);
      setToken(result.access_token);
      window.location.assign(next);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center p-4">
      <Link href="/" className="mb-4 text-center font-semibold text-indigo-700">Enterprise AI Analyst</Link>
      {/* method="post" keeps a password out of the URL if the page is used before it has loaded */}
      <form method="post" onSubmit={send} className="card space-y-4">
        <h1 className="text-xl font-semibold">{title}</h1>
        <Alert>{error}</Alert>
        {fields.map((f) => (
          <label key={f.name} className="block"><span className="label">{f.label}</span>
            <input className="input" name={f.name} type={f.type ?? "text"} minLength={f.min} required /></label>
        ))}
        <button className="btn w-full" disabled={busy}>{busy ? "Please wait…" : submit}</button>
        {footer}
      </form>
    </main>
  );
}
