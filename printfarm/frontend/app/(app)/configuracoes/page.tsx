"use client";
import { useEffect, useState } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { dateTime } from "@/lib/format";
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Select, Table, Tabs, td, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

const CHANNELS: [string, string][] = [["in_app", "No sistema"], ["email", "E-mail"], ["telegram", "Telegram"], ["whatsapp", "WhatsApp"], ["webhook", "Webhook"]];

export default function SettingsPage() {
  const user = useUser();
  const tabs: [string, string][] = [["general", "Geral"], ["notifications", "Minhas notificações"], ["security", "Segurança"]];
  if (can(user, "automations.manage")) tabs.splice(1, 0, ["automations", "Automações"]);
  if (can(user, "audit.view")) tabs.push(["audit", "Auditoria"]);
  const [tab, setTab] = useState("general");
  return (
    <>
      <PageHeader title="Configurações" />
      <Tabs value={tab} onChange={setTab} tabs={tabs} />
      {tab === "general" && <General manage={can(user, "settings.manage")} />}
      {tab === "automations" && <Automations />}
      {tab === "notifications" && <Prefs />}
      {tab === "security" && <Security />}
      {tab === "audit" && <Audit />}
    </>
  );
}

function General({ manage }: { manage: boolean }) {
  const s = useApi("/settings");
  const [f, setF] = useState<any>({});
  useEffect(() => { if (s.data) setF(s.data); }, [s.data]);
  async function save() {
    try { await api("/settings", { method: "PUT", json: { name: f.name, timezone: f.timezone, auto_assign: f.auto_assign, auto_dispatch: f.auto_dispatch, telemetry_retention_days: Number(f.telemetry_retention_days) } }); toast("Configurações salvas.", "good"); s.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  if (!s.data) return null;
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Organização">
        <div className="grid gap-4">
          <Field label="Nome"><Input disabled={!manage} value={f.name || ""} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Fuso horário"><Input disabled={!manage} value={f.timezone || ""} onChange={(e) => setF({ ...f, timezone: e.target.value })} /></Field>
          <Field label="Moeda"><Input disabled value={f.currency || "BRL"} /></Field>
          <Field label="Retenção de telemetria detalhada (dias)"><Input type="number" disabled={!manage} value={f.telemetry_retention_days ?? 90} onChange={(e) => setF({ ...f, telemetry_retention_days: e.target.value })} /></Field>
        </div>
      </Card>
      <Card title="Fila inteligente">
        <div className="space-y-3 text-sm">
          <label className="flex items-start gap-2"><input type="checkbox" disabled={!manage} checked={!!f.auto_assign} onChange={(e) => setF({ ...f, auto_assign: e.target.checked })} />
            <span>Atribuir automaticamente trabalhos a impressoras livres e compatíveis.</span></label>
          <label className="flex items-start gap-2"><input type="checkbox" disabled={!manage} checked={!!f.auto_dispatch} onChange={(e) => setF({ ...f, auto_dispatch: e.target.checked })} />
            <span>Enviar e iniciar automaticamente após atribuir. <b className="text-warning">Atenção:</b> só use se houver remoção automática de peças ou alguém para limpar a mesa; a validação de arquivo/material continua obrigatória.</span></label>
        </div>
        <div className="mt-4 border-t border-line pt-3 text-xs text-ink-3">
          Sistema: IA {s.data.system.ai_enabled ? <Badge tone="good">ativa</Badge> : <Badge>modo local</Badge>} · armazenamento {s.data.system.storage} · Redis {s.data.system.redis ? "sim" : "não"} · ambiente {s.data.system.environment}
        </div>
      </Card>
      {manage && <div><Button variant="primary" onClick={save}>Salvar</Button></div>}
    </div>
  );
}

function Automations() {
  const a = useApi("/automations");
  const [form, setForm] = useState<any>(null);
  const triggers: [string, string][] = Object.entries(a.data?.triggers || {}) as any;
  const actions: [string, string][] = Object.entries(a.data?.actions || {}) as any;
  async function toggle(r: any) { await api(`/automations/${r.id}`, { method: "PUT", json: { ...r, enabled: !r.enabled } }); a.reload(); }
  async function save() {
    try {
      const body = { name: form.name, trigger: form.trigger, action: form.action, conditions: JSON.parse(form.conditions || "{}"), params: JSON.parse(form.params || "{}"), enabled: form.enabled };
      if (form.id) await api(`/automations/${form.id}`, { method: "PUT", json: body }); else await api("/automations", { method: "POST", json: body });
      setForm(null); a.reload();
    } catch (e: any) { toast(e instanceof SyntaxError ? "JSON inválido em condições/parâmetros." : e.message, "critical"); }
  }
  async function del(r: any) { await api(`/automations/${r.id}`, { method: "DELETE" }); a.reload(); }
  return (
    <Card title="Regras de automação" actions={<Button size="sm" variant="primary" onClick={() => setForm({ name: "", trigger: triggers[0]?.[0], action: "notify", conditions: "{}", params: "{}", enabled: true })}>+ Regra</Button>}>
      <Table head={["Regra", "Quando", "Então", "Execuções", "Ativa", ""]} empty={!a.data?.rules?.length}>
        {(a.data?.rules || []).map((r: any) => (
          <tr key={r.id}><td className={td}>{r.name}</td><td className={td}>{a.data.triggers[r.trigger] || r.trigger}</td><td className={td}>{a.data.actions[r.action] || r.action}</td>
            <td className={td}>{r.run_count} {r.last_run_at && <span className="text-xs text-ink-3">· {dateTime(r.last_run_at)}</span>}</td>
            <td className={td}><button onClick={() => toggle(r)}>{r.enabled ? <Badge tone="good">Sim</Badge> : <Badge>Não</Badge>}</button></td>
            <td className={td}><div className="flex gap-1"><Button size="sm" variant="ghost" onClick={() => setForm({ ...r, conditions: JSON.stringify(r.conditions), params: JSON.stringify(r.params) })}>Editar</Button><Button size="sm" variant="ghost" onClick={() => del(r)}>Excluir</Button></div></td></tr>
        ))}
      </Table>
      <Modal open={!!form} onClose={() => setForm(null)} title="Regra de automação" footer={<><Button variant="ghost" onClick={() => setForm(null)}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
        {form && <div className="grid gap-4">
          <Field label="Nome"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="Quando"><Select value={form.trigger} onChange={(e) => setForm({ ...form, trigger: e.target.value })} options={triggers} /></Field>
          <Field label="Então"><Select value={form.action} onChange={(e) => setForm({ ...form, action: e.target.value })} options={actions} /></Field>
          <Field label="Condições (JSON)" hint='Ex.: {"level": "critical"}'><Input value={form.conditions} onChange={(e) => setForm({ ...form, conditions: e.target.value })} /></Field>
          <Field label="Parâmetros (JSON)" hint='Ex.: {"severity": "alert"}'><Input value={form.params} onChange={(e) => setForm({ ...form, params: e.target.value })} /></Field>
        </div>}
      </Modal>
    </Card>
  );
}

function Prefs() {
  const p = useApi<any[]>("/notifications/preferences");
  async function update(row: any, channels: string[], enabled: boolean) { await api("/notifications/preferences", { method: "PUT", json: { event_type: row.event_type, channels, enabled } }); p.reload(); }
  return (
    <Card title="Como você quer ser avisado">
      <Table head={["Evento", "Ativo", ...CHANNELS.map((c) => c[1])]}>
        {(p.data || []).map((r) => (
          <tr key={r.event_type}><td className={td}>{r.label}</td>
            <td className={td}><input type="checkbox" checked={r.enabled} onChange={(e) => update(r, r.channels, e.target.checked)} aria-label={`Ativar ${r.label}`} /></td>
            {CHANNELS.map(([c]) => <td key={c} className={td}><input type="checkbox" checked={r.channels.includes(c)} aria-label={`${r.label} por ${c}`}
              onChange={(e) => update(r, e.target.checked ? [...r.channels, c] : r.channels.filter((x: string) => x !== c), r.enabled)} /></td>)}
          </tr>
        ))}
      </Table>
      <p className="mt-3 text-xs text-ink-3">Canais externos precisam estar configurados em Integrações. Sem configuração, a notificação fica só no sistema.</p>
    </Card>
  );
}

function Security() {
  const sessions = useApi<any[]>("/auth/sessions");
  const [f, setF] = useState({ current_password: "", new_password: "" });
  async function change() {
    try { await api("/auth/password", { method: "POST", json: f }); toast("Senha alterada. Outras sessões foram encerradas.", "good"); setF({ current_password: "", new_password: "" }); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Alterar senha">
        <div className="grid gap-3">
          <Field label="Senha atual"><Input type="password" autoComplete="current-password" value={f.current_password} onChange={(e) => setF({ ...f, current_password: e.target.value })} /></Field>
          <Field label="Nova senha"><Input type="password" autoComplete="new-password" value={f.new_password} onChange={(e) => setF({ ...f, new_password: e.target.value })} /></Field>
          <Button variant="primary" onClick={change}>Alterar</Button>
        </div>
      </Card>
      <Card title="Sessões ativas">
        <ul className="space-y-2 text-xs">{(sessions.data || []).map((s: any) => <li key={s.id} className="rounded-lg bg-bg p-2">{s.user_agent || "—"}<div className="text-ink-3">{s.ip} · criada {dateTime(s.created_at)}</div></li>)}</ul>
      </Card>
    </div>
  );
}

function Audit() {
  const [q, setQ] = useState("");
  const a = useApi<any[]>(`/audit?limit=300${q ? `&action=${encodeURIComponent(q)}` : ""}`);
  return (
    <Card title="Trilha de auditoria" actions={<Input placeholder="Filtrar ação" value={q} onChange={(e) => setQ(e.target.value)} className="!h-8 w-48" />}>
      <Table head={["Quando", "Usuário", "Ação", "Entidade", "Detalhes", "IP"]} empty={!a.data?.length}>
        {(a.data || []).map((r, i) => <tr key={i}><td className={td}>{dateTime(r.ts)}</td><td className={td}>{r.user || r.actor}</td><td className={td}>{r.action}</td><td className={td}>{r.entity || "—"}</td>
          <td className={`${td} max-w-80 truncate text-xs text-ink-2`}>{r.details ? JSON.stringify(r.details) : ""}</td><td className={td}>{r.ip || ""}</td></tr>)}
      </Table>
    </Card>
  );
}
