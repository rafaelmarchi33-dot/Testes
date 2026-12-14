"use client";
import { useState } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { date, dateTime } from "@/lib/format";
import { Badge, Button, Card, ErrorBox, Field, Input, Modal, PageHeader, Select, Table, td, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

const UNIT: Record<string, string> = { pending: "Pendente", printed: "Impressa", approved: "Aprovada", rejected: "Reprovada", packed: "Embalada", shipped: "Enviada" };

export default function Production() {
  const user = useUser();
  const batches = useApi<any[]>("/batches");
  const products = useApi<any[]>(can(user, "products.view") ? "/products" : null);
  const [units, setUnits] = useState<any>(null);
  const [form, setForm] = useState(false);
  const [serial, setSerial] = useState("");
  const [trace, setTrace] = useState<any>(null);
  async function openUnits(b: any) { setUnits({ b, list: await api(`/batches/${b.id}/units`) }); }
  async function setUnit(u: any, status: string) { await api(`/units/${u.id}`, { method: "PATCH", json: { status } }); openUnits(units.b); batches.reload(); }
  async function doTrace() { try { setTrace(await api(`/trace/${encodeURIComponent(serial.trim())}`)); } catch (e: any) { toast(e.message, "critical"); } }
  return (
    <>
      <PageHeader title="Produção" subtitle="Lotes, unidades e rastreabilidade (unidade → lote → pedido → impressora → bobina)."
        actions={can(user, "production.manage") && <Button variant="primary" onClick={() => setForm(true)}>+ Novo lote</Button>} />
      <Card title="Rastrear unidade" className="mb-4">
        <div className="flex gap-2"><Input placeholder="Número de série da unidade (ex.: L2412-0001-003)" value={serial} onChange={(e) => setSerial(e.target.value)} onKeyDown={(e) => e.key === "Enter" && doTrace()} /><Button onClick={doTrace}>Rastrear</Button></div>
        {trace && <pre className="mt-3 overflow-x-auto rounded-xl bg-bg p-3 text-xs">{JSON.stringify(trace, null, 2)}</pre>}
      </Card>
      <ErrorBox error={batches.error} />
      <Card title="Lotes">
        <Table head={["Lote", "Produto", "Quantidade", "Unidades", "Status", "Criado", ""]} empty={!batches.data?.length}>
          {(batches.data || []).map((b) => (
            <tr key={b.id}><td className={`${td} font-medium`}>{b.code}</td><td className={td}>{b.product || "—"}</td><td className={`${td} num`}>{b.quantity}</td>
              <td className={td}><div className="flex flex-wrap gap-1">{Object.entries(b.units).map(([s, n]: any) => <Badge key={s} tone={s === "rejected" ? "critical" : s === "pending" ? "neutral" : "good"}>{UNIT[s] || s}: {n}</Badge>)}</div></td>
              <td className={td}>{b.status}</td><td className={td}>{date(b.created_at)}</td><td className={td}><Button size="sm" onClick={() => openUnits(b)}>Unidades</Button></td></tr>
          ))}
        </Table>
      </Card>
      <Modal open={!!units} onClose={() => setUnits(null)} title={`Unidades — ${units?.b?.code || ""}`} wide>
        {units && <Table head={["Série", "Status", "Impressa em", ""]}>
          {units.list.map((u: any) => <tr key={u.id}><td className={`${td} num`}>{u.serial}</td><td className={td}>{UNIT[u.status] || u.status}</td><td className={td}>{dateTime(u.printed_at)}</td>
            <td className={td}>{can(user, "production.manage") && <Select className="!h-8 w-36" value={u.status} onChange={(e) => setUnit(u, e.target.value)} options={Object.entries(UNIT) as [string, string][]} />}</td></tr>)}
        </Table>}
      </Modal>
      {form && <BatchForm products={products.data || []} onClose={() => setForm(false)} onSaved={() => { setForm(false); batches.reload(); }} />}
    </>
  );
}

function BatchForm({ products, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ product_id: products[0]?.id || "", quantity: 10, priority: 3 });
  const [err, setErr] = useState<string | null>(null);
  async function save() {
    try { const r = await api("/batches", { method: "POST", json: { product_id: f.product_id, quantity: Number(f.quantity), priority: Number(f.priority) } }); toast(`Lote ${r.code}: ${r.jobs.length} trabalho(s) na fila.`, "good"); onSaved(); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title="Novo lote de produção" footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Criar lote</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4">
        <Field label="Produto"><Select value={f.product_id} onChange={(e) => setF({ ...f, product_id: e.target.value })} options={products.map((p: any) => [p.id, p.name])} /></Field>
        <Field label="Unidades" hint="Gera os trabalhos de impressão (placas) conforme unidades por placa do produto."><Input type="number" min={1} value={f.quantity} onChange={(e) => setF({ ...f, quantity: e.target.value })} /></Field>
        <Field label="Prioridade (1 a 5)"><Input type="number" min={1} max={5} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}
