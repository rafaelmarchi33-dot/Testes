"use client";
import { useRef, useState } from "react";
import { api, can } from "@/lib/api";
import { useApi, useRealtime } from "@/lib/hooks";
import { dateTime, duration, grams, localToIso, num } from "@/lib/format";
import { Badge, Button, Card, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, Table, Tabs, td, toast, useConfirm } from "@/components/ui";
import { useUser } from "@/components/Shell";

const JOB_STATUS: Record<string, [string, string]> = {
  draft: ["neutral", "Rascunho"], queued: ["accent", "Na fila"], assigned: ["accent", "Atribuído"], sending: ["warning", "Enviando"],
  printing: ["accent", "Imprimindo"], paused: ["warning", "Pausado"], completed: ["good", "Concluído"], failed: ["critical", "Falhou"], cancelled: ["neutral", "Cancelado"],
};
const PRIO: [string, string][] = [["1", "1 — máxima"], ["2", "2 — alta"], ["3", "3 — normal"], ["4", "4 — baixa"], ["5", "5 — mínima"]];

export default function Queue() {
  const user = useUser();
  const [tab, setTab] = useState("queue");
  const queue = useApi<any[]>("/queue");
  const jobs = useApi<any[]>("/jobs");
  const files = useApi<any[]>("/files");
  const products = useApi<any[]>(can(user, "products.view") ? "/products" : null);
  const [newJob, setNewJob] = useState(false);
  const [cand, setCand] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const { confirm, dialog } = useConfirm();
  const fileRef = useRef<HTMLInputElement>(null);
  useRealtime(() => { queue.reload(); jobs.reload(); }, ["printer", "command", "queue"]);
  const manage = can(user, "queue.manage");

  async function upload(fl: FileList | null) {
    if (!fl?.length) return;
    setBusy(true);
    try {
      for (const f of Array.from(fl)) {
        const fd = new FormData(); fd.append("file", f);
        const r = await api("/files", { method: "POST", body: fd });
        toast(`${r.filename}: ${r.sliced ? "fatiado" : "modelo (precisa fatiar)"}${r.meta?.printer_model ? ` · perfil ${r.meta.printer_model}` : ""}`, "good");
      }
      files.reload();
    } catch (e: any) { toast(e.message, "critical"); } finally { setBusy(false); if (fileRef.current) fileRef.current.value = ""; }
  }
  async function move(id: string, dir: -1 | 1) {
    const ids = (queue.data || []).map((x) => x.id);
    const i = ids.indexOf(id), j = i + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    await api("/queue/reorder", { method: "POST", json: { job_ids: ids } });
    queue.reload();
  }
  async function autoAssign() {
    try {
      const r = await api("/queue/auto-assign", { method: "POST" });
      toast(r.assignments.length ? `${r.assignments.length} trabalho(s) atribuído(s).` : "Nenhuma impressora livre e compatível no momento.", r.assignments.length ? "good" : "neutral");
      queue.reload();
    } catch (e: any) { toast(e.message, "critical"); }
  }
  async function openCandidates(j: any) { try { setCand(await api(`/jobs/${j.id}/candidates`)); } catch (e: any) { toast(e.message, "critical"); } }
  async function assign(jobId: string, printerId: string) {
    try { await api(`/queue/${jobId}/assign`, { method: "POST", json: { printer_id: printerId } }); toast("Atribuído.", "good"); setCand(null); queue.reload(); } catch (e: any) { toast(e.message, "critical"); }
  }
  async function dispatch(j: any, printerId?: string) {
    const pid = printerId || j.assigned_printer_id;
    if (!pid) return toast("Atribua uma impressora antes de enviar.", "critical");
    const pname = j.assigned_printer_name || cand?.printers?.find((p: any) => p.printer_id === pid)?.name;
    if (!(await confirm("Enviar e iniciar impressão", <>O arquivo <b>{j.file_name}</b> será transferido para <b>{pname}</b> e a impressão começará. Confirme que a mesa está limpa e o material correto está carregado ({j.material || "?"} {j.color || ""}).</>, { danger: true }))) return;
    try {
      const r = await api(`/jobs/${j.id}/dispatch`, { method: "POST", json: { printer_id: pid, confirm: true } });
      toast(r.command.status === "ok" ? "Impressão iniciada (confirmada pela impressora)." : `Falha: ${r.command.result?.error || r.command.status}`, r.command.status === "ok" ? "good" : "critical");
      setCand(null); queue.reload(); jobs.reload();
    } catch (e: any) { toast(e.message, "critical"); }
  }
  async function cancel(j: any) {
    if (!(await confirm("Cancelar trabalho", <>Remover <b>{j.name}</b> da fila?</>, { danger: true }))) return;
    try { await api(`/jobs/${j.id}`, { method: "DELETE" }); queue.reload(); jobs.reload(); } catch (e: any) { toast(e.message, "critical"); }
  }
  async function duplicate(j: any) { await api(`/jobs/${j.id}/duplicate`, { method: "POST" }); queue.reload(); jobs.reload(); }

  return (
    <>
      {dialog}
      <PageHeader title="Fila de impressão" subtitle="Nenhum arquivo é enviado sem validar arquivo, perfil, máquina e material."
        actions={manage && <>
          <input ref={fileRef} type="file" multiple accept=".stl,.3mf,.gcode,.bgcode,.gco" className="hidden" onChange={(e) => upload(e.target.files)} />
          <Button onClick={() => fileRef.current?.click()} loading={busy}>Enviar arquivos</Button>
          <Button onClick={autoAssign}>Distribuir automaticamente</Button>
          <Button variant="primary" onClick={() => setNewJob(true)}>+ Novo trabalho</Button>
        </>} />
      <Tabs value={tab} onChange={setTab} tabs={[["queue", `Fila (${queue.data?.length ?? 0})`], ["jobs", "Todos os trabalhos"], ["files", `Arquivos (${files.data?.length ?? 0})`]]} />
      <ErrorBox error={queue.error || jobs.error} />
      {tab === "queue" && (
        (queue.data || []).length === 0 ? <Empty title="Fila vazia">Envie arquivos fatiados e crie trabalhos.</Empty> : (
          <div className="space-y-2">
            {(queue.data || []).map((j, i) => (
              <div key={j.id} className="flex flex-col gap-3 rounded-2xl border border-line bg-surface p-3 md:flex-row md:items-center">
                {manage && <div className="flex gap-1 md:flex-col">
                  <button aria-label="Subir" className="rounded-lg px-2 text-ink-3 hover:bg-surface-2" onClick={() => move(j.id, -1)} disabled={i === 0}>▲</button>
                  <button aria-label="Descer" className="rounded-lg px-2 text-ink-3 hover:bg-surface-2" onClick={() => move(j.id, 1)} disabled={i === queue.data!.length - 1}>▼</button>
                </div>}
                <div className="num w-8 text-center text-sm text-ink-3">#{i + 1}</div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2"><span className="font-medium">{j.name}</span><Badge tone={JOB_STATUS[j.status]?.[0]}>{JOB_STATUS[j.status]?.[1]}</Badge><Badge>P{j.priority}</Badge></div>
                  <div className="mt-1 truncate text-xs text-ink-3">{j.file_name || "sem arquivo"} · {j.material || "?"} {j.color || ""} · {duration(j.estimated_seconds)} · {grams(j.estimated_grams)}{j.due_at && ` · prazo ${dateTime(j.due_at)}`}</div>
                  {j.validation?.errors?.length > 0 && <div className="mt-1 text-xs text-[#f3a0a1]">⚠ {j.validation.errors.join(" · ")}</div>}
                  {j.validation?.warnings?.length > 0 && <div className="mt-1 text-xs text-warning">{j.validation.warnings.join(" · ")}</div>}
                  {j.assigned_printer_name && <div className="mt-1 text-xs text-accent-2">→ {j.assigned_printer_name} ({j.assignment_mode === "auto" ? "automático" : "manual"}){j.assignment_reason && ` · ${j.assignment_reason}`}</div>}
                </div>
                {manage && <div className="flex flex-wrap gap-2">
                  <Button size="sm" onClick={() => openCandidates(j)}>Escolher máquina</Button>
                  {j.assigned_printer_id && can(user, "printers.control") && <Button size="sm" variant="primary" onClick={() => dispatch(j)}>Enviar</Button>}
                  <Button size="sm" variant="ghost" onClick={() => duplicate(j)}>Duplicar</Button>
                  <Button size="sm" variant="ghost" onClick={() => cancel(j)}>Remover</Button>
                </div>}
              </div>
            ))}
          </div>
        )
      )}
      {tab === "jobs" && (
        <Card>
          <Table head={["Trabalho", "Status", "Impressora", "Material", "Estimativa", "Criado"]} empty={!jobs.data?.length}>
            {(jobs.data || []).map((j) => <tr key={j.id}><td className={td}>{j.name}</td><td className={td}><Badge tone={JOB_STATUS[j.status]?.[0]}>{JOB_STATUS[j.status]?.[1]}</Badge></td>
              <td className={td}>{j.printer_name || "—"}</td><td className={td}>{j.material || "—"} {j.color || ""}</td><td className={`${td} num`}>{duration(j.estimated_seconds)} · {grams(j.estimated_grams)}</td><td className={td}>{dateTime(j.created_at)}</td></tr>)}
          </Table>
        </Card>
      )}
      {tab === "files" && (
        <Card>
          <Table head={["Arquivo", "Tipo", "Fatiado", "Perfil/máquina", "Tempo", "Filamento", "Enviado"]} empty={!files.data?.length}>
            {(files.data || []).map((f) => <tr key={f.id}><td className={`${td} max-w-64 truncate`}>{f.filename}</td><td className={td}>{f.kind}</td>
              <td className={td}>{f.sliced ? <Badge tone="good">Sim</Badge> : <Badge tone="warning">Não</Badge>}</td><td className={td}>{f.meta?.printer_model || "—"}</td>
              <td className={`${td} num`}>{duration(f.meta?.seconds)}</td><td className={`${td} num`}>{grams(f.meta?.grams)} {f.meta?.filament_type || ""}</td><td className={td}>{dateTime(f.created_at)}</td></tr>)}
          </Table>
          <p className="mt-3 text-xs text-ink-3">Arquivos não são intercambiáveis entre fabricantes: G-code de uma máquina Klipper não é enviado a uma Bambu Lab, e .gcode.3mf da Bambu só vai para o modelo para o qual foi fatiado.</p>
        </Card>
      )}
      {newJob && <JobForm files={files.data || []} products={products.data || []} onClose={() => setNewJob(false)} onSaved={() => { setNewJob(false); queue.reload(); jobs.reload(); }} />}
      <Modal open={!!cand} onClose={() => setCand(null)} title={`Máquinas para ${cand?.job?.name || ""}`} wide>
        {cand && <Table head={["Impressora", "Status", "Compatível", "Motivos", ""]}>
          {cand.printers.map((p: any) => (
            <tr key={p.printer_id}><td className={td}>{p.name}<div className="text-xs text-ink-3">{p.model}</div></td><td className={td}>{p.status}</td>
              <td className={td}>{p.available_now ? <Badge tone="good">Disponível</Badge> : p.compatible ? <Badge tone="warning">Compatível, ocupada</Badge> : <Badge tone="critical">Incompatível</Badge>}</td>
              <td className={`${td} text-xs text-ink-2`}>{[...(p.reasons || []), ...(p.compat_reasons || [])].filter((v: string, i: number, a: string[]) => a.indexOf(v) === i).join(" · ")}</td>
              <td className={td}><div className="flex gap-1">
                {p.compatible && <Button size="sm" onClick={() => assign(cand.job.id, p.printer_id)}>Atribuir</Button>}
                {p.available_now && p.commands_validated && can(user, "printers.control") && <Button size="sm" variant="primary" onClick={() => dispatch(cand.job, p.printer_id)}>Enviar agora</Button>}
              </div></td></tr>
          ))}
        </Table>}
      </Modal>
    </>
  );
}

