"use client";
import Link from "next/link";
import { use, useState } from "react";
import { useRouter } from "next/navigation";
import { api, can } from "@/lib/api";
import { useApi, useRealtime } from "@/lib/hooks";
import { ago, dateTime, duration, grams, num } from "@/lib/format";
import { LineChart } from "@/components/charts";
import { Badge, Button, Card, ErrorBox, LevelBadge, Loading, PageHeader, Progress, StatusBadge, Table, Tabs, td, toast, useConfirm, Modal } from "@/components/ui";
import { PrinterForm } from "@/components/PrinterForm";
import { useUser } from "@/components/Shell";

const OUTCOME: Record<string, [string, string]> = { running: ["accent", "Em andamento"], success: ["good", "Sucesso"], failed: ["critical", "Falha"], cancelled: ["neutral", "Cancelada"], interrupted: ["serious", "Interrompida"] };

export default function PrinterDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const user = useUser();
  const router = useRouter();
  const p = useApi(`/printers/${id}`);
  const [hours, setHours] = useState(6);
  const tel = useApi<any[]>(`/printers/${id}/telemetry?hours=${hours}`);
  const hist = useApi<any[]>(`/printers/${id}/history`);
  const events = useApi<any[]>(`/printers/${id}/events`);
  const cmds = useApi<any[]>(`/printers/${id}/commands`);
  const cam = useApi(`/cameras/by-printer/${id}`);
  const catalog = useApi("/printers/catalog");
  const gateways = useApi<any[]>("/gateways");
  const [tab, setTab] = useState("overview");
  const [busy, setBusy] = useState<string | null>(null);
  const [edit, setEdit] = useState(false);
  const [enableOpen, setEnableOpen] = useState(false);
  const { confirm, dialog } = useConfirm();
  useRealtime((ev) => { if (ev.data?.id === id || ev.data?.printer_id === id) { p.reload(); if (ev.event === "command") cmds.reload(); } }, ["printer", "command", "alert"]);

  if (!p.data) return p.error ? <ErrorBox error={p.error} /> : <Loading />;
  const d = p.data, s = d.state || {}, caps = d.capabilities || {};
  const labels = catalog.data?.capability_labels || {};
  const canControl = can(user, "printers.control");
  const ready = d.commands_validated && d.gateway_connected && d.connection === "online";

  async function command(action: string, label: string) {
    const destructive = action === "cancel_print";
    if (destructive) {
      if (!(await confirm("Cancelar impressão", <>A impressão atual em <b>{d.name}</b> será cancelada. Isso não pode ser desfeito.</>, { danger: true, word: "CANCELAR" }))) return;
    } else if (!(await confirm(label, <>Enviar o comando <b>{label.toLowerCase()}</b> para <b>{d.name}</b>?</>))) return;
    setBusy(action);
    try {
      const r = await api(`/printers/${id}/commands`, { method: "POST", json: { action, confirm: destructive, idempotency_key: `${action}:${id}:${crypto.randomUUID()}` } });
      if (r.status === "ok") toast(`${label}: confirmado pela impressora.`, "good");
      else toast(`${label}: ${r.result?.error || r.status}`, "critical");
      p.reload(); cmds.reload();
    } catch (e: any) { toast(e.message, "critical"); } finally { setBusy(null); }
  }
  async function validate() {
    setBusy("validate");
    try { await api(`/printers/${id}/validate`, { method: "POST" }); toast("Validação concluída.", "good"); p.reload(); }
    catch (e: any) { toast(e.message, "critical"); } finally { setBusy(null); }
  }
  async function enable() {
    try { await api(`/printers/${id}/enable-commands`, { method: "POST", json: { confirm_prerequisites: true } }); setEnableOpen(false); toast("Comandos liberados.", "good"); p.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  async function disable() { await api(`/printers/${id}/disable-commands`, { method: "POST" }); p.reload(); }
  async function toggleMaintenance() {
    try { await api(`/printers/${id}/maintenance?enabled=${!d.maintenance_mode}`, { method: "POST" }); p.reload(); } catch (e: any) { toast(e.message, "critical"); }
  }
  async function remove() {
    if (!(await confirm("Excluir impressora", <>Excluir <b>{d.name}</b>? O histórico desta máquina também será apagado.</>, { danger: true, word: "EXCLUIR" }))) return;
    try { await api(`/printers/${id}?confirm=true`, { method: "DELETE" }); router.replace("/impressoras"); } catch (e: any) { toast(e.message, "critical"); }
  }
  async function snapshot() {
    if (!cam.data) return;
    setBusy("snap");
    try { await api(`/cameras/${cam.data.id}/snapshot`, { method: "POST" }); cam.reload(); } catch (e: any) { toast(e.message, "critical"); } finally { setBusy(null); }
  }
  const pts = (k: string) => (tel.data || []).filter((r) => r[k] != null).map((r) => ({ t: new Date(r.ts).getTime(), v: r[k] }));
  const rep = d.validation_report || {};

  return (
    <>
      {dialog}
      <PageHeader title={d.name} subtitle={<span className="flex flex-wrap items-center gap-2">{d.brand} {d.model}{d.serial && <> · {d.serial}</>} · {d.host || "sem IP"} <StatusBadge status={d.maintenance_mode ? "maintenance" : d.status} /></span>}
        actions={<>
          <Link href="/impressoras"><Button variant="ghost">← Frota</Button></Link>
          {can(user, "printers.manage") && <Button onClick={() => setEdit(true)}>Editar</Button>}
          {can(user, "maintenance.manage") && <Button onClick={toggleMaintenance}>{d.maintenance_mode ? "Encerrar manutenção" : "Modo manutenção"}</Button>}
        </>} />

      {!d.gateway_id && <ErrorBox error="Sem gateway atribuído: a nuvem não tem como se comunicar com esta impressora." />}
      {d.gateway_id && !d.gateway_connected && <ErrorBox error="O gateway responsável está desconectado. O status exibido pode estar desatualizado; a impressora é marcada offline após o tempo limite." />}

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="Agora" className="xl:col-span-2">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <div className="text-xs text-ink-3">Arquivo</div>
              <div className="truncate font-medium">{s.file || s.job_name || "—"}</div>
              <div className="mt-3 flex items-center gap-2"><Progress value={s.progress} /><span className="num w-12 text-right text-sm">{num(s.progress)}%</span></div>
              <div className="mt-3 grid grid-cols-3 gap-2 text-sm">
                <div><div className="text-xs text-ink-3">Decorrido</div><div className="num">{duration(s.elapsed_s)}</div></div>
                <div><div className="text-xs text-ink-3">Restante</div><div className="num">{duration(s.remaining_s)}</div></div>
                <div><div className="text-xs text-ink-3">Camada</div><div className="num">{s.layer != null ? `${s.layer}/${s.total_layers ?? "?"}` : "—"}</div></div>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3 text-sm">
              <div className="rounded-xl bg-bg p-3"><div className="text-xs text-ink-3">Bico</div><div className="num text-lg">{s.nozzle_temp != null ? `${num(s.nozzle_temp, 1)}°C` : "—"}</div><div className="text-xs text-ink-3">alvo {s.nozzle_target != null ? `${num(s.nozzle_target)}°C` : "—"}</div></div>
              <div className="rounded-xl bg-bg p-3"><div className="text-xs text-ink-3">Mesa</div><div className="num text-lg">{s.bed_temp != null ? `${num(s.bed_temp, 1)}°C` : "—"}</div><div className="text-xs text-ink-3">alvo {s.bed_target != null ? `${num(s.bed_target)}°C` : "—"}</div></div>
              <div className="rounded-xl bg-bg p-3"><div className="text-xs text-ink-3">Conexão</div><div>{d.connection === "online" ? "Online" : "Offline"}</div><div className="text-xs text-ink-3">{ago(d.last_seen_at)}</div></div>
              <div className="rounded-xl bg-bg p-3"><div className="text-xs text-ink-3">Uso total</div><div className="num">{d.total_hours} h</div><div className="text-xs text-ink-3">{d.total_cycles} ciclos</div></div>
            </div>
          </div>
          {s.error_message && <p className="mt-3 rounded-xl border border-critical/40 bg-critical/10 p-3 text-sm">Erro {s.error_code}: {s.error_message}</p>}
          {s.ams?.length > 0 && (
            <div className="mt-4">
              <div className="mb-2 text-xs text-ink-3">AMS / slots de filamento (informado pela impressora)</div>
              <div className="flex flex-wrap gap-2">
                {s.ams.flatMap((u: any) => (u.trays || []).map((t: any) => (
                  <div key={`${u.id}-${t.id}`} className="flex items-center gap-2 rounded-xl border border-line px-3 py-2 text-xs">
                    <span className="h-4 w-4 rounded-full ring-1 ring-white/20" style={{ background: t.color || "transparent" }} />
                    <span>AMS {Number(u.id) + 1} · slot {Number(t.id) + 1}</span><span className="text-ink-2">{t.type}</span>{t.remain_pct != null && <span className="num text-ink-3">{t.remain_pct}%</span>}
                  </div>
                )))}
              </div>
            </div>
          )}
        </Card>

        <Card title="Controle remoto">
          {!d.commands_validated ? (
            <div className="space-y-3 text-sm">
              <p className="text-ink-2">Comandos bloqueados até a conexão ser validada e o administrador confirmar os pré-requisitos do fabricante.</p>
              {rep.validated_at && (
                <div className="rounded-xl border border-line p-3">
                  <div className="mb-2 flex items-center justify-between text-xs"><span>Última validação {dateTime(rep.validated_at)}</span><Badge tone={rep.ok ? "good" : "critical"}>{rep.ok ? "Aprovada" : "Reprovada"}</Badge></div>
                  <ul className="space-y-1 text-xs">{(rep.checks || []).map((c: any, i: number) => <li key={i} className="flex gap-2"><span className={c.ok ? "text-good" : "text-critical"}>{c.ok ? "✓" : "✕"}</span><span><b>{c.name}</b> — {c.detail}</span></li>)}</ul>
                </div>
              )}
              {can(user, "printers.manage") && (
                <div className="flex flex-wrap gap-2">
                  <Button onClick={validate} loading={busy === "validate"} disabled={!d.gateway_connected}>Validar conexão</Button>
                  <Button variant="primary" disabled={!rep.ok} onClick={() => setEnableOpen(true)}>Liberar comandos</Button>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <Button disabled={!canControl || !ready || !caps.pause_print?.supported || d.status !== "printing"} loading={busy === "pause_print"} onClick={() => command("pause_print", "Pausar")}>Pausar</Button>
                <Button disabled={!canControl || !ready || !caps.resume_print?.supported || d.status !== "paused"} loading={busy === "resume_print"} onClick={() => command("resume_print", "Retomar")}>Retomar</Button>
                <Button variant="danger" disabled={!canControl || !ready || !caps.cancel_print?.supported || !["printing", "paused"].includes(d.status)} loading={busy === "cancel_print"} onClick={() => command("cancel_print", "Cancelar")}>Cancelar</Button>
                <Button disabled={!canControl || !ready || !caps.light?.supported} onClick={() => command("light_on", "Ligar luz")}>Luz</Button>
              </div>
              <Button size="sm" variant="ghost" disabled={!d.gateway_connected} onClick={() => command("refresh_status", "Atualizar status")}>Atualizar status</Button>
              {!ready && <p className="text-xs text-warning">Impressora ou gateway sem comunicação: comandos indisponíveis.</p>}
              {can(user, "printers.manage") && <div className="flex gap-2 border-t border-line pt-3"><Button size="sm" onClick={validate} loading={busy === "validate"}>Revalidar</Button><Button size="sm" variant="ghost" onClick={disable}>Bloquear comandos</Button></div>}
            </div>
          )}
        </Card>
      </div>

      <div className="mt-4"><Tabs value={tab} onChange={setTab} tabs={[["overview", "Telemetria"], ["camera", "Câmera"], ["caps", "Capacidades"], ["history", "Histórico"], ["events", "Eventos"], ["commands", "Comandos"]]} /></div>

      {tab === "overview" && (
        <Card title="Temperaturas" actions={<select className="rounded-lg border border-line bg-bg px-2 py-1 text-xs" value={hours} onChange={(e) => setHours(Number(e.target.value))}>{[1, 6, 24, 72].map((h) => <option key={h} value={h}>{h} h</option>)}</select>}>
          <LineChart series={[{ name: "Bico", points: pts("nozzle_temp") }, { name: "Mesa", points: pts("bed_temp") }]} format={(v) => `${v.toFixed(0)}°`} />
        </Card>
      )}
      {tab === "camera" && (
        <Card title="Câmera" actions={cam.data && <Button size="sm" onClick={snapshot} loading={busy === "snap"}>Capturar agora</Button>}>
          {!cam.data ? <p className="text-sm text-ink-3">Nenhuma câmera configurada. Configure em <Link className="text-accent-2" href="/cameras">Câmeras</Link>.</p> : (
            <div>
              {cam.data.image_url ? <img src={cam.data.image_url} alt={`Câmera de ${d.name}`} className="w-full max-w-3xl rounded-xl border border-line" /> : <p className="text-sm text-ink-3">Sem imagem ainda.</p>}
              <p className="mt-2 text-xs text-ink-3">Última imagem: {dateTime(cam.data.last_snapshot_at)} {cam.data.last_error && `· erro: ${cam.data.last_error}`}</p>
            </div>
          )}
        </Card>
      )}
      {tab === "caps" && (
        <Card title="Capacidades declaradas pelo gateway">
          <Table head={["Recurso", "Suportado", "Verificado", "Observação"]}>
            {Object.entries(caps).map(([k, c]: any) => (
              <tr key={k}><td className={td}>{labels[k] || k}</td><td className={td}>{c.supported ? <Badge tone="good">Sim</Badge> : <Badge>Não</Badge>}</td>
                <td className={td}>{c.verified ? <Badge tone="good">Sim</Badge> : <Badge>Não</Badge>}</td><td className={`${td} text-xs text-ink-2`}>{c.note || ""}</td></tr>
            ))}
          </Table>
          <p className="mt-3 text-xs text-ink-3">“Verificado” = já confirmado na prática (ex.: primeiro comando aceito pela impressora).</p>
        </Card>
      )}
      {tab === "history" && (
        <Card title="Histórico de impressões">
          <Table head={["Início", "Arquivo", "Resultado", "Duração", "Progresso", "Material", "Origem"]} empty={!hist.data?.length}>
            {(hist.data || []).map((h) => (
              <tr key={h.id}><td className={td}>{dateTime(h.started_at)}</td><td className={`${td} max-w-60 truncate`}>{h.file_name || "—"}</td>
                <td className={td}><Badge tone={OUTCOME[h.outcome]?.[0]}>{OUTCOME[h.outcome]?.[1] || h.outcome}</Badge></td>
                <td className={`${td} num`}>{num(h.hours, 2)} h</td><td className={`${td} num`}>{num(h.progress)}%</td>
                <td className={td}>{[h.material, h.color].filter(Boolean).join(" ") || "—"} {h.grams_estimated ? `· ${grams(h.grams_estimated)}` : ""}</td>
                <td className={td}>{h.source === "dispatched" ? "Fila do sistema" : "Observada"}</td></tr>
            ))}
          </Table>
        </Card>
      )}
      {tab === "events" && (
        <Card title="Eventos e logs">
          <ul className="divide-y divide-line/60 text-sm">
            {(events.data || []).map((e, i) => <li key={i} className="flex gap-3 py-2"><span className="w-32 shrink-0 text-xs text-ink-3">{dateTime(e.ts)}</span><span className="w-28 shrink-0 text-xs text-ink-2">{e.kind}</span><span>{e.message}</span></li>)}
            {!events.data?.length && <li className="py-6 text-center text-ink-3">Sem eventos.</li>}
          </ul>
        </Card>
      )}
      {tab === "commands" && (
        <Card title="Registro de comandos (auditoria)">
          <Table head={["Quando", "Ação", "Status", "Origem", "Erro"]} empty={!cmds.data?.length}>
            {(cmds.data || []).map((c) => <tr key={c.id}><td className={td}>{dateTime(c.created_at)}</td><td className={td}>{c.action}</td>
              <td className={td}><Badge tone={c.status === "ok" ? "good" : c.status === "sent" ? "accent" : "critical"}>{c.status}</Badge></td><td className={td}>{c.source}</td><td className={`${td} text-xs`}>{c.error || ""}</td></tr>)}
          </Table>
        </Card>
      )}
      {can(user, "printers.manage") && <div className="mt-6 text-right"><Button variant="ghost" onClick={remove}>Excluir impressora</Button></div>}

      <Modal open={enableOpen} onClose={() => setEnableOpen(false)} title="Liberar comandos remotos"
        footer={<><Button variant="ghost" onClick={() => setEnableOpen(false)}>Voltar</Button><Button variant="primary" onClick={enable}>Confirmo os pré-requisitos</Button></>}>
        <div className="space-y-2 text-sm text-ink-2">
          <p>Confirme que:</p>
          <ul className="list-disc space-y-1 pl-5">
            {d.adapter === "bambu_lan" ? <>
              <li>A impressora está em <b>LAN Only</b> e com <b>Developer Mode</b> ativado (firmware que exige esse modo para controle LAN).</li>
              <li>O código de acesso LAN cadastrado é o atual.</li>
            </> : <li>A API da impressora aceita comandos deste gateway (chave/usuário configurados).</li>}
            <li>Há uma pessoa responsável pela segurança física da máquina ao operar remotamente.</li>
          </ul>
          <p className="text-xs text-ink-3">Os comandos ficam registrados na auditoria. Cancelamentos exigem confirmação adicional.</p>
        </div>
      </Modal>
      {edit && catalog.data && <PrinterForm open={edit} onClose={() => setEdit(false)} catalog={catalog.data} gateways={gateways.data || []}
        initial={{ id, name: d.name, model: d.model, brand: d.brand, adapter: d.adapter, gateway_id: d.gateway_id || "", serial: d.serial || "", host: d.host || "", port: d.port || "", access_code: "", api_key: "", loaded_material: d.loaded_material || "", loaded_color: d.loaded_color || "", start_url_scheme: d.options?.start_url_scheme || "", power_watts: d.power_watts ?? "", purchase_price: d.purchase_price ?? "", lifetime_hours: d.lifetime_hours ?? "", maintenance_cost_per_hour: d.maintenance_cost_per_hour ?? "" }}
        onSaved={() => { setEdit(false); p.reload(); }} />}
    </>
  );
}
