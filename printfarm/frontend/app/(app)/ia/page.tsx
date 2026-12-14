"use client";
import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, can } from "@/lib/api";
import { useApi, useRealtime } from "@/lib/hooks";
import { dateTime, pct } from "@/lib/format";
import { Badge, Button, Card, Empty, ErrorBox, LevelBadge, Modal, PageHeader, Select, Tabs, Textarea, toast, useConfirm } from "@/components/ui";
import { Markdown } from "@/components/Markdown";
import { useUser } from "@/components/Shell";

const SUGGESTIONS = ["Quais impressoras estão paradas?", "Quais impressões terminam nas próximas duas horas?", "Quanto filamento PLA foi consumido nesta semana?",
  "Quais máquinas tiveram mais problemas?", "Qual produto está gerando maior lucro?", "Quantas peças consigo produzir até sexta-feira?", "Quais pedidos estão atrasados?", "Como distribuir a fila atual?"];
const ACTION_PT: Record<string, string> = { pause_print: "Pausar impressão", resume_print: "Retomar impressão", cancel_print: "Cancelar impressão", dispatch_job: "Enviar trabalho" };

export default function AIPage() { return <Suspense><AI /></Suspense>; }

function AI() {
  const sp = useSearchParams();
  const [tab, setTab] = useState(sp.get("tab") || "chat");
  const status = useApi("/ai/status");
  return (
    <>
      <PageHeader title="M2M AI Factory" subtitle={status.data?.llm_enabled ? `Assistente conectado ao modelo ${status.data.model}. Respostas baseadas exclusivamente nos dados do sistema.` : "Modo local: perguntas operacionais respondidas pelas consultas internas, sem modelo de linguagem."} />
      {status.data?.note && <p className="mb-4 rounded-xl border border-line bg-surface p-3 text-xs text-ink-2">{status.data.note}</p>}
      <Tabs value={tab} onChange={setTab} tabs={[["chat", "Assistente"], ["actions", "Ações para aprovação"], ["alerts", "Alertas"]]} />
      {tab === "chat" && <Chat />}
      {tab === "actions" && <Actions />}
      {tab === "alerts" && <Alerts focus={sp.get("id")} />}
    </>
  );
}

