"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Alert } from "@/components/ui";

export default function Reset() {
  const [token, setToken] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  // The token is in the URL fragment, which browsers never send to servers.
  useEffect(() => setToken(window.location.hash.slice(1)), []);

  async function send(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError("");
    try {
      const password = new FormData(e.currentTarget).get("password");
      await api("/auth/password/reset", "POST", { token, password });
      setDone(true);
    } catch (err) { setError((err as Error).message); }
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center p-4">
      <form method="post" onSubmit={send} className="card space-y-4">
        <h1 className="text-xl font-semibold">Choose a new password</h1>
        <Alert>{error}</Alert>
        {done ? <Alert tone="info">Password changed. You can sign in now.</Alert> : (
          <>
            <label className="block"><span className="label">New password</span>
              <input className="input" name="password" type="password" minLength={10} required /></label>
            <button className="btn w-full" disabled={!token}>Change password</button>
          </>
        )}
        <p className="text-sm"><Link className="text-indigo-700 underline" href="/login">Sign in</Link></p>
      </form>
    </main>
  );
}
