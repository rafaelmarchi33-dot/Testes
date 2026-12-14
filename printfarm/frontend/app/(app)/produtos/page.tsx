"use client";
import { useState } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { grams, money, num, pct } from "@/lib/format";
import { Badge, Button, Card, ErrorBox, Field, Input, Modal, PageHeader, Select, Table, td, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

const COST_PT: Record<string, string> = { filament: "Filamento", energy: "Energia", depreciation: "Depreciação", maintenance: "Manutenção", labor: "Mão de obra", packaging: "Embalagem", other: "Outros", marketplace_fee: "Taxa marketplace", taxes: "Impostos" };

export default function Products() {
  const user = useUser();
  const products = useApi<any[]>("/products");
  const files = useApi<any[]>(can(user, "queue.view") ? "/files" : null);
  const [edit, setEdit] = useState<any>(null);
  const [eco, setEco] = useState<any>(null);
  async function showEco(p: any) { try { setEco({ p, ...(await api(`/products/${p.id}/economics`)) }); } catch (e: any) { toast(e.message, "critical"); } }
  return (
    <>
      <PageHeader title="Produtos" subtitle="Catálogo com arquivos, tempo, material e preço. Custos calculados pelos parâmetros financeiros."
        actions={can(user, "products.manage") && <Button variant="primary" onClick={() => setEdit({})}>+ Novo produto</Button>} />
      <ErrorBox error={products.error} />
      <Card>
        <Table head={["Produto", "SKU", "Material", "g/un.", "min/placa", "un./placa", "Preço", ""]} empty={!products.data?.length}>
          {(products.data || []).map((p) => (
            <tr key={p.id}><td className={`${td} font-medium`}>{p.name}{!p.active && <Badge>inativo</Badge>}</td><td className={td}>{p.sku || "—"}</td><td className={td}>{p.material_type || "—"} {p.color || ""}</td>
              <td className={`${td} num`}>{num(p.grams_per_unit, 1)}</td><td className={`${td} num`}>{num(p.print_minutes_per_plate)}</td><td className={`${td} num`}>{p.units_per_plate}</td><td className={`${td} num`}>{money(p.sale_price)}</td>
              <td className={td}><div className="flex gap-1">{can(user, "finance.view") && <Button size="sm" onClick={() => showEco(p)}>Custos</Button>}{can(user, "products.manage") && <Button size="sm" variant="ghost" onClick={() => setEdit(p)}>Editar</Button>}</div></td></tr>
          ))}
        </Table>
      </Card>
      {edit && <ProductForm initial={edit} files={files.data || []} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); products.reload(); }} />}
      <Modal open={!!eco} onClose={() => setEco(null)} title={`Custo unitário — ${eco?.p?.name || ""}`}>
        {eco && (
          <div className="space-y-3 text-sm">
            <Table head={["Componente", "R$/unidade"]}>
              {Object.entries(eco.breakdown).map(([k, v]: any) => <tr key={k}><td className={td}>{COST_PT[k] || k}</td><td className={`${td} num`}>{money(v)}</td></tr>)}
            </Table>
            <div className="grid grid-cols-2 gap-2 rounded-xl bg-bg p-3">
              <span>Custo de produção</span><span className="num text-right">{money(eco.production_cost)}</span>
              <span>Custo variável total</span><span className="num text-right">{money(eco.variable_cost)}</span>
              <span>Preço de venda</span><span className="num text-right">{money(eco.sale_price)}</span>
              <span>Margem de contribuição</span><span className="num text-right">{money(eco.contribution_margin)} ({pct(eco.contribution_margin_pct)})</span>
              <span className="font-semibold">Lucro líquido estimado</span><span className="num text-right font-semibold">{money(eco.net_profit)} ({pct(eco.net_margin_pct)})</span>
            </div>
            <p className="text-xs text-ink-3">Filamento: {money(eco.cost_per_gram)}/g ({eco.cost_per_gram_basis}). Taxas de máquina: {eco.printer_used_for_rates || "padrão"}. <Badge tone="warning">Estimado</Badge></p>
            {eco.warnings?.map((w: string) => <p key={w} className="text-xs text-warning">⚠ {w}</p>)}
          </div>
        )}
      </Modal>
    </>
  );
}

function ProductForm({ initial, files, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ name: "", sku: "", file_id: "", material_type: "PLA", color: "", grams_per_unit: 0, print_minutes_per_plate: 0, units_per_plate: 1, labor_minutes_per_unit: 0, packaging_cost: 0, other_cost: 0, sale_price: 0, ...initial });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  async function save() {
    const nums = ["grams_per_unit", "print_minutes_per_plate", "units_per_plate", "labor_minutes_per_unit", "packaging_cost", "other_cost", "sale_price"];
    const body: any = { name: f.name, sku: f.sku || null, file_id: f.file_id || null, material_type: f.material_type || null, color: f.color || null };
    nums.forEach((k) => (body[k] = Number(f[k]) || 0));
    try { await api(initial.id ? `/products/${initial.id}` : "/products", { method: initial.id ? "PATCH" : "POST", json: body }); toast("Produto salvo.", "good"); onSaved(); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title={initial.id ? "Editar produto" : "Novo produto"} wide footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Nome" className="sm:col-span-2"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="SKU"><Input value={f.sku || ""} onChange={set("sku")} /></Field>
        <Field label="Arquivo de produção" hint="Tempo e gramas são preenchidos a partir do arquivo fatiado, se vazios." className="sm:col-span-3">
          <Select value={f.file_id || ""} onChange={set("file_id")} options={[["", "—"], ...files.map((x: any) => [x.id, `${x.filename} (${grams(x.meta?.grams)})`])]} />
        </Field>
        <Field label="Material"><Input value={f.material_type || ""} onChange={set("material_type")} /></Field>
        <Field label="Cor"><Input value={f.color || ""} onChange={set("color")} /></Field>
        <Field label="Gramas por unidade"><Input type="number" step="0.1" value={f.grams_per_unit} onChange={set("grams_per_unit")} /></Field>
        <Field label="Minutos por placa"><Input type="number" value={f.print_minutes_per_plate} onChange={set("print_minutes_per_plate")} /></Field>
        <Field label="Unidades por placa"><Input type="number" min={1} value={f.units_per_plate} onChange={set("units_per_plate")} /></Field>
        <Field label="Mão de obra (min/un.)"><Input type="number" value={f.labor_minutes_per_unit} onChange={set("labor_minutes_per_unit")} /></Field>
        <Field label="Embalagem (R$/un.)"><Input type="number" step="0.01" value={f.packaging_cost} onChange={set("packaging_cost")} /></Field>
        <Field label="Outros custos (R$/un.)"><Input type="number" step="0.01" value={f.other_cost} onChange={set("other_cost")} /></Field>
        <Field label="Preço de venda (R$)"><Input type="number" step="0.01" value={f.sale_price} onChange={set("sale_price")} /></Field>
      </div>
    </Modal>
  );
}
