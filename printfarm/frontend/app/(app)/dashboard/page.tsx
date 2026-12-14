"use client";
import Link from "next/link";
import { useState } from "react";
import { useApi, useRealtime } from "@/lib/hooks";
import { can } from "@/lib/api";
import { grams, money, num, pct } from "@/lib/format";
import { BarChart, HBars, ShareBar } from "@/components/charts";
import { Card, Empty, ErrorBox, Kpi, PageHeader, Select, Input, StatusBadge, Progress } from "@/components/ui";
import { useUser } from "@/components/Shell";

const PERIODS: [string, string][] = [["today", "Hoje"], ["7d", "7 dias"], ["30d", "30 dias"], ["90d", "90 dias"], ["365d", "12 meses"], ["custom", "Personalizado"]];

export default function Dashboard() {
  const user = useUser();
  const [period, setPeriod] = useState("30d");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [printer, setPrinter] = useState("");
  const [material, setMaterial] = useState("");
  const qs = new URLSearchParams({ period, ...(period === "custom" && start ? { start, end } : {}), ...(printer ? { printer_id: printer } : {}), ...(material ? { material } : {}) }).toString();
  const dash = useApi(`/dashboard?${qs}`, []);
  const ser = useApi(can(user, "reports.view") ? `/analytics/series?${qs}&group=${period === "365d" ? "month" : "day"}` : null);
  const printers = useApi<any[]>("/printers");
  useRealtime(() => { dash.reload(); printers.reload(); }, ["printer", "alert"]);
  const k = dash.data?.kpis || {};
  const v = (key: string) => k[key]?.value;
  const b = (key: string) => k[key]?.basis;
  const active = (printers.data || []).filter((p) => ["printing", "paused"].includes(p.status));
  const materials = Array.from(new Set((printers.data || []).map((p: any) => p.loaded_material).filter(Boolean))) as string[];

  return (
    <>
      <PageHeader title="Dashboard executivo" subtitle="Indicadores calculados a partir dos dados recebidos das impressoras e dos registros do sistema."
        actions={
          <div className="flex flex-wrap gap-2">
            <Select value={period} onChange={(e) => setPeriod(e.target.value)} options={PERIODS} className="!h-9 w-36" aria-label="Período" />
            {period === "custom" && <>
              <Input type="date" value={start} onChange={(e) => setStart(e.target.value)} className="!h-9 w-40" aria-label="Início" />
              <Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} className="!h-9 w-40" aria-label="Fim" />
            </>}
            <Select value={printer} onChange={(e) => setPrinter(e.target.value)} className="!h-9 w-60" aria-label="Impressora"
              options={[["", "Todas as impressoras"], ...(printers.data || []).map((p: any) => [p.id, p.name] as [string, string])]} />
            <Select value={material} onChange={(e) => setMaterial(e.target.value)} className="!h-9 w-48" aria-label="Material"
              options={[["", "Todos os materiais"], ...materials.map((m) => [m, m] as [string, string])]} />
          </div>
        } />
      <ErrorBox error={dash.error} />
      {dash.data && !dash.data.has_data && (
        <div className="mb-4"><Empty title="Ainda não há dados de produção">
          Os indicadores aparecem quando houver impressoras conectadas por um gateway ou execuções registradas.{" "}
          <Link className="text-accent-2 underline" href="/impressoras">Conectar um gateway e cadastrar impressoras</Link>.
        </Empty></div>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Impressoras" value={num(v("printers_total"))} sub={`${num(v("printers_online"))} online · ${num(v("printers_offline"))} offline`} basis={b("printers_total")} />
        <Kpi label="Imprimindo agora" value={num(v("printers_working"))} sub={`${num(v("printers_available"))} disponíveis`} basis={b("printers_working")} />
        <Kpi label="Concluídas hoje" value={num(v("jobs_done_today"))} sub={`${num(v("jobs_failed"))} falhas no período`} basis={b("jobs_done_today")} />
        <Kpi label="Taxa de sucesso" value={pct(v("success_rate"))} sub="execuções finalizadas" basis={b("success_rate")} />
        <Kpi label="Horas de impressão" value={num(v("print_hours"), 1)} sub={`utilização ${pct(v("utilization_pct"))}`} basis={b("print_hours")} />
        <Kpi label="Filamento consumido" value={grams(v("filament_grams"))} basis={b("filament_grams")} />
        {k.estimated_cost && <Kpi label="Custo de produção" value={money(v("estimated_cost"))} basis={b("estimated_cost")} />}
        <Kpi label="Pedidos em aberto" value={num(v("orders_pending"))} sub={`${num(v("orders_late"))} atrasados`} basis={b("orders_pending")} />
        <Kpi label="Unidades no mês" value={num(v("units_this_month"))} basis={b("units_this_month")} />
        <Kpi label="Gateways online" value={`${num(v("gateways_online"))}/${num(v("gateways_total"))}`} basis={b("gateways_online")} />
        <Kpi label="Alertas abertos" value={num(v("open_alerts"))} basis={b("open_alerts")} />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card title="Em produção agora" className="xl:col-span-1" actions={<Link href="/impressoras" className="text-xs text-accent-2">Ver frota</Link>}>
          {active.length === 0 ? <p className="py-6 text-center text-sm text-ink-3">Nenhuma impressora imprimindo.</p> : (
            <ul className="space-y-3">
              {active.map((p: any) => (
                <li key={p.id}>
                  <Link href={`/impressoras/${p.id}`} className="block rounded-xl border border-line p-3 hover:border-accent/50">
                    <div className="flex items-center justify-between gap-2 text-sm"><span className="font-medium">{p.name}</span><StatusBadge status={p.status} /></div>
                    <div className="mt-1 truncate text-xs text-ink-3">{p.state?.file || p.state?.job_name || "—"}</div>
                    <div className="mt-2 flex items-center gap-2"><Progress value={p.state?.progress} /><span className="num w-10 text-right text-xs">{num(p.state?.progress)}%</span></div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Execuções concluídas por dia" className="xl:col-span-2">
          {ser.data ? <BarChart data={ser.data.production.map((x: any) => ({ label: x.bucket.slice(5), value: x.success }))} unit="Concluídas" format={(n) => num(n)} />
            : <p className="py-8 text-center text-sm text-ink-3">{can(user, "reports.view") ? "Carregando…" : "Sem permissão para análises."}</p>}
        </Card>
        <Card title="Horas de impressão por máquina">
          {ser.data && <HBars data={ser.data.by_printer.sort((a: any, z: any) => z.hours - a.hours).slice(0, 10).map((x: any) => ({ label: x.name, value: x.hours }))} format={(n) => `${num(n, 1)} h`} />}
        </Card>
        <Card title="Consumo de filamento por material (estimado)">
          {ser.data && <ShareBar data={ser.data.by_material.map((x: any) => ({ label: x.material, value: x.grams }))} format={(n) => grams(n)} />}
        </Card>
        <Card title="Falhas por máquina">
          {ser.data && <HBars data={ser.data.by_printer.filter((x: any) => x.failed > 0).sort((a: any, z: any) => z.failed - a.failed).slice(0, 10).map((x: any) => ({ label: x.name, value: x.failed }))} format={(n) => num(n)} color="#f18a59" />}
        </Card>
        {can(user, "finance.view") && ser.data && (
          <Card title="Custo por produto (estimado)" className="xl:col-span-3">
            <HBars data={ser.data.cost_by_product.sort((a: any, z: any) => z.total - a.total).slice(0, 12).map((x: any) => ({ label: x.product, value: x.total }))} format={money} />
          </Card>
        )}
      </div>
      <p className="mt-4 text-xs text-ink-3">“Real” = medido pelas impressoras/registrado no sistema. “Estimado” = calculado a partir de parâmetros (fatiador, preço do kWh, depreciação). Nenhum dado demonstrativo é exibido.</p>
    </>
  );
}
