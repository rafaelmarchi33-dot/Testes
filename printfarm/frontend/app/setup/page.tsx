"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, setAuth } from "@/lib/api";
import { Button, ErrorBox, Field, Input } from "@/components/ui";
import { Brand } from "@/components/Brand";

export default function Setup() {
  const r = useRouter();
  const [f, setF] = useState({ organization: "", name: "", email: "", password: "" });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => { api("/auth/status").then((s) => !s.needs_setup && r.replace("/login")).catch(() => {}); }, [r]);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true); setError(null);
    try {
      const d = await api("/auth/setup", { method: "POST", json: f });
      setAuth({ access_token: d.access_token, refresh_token: d.refresh_token, user: d.user });
      r.replace("/impressoras");
    } catch (err: any) { setError(err.message); } finally { setLoading(false); }
  }
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value });
  return (
    <main className="flex min-h-dvh items-center justify-center p-4">
      <form onSubmit={submit} className="glow w-full max-w-md space-y-4 rounded-2xl border border-line bg-surface p-6">
        <Brand />
        <div>
          <h1 className="text-lg font-semibold">Primeiro acesso</h1>
          <p className="text-sm text-ink-2">Crie a organização e a conta de administrador. Esta tela só aparece uma vez.</p>
        </div>
        <ErrorBox error={error} />
        <Field label="Empresa"><Input required value={f.organization} onChange={set("organization")} /></Field>
        <Field label="Seu nome"><Input required value={f.name} onChange={set("name")} /></Field>
        <Field label="E-mail"><Input type="email" required value={f.email} onChange={set("email")} /></Field>
        <Field label="Senha" hint="Mínimo de 10 caracteres, com maiúscula, minúscula e número."><Input type="password" autoComplete="new-password" required value={f.password} onChange={set("password")} /></Field>
        <Button variant="primary" className="w-full" loading={loading}>Criar e entrar</Button>
      </form>
    </main>
  );
}
