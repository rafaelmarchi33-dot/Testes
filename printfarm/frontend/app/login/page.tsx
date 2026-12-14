"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, setAuth } from "@/lib/api";
import { Button, ErrorBox, Field, Input } from "@/components/ui";
import { Brand } from "@/components/Brand";

export default function Login() {
  const r = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    api("/auth/status").then((s) => s.needs_setup && r.replace("/setup")).catch(() => setError("API indisponível. Verifique se o backend está em execução."));
  }, [r]);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true); setError(null);
    try {
      const d = await api("/auth/login", { method: "POST", json: { email, password } });
      setAuth({ access_token: d.access_token, refresh_token: d.refresh_token, user: d.user });
      r.replace("/dashboard");
    } catch (err: any) { setError(err.message); } finally { setLoading(false); }
  }
  return (
    <main className="flex min-h-dvh items-center justify-center bg-[radial-gradient(ellipse_at_top,rgba(139,92,246,0.18),transparent_60%)] p-4">
      <form onSubmit={submit} className="glow w-full max-w-sm space-y-4 rounded-2xl border border-line bg-surface p-6">
        <Brand />
        <div>
          <h1 className="text-lg font-semibold">Entrar</h1>
          <p className="text-sm text-ink-2">Centro de controle da sua fazenda de impressão.</p>
        </div>
        <ErrorBox error={error} />
        <Field label="E-mail"><Input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label="Senha"><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <Button variant="primary" className="w-full" loading={loading}>Entrar</Button>
      </form>
    </main>
  );
}