function JobForm({ files, products, onClose, onSaved }: { files: any[]; products: any[]; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<any>({ name: "", file_id: files[0]?.id || "", product_id: "", quantity: 1, plate: 1, material: "", color: "", priority: "3", due_at: "", scheduled_for: "" });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save() {
    try {
      await api("/jobs", { method: "POST", json: { ...f, name: f.name || null, product_id: f.product_id || null, file_id: f.file_id || null,
        quantity: Number(f.quantity), plate: Number(f.plate), priority: Number(f.priority), material: f.material || null, color: f.color || null,
        due_at: localToIso(f.due_at), scheduled_for: localToIso(f.scheduled_for) } });
      toast("Trabalho(s) criado(s) e validado(s).", "good"); onSaved();
    } catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title="Novo trabalho de impressão" wide footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Criar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Arquivo fatiado"><Select value={f.file_id} onChange={set("file_id")} options={[["", "—"], ...files.map((x) => [x.id, `${x.filename}${x.sliced ? "" : " (não fatiado)"}`] as [string, string])]} /></Field>
        <Field label="Produto (opcional)"><Select value={f.product_id} onChange={set("product_id")} options={[["", "—"], ...products.map((x) => [x.id, x.name] as [string, string])]} /></Field>
        <Field label="Nome (opcional)"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Execuções (placas)" hint="Cada execução vira um trabalho distribuível."><Input type="number" min={1} value={f.quantity} onChange={set("quantity")} /></Field>
        <Field label="Placa do 3MF"><Input type="number" min={1} value={f.plate} onChange={set("plate")} /></Field>
        <Field label="Prioridade"><Select value={f.priority} onChange={set("priority")} options={PRIO} /></Field>
        <Field label="Material"><Input value={f.material} onChange={set("material")} placeholder="do arquivo, se vazio" /></Field>
        <Field label="Cor"><Input value={f.color} onChange={set("color")} /></Field>
        <Field label="Prazo"><Input type="datetime-local" value={f.due_at} onChange={set("due_at")} /></Field>
        <Field label="Agendar para"><Input type="datetime-local" value={f.scheduled_for} onChange={set("scheduled_for")} /></Field>
      </div>
    </Modal>
  );
}