function Chat() {
  const convs = useApi<any[]>("/ai/conversations");
  const [conv, setConv] = useState<string | null>(null);
  const [msgs, setMsgs] = useState<any[]>([]);
  const [pending, setPending] = useState<any[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs, busy]);
  async function open(id: string) { const c = await api(`/ai/conversations/${id}`); setConv(id); setMsgs(c.messages || []); setPending([]); }
  async function send(m?: string) {
    const message = (m ?? text).trim();
    if (!message || busy) return;
    setText(""); setBusy(true);
    setMsgs((x) => [...x, { role: "user", content: message, ts: new Date().toISOString() }]);
    try {
      const r = await api("/ai/chat", { method: "POST", json: { message, conversation_id: conv } });
      setConv(r.conversation_id); setMsgs((x) => [...x, r.reply]); setPending(r.pending_actions || []); convs.reload();
    } catch (e: any) { setMsgs((x) => [...x, { role: "assistant", content: `Erro: ${e.message}`, mode: "error" }]); } finally { setBusy(false); }
  }
  async function del(id: string) { await api(`/ai/conversations/${id}`, { method: "DELETE" }); if (id === conv) { setConv(null); setMsgs([]); } convs.reload(); }
  return (
    <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
      <Card title="Conversas" actions={<Button size="sm" variant="ghost" onClick={() => { setConv(null); setMsgs([]); setPending([]); }}>Nova</Button>} pad={false}>
        <ul className="max-h-[60vh] overflow-y-auto p-2">
          {(convs.data || []).map((c) => (
            <li key={c.id} className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 text-sm ${c.id === conv ? "bg-surface-3" : "hover:bg-surface-2"}`}>
              <button className="min-w-0 flex-1 truncate text-left" onClick={() => open(c.id)}>{c.title}</button>
              <button className="text-xs text-ink-3 opacity-0 group-hover:opacity-100" onClick={() => del(c.id)} aria-label="Excluir conversa">✕</button>
            </li>
          ))}
          {!convs.data?.length && <li className="p-3 text-xs text-ink-3">Nenhuma conversa.</li>}
        </ul>
      </Card>
      <Card pad={false} className="flex min-h-[60vh] flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {msgs.length === 0 && (
            <div className="flex flex-wrap gap-2">{SUGGESTIONS.map((s) => <button key={s} onClick={() => send(s)} className="rounded-full border border-line px-3 py-1.5 text-xs text-ink-2 hover:border-accent hover:text-ink">{s}</button>)}</div>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={m.role === "user" ? "flex justify-end" : ""}>
              <div className={m.role === "user" ? "max-w-[85%] rounded-2xl rounded-br-md bg-accent px-4 py-2 text-sm text-white" : "max-w-full rounded-2xl rounded-bl-md border border-line bg-surface-2 px-4 py-3"}>
                {m.role === "user" ? m.content : <Markdown text={m.content} />}
                {m.role !== "user" && m.tools?.length > 0 && <div className="mt-2 text-[11px] text-ink-3">Consultas: {m.tools.map((t: any) => t.name).join(", ")} {m.mode === "local" && "· modo local"}</div>}
              </div>
            </div>
          ))}
          {busy && <div className="text-xs text-ink-3">Consultando os dados…</div>}
          {pending.length > 0 && <p className="rounded-xl border border-accent/40 bg-accent/10 p-3 text-xs">A IA sugeriu {pending.length} ação(ões). Nada foi executado: revise na aba “Ações para aprovação”.</p>}
          <div ref={end} />
        </div>
        <form className="flex gap-2 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <Textarea rows={1} value={text} onChange={(e) => setText(e.target.value)} placeholder="Pergunte sobre a produção…" className="!min-h-10 resize-none"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
          <Button variant="primary" loading={busy}>Enviar</Button>
        </form>
      </Card>
    </div>
  );
}

function Actions() {
  const user = useUser();
  const [status, setStatus] = useState("pending");
  const acts = useApi<any[]>(`/ai/actions?status=${status}`);
  const { confirm, dialog } = useConfirm();
  useRealtime(() => acts.reload(), ["notification"]);
  async function decide(a: any, approve: boolean) {
    const critical = a.action === "cancel_print" || a.action === "dispatch_job";
    if (approve && !(await confirm(`Aprovar: ${ACTION_PT[a.action] || a.action}`, <>Executar em <b>{a.printer_name}</b>{a.job_name && <> o trabalho <b>{a.job_name}</b></>}? Motivo da IA: {a.rationale}</>, { danger: critical, word: critical ? "APROVAR" : undefined }))) return;
    try { const r = await api(`/ai/actions/${a.id}/decide`, { method: "POST", json: { approve, confirm: critical } }); toast(`Ação ${r.status}.`, r.status === "executed" || r.status === "rejected" ? "good" : "critical"); acts.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  return (
    <>
      {dialog}
      <div className="mb-3"><Select value={status} onChange={(e) => setStatus(e.target.value)} className="!h-9 w-48" options={[["pending", "Pendentes"], ["executed", "Executadas"], ["rejected", "Rejeitadas"], ["failed", "Falharam"], ["", "Todas"]]} /></div>
      {!acts.data?.length ? <Empty title="Nenhuma ação">A IA nunca executa comandos sozinha: ela sugere e uma pessoa autorizada aprova.</Empty> : (
        <div className="space-y-2">
          {acts.data.map((a) => (
            <Card key={a.id}>
              <div className="flex flex-col gap-3 md:flex-row md:items-center">
                <div className="flex-1">
                  <div className="flex flex-wrap items-center gap-2"><b>{ACTION_PT[a.action] || a.action}</b><span className="text-ink-2">{a.printer_name}</span>{a.job_name && <Badge>{a.job_name}</Badge>}<Badge tone={a.status === "pending" ? "warning" : a.status === "executed" ? "good" : "neutral"}>{a.status}</Badge></div>
                  <p className="mt-1 text-sm text-ink-2">{a.rationale}</p>
                  <p className="mt-1 text-xs text-ink-3">{dateTime(a.created_at)}{a.result?.error && ` · ${a.result.error}`}</p>
                </div>
                {a.status === "pending" && can(user, "ai.approve") && <div className="flex gap-2"><Button variant="ghost" onClick={() => decide(a, false)}>Rejeitar</Button><Button variant="primary" onClick={() => decide(a, true)}>Aprovar</Button></div>}
              </div>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}

function Alerts({ focus }: { focus: string | null }) {
  const [status, setStatus] = useState("open,acknowledged");
  const alerts = useApi<any[]>(`/alerts?status=${status}`);
  const [img, setImg] = useState<string | null>(null);
  useRealtime(() => alerts.reload(), ["alert"]);
  async function update(a: any, s: string, fp?: boolean) { await api(`/alerts/${a.id}`, { method: "PATCH", json: { status: s, false_positive: fp } }); alerts.reload(); }
  async function showImage(a: any) { try { setImg((await api(`/cameras/alert-image/${a.id}`)).url); } catch (e: any) { toast(e.message, "critical"); } }
  return (
    <>
      <div className="mb-3"><Select value={status} onChange={(e) => setStatus(e.target.value)} className="!h-9 w-48" options={[["open,acknowledged", "Abertos"], ["resolved,dismissed", "Encerrados"], ["", "Todos"]]} /></div>
      <ErrorBox error={alerts.error} />
      {!alerts.data?.length ? <Empty title="Nenhum alerta" /> : (
        <div className="space-y-2">
          {alerts.data.map((a) => (
            <Card key={a.id} className={a.id === focus ? "ring-1 ring-accent" : ""}>
              <div className="flex flex-wrap items-center gap-2"><LevelBadge level={a.level} /><b>{a.title}</b><span className="text-sm text-ink-2">{a.printer}</span>
                {a.confidence != null && <Badge>confiança {pct(a.confidence * 100)}</Badge>}<Badge>{a.source === "vision" ? "Visão computacional" : "Telemetria"}</Badge>
                <span className="ml-auto text-xs text-ink-3">{dateTime(a.created_at)}</span></div>
              <div className="mt-2 grid gap-2 text-sm md:grid-cols-3">
                <div><div className="text-xs text-ink-3">Evidência</div>{a.evidence?.description || a.evidence?.message || Object.entries(a.evidence || {}).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"}</div>
                <div><div className="text-xs text-ink-3">Causa provável</div>{a.probable_cause || "—"}</div>
                <div><div className="text-xs text-ink-3">Recomendação</div>{a.recommendation || "—"}</div>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {a.has_image && <Button size="sm" onClick={() => showImage(a)}>Ver imagem</Button>}
                {a.status === "open" && <Button size="sm" onClick={() => update(a, "acknowledged")}>Reconhecer</Button>}
                {!["resolved", "dismissed"].includes(a.status) && <Button size="sm" onClick={() => update(a, "resolved")}>Resolver</Button>}
                {!["resolved", "dismissed"].includes(a.status) && <Button size="sm" variant="ghost" onClick={() => update(a, "dismissed", true)}>Alarme falso</Button>}
              </div>
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!img} onClose={() => setImg(null)} title="Evidência" wide>{img && <img src={img} alt="Evidência do alerta" className="w-full rounded-xl" />}</Modal>
    </>
  );
}
