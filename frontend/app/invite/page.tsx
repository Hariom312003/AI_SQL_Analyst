"use client";
import { useEffect, useState } from "react";
import { AuthForm } from "@/components/auth-form";

export default function Invite() {
  const [token, setToken] = useState("");
  // The token is in the URL fragment, which browsers never send to servers.
  useEffect(() => setToken(window.location.hash.slice(1)), []);
  return (
    <AuthForm title="Join your team" path="/auth/invitations/accept" next="/app" submit="Join" extra={{ token }}
      fields={[{ name: "name", label: "Your name" },
        { name: "password", label: "Password (new, or your existing one)", type: "password", min: 10 }]} />
  );
}
