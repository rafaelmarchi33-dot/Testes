"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { api, can, getAuth, setAuth, User } from "@/lib/api";
import { useRealtime, useRealtimeStatus, closeRealtime } from "@/lib/hooks";
import { ago } from "@/lib/format";
import { Brand } from "./Brand";
import { Toaster, cx, toast } from "./ui";

const NAV: [string, string, string, string][] = [
  ["/dashboard", "Dashboard", "M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z", "dashboard.view"],
  ["/impressoras", "Impressoras", "M6 9V2h12v7M6 18H4a2 2 0 01-2-2v-5a2 2 0 012-2h16a2 2 0 012 2v5a2 2 0 01-2 2h-2M6 14h12v8H6z", "printers.view"],
  ["/cameras", "Câmeras", "M23 7l-7 5 7 5V7zM1 5h15v14H1z", "cameras.view"],
  ["/fila", "Fila de impressão", "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01", "queue.view"],
  ["/producao", "Produção", "M2 20h20M5 20V8l5 4V8l5 4V4h4v16", "production.view"],
  ["/pedidos", "Pedidos", "M6 2L3 6v14a2 2 0 002 2h14a2 2 0 002-2V6l-3-4zM3 6h18M16 10a4 4 0 01-8 0", "orders.view"],
  ["/produtos", "Produtos", "M21 16V8l-9-5-9 5v8l9 5 9-5zM3.3 7L12 12l8.7-5M12 22V12", "products.view"],
  ["/filamentos", "Filamentos", "M12 2a10 10 0 100 20 10 10 0 000-20zm0 6a4 4 0 110 8 4 4 0 010-8z", "materials.view"],
  ["/financeiro", "Financeiro", "M12 1v22M17 5H9.5a3.5 3.5 0 000 7h5a3.5 3.5 0 010 7H6", "finance.view"],
  ["/ia", "Inteligência Artificial", "M12 2l2.4 7.4H22l-6.2 4.5 2.4 7.4L12 16.8l-6.2 4.5 2.4-7.4L2 9.4h7.6z", "ai.use"],
  ["/manutencao", "Manutenção", "M14.7 6.3a4 4 0 00-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 005.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z", "maintenance.view"],
  ["/relatorios", "Relatórios", "M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8zM14 2v6h6M8 13h8M8 17h5", "reports.view"],
  ["/integracoes", "Integrações", "M10 13a5 5 0 007.5.5l3-3a5 5 0 00-7-7l-1.7 1.7M14 11a5 5 0 00-7.5-.5l-3 3a5 5 0 007 7l1.7-1.7", "integrations.manage"],
  ["/usuarios", "Usuários", "M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2M9 11a4 4 0 100-8 4 4 0 000 8zM23 21v-2a4 4 0 00-3-3.9M16 3.1a4 4 0 010 7.8", "users.manage"],
  ["/configuracoes", "Configurações", "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-2.9 1.2V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-2.9-1.2l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00-1.2-2.9H3a2 2 0 110-4h.1a1.7 1.7 0 001.2-2.9l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z", "dashboard.view"],
];

const UserCtx = createContext<User | null>(null);
export const useUser = () => useContext(UserCtx);

function Icon({ d, className }: { d: string; className?: string }) {
  return <svg viewBox="0 0 24 24" className={cx("h-[18px] w-[18px] shrink-0", className)} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={d} /></svg>;
}

