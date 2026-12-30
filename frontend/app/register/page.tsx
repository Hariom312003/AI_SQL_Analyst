"use client";
import { AuthForm } from "@/components/auth-form";

export default function Register() {
  return (
    <AuthForm title="Create your workspace" path="/auth/register" next="/app/datasets?welcome=1" submit="Create workspace"
      fields={[{ name: "organization", label: "Business name", min: 2 }, { name: "name", label: "Your name" },
        { name: "email", label: "Email", type: "email" },
        { name: "password", label: "Password (at least 10 characters)", type: "password", min: 10 }]} />
  );
}
