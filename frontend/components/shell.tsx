"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import { api, refresh, setToken } from "@/lib/api";
import { Me, RANK, Role } from "@/lib/types";
import { Loading } from "./ui";

const Session = createContext<{ me: Me; reload: () => Promise<void>; can: (role: Role) => boolean } | null>(null);
export const useSession = () => useContext(Session)!;

const NAV: [string, string, Role, boolean?][] = [
  ["/app", "Dashboard", "viewer"], ["/app/datasets", "Datasets", "viewer"], ["/app/chat", "AI Analyst", "analyst"],
  ["/app/analytics", "Analytics", "viewer"], ["/app/reports", "Reports", "viewer"],
  ["/app/team", "Team", "manager"], ["/app/settings", "Settings", "admin"], ["/app/profile", "Profile", "viewer"],
  ["/app/admin", "Platform admin", "viewer", true],
];

export function Shell({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [open, setOpen] = useState(false);
  const path = usePathname();
  const router = useRouter();
  const reload = async () => setMe(await api<Me>("/auth/me"));

  useEffect(() => {
    (async () => {
      if (await refresh()) await reload();
      else router.replace("/login");
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => setOpen(false), [path]);

  if (!me) return <main className="p-8"><Loading /></main>;
  const can = (role: Role) => RANK[me.role] >= RANK[role];

  async function signOut() {
    await api("/auth/logout", "POST");
    setToken(null);
    router.replace("/login");
  }
  async function switchOrg(id: string) {
    const result = await api<{ access_token: string }>("/auth/switch", "POST", { organization_id: id });
    setToken(result.access_token);
    window.location.assign("/app");
  }

  return (
    <Session.Provider value={{ me, reload, can }}>
      <div className="min-h-screen md:flex">
        <aside className="border-b border-slate-200 bg-white p-4 md:w-60 md:shrink-0 md:border-b-0 md:border-r">
          <div className="flex items-center justify-between">
            <span className="font-semibold text-indigo-700">Enterprise AI Analyst</span>
            <button className="btn-light md:hidden" onClick={() => setOpen(!open)} aria-expanded={open}>Menu</button>
          </div>
          <div className={`${open ? "block" : "hidden"} md:block`}>
            {me.organizations.length > 1 ? (
              <select className="input mt-3" value={me.organization.id} onChange={(e) => switchOrg(e.target.value)} aria-label="Organisation">
                {me.organizations.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </select>
            ) : <p className="mt-2 text-sm text-slate-500">{me.organization.name}</p>}
            <nav className="mt-4 space-y-1">
              {NAV.filter(([, , role, superOnly]) => can(role) && (!superOnly || me.is_super_admin)).map(([href, label]) => (
                <Link key={href} href={href} className={`block rounded-lg px-3 py-2 text-sm ${path === href ? "bg-indigo-50 font-medium text-indigo-700" : "hover:bg-slate-100"}`}>
                  {label}
                </Link>
              ))}
            </nav>
            <div className="mt-6 border-t border-slate-100 pt-4 text-sm">
              <p className="font-medium">{me.name}</p>
              <p className="text-slate-500">{me.role}</p>
              <button className="btn-light mt-2" onClick={signOut}>Sign out</button>
            </div>
          </div>
        </aside>
        <main className="min-w-0 flex-1 p-4 md:p-8">{children}</main>
      </div>
    </Session.Provider>
  );
}
