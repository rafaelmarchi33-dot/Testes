"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { ago } from "@/lib/format";
import { Badge, Button, Card, ErrorBox, Field, Input, Modal, PageHeader, Select, Table, td, toast } from "@/components/ui";

export default function Users() {
  const data = useApi("/users");
  const [form, setForm] = useState<any>(null);
  const roles: [string, string][] = (data.data?.roles || []).map((r: any) => [r.key, r.name]);
  async function save() {
    try {
      if (form.id) await api(`/users/${form.id}`, { method: "PATCH", json: { name: form.name, role: form.role, active: form.active, ...(form.password ? { password: form.password } : {}) } });
      else await api("/users", { method: "POST", json: { name: form.name, email: form.email, password: form.password, role: form.role } });
      toast("Usuário salvo.", "good"); setForm(null); data.reload();
    } catch (e: any) { toast(e.message, "critical"); }
  }
  return (
    <>
      <PageHeader title="Usuários e permissões" subtitle="Administrador, Operador, Financeiro e Consulta. Todas as ações sensíveis ficam na auditoria."
        actions={<Button variant="primary" onClick={() => setForm({ name: "", email: "", password: "", role: "operator", active: true })}>+ Novo usuário</Button>} />
      <ErrorBox error={data.error} />
      <Card>
        <Table head={["Nome", "E-mail", "Função", "Status", "Último acesso", ""]} empty={!data.data?.users?.length}>
          {(data.data?.users || []).map((u: any) => (
            <tr key={u.id}><td className={td}>{u.name}</td><td className={td}>{u.email}</td><td className={td}>{u.role_name}</td>
              <td className={td}>{u.active ? <Badge tone="good">Ativo</Badge> : <Badge>Inativo</Badge>}</td><td className={td}>{ago(u.last_login_at)}</td>
              <td className={td}><Button size="sm" variant="ghost" onClick={() => setForm({ ...u, password: "" })}>Editar</Button></td></tr>
          ))}
        </Table>
      </Card>
      <Card title="Permissões por função" className="mt-4">
        <Table head={["Função", "Permissões"]}>
          {(data.data?.roles || []).map((r: any) => <tr key={r.key}><td className={`${td} align-top`}>{r.name}</td><td className={`${td} text-xs text-ink-2`}>{r.permissions.join(", ")}</td></tr>)}
        </Table>
      </Card>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? "Editar usuário" : "Novo usuário"} footer={<><Button variant="ghost" onClick={() => setForm(null)}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
        {form && (
          <div className="grid gap-4">
            <Field label="Nome"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            {!form.id && <Field label="E-mail"><Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>}
            <Field label={form.id ? "Nova senha (opcional)" : "Senha"} hint="Mínimo 10 caracteres, com maiúscula, minúscula e número."><Input type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
            <Field label="Função"><Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} options={roles} /></Field>
            {form.id && <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.active} onChange={(e) => setForm({ ...form, active: e.target.checked })} /> Ativo</label>}
          </div>
        )}
      </Modal>
    </>
  );
}
