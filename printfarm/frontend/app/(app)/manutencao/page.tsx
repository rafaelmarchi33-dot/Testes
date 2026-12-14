"use client";
import { useState } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { dateTime, money, num } from "@/lib/format";
import { Badge, Button, Card, ErrorBox, Field, Input, Modal, PageHeader, Progress, Select, Table, Tabs, td, Textarea, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

const TASKS: [string, string][] = [["cleaning", "Limpeza"], ["lubrication", "Lubrificação"], ["nozzle", "Troca de bico"], ["belts", "Ajuste de correias"], ["calibration", "Calibração"], ["bed", "Mesa / placa"], ["firmware", "Firmware"], ["inspection", "Inspeção"], ["repair", "Reparo"], ["other", "Outro"]];
const TASK = Object.fromEntries(TASKS);

export default function Maintenance() {
  const user = useUser();
  const [tab, setTab] = useState("due");
  const due = useApi<any[]>("/maintenance/due");
  const recs = useApi<any[]>("/maintenance/records");
  const plans = useApi<any[]>("/maintenance/plans");
  const stats = useApi<any[]>("/maintenance/stats");
  const printers = useApi<any[]>("/printers");
  const [rec, setRec] = useState<any>(null);
  const manage = can(user, "maintenance.manage");
  const reload = () => { due.reload(); recs.reload(); stats.reload(); };
  return (
    <>
      <PageHeader title="Manutenção" subtitle="Planos por horas impressas, ciclos ou dias, calculados com o uso real informado pelas impressoras."
        actions={manage && <Button variant="primary" onClick={() => setRec({ printer_id: printers.data?.[0]?.id || "", task_type: "cleaning", description: "", cost: 0, parts: "", status: "done" })}>+ Registrar manutenção</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={[["due", "Agenda"], ["records", "Registros"], ["plans", "Planos"], ["stats", "Por máquina"]]} />
      <ErrorBox error={due.error} />
      {tab === "due" && (
        <Card>
          <Table head={["Impressora", "Plano", "Progresso", "Situação", ""]} empty={!due.data?.length}>
            {(due.data || []).map((d, i) => (
              <tr key={i}><td className={td}>{d.printer}</td><td className={td}>{d.plan}</td>
                <td className={td}><div className="flex items-center gap-2"><div className="w-28"><Progress value={Math.min(100, d.progress_pct)} /></div><span className="num text-xs">{num(d.progress_pct)}%</span></div></td>
                <td className={td}>{d.due ? <Badge tone="warning" icon="▲">Vencida: {d.reasons.join(", ")}</Badge> : <span className="text-xs text-ink-3">{num(d.hours_since, 1)} h · {d.cycles_since} ciclos · {d.days_since} dias</span>}</td>
                <td className={td}>{manage && <Button size="sm" onClick={() => setRec({ printer_id: d.printer_id, plan_id: d.plan_id, task_type: d.task_type, description: d.plan, cost: 0, parts: "", status: "done" })}>Registrar</Button>}</td></tr>
            ))}
          </Table>
        </Card>
      )}
      {tab === "records" && (
        <Card>
          <Table head={["Data", "Impressora", "Tipo", "Descrição", "Peças", "Custo", "Status", ""]} empty={!recs.data?.length}>
            {(recs.data || []).map((r) => <tr key={r.id}><td className={td}>{dateTime(r.performed_at || r.created_at)}</td><td className={td}>{r.printer}</td><td className={td}>{TASK[r.task_type] || r.task_type}</td>
              <td className={td}>{r.description}</td><td className={td}>{r.parts || "—"}</td><td className={`${td} num`}>{money(r.cost)}</td><td className={td}>{r.status === "done" ? <Badge tone="good">Feita</Badge> : <Badge tone="warning">Pendente</Badge>}</td>
              <td className={td}>{manage && r.status !== "done" && <Button size="sm" onClick={async () => { await api(`/maintenance/records/${r.id}/complete`, { method: "POST" }); reload(); }}>Concluir</Button>}</td></tr>)}
          </Table>
        </Card>
      )}
      {tab === "plans" && (
        <Card>
          <Table head={["Plano", "Aplica-se a", "Tipo", "A cada", "Ativo"]} empty={!plans.data?.length}>
            {(plans.data || []).map((p) => <tr key={p.id}><td className={td}>{p.name}<div className="text-xs text-ink-3">{p.instructions}</div></td><td className={td}>{[p.brand, p.model].filter(Boolean).join(" ") || "Todas"}</td>
              <td className={td}>{TASK[p.task_type] || p.task_type}</td><td className={td}>{[p.every_hours && `${p.every_hours} h`, p.every_cycles && `${p.every_cycles} ciclos`, p.every_days && `${p.every_days} dias`].filter(Boolean).join(" ou ")}</td>
              <td className={td}>{p.active ? "Sim" : "Não"}</td></tr>)}
          </Table>
        </Card>
      )}
      {tab === "stats" && (
        <Card>
          <Table head={["Impressora", "Horas", "Ciclos", "Manutenções", "Custo"]} empty={!stats.data?.length}>
            {(stats.data || []).map((s) => <tr key={s.printer_id}><td className={td}>{s.printer}</td><td className={`${td} num`}>{num(s.hours, 1)}</td><td className={`${td} num`}>{s.cycles}</td><td className={`${td} num`}>{s.records}</td><td className={`${td} num`}>{money(s.maintenance_cost)}</td></tr>)}
          </Table>
        </Card>
      )}
      {rec && <RecordForm initial={rec} printers={printers.data || []} onClose={() => setRec(null)} onSaved={() => { setRec(null); reload(); }} />}
    </>
  );
}

function RecordForm({ initial, printers, onClose, onSaved }: any) {
  const [f, setF] = useState<any>(initial);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save() {
    try { await api("/maintenance/records", { method: "POST", json: { ...f, cost: Number(f.cost) || 0, parts: f.parts || null, plan_id: f.plan_id || null } }); toast("Manutenção registrada.", "good"); onSaved(); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title="Registrar manutenção" footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Impressora"><Select value={f.printer_id} onChange={set("printer_id")} options={printers.map((p: any) => [p.id, p.name])} /></Field>
        <Field label="Tipo"><Select value={f.task_type} onChange={set("task_type")} options={TASKS} /></Field>
        <Field label="Descrição" className="sm:col-span-2"><Textarea value={f.description} onChange={set("description")} /></Field>
        <Field label="Peças trocadas"><Input value={f.parts} onChange={set("parts")} /></Field>
        <Field label="Custo (R$)"><Input type="number" step="0.01" value={f.cost} onChange={set("cost")} /></Field>
        <Field label="Status"><Select value={f.status} onChange={set("status")} options={[["done", "Realizada"], ["scheduled", "Agendada"]]} /></Field>
      </div>
    </Modal>
  );
}
