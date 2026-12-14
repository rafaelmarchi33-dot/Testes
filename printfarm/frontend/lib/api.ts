"use client";

export type User = {
  id: string; name: string; email: string; role: string; role_name?: string; permissions: string[];
  organization_id: string; organization?: string;
};

const KEY = "m2m.auth";
type Tokens = { access_token: string; refresh_token: string; user: User };

export class ApiError extends Error {
  constructor(public status: number, message: string, public data?: unknown) { super(message); }
}

export function getAuth(): Tokens | null {
  if (typeof window === "undefined") return null;
  try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch { return null; }
}
export function setAuth(t: Tokens | null) {
  if (t) localStorage.setItem(KEY, JSON.stringify(t)); else localStorage.removeItem(KEY);
  window.dispatchEvent(new Event("m2m-auth"));
}

let refreshing: Promise<boolean> | null = null;
async function refresh(): Promise<boolean> {
  const a = getAuth();
  if (!a?.refresh_token) return false;
  refreshing ??= (async () => {
    try {
      const r = await fetch("/api/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: a.refresh_token }) });
      if (!r.ok) { setAuth(null); return false; }
      const d = await r.json();
      setAuth({ access_token: d.access_token, refresh_token: d.refresh_token, user: d.user ?? a.user });
      return true;
    } catch { return false; } finally { setTimeout(() => (refreshing = null), 0); }
  })();
  return refreshing;
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}, retry = true): Promise<T> {
  const headers = new Headers(opts.headers);
  const a = getAuth();
  if (a) headers.set("Authorization", `Bearer ${a.access_token}`);
  let body = opts.body;
  if (opts.json !== undefined) { headers.set("Content-Type", "application/json"); body = JSON.stringify(opts.json); }
  const r = await fetch(path.startsWith("/api") ? path : `/api${path}`, { ...opts, headers, body });
  if (r.status === 401 && retry && a && (await refresh())) return api(path, opts, false);
  if (r.status === 401 && !path.startsWith("/auth")) { setAuth(null); }
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const d = (data as any)?.detail;
    const msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join("; ") : `Erro ${r.status}`;
    throw new ApiError(r.status, msg, data);
  }
  return data as T;
}

export async function download(path: string, filename: string) {
  const a = getAuth();
  const r = await fetch(`/api${path}`, { headers: a ? { Authorization: `Bearer ${a.access_token}` } : {} });
  if (r.status === 401 && (await refresh())) return download(path, filename);
  if (!r.ok) throw new ApiError(r.status, "Falha ao gerar o arquivo");
  const blob = await r.blob();
  const url = URL.createObjectURL(blob);
  const el = document.createElement("a");
  el.href = url; el.download = filename; el.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function wsUrl(path: string) {
  const env = process.env.NEXT_PUBLIC_WS_URL;
  const base = env || `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;
  return `${base}${path}`;
}

export function can(user: User | null | undefined, perm: string) {
  return !!user && (user.permissions?.includes(perm) || user.permissions?.includes("*"));
}
