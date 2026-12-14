"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, getAuth, wsUrl } from "./api";

export function useApi<T = any>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!!path);
  const load = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try { setData(await api<T>(path)); setError(null); }
    catch (e: any) { setError(e.message); }
    finally { setLoading(false); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { load(); }, [load]);
  return { data, error, loading, reload: load, setData };
}

type Listener = (ev: { event: string; data: any }) => void;
const listeners = new Set<Listener>();
let socket: WebSocket | null = null;
let retry = 0;
let connected = false;
const statusListeners = new Set<(c: boolean) => void>();

function connect() {
  const a = getAuth();
  if (!a || socket) return;
  socket = new WebSocket(wsUrl(`/ws/ui?token=${encodeURIComponent(a.access_token)}`));
  socket.onopen = () => { retry = 0; connected = true; statusListeners.forEach((f) => f(true)); };
  socket.onmessage = (m) => {
    try { const ev = JSON.parse(m.data); if (ev.event !== "ping") listeners.forEach((l) => l(ev)); } catch { /* ignora */ }
  };
  socket.onclose = () => {
    socket = null; connected = false; statusListeners.forEach((f) => f(false));
    if (getAuth()) setTimeout(connect, Math.min(30000, 1000 * 2 ** retry++));
  };
}

/** Eventos em tempo real (status de impressoras, alertas, notificações). */
export function useRealtime(fn: Listener, events?: string[]) {
  const ref = useRef(fn);
  ref.current = fn;
  useEffect(() => {
    connect();
    const l: Listener = (ev) => { if (!events || events.includes(ev.event)) ref.current(ev); };
    listeners.add(l);
    return () => { listeners.delete(l); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

export function useRealtimeStatus() {
  const [c, setC] = useState(connected);
  useEffect(() => { connect(); statusListeners.add(setC); return () => { statusListeners.delete(setC); }; }, []);
  return c;
}

export function closeRealtime() { socket?.close(); socket = null; }
