"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Badge, Button, Card, Field, Input, Modal, PageHeader, toast } from "@/components/ui";

export default function Integrations() {
  const list = useApi<any[]>("/integrations");
  const [edit, setEdit] = useState<any>(null);
  async function test(p: string) { try { const r = await api(`/integrations/${p}/test`, { method: "POST" }); toast(`Teste: ${r.status}`, r.status === "sent" ? "good" : "neutral"); list.reload(); } catch (e: any) { toast(e.message, "critical"); } }
  return (
    <>
      <PageHeader title="Integrações" subtitle="Credenciais são armazenadas criptografadas (AES-256-GCM) e nunca são exibidas de volta." />
      <div className="grid gap-3 md:grid-cols-2">
        {(list.data || []).map((i) => (
          <Card key={i.provider} title={i.label} actions={<Badge tone={i.status === "configured" ? "good" : i.status === "error" ? "critical" : "neutral"}>{i.status === "configured" ? "Configurada" : i.status === "disabled" ? "Desativada" : i.status === "error" ? "Erro" : "Não configurada"}</Badge>}>
            <p className="text-sm text-ink-2">{i.help}</p>
            {i.last_error && <p className="mt-2 text-xs text-warning">Último erro: {i.last_error}</p>}
            {!i.readonly && <div className="mt-3 flex gap-2"><Button size="sm" onClick={() => setEdit(i)}>Configurar</Button>{i.enabled && i.provider !== "mercado_livre" && <Button size="sm" variant="ghost" onClick={() => test(i.provider)}>Enviar teste</Button>}</div>}
          </Card>
        ))}
      </div>
      {edit && <Edit i={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); list.reload(); }} />}
    </>
  );
}

function Edit({ i, onClose, onSaved }: any) {
  const [config, setConfig] = useState<Record<string, string>>(i.config || {});
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [enabled, setEnabled] = useState(i.enabled || !i.has_secrets);
  async function save() {
    try { await api(`/integrations/${i.provider}`, { method: "PUT", json: { enabled, config, secrets } }); toast("Integração salva.", "good"); onSaved(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  return (
    <Modal open onClose={onClose} title={i.label} footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <div className="grid gap-4">
        {FIELDS[i.provider]?.config.map((k) => <Field key={k} label={k}><Input value={config[k] || ""} onChange={(e) => setConfig({ ...config, [k]: e.target.value })} /></Field>)}
        {FIELDS[i.provider]?.secrets.map((k) => <Field key={k} label={`${k} (secreto)`} hint={i.has_secrets ? "Deixe em branco para manter o atual." : undefined}><Input type="password" autoComplete="off" value={secrets[k] || ""} onChange={(e) => setSecrets({ ...secrets, [k]: e.target.value })} /></Field>)}
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Ativa</label>
      </div>
    </Modal>
  );
}

const FIELDS: Record<string, { config: string[]; secrets: string[] }> = {
  telegram: { config: ["default_recipient"], secrets: ["bot_token"] },
  email: { config: ["host", "port", "user", "from", "default_recipient"], secrets: ["password"] },
  whatsapp: { config: ["phone_number_id", "default_recipient"], secrets: ["access_token"] },
  webhook: { config: ["url"], secrets: [] },
  mercado_livre: { config: ["client_id", "redirect_uri"], secrets: ["client_secret"] },
};
