"use client";
import { useEffect, useState } from "react";
import { api, can } from "@/lib/api";
import { useApi, useRealtime } from "@/lib/hooks";
import { ago, num } from "@/lib/format";
import { Badge, Button, Empty, ErrorBox, Field, Input, Modal, PageHeader, Select, StatusBadge, toast } from "@/components/ui";
import { useUser } from "@/components/Shell";

export default function Cameras() {
  const user = useUser();
  const cams = useApi<any>("/cameras");
  const printers = useApi<any[]>("/printers");
  const [add, setAdd] = useState(false);
  const [big, setBig] = useState<any>(null);
  const [busy, setBusy] = useState<string | null>(null);
  useRealtime(() => cams.reload(), ["snapshot", "printer"]);
  // URLs das imagens são assinadas e expiram em 5 min: renova periodicamente
  useEffect(() => { const t = setInterval(() => cams.reload(), 60_000); return () => clearInterval(t); }, [cams.reload]);
  async function snap(c: any) {
    setBusy(c.id);
    try { await api(`/cameras/${c.id}/snapshot`, { method: "POST" }); cams.reload(); } catch (e: any) { toast(e.message, "critical"); } finally { setBusy(null); }
  }
  async function toggle(c: any, k: string) { await api(`/cameras/${c.id}`, { method: "PATCH", json: { [k]: !c[k] } }); cams.reload(); }
  const list: any[] = cams.data?.cameras || [];
  return (
    <>
      <PageHeader title="Câmeras" subtitle="Imagens obtidas pelo gateway apenas por métodos oficiais/autorizados de cada fabricante. Imagens exigem login e expiram."
        actions={can(user, "printers.manage") && <Button variant="primary" onClick={() => setAdd(true)}>+ Adicionar câmera</Button>} />
      <ErrorBox error={cams.error} />
      {list.length === 0 ? <Empty title="Nenhuma câmera configurada">Bambu Lab A1/P1: tipo “JPEG via TLS”. Moonraker/OctoPrint: URL de snapshot da webcam.</Empty> : (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {list.map((c) => (
            <div key={c.id} className="overflow-hidden rounded-2xl border border-line bg-surface">
              <button className="relative block aspect-video w-full bg-bg" onClick={() => c.image_url && setBig(c)} aria-label={`Ampliar ${c.name}`}>
                {c.image_url ? <img src={c.image_url} alt={c.name} className="h-full w-full object-cover" /> : <span className="text-xs text-ink-3">Sem imagem</span>}
                <span className="absolute left-2 top-2 rounded-md bg-black/60 px-2 py-0.5 text-[11px]">{ago(c.last_snapshot_at)}</span>
              </button>
              <div className="p-3">
                <div className="flex items-center justify-between gap-2"><span className="font-medium">{c.printer_name || c.name}</span>{c.printer_status && <StatusBadge status={c.printer_status} />}</div>
                <div className="mt-1 text-xs text-ink-3">{c.kind_label}{c.progress != null && ` · ${num(c.progress)}%`}</div>
                {c.last_error && <div className="mt-1 text-xs text-warning">Última falha: {c.last_error}</div>}
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button size="sm" onClick={() => snap(c)} loading={busy === c.id} disabled={!c.gateway_connected}>Capturar</Button>
                  {can(user, "printers.manage") && <>
                    <Button size="sm" variant="ghost" onClick={() => toggle(c, "enabled")}>{c.enabled ? "Desativar" : "Ativar"}</Button>
                    <Button size="sm" variant="ghost" onClick={() => toggle(c, "ai_monitoring")}>{c.ai_monitoring ? "IA: ligada" : "IA: desligada"}</Button>
                  </>}
                  {!c.gateway_connected && <Badge tone="warning">Gateway offline</Badge>}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
      <Modal open={!!big} onClose={() => setBig(null)} title={big?.printer_name || ""} wide>{big && <img src={big.image_url} alt="" className="w-full rounded-xl" />}</Modal>
      {add && <AddCamera kinds={cams.data?.kinds || {}} printers={printers.data || []} onClose={() => setAdd(false)} onSaved={() => { setAdd(false); cams.reload(); }} />}
    </>
  );
}

function AddCamera({ kinds, printers, onClose, onSaved }: any) {
  const [f, setF] = useState<any>({ printer_id: printers[0]?.id || "", name: "", kind: "bambu_jpeg", snapshot_interval_s: 60, ai_monitoring: false, url: "" });
  const [err, setErr] = useState<string | null>(null);
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  async function save() {
    try { await api("/cameras", { method: "POST", json: { ...f, name: f.name || "Câmera", snapshot_interval_s: Number(f.snapshot_interval_s), url: f.url || null } }); onSaved(); }
    catch (e: any) { setErr(e.message); }
  }
  return (
    <Modal open onClose={onClose} title="Adicionar câmera" footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" onClick={save}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4">
        <Field label="Impressora"><Select value={f.printer_id} onChange={set("printer_id")} options={printers.map((p: any) => [p.id, p.name])} /></Field>
        <Field label="Nome"><Input value={f.name} onChange={set("name")} /></Field>
        <Field label="Tipo"><Select value={f.kind} onChange={set("kind")} options={Object.entries(kinds) as [string, string][]} /></Field>
        {f.kind === "snapshot_url" && <Field label="URL do snapshot (rede local do gateway)"><Input value={f.url} onChange={set("url")} placeholder="http://192.168.0.60/webcam/?action=snapshot" /></Field>}
        <Field label="Intervalo durante impressão (s)" hint="Mínimo 10 s. Imagens só são capturadas enquanto a impressora imprime."><Input type="number" min={10} value={f.snapshot_interval_s} onChange={set("snapshot_interval_s")} /></Field>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={f.ai_monitoring} onChange={set("ai_monitoring")} /> Monitoramento por IA (requer chave da API Claude; nunca pausa sozinho)</label>
      </div>
    </Modal>
  );
}