function Search() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any[]>([]);
  const [open, setOpen] = useState(false);
  const r = useRouter();
  useEffect(() => {
    if (q.trim().length < 2) { setRes([]); return; }
    const t = setTimeout(() => api(`/search?q=${encodeURIComponent(q)}`).then(setRes).catch(() => {}), 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="relative w-full max-w-md">
      <input value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); }} onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        placeholder="Buscar impressora, pedido, produto, trabalho…" aria-label="Busca global"
        className="h-9 w-full rounded-xl border border-line bg-surface px-3 text-sm outline-none placeholder:text-ink-3 focus:border-accent" />
      {open && res.length > 0 && (
        <div className="absolute left-0 right-0 top-11 z-40 overflow-hidden rounded-xl border border-line bg-surface-2 shadow-2xl">
          {res.map((x, i) => (
            <button key={i} onMouseDown={() => { r.push(x.link); setQ(""); }} className="flex w-full items-center gap-3 px-3 py-2 text-left text-sm hover:bg-surface-3">
              <span className="w-20 shrink-0 text-xs text-ink-3">{x.type}</span>
              <span className="truncate">{x.label}</span>
              <span className="ml-auto truncate text-xs text-ink-3">{x.sub}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function Bell() {
  const [data, setData] = useState<{ unread: number; items: any[] }>({ unread: 0, items: [] });
  const [open, setOpen] = useState(false);
  const load = () => api("/notifications").then(setData).catch(() => {});
  useEffect(() => { load(); }, []);
  useRealtime((ev) => { load(); if (ev.data?.title) toast(ev.data.title, ev.data.severity === "critical" ? "critical" : "neutral"); }, ["notification"]);
  return (
    <div className="relative">
      <button onClick={() => setOpen(!open)} className="relative rounded-xl p-2 text-ink-2 hover:bg-surface-2 hover:text-ink" aria-label={`Notificações (${data.unread} não lidas)`}>
        <Icon d="M18 8A6 6 0 006 8c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 01-3.4 0" />
        {data.unread > 0 && <span className="num absolute -right-0.5 -top-0.5 rounded-full bg-accent px-1.5 text-[10px] font-bold text-white">{data.unread > 99 ? "99+" : data.unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 top-12 z-40 w-[min(92vw,380px)] overflow-hidden rounded-2xl border border-line bg-surface-2 shadow-2xl">
          <div className="flex items-center justify-between border-b border-line px-4 py-2.5">
            <span className="text-sm font-semibold">Notificações</span>
            <button className="text-xs text-accent-2" onClick={() => api("/notifications/read", { method: "POST", json: [] }).then(load)}>Marcar todas como lidas</button>
          </div>
          <div className="max-h-[60vh] overflow-y-auto">
            {data.items.length === 0 && <p className="p-6 text-center text-sm text-ink-3">Sem notificações.</p>}
            {data.items.slice(0, 40).map((n) => (
              <Link key={n.id} href={n.link || "#"} onClick={() => setOpen(false)} className={cx("block border-b border-line/50 px-4 py-3 hover:bg-surface-3", !n.read && "bg-accent/5")}>
                <div className="flex items-center gap-2 text-sm">
                  {!n.read && <span className="h-1.5 w-1.5 rounded-full bg-accent" />}
                  <span className="font-medium">{n.title}</span>
                  <span className="ml-auto text-xs text-ink-3">{ago(n.created_at)}</span>
                </div>
                {n.body && <p className="mt-0.5 line-clamp-2 text-xs text-ink-2">{n.body}</p>}
              </Link>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [menu, setMenu] = useState(false);
  const path = usePathname();
  const router = useRouter();
  const live = useRealtimeStatus();
  const checked = useRef(false);
  useEffect(() => {
    const sync = () => {
      const a = getAuth();
      if (!a) { router.replace("/login"); return; }
      setUser(a.user);
    };
    sync();
    if (!checked.current) {
      checked.current = true;
      api("/auth/me").then((r: any) => { const u = r.user ?? r; const a = getAuth(); if (a) setAuth({ ...a, user: u }); setUser(u); }).catch(() => {});
    }
    window.addEventListener("m2m-auth", sync);
    return () => window.removeEventListener("m2m-auth", sync);
  }, [router]);
  useEffect(() => setMenu(false), [path]);
  if (!user) return null;
  async function logout() {
    const a = getAuth();
    try { await api("/auth/logout", { method: "POST", json: { refresh_token: a?.refresh_token } }); } catch { /* ignora */ }
    closeRealtime(); setAuth(null); router.replace("/login");
  }
  const items = NAV.filter((n) => can(user, n[3]));
  const nav = (
    <nav className="flex flex-col gap-0.5 p-3">
      {items.map(([href, label, d]) => {
        const active = path === href || path.startsWith(href + "/");
        return (
          <Link key={href} href={href} className={cx("flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition",
            active ? "bg-accent/15 font-medium text-white ring-1 ring-inset ring-accent/40" : "text-ink-2 hover:bg-surface-2 hover:text-ink")}>
            <Icon d={d} className={active ? "text-accent-2" : ""} />{label}
          </Link>
        );
      })}
    </nav>
  );
  return (
    <UserCtx.Provider value={user}>
      <div className="flex min-h-dvh">
        <aside className="sticky top-0 hidden h-dvh w-64 shrink-0 flex-col border-r border-line bg-[#101015] lg:flex">
          <div className="border-b border-line px-5 py-4"><Brand /></div>
          <div className="flex-1 overflow-y-auto">{nav}</div>
          <div className="border-t border-line p-3 text-xs text-ink-3">
            <div className="truncate px-2 text-ink-2">{user.name}</div>
            <div className="flex items-center justify-between px-2">
              <span>{user.role_name}</span>
              <button onClick={logout} className="text-accent-2 hover:underline">Sair</button>
            </div>
          </div>
        </aside>
        {menu && (
          <div className="fixed inset-0 z-50 bg-black/60 lg:hidden" onClick={() => setMenu(false)}>
            <aside className="h-full w-72 overflow-y-auto border-r border-line bg-[#101015]" onClick={(e) => e.stopPropagation()}>
              <div className="flex items-center justify-between border-b border-line px-5 py-4"><Brand /><button onClick={logout} className="text-xs text-accent-2">Sair</button></div>
              {nav}
            </aside>
          </div>
        )}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line bg-bg/85 px-3 backdrop-blur md:px-6" style={{ paddingTop: "env(safe-area-inset-top)" }}>
            <button className="rounded-xl p-2 text-ink-2 hover:bg-surface-2 lg:hidden" onClick={() => setMenu(true)} aria-label="Abrir menu">
              <Icon d="M3 12h18M3 6h18M3 18h18" />
            </button>
            <Search />
            <div className="ml-auto flex items-center gap-2">
              <span className={cx("hidden items-center gap-1.5 text-xs sm:flex", live ? "text-ink-2" : "text-warning")} title="Atualizações em tempo real">
                <span className={cx("h-2 w-2 rounded-full", live ? "bg-good" : "bg-warning")} />{live ? "Tempo real" : "Reconectando…"}
              </span>
              <Bell />
            </div>
          </header>
          <main className="mx-auto w-full max-w-[1600px] flex-1 p-3 md:p-6">{children}</main>
        </div>
      </div>
      <Toaster />
    </UserCtx.Provider>
  );
}
