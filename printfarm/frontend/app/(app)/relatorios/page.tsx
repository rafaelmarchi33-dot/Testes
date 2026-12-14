"use client";
import { useState } from "react";
import { download } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Button, Card, Field, Input, PageHeader, Select, Table, td, toast } from "@/components/ui";
import { api } from "@/lib/api";

export default function Reports() {
  const list = useApi<any[]>("/reports");
  const [period, setPeriod] = useState("30d");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [preview, setPreview] = useState<any>(null);
  const qs = (fmt: string) => `format=${fmt}&period=${period}${period === "custom" ? `&start=${start}&end=${end}` : ""}`;
  async function get(key: string, fmt: string) {
    try {
      if (fmt === "json") setPreview(await api(`/reports/${key}?${qs("json")}`));
      else await download(`/reports/${key}?${qs(fmt)}`, `m2m-${key}.${fmt}`);
    } catch (e: any) { toast(e.message, "critical"); }
  }
  return (
    <>
      <PageHeader title="Relatórios" subtitle="Exportação em CSV (separador ;), Excel e PDF, com horário de Brasília." />
      <Card className="mb-4">
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Período"><Select value={period} onChange={(e) => setPeriod(e.target.value)} className="w-44" options={[["today", "Hoje"], ["7d", "7 dias"], ["30d", "30 dias"], ["90d", "90 dias"], ["365d", "12 meses"], ["custom", "Personalizado"]]} /></Field>
          {period === "custom" && <><Field label="Início"><Input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></Field><Field label="Fim"><Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></Field></>}
        </div>
      </Card>
      <div className="grid gap-3 md:grid-cols-2">
        {(list.data || []).map((r) => (
          <Card key={r.key}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium">{r.title}</span>
              <div className="flex gap-1">{["json", "csv", "xlsx", "pdf"].map((f) => <Button key={f} size="sm" variant={f === "json" ? "ghost" : "outline"} onClick={() => get(r.key, f)}>{f === "json" ? "Ver" : f.toUpperCase()}</Button>)}</div>
            </div>
          </Card>
        ))}
      </div>
      {preview && (
        <Card title={preview.title} className="mt-4" actions={<Button size="sm" variant="ghost" onClick={() => setPreview(null)}>Fechar</Button>}>
          <Table head={preview.columns} empty={!preview.rows.length}>
            {preview.rows.slice(0, 200).map((r: any[], i: number) => <tr key={i}>{r.map((c, j) => <td key={j} className={`${td} num`}>{String(c ?? "")}</td>)}</tr>)}
          </Table>
        </Card>
      )}
    </>
  );
}
