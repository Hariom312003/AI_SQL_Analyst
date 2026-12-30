"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { Alert, useApi } from "@/components/ui";

export default function Forgot() {
  const { data } = useApi<{ password_reset_email: boolean }>("/auth/options");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  async function send(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    try {
      const body = Object.fromEntries(new FormData(e.currentTarget));
      setNote((await api<{ detail: string }>("/auth/password/forgot", "POST", body)).detail);
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center p-4">
      <form method="post" onSubmit={send} className="card space-y-4">
        <h1 className="text-xl font-semibold">Reset your password</h1>
        <Alert>{error}</Alert>
        <Alert tone="info">{note}</Alert>
        {data && !data.password_reset_email ? (
          <p className="text-sm">Email is not set up on this server. Ask whoever runs it for a reset link.</p>
        ) : (
          <>
            <label className="block"><span className="label">Email</span>
              <input className="input" name="email" type="email" required /></label>
            <button className="btn w-full">Send reset link</button>
          </>
        )}
        <p className="text-sm"><Link className="text-indigo-700 underline" href="/login">Back to sign in</Link></p>
      </form>
    </main>
  );
}
