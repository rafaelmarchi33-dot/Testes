"use client";
import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { date, dateTime, localToIso, money, num } from "@/lib/format";
import { Badge, Button, Card, ErrorBox, Field, Input, Modal, PageHeader, Select, Table, Textarea, td, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

export default function OrdersPage() { return <Suspense><Orders /></Suspense>; }

function Orders() {
  const user = useUser();
  const sp = useSearchParams();
  const [status, setStatus] = useState("");
  const orders = useApi<any[]>(`/orders${status ? `?status=${status}` : ""}`);
  const flow = useApi<any[]>("/orders/flow");
  const products = useApi<any[]>(can(user, "products.view") ? "/products" : null);
  const [open, setOpen] = useState<string | null>(sp.get("id"));
  const [form, setForm] = useState(false);
  const manage = can(user, "orders.manage");
  return (
    <>
      <PageHeader title="Pedidos" subtitle="Do recebimento à entrega. Integração oficial com Mercado Livre prevista (API oficial, via Integrações)."
        actions={manage && <Button variant="primary" onClick={() => setForm(true)}>+ Novo pedido</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Select value={status} onChange={(e) => setStatus(e.target.value)} className="!h-9 w-56" options={[["", "Todos os status"], ...(flow.data || []).map((f) => [f.status, f.label] as [string, string])]} />
      </div>
      <ErrorBox error={orders.error} />
      <Card>
        <Table head={["Pedido", "Cliente", "Produto", "Qtd.", "Status", "Prazo", "Valor"]} empty={!orders.data?.length}>
          {(orders.data || []).map((o) => (
            <tr key={o.id} className="cursor-pointer hover:bg-surface-2" onClick={() => setOpen(o.id)}>
              <td className={`${td} font-medium`}>{o.code}</td><td className={td}>{o.customer}<div className="text-xs text-ink-3">{o.channel}</div></td>
              <td className={td}>{o.product_name || "—"}</td><td className={`${td} num`}>{o.units_done}/{o.quantity}</td>
              <td className={td}><Badge tone={o.status === "completed" ? "good" : o.status === "cancelled" ? "neutral" : "accent"}>{o.status_label}</Badge>{o.late && <span className="ml-1"><Badge tone="critical" icon="!">Atrasado</Badge></span>}</td>
              <td className={td}>{date(o.due_at)}</td><td className={`${td} num`}>{money(o.sale_price)}</td>
            </tr>
          ))}
        </Table>
      </Card>
      {open && <OrderDetail id={open} flow={flow.data || []} onClose={() => { setOpen(null); orders.reload(); }} />}
      {form && <OrderForm products={products.data || []} onClose={() => setForm(false)} onSaved={() => { setForm(false); orders.reload(); }} />}
    </>
  );
}

function OrderDetail({ id, flow, onClose }: { id: string; flow: any[]; onClose: () => void }) {
  const user = useUser();
  const o = useApi(`/orders/${id}`);
  async function setStatus(s: string) {
    try { await api(`/orders/${id}/status`, { method: "POST", json: { status: s } }); o.reload(); } catch (e: any) { toast(e.message, "critical"); }
  }
  async function batch() {
    try { const r = await api("/batches", { method: "POST", json: { order_id: id, product_id: o.data.product_id, quantity: o.data.quantity - o.data.units_done } }); toast(`Lote ${r.code} criado com ${r.jobs.length} trabalho(s) na fila.`, "good"); o.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  const d = o.data;
  const idx = flow.findIndex((f) => f.status === d?.status);
  return (
    <Modal open onClose={onClose} title={d ? `Pedido ${d.code}` : "Pedido"} wide>
      {!d ? null : (
        <div className="space-y-4 text-sm">
          <div className="grid gap-3 sm:grid-cols-3">
            <div><div className="text-xs text-ink-3">Cliente</div>{d.customer}</div>
            <div><div className="text-xs text-ink-3">Produto</div>{d.product_name || "—"} × {d.quantity}</div>
            <div><div className="text-xs text-ink-3">Prazo</div>{dateTime(d.due_at)}</div>
            <div><div className="text-xs text-ink-3">Valor de venda</div>{money(d.sale_price)}</div>
            {"actual_cost" in d && <div><div className="text-xs text-ink-3">Custo apurado</div>{money(d.actual_cost)} <Badge tone="warning">Estimado</Badge></div>}
            <div><div className="text-xs text-ink-3">Produzido</div>{num(d.units_done)} un.</div>
          </div>
          <div className="flex flex-wrap gap-1">
            {flow.filter((f) => f.status !== "cancelled").map((f, i) => (
              <button key={f.status} disabled={!can(user, "orders.manage")} onClick={() => setStatus(f.status)}
                className={`rounded-lg px-2.5 py-1 text-xs ${i <= idx ? "bg-accent/20 text-accent-2" : "bg-surface-3 text-ink-3"} ${f.status === d.status ? "ring-1 ring-accent" : ""}`}>{f.label}</button>
            ))}
            {can(user, "orders.manage") && <button onClick={() => setStatus("cancelled")} className="rounded-lg px-2.5 py-1 text-xs text-[#f3a0a1]">Cancelar pedido</button>}
          </div>
          {can(user, "production.manage") && d.product_id && <Button onClick={batch}>Gerar lote de produção e trabalhos</Button>}
          <div className="grid gap-4 sm:grid-cols-2">
            <div><div className="mb-1 text-xs font-medium text-ink-2">Trabalhos</div>{d.jobs.length ? d.jobs.map((j: any) => <div key={j.id} className="text-xs">{j.name} — {j.status}</div>) : <div className="text-xs text-ink-3">Nenhum.</div>}</div>
            <div><div className="mb-1 text-xs font-medium text-ink-2">Histórico de status</div>{d.log.map((l: any, i: number) => <div key={i} className="text-xs">{dateTime(l.ts)} — {flow.find((f) => f.status === l.status)?.label || l.status}</div>)}</div>
          </div>
          {d.notes && <p className="rounded-xl bg-bg p-3 text-xs">{d.notes}</p>}
        </div>
      )}
    </Modal>
  );
}

function OrderForm({ products, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ customer: "", channel: "direto", external_id: "", product_id: products[0]?.id || "", quantity: 1, material: "", color: "", due_at: "", priority: 3, sale_price: "", notes: "" });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  useEffect(() => { const p = products.find((x: any) => x.id === f.product_id); if (p && !f.sale_price) setF((x: any) => ({ ...x, sale_price: p.sale_price ? String(p.sale_price * x.quantity) : "" })); }, [f.product_id]); // eslint-disable-line
  async function save() {
    try {
      await api("/orders", { method: "POST", json: { ...f, product_id: f.product_id || null, external_id: f.external_id || null, quantity: Number(f.quantity), priority: Number(f.priority),
        sale_price: f.sale_price ? Number(f.sale_price) : null, due_at: localToIso(f.due_at), material: f.material || null, color: f.color || null } });
      onSaved();
    } catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title="Novo pedido" wide footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Cliente"><Input value={f.customer} onChange={set("customer")} /></Field>
        <Field label="Canal"><Select value={f.channel} onChange={set("channel")} options={[["direto", "Venda direta"], ["mercado_livre", "Mercado Livre"], ["shopee", "Shopee"], ["site", "Site"], ["outro", "Outro"]]} /></Field>
        <Field label="Nº no canal (opcional)"><Input value={f.external_id} onChange={set("external_id")} /></Field>
        <Field label="Produto"><Select value={f.product_id} onChange={set("product_id")} options={[["", "—"], ...products.map((p: any) => [p.id, p.name])]} /></Field>
        <Field label="Quantidade"><Input type="number" min={1} value={f.quantity} onChange={set("quantity")} /></Field>
        <Field label="Valor total de venda (R$)"><Input type="number" step="0.01" value={f.sale_price} onChange={set("sale_price")} /></Field>
        <Field label="Material"><Input value={f.material} onChange={set("material")} /></Field>
        <Field label="Cor"><Input value={f.color} onChange={set("color")} /></Field>
        <Field label="Prazo"><Input type="datetime-local" value={f.due_at} onChange={set("due_at")} /></Field>
        <Field label="Prioridade (1 a 5)"><Input type="number" min={1} max={5} value={f.priority} onChange={set("priority")} /></Field>
        <Field label="Observações" className="sm:col-span-2"><Textarea value={f.notes} onChange={set("notes")} /></Field>
      </div>
    </Modal>
  );
}
