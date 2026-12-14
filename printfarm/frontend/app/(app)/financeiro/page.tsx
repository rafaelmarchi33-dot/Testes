"use client";
import { useEffect, useState } from "react";
import { api, can } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { date, duration, grams, localToIso, money, num } from "@/lib/format";
import { HBars } from "@/components/charts";
import { BasisTag, Button, Card, ErrorBox, Field, Input, Kpi, PageHeader, Select, Table, Tabs, td, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

const CAT: Record<string, string> = { filament: "Filamento", energy: "Energia", depreciation: "Depreciação", maintenance: "Manutenção", labor: "Mão de obra", packaging: "Embalagem", failure: "Perdas por falha", other: "Outros" };
const PARAMS: [string, string, string][] = [["kwh_price", "Preço do kWh (R$)", "0.01"], ["labor_hour_rate", "Mão de obra (R$/hora)", "0.01"], ["tax_pct", "Impostos sobre venda (%)", "0.1"],
  ["marketplace_fee_pct", "Taxa de marketplace padrão (%)", "0.1"], ["changeover_minutes", "Troca entre placas (min)", "1"], ["operating_hours_per_day", "Horas de operação por dia", "1"], ["failure_allowance_pct", "Margem para falhas (%)", "0.1"]];

export default function Finance() {
  const user = useUser();
  const [tab, setTab] = useState("summary");
  const [period, setPeriod] = useState("30d");
  const sum = useApi(`/finance/summary?period=${period}`);
  return (
    <>
      <PageHeader title="Financeiro" subtitle="Faturamento, margem de contribuição e lucro líquido apresentados separadamente."
        actions={<Select value={period} onChange={(e) => setPeriod(e.target.value)} className="!h-9 w-36" options={[["7d", "7 dias"], ["30d", "30 dias"], ["90d", "90 dias"], ["365d", "12 meses"]]} />} />
      <Tabs value={tab} onChange={setTab} tabs={[["summary", "Resultado"], ["sim", "Simulador"], ["expenses", "Despesas"], ["params", "Parâmetros de custo"]]} />
      {tab === "summary" && <Summary s={sum.data} error={sum.error} />}
      {tab === "sim" && <Simulator />}
      {tab === "expenses" && <Expenses manage={can(user, "finance.manage")} />}
      {tab === "params" && <Params manage={can(user, "finance.manage")} />}
    </>
  );
}

function Summary({ s, error }: any) {
  if (error) return <ErrorBox error={error} />;
  if (!s) return null;
  return (
    <>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Faturamento" value={money(s.revenue)} sub="pedidos concluídos" basis="real" />
        <Kpi label="Custos variáveis" value={money(s.variable_costs)} sub={`inclui impostos ${money(s.taxes_estimated)}`} basis="estimated" />
        <Kpi label="Margem de contribuição" value={money(s.contribution_margin)} basis="estimated" />
        <Kpi label="Custos de capacidade" value={money(s.capacity_costs)} sub="depreciação, manutenção, mão de obra" basis="estimated" />
        <Kpi label="Despesas operacionais" value={money(s.operating_expenses)} basis="real" />
        <Kpi label="Lucro líquido" value={money(s.net_profit)} basis="estimated" />
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2">
        <Card title="Custos por categoria"><HBars data={Object.entries(s.costs_by_category).map(([k, v]: any) => ({ label: CAT[k] || k, value: v }))} format={money} /></Card>
        <Card title="Custo por impressora"><HBars data={s.cost_by_printer.map((x: any) => ({ label: x.printer, value: x.cost }))} format={money} /></Card>
        <Card title="Lucratividade por produto" className="lg:col-span-2">
          <Table head={["Produto", "Unidades", "Faturamento", "Custo apurado", "Resultado"]} empty={!s.by_product.length}>
            {s.by_product.map((p: any) => <tr key={p.product}><td className={td}>{p.product}</td><td className={`${td} num`}>{p.units}</td><td className={`${td} num`}>{money(p.revenue)}</td><td className={`${td} num`}>{money(p.cost)}</td><td className={`${td} num`}>{money(p.margin)}</td></tr>)}
          </Table>
        </Card>
      </div>
      <p className="mt-3 text-xs text-ink-3">Faturamento: {s.basis.revenue}. Custos: estimados pelos parâmetros. Despesas: {s.basis.expenses}.</p>
    </>
  );
}

function Simulator() {
  const products = useApi<any[]>("/products");
  const [f, setF] = useState({ product_id: "", quantity: 100, deadline: "" });
  const [r, setR] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (!f.product_id && products.data?.[0]) setF((x) => ({ ...x, product_id: products.data![0].id })); }, [products.data, f.product_id]);
  async function run() {
    try { setErr(null); setR(await api("/finance/simulate", { method: "POST", json: { product_id: f.product_id, quantity: Number(f.quantity), deadline: localToIso(f.deadline) } })); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card title="Simular produção">
        <div className="space-y-3">
          <Field label="Produto"><Select value={f.product_id} onChange={(e) => setF({ ...f, product_id: e.target.value })} options={(products.data || []).map((p) => [p.id, p.name] as [string, string])} /></Field>
          <Field label="Unidades"><Input type="number" min={1} value={f.quantity} onChange={(e) => setF({ ...f, quantity: Number(e.target.value) })} /></Field>
          <Field label="Prazo (opcional)"><Input type="datetime-local" value={f.deadline} onChange={(e) => setF({ ...f, deadline: e.target.value })} /></Field>
          <Button variant="primary" className="w-full" onClick={run} disabled={!f.product_id}>Calcular</Button>
        </div>
      </Card>
      <Card title={<span className="flex items-center gap-2">Resultado <BasisTag basis="estimated" /></span>} className="lg:col-span-2">
        <ErrorBox error={err} />
        {!r ? <p className="text-sm text-ink-3">Informe produto e quantidade.</p> : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="Placas" value={num(r.plates)} sub={`${r.units_per_plate} un./placa · +${r.failure_allowance_pct}% falhas`} />
              <Kpi label="Horas-máquina" value={num(r.machine_hours, 1)} />
              <Kpi label="Material" value={grams(r.material_grams)} sub={r.material_type} />
              <Kpi label="Prazo de produção" value={r.makespan_hours != null ? duration(r.makespan_hours * 3600) : "—"} sub={r.printers_used ? `${r.printers_used} impressora(s) · entrega ${date(r.estimated_delivery)}` : undefined} />
              <Kpi label="Custo total" value={money(r.estimated_cost_total)} />
              <Kpi label="Faturamento" value={money(r.revenue)} />
              <Kpi label="Margem de contribuição" value={money(r.contribution_margin_total)} />
              <Kpi label="Lucro líquido" value={money(r.net_profit_total)} />
            </div>
            {r.printers_needed_for_deadline !== undefined && <p className="text-sm">Impressoras necessárias para cumprir o prazo: <b>{r.printers_needed_for_deadline ?? "inviável"}</b></p>}
            <p className="text-xs text-ink-3">Compatíveis: {r.compatible_printers.map((p: any) => p.name).join(", ") || "nenhuma"}.</p>
            {r.warnings.map((w: string) => <p key={w} className="text-xs text-warning">⚠ {w}</p>)}
          </div>
        )}
      </Card>
    </div>
  );
}

