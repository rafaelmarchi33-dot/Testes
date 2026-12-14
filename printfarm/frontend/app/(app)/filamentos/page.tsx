"use client";
import { useState } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { date, grams, money, num } from "@/lib/format";
import { Badge, Button, Card, ErrorBox, Field, Input, Kpi, Modal, PageHeader, Progress, Select, Table, Tabs, td, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

export default function Filaments() {
  const user = useUser();
  const [tab, setTab] = useState("stock");
  const stock = useApi("/stock");
  const mats = useApi("/materials");
  const spools = useApi<any[]>("/spools");
  const printers = useApi<any[]>("/printers");
  const [matForm, setMatForm] = useState(false);
  const [spoolForm, setSpoolForm] = useState(false);
  const [edit, setEdit] = useState<any>(null);
  const manage = can(user, "materials.manage");
  const reload = () => { stock.reload(); mats.reload(); spools.reload(); };
  return (
    <>
      <PageHeader title="Filamentos" subtitle="Bobinas, consumo por impressão e previsão de reposição."
        actions={manage && <><Button onClick={() => setMatForm(true)}>+ Material</Button><Button variant="primary" onClick={() => setSpoolForm(true)}>+ Bobinas</Button></>} />
      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi label="Valor em estoque" value={money(stock.data?.stock_value)} basis="estimated" />
        <Kpi label="Bobinas ativas" value={num((spools.data || []).filter((s) => s.status !== "empty").length)} basis="real" />
        <Kpi label="Materiais abaixo do mínimo" value={num((stock.data?.items || []).filter((i: any) => i.available_grams < i.low_stock_grams).length)} basis="real" />
        <Kpi label="Consumo 30 dias" value={grams((stock.data?.items || []).reduce((s: number, i: any) => s + (i.consumption_30d_grams || 0), 0))} basis="estimated" />
      </div>
      <Tabs value={tab} onChange={setTab} tabs={[["stock", "Estoque por material"], ["spools", "Bobinas"], ["materials", "Materiais"]]} />
      <ErrorBox error={stock.error || spools.error} />
      {tab === "stock" && (
        <Card>
          <Table head={["Material", "Cor", "Marca", "Disponível", "Reservado", "Bobinas", "Consumo 30d", "Dura (dias)", "Repor até"]} empty={!stock.data?.items?.length}>
            {(stock.data?.items || []).map((i: any) => (
              <tr key={i.material_id}><td className={td}>{i.type}</td><td className={td}>{i.color}</td><td className={td}>{i.brand}</td>
                <td className={`${td} num`}>{grams(i.available_grams)} {i.available_grams < i.low_stock_grams && <Badge tone="warning" icon="▲">Baixo</Badge>}</td>
                <td className={`${td} num`}>{grams(i.reserved_grams)}</td><td className={`${td} num`}>{i.spools}</td><td className={`${td} num`}>{grams(i.consumption_30d_grams)}</td>
                <td className={`${td} num`}>{i.days_of_stock ?? "—"}</td><td className={td}>{date(i.reorder_by)}</td></tr>
            ))}
          </Table>
          <p className="mt-3 text-xs text-ink-3">Base: {stock.data?.basis}.</p>
        </Card>
      )}
      {tab === "spools" && (
        <Card>
          <Table head={["Código", "Material", "Restante", "Custo/g", "Impressora", "Fornecedor / lote", "Status", ""]} empty={!spools.data?.length}>
            {(spools.data || []).map((s) => (
              <tr key={s.id}><td className={`${td} num`}>{s.code || s.id.slice(0, 6)}</td><td className={td}>{s.material.type} {s.material.color} <span className="text-xs text-ink-3">{s.material.brand}</span></td>
                <td className={td}><div className="flex items-center gap-2"><div className="w-20"><Progress value={s.remaining_pct} /></div><span className="num text-xs">{grams(s.remaining_grams)}</span></div></td>
                <td className={`${td} num`}>{money(s.cost_per_gram)}</td><td className={td}>{s.printer_name || "—"}{s.ams_slot && ` · slot ${s.ams_slot}`}</td>
                <td className={td}>{s.supplier || "—"} {s.lot && `· ${s.lot}`}</td><td className={td}>{s.status}</td>
                <td className={td}>{manage && <Button size="sm" variant="ghost" onClick={() => setEdit(s)}>Editar</Button>}</td></tr>
            ))}
          </Table>
        </Card>
      )}
      {tab === "materials" && (
        <Card>
          <Table head={["Tipo", "Marca", "Cor", "Diâmetro", "Estoque mínimo"]} empty={!mats.data?.materials?.length}>
            {(mats.data?.materials || []).map((m: any) => <tr key={m.id}><td className={td}>{m.type}</td><td className={td}>{m.brand}</td>
              <td className={td}><span className="mr-2 inline-block h-3 w-3 rounded-full align-middle ring-1 ring-white/20" style={{ background: m.color_hex || "transparent" }} />{m.color}</td><td className={td}>{m.diameter_mm} mm</td><td className={`${td} num`}>{grams(m.low_stock_grams)}</td></tr>)}
          </Table>
        </Card>
      )}
      {matForm && <MaterialForm types={mats.data?.types || []} onClose={() => setMatForm(false)} onSaved={() => { setMatForm(false); reload(); }} />}
      {spoolForm && <SpoolForm materials={mats.data?.materials || []} onClose={() => setSpoolForm(false)} onSaved={() => { setSpoolForm(false); reload(); }} />}
      {edit && <SpoolEdit spool={edit} printers={printers.data || []} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); reload(); }} />}
    </>
  );
}

