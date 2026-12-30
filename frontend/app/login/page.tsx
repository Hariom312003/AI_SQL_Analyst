"use client";
import Link from "next/link";
import { AuthForm } from "@/components/auth-form";

export default function Login() {
  return (
    <AuthForm title="Sign in" path="/auth/login" next="/app" submit="Sign in"
      fields={[{ name: "email", label: "Email", type: "email" }, { name: "password", label: "Password", type: "password" }]}
      footer={<div className="space-y-1 text-sm">
        <p><Link className="text-indigo-700 underline" href="/forgot">Forgot your password?</Link></p>
        <p>New here? <Link className="text-indigo-700 underline" href="/register">Create a workspace</Link></p>
      </div>} />
  );
}
