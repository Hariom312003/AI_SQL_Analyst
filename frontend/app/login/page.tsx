"use client";
import Link from "next/link";
import { AuthForm } from "@/components/auth-form";

export default function Login() {
  return (
    <AuthForm title="Sign in" path="/auth/login" next="/app" submit="Sign in"
      fields={[{ name: "email", label: "Email", type: "email" }, { name: "password", label: "Password", type: "password" }]}
      footer={<p className="text-sm">New here? <Link className="text-indigo-700 underline" href="/register">Create a workspace</Link></p>} />
  );
}