function MaterialForm({ types, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ type: "PLA", brand: "", color: "", color_hex: "#ffffff", diameter_mm: 1.75, low_stock_grams: 1000 });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save() { try { await api("/materials", { method: "POST", json: { ...f, diameter_mm: Number(f.diameter_mm), low_stock_grams: Number(f.low_stock_grams) } }); onSaved(); } catch (e: any) { setErr(e.message); } }
  return (
    <Modal open onClose={onClose} title="Novo material" footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Tipo"><Select value={f.type} onChange={set("type")} options={types} /></Field>
        <Field label="Marca"><Input value={f.brand} onChange={set("brand")} /></Field>
        <Field label="Cor"><Input value={f.color} onChange={set("color")} /></Field>
        <Field label="Cor (amostra)"><Input type="color" value={f.color_hex} onChange={set("color_hex")} className="!p-1" /></Field>
        <Field label="Diâmetro (mm)"><Input type="number" step="0.01" value={f.diameter_mm} onChange={set("diameter_mm")} /></Field>
        <Field label="Estoque mínimo (g)"><Input type="number" value={f.low_stock_grams} onChange={set("low_stock_grams")} /></Field>
      </div>
    </Modal>
  );
}

function SpoolForm({ materials, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ material_id: materials[0]?.id || "", quantity: 1, initial_grams: 1000, price: "", supplier: "", lot: "", purchased_at: "" });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save() {
    try { await api("/spools", { method: "POST", json: { ...f, quantity: Number(f.quantity), initial_grams: Number(f.initial_grams), price: Number(f.price), supplier: f.supplier || null, lot: f.lot || null, purchased_at: f.purchased_at ? new Date(f.purchased_at).toISOString() : null } }); toast("Bobinas cadastradas.", "good"); onSaved(); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title="Cadastrar bobinas" footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save} disabled={!f.material_id || !f.price}>Salvar</Button></>}>
      <ErrorBox error={err} />
      {materials.length === 0 ? <p className="text-sm text-ink-2">Cadastre um material primeiro.</p> : (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Material" className="sm:col-span-2"><Select value={f.material_id} onChange={set("material_id")} options={materials.map((m: any) => [m.id, `${m.type} ${m.color} — ${m.brand}`])} /></Field>
          <Field label="Quantidade de bobinas"><Input type="number" min={1} value={f.quantity} onChange={set("quantity")} /></Field>
          <Field label="Peso líquido (g)"><Input type="number" value={f.initial_grams} onChange={set("initial_grams")} /></Field>
          <Field label="Preço por bobina (R$)"><Input type="number" step="0.01" value={f.price} onChange={set("price")} /></Field>
          <Field label="Data da compra"><Input type="date" value={f.purchased_at} onChange={set("purchased_at")} /></Field>
          <Field label="Fornecedor"><Input value={f.supplier} onChange={set("supplier")} /></Field>
          <Field label="Lote"><Input value={f.lot} onChange={set("lot")} /></Field>
        </div>
      )}
    </Modal>
  );
}

function SpoolEdit({ spool, printers, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ remaining_grams: spool.remaining_grams, printer_id: spool.printer_id || "", ams_slot: spool.ams_slot || "", status: spool.status });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save() {
    try { await api(`/spools/${spool.id}`, { method: "PATCH", json: { remaining_grams: Number(f.remaining_grams), printer_id: f.printer_id || "", ams_slot: f.ams_slot || null, ...(f.status !== spool.status ? { status: f.status } : {}) } }); onSaved(); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title={`Bobina ${spool.code || ""}`} footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4">
        <Field label="Restante (g)" hint="Ajuste após pesagem: a diferença é registrada como ajuste de estoque."><Input type="number" value={f.remaining_grams} onChange={set("remaining_grams")} /></Field>
        <Field label="Carregada na impressora"><Select value={f.printer_id} onChange={set("printer_id")} options={[["", "— em estoque —"], ...printers.map((p: any) => [p.id, p.name])]} /></Field>
        <Field label="Slot AMS (opcional)"><Input value={f.ams_slot} onChange={set("ams_slot")} /></Field>
        <Field label="Status"><Select value={f.status} onChange={set("status")} options={[["stock", "Em estoque"], ["loaded", "Carregada"], ["empty", "Vazia"], ["discarded", "Descartada"]]} /></Field>
      </div>
    </Modal>
  );
}