function Expenses({ manage }: { manage: boolean }) {
  const ex = useApi<any[]>("/finance/expenses");
  const [f, setF] = useState({ category: "aluguel", description: "", amount: "", date: new Date().toISOString().slice(0, 10), recurring: false });
  async function add() {
    try { await api("/finance/expenses", { method: "POST", json: { ...f, amount: Number(f.amount), date: new Date(f.date + "T12:00:00").toISOString() } }); setF({ ...f, description: "", amount: "" }); ex.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  async function del(id: string) { await api(`/finance/expenses/${id}`, { method: "DELETE" }); ex.reload(); }
  return (
    <Card title="Despesas operacionais">
      {manage && (
        <div className="mb-4 grid gap-2 sm:grid-cols-6">
          <Select value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })} options={[["aluguel", "Aluguel"], ["energia_fixa", "Energia (fixa)"], ["internet", "Internet"], ["salarios", "Salários"], ["software", "Software"], ["frete", "Frete"], ["outros", "Outros"]]} />
          <Input className="sm:col-span-2" placeholder="Descrição" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <Input type="number" step="0.01" placeholder="Valor" value={f.amount} onChange={(e) => setF({ ...f, amount: e.target.value })} />
          <Input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} />
          <Button variant="primary" onClick={add} disabled={!f.description || !f.amount}>Lançar</Button>
        </div>
      )}
      <Table head={["Data", "Categoria", "Descrição", "Valor", ""]} empty={!ex.data?.length}>
        {(ex.data || []).map((e) => <tr key={e.id}><td className={td}>{date(e.date)}</td><td className={td}>{e.category}</td><td className={td}>{e.description}</td><td className={`${td} num`}>{money(e.amount)}</td>
          <td className={td}>{manage && <Button size="sm" variant="ghost" onClick={() => del(e.id)}>Excluir</Button>}</td></tr>)}
      </Table>
    </Card>
  );
}

function Params({ manage }: { manage: boolean }) {
  const p = useApi("/finance/params");
  const [f, setF] = useState<Record<string, any>>({});
  useEffect(() => { if (p.data) setF(p.data.params); }, [p.data]);
  async function save() {
    try { await api("/finance/params", { method: "PUT", json: Object.fromEntries(PARAMS.map(([k]) => [k, Number(f[k])])) }); toast("Parâmetros salvos.", "good"); p.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  return (
    <Card title="Parâmetros de custo">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {PARAMS.map(([k, l, step]) => <Field key={k} label={l}><Input type="number" step={step} disabled={!manage} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>)}
      </div>
      <p className="mt-3 text-xs text-ink-3">Consumo elétrico, valor de compra e vida útil de cada máquina são definidos no cadastro da impressora. Custo do filamento vem do preço das bobinas cadastradas.</p>
      {manage && <Button variant="primary" className="mt-4" onClick={save}>Salvar</Button>}
    </Card>
  );
}
