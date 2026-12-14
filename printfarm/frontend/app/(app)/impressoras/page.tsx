"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { api, can } from "@/lib/api";
import { useApi, useRealtime } from "@/lib/hooks";
import { ago, duration, num, STATUS_PT } from "@/lib/format";
import { Badge, Button, Card, Empty, ErrorBox, Input, Loading, Modal, PageHeader, Progress, Select, StatusBadge, Tabs, Table, td, toast, useConfirm } from "@/components/ui";
import { PrinterForm } from "@/components/PrinterForm";
import { useUser } from "@/components/Shell";

export default function Printers() {
  const user = useUser();
  const [tab, setTab] = useState("fleet");
  const printers = useApi<any[]>("/printers");
  const gateways = useApi<any[]>("/gateways");
  const catalog = useApi("/printers/catalog");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [view, setView] = useState<"cards" | "list">("cards");
  const [form, setForm] = useState(false);
  useRealtime(() => { printers.reload(); gateways.reload(); }, ["printer", "gateway"]);
  const list = useMemo(() => (printers.data || []).filter((p) =>
    (!q || `${p.name} ${p.model} ${p.serial || ""}`.toLowerCase().includes(q.toLowerCase())) && (!status || p.status === status)), [printers.data, q, status]);
  const counts: Record<string, number> = {};
  for (const p of printers.data || []) counts[p.status] = (counts[p.status] || 0) + 1;

  return (
    <>
      <PageHeader title="Impressoras" subtitle="Status vindo dos gateways. Uma impressora só aparece online após confirmação real de comunicação."
        actions={can(user, "printers.manage") && <Button variant="primary" onClick={() => setForm(true)}>+ Cadastrar impressora</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={[["fleet", "Frota"], ["gateways", `Gateways (${gateways.data?.length ?? 0})`]]} />
      {tab === "fleet" ? (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            <Input placeholder="Filtrar por nome, modelo, série" value={q} onChange={(e) => setQ(e.target.value)} className="!h-9 max-w-xs" />
            <Select value={status} onChange={(e) => setStatus(e.target.value)} className="!h-9 w-44"
              options={[["", `Todos (${printers.data?.length ?? 0})`], ...Object.keys(STATUS_PT).filter((s) => counts[s]).map((s) => [s, `${STATUS_PT[s]} (${counts[s]})`] as [string, string])]} />
            <div className="ml-auto flex rounded-xl border border-line p-0.5">
              {(["cards", "list"] as const).map((v) => <button key={v} onClick={() => setView(v)} className={`rounded-lg px-3 py-1 text-xs ${view === v ? "bg-surface-3" : "text-ink-3"}`}>{v === "cards" ? "Cartões" : "Lista"}</button>)}
            </div>
          </div>
          <ErrorBox error={printers.error} />
          {printers.loading && !printers.data ? <Loading /> : list.length === 0 ? (
            <Empty title="Nenhuma impressora">Cadastre um gateway na aba “Gateways” e depois as impressoras da rede local.</Empty>
          ) : view === "cards" ? (
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
              {list.map((p) => <PrinterCard key={p.id} p={p} />)}
            </div>
          ) : (
            <Card pad>
              <Table head={["Nome", "Modelo", "Status", "Progresso", "Restante", "Bico/Mesa", "Material", "Últ. comunicação"]}>
                {list.map((p) => (
                  <tr key={p.id} className="hover:bg-surface-2">
                    <td className={td}><Link className="font-medium hover:text-accent-2" href={`/impressoras/${p.id}`}>{p.name}</Link></td>
                    <td className={td}>{p.brand} {p.model}</td>
                    <td className={td}><StatusBadge status={p.status} /></td>
                    <td className={`${td} num`}>{p.state?.progress != null ? `${num(p.state.progress)}%` : "—"}</td>
                    <td className={`${td} num`}>{duration(p.state?.remaining_s)}</td>
                    <td className={`${td} num`}>{p.state?.nozzle_temp != null ? `${num(p.state.nozzle_temp)}° / ${num(p.state.bed_temp)}°` : "—"}</td>
                    <td className={td}>{[p.loaded_material, p.loaded_color].filter(Boolean).join(" ") || "—"}</td>
                    <td className={td}>{ago(p.last_seen_at)}</td>
                  </tr>
                ))}
              </Table>
            </Card>
          )}
        </>
      ) : <Gateways gw={gateways} />}
      {form && catalog.data && <PrinterForm open={form} onClose={() => setForm(false)} catalog={catalog.data} gateways={gateways.data || []}
        onSaved={() => { setForm(false); printers.reload(); }} />}
    </>
  );
}

function PrinterCard({ p }: { p: any }) {
  const s = p.state || {};
  return (
    <Link href={`/impressoras/${p.id}`} className="group rounded-2xl border border-line bg-surface p-4 transition hover:border-accent/50">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="truncate font-semibold">{p.name}</div>
          <div className="truncate text-xs text-ink-3">{p.brand} {p.model}{p.serial ? ` · ${p.serial}` : ""}</div>
        </div>
        <StatusBadge status={p.maintenance_mode ? "maintenance" : p.status} />
      </div>
      <div className="mt-3 min-h-10 text-sm">
        {["printing", "paused"].includes(p.status) ? (
          <>
            <div className="truncate text-xs text-ink-2">{s.file || s.job_name || "—"}</div>
            <div className="mt-1.5 flex items-center gap-2"><Progress value={s.progress} /><span className="num w-10 text-right text-xs">{num(s.progress)}%</span></div>
            <div className="mt-1 flex justify-between text-xs text-ink-3"><span>Restante {duration(s.remaining_s)}</span>{s.layer != null && <span>Camada {s.layer}/{s.total_layers ?? "?"}</span>}</div>
          </>
        ) : p.status === "error" ? <p className="text-xs text-[#f3a0a1]">{s.error_message || s.error_code || "Erro informado pela impressora"}</p>
          : p.connection !== "online" ? <p className="text-xs text-ink-3">{p.gateway_id ? (p.gateway_connected ? "Gateway conectado, sem resposta da impressora." : "Gateway desconectado.") : "Sem gateway atribuído."}</p>
          : <p className="text-xs text-ink-3">Pronta para imprimir.</p>}
      </div>
      <div className="mt-3 grid grid-cols-3 gap-2 border-t border-line pt-3 text-xs">
        <div><div className="text-ink-3">Bico</div><div className="num">{s.nozzle_temp != null ? `${num(s.nozzle_temp)}°C` : "—"}</div></div>
        <div><div className="text-ink-3">Mesa</div><div className="num">{s.bed_temp != null ? `${num(s.bed_temp)}°C` : "—"}</div></div>
        <div><div className="text-ink-3">Material</div><div className="truncate">{p.loaded_material || "—"}</div></div>
      </div>
      <div className="mt-2 flex items-center justify-between text-[11px] text-ink-3">
        <span>{p.total_hours} h · {p.total_cycles} ciclos</span><span>{ago(p.last_seen_at)}</span>
      </div>
    </Link>
  );
}

function Gateways({ gw }: { gw: ReturnType<typeof useApi<any[]>> }) {
  const user = useUser();
  const [name, setName] = useState("");
  const [pair, setPair] = useState<any>(null);
  const [disc, setDisc] = useState<any>(null);
  const { confirm, dialog } = useConfirm();
  async function create() {
    try { const r = await api("/gateways", { method: "POST", json: { name: name || "Gateway" } }); setPair(r); setName(""); gw.reload(); }
    catch (e: any) { toast(e.message, "critical"); }
  }
  async function newCode(id: string) { try { setPair(await api(`/gateways/${id}/pairing-code`, { method: "POST" })); } catch (e: any) { toast(e.message, "critical"); } }
  async function revoke(g: any) {
    if (!(await confirm("Revogar gateway", <>O gateway <b>{g.name}</b> perderá o acesso imediatamente e suas impressoras ficarão sem comunicação.</>, { danger: true, word: "REVOGAR" }))) return;
    try { await api(`/gateways/${g.id}`, { method: "DELETE" }); gw.reload(); } catch (e: any) { toast(e.message, "critical"); }
  }
  async function discover(g: any) {
    setDisc({ loading: true, g });
    try { setDisc({ g, ...(await api(`/gateways/${g.id}/discover`, { method: "POST" })) }); } catch (e: any) { setDisc(null); toast(e.message, "critical"); }
  }
  return (
    <>
      {dialog}
      {can(user, "gateways.manage") && (
        <Card title="Adicionar gateway" className="mb-4">
          <div className="flex flex-col gap-2 sm:flex-row">
            <Input placeholder="Nome (ex.: Raspberry Pi — Galpão 1)" value={name} onChange={(e) => setName(e.target.value)} />
            <Button variant="primary" onClick={create}>Gerar código de pareamento</Button>
          </div>
          <p className="mt-2 text-xs text-ink-3">O gateway (Raspberry Pi 5 ou mini PC Linux) fica na mesma rede das impressoras e abre uma conexão de saída segura com a nuvem — não é preciso abrir portas no roteador.</p>
        </Card>
      )}
      <ErrorBox error={gw.error} />
      {(gw.data || []).length === 0 ? <Empty title="Nenhum gateway pareado" /> : (
        <div className="grid gap-3 md:grid-cols-2">
          {(gw.data || []).map((g) => (
            <Card key={g.id} title={g.name} actions={<Badge tone={g.connected ? "good" : g.pairing_pending ? "warning" : "neutral"} icon={g.connected ? "●" : "○"}>{g.connected ? "Conectado" : g.pairing_pending ? "Aguardando pareamento" : "Desconectado"}</Badge>}>
              <dl className="grid grid-cols-2 gap-2 text-xs">
                <dt className="text-ink-3">Host</dt><dd>{g.hostname || "—"}</dd>
                <dt className="text-ink-3">IP local</dt><dd>{g.local_ip || "—"}</dd>
                <dt className="text-ink-3">Versão</dt><dd>{g.version || "—"}</dd>
                <dt className="text-ink-3">Plataforma</dt><dd className="truncate">{g.platform || "—"}</dd>
                <dt className="text-ink-3">Impressoras</dt><dd>{g.printers}</dd>
                <dt className="text-ink-3">Última mensagem</dt><dd>{ago(g.last_seen_at)}</dd>
                {g.host_metrics?.cpu_temp != null && <><dt className="text-ink-3">CPU</dt><dd>{num(g.host_metrics.cpu_temp, 1)}°C · carga {num(g.host_metrics.load, 1)}</dd></>}
                {g.host_metrics?.mem_available_mb != null && <><dt className="text-ink-3">Memória livre</dt><dd>{num(g.host_metrics.mem_available_mb)} MB</dd></>}
                {g.host_metrics?.disk_free_gb != null && <><dt className="text-ink-3">Disco livre</dt><dd>{num(g.host_metrics.disk_free_gb, 1)} GB</dd></>}
                {g.host_metrics?.buffered_messages > 0 && <><dt className="text-ink-3">Buffer offline</dt><dd>{g.host_metrics.buffered_messages} mensagens</dd></>}
              </dl>
              <div className="mt-3 flex flex-wrap gap-2">
                {g.connected && can(user, "printers.manage") && <Button size="sm" onClick={() => discover(g)}>Procurar impressoras</Button>}
                {can(user, "gateways.manage") && <Button size="sm" onClick={() => newCode(g.id)}>Novo código</Button>}
                {can(user, "gateways.manage") && <Button size="sm" variant="ghost" onClick={() => revoke(g)}>Revogar</Button>}
              </div>
            </Card>
          ))}
        </div>
      )}
      <Modal open={!!pair} onClose={() => setPair(null)} title="Parear gateway">
        {pair && (
          <div className="space-y-3 text-sm">
            <p>Código (válido por {pair.expires_in_minutes} min, uso único):</p>
            <div className="num rounded-xl border border-accent/50 bg-bg p-4 text-center text-3xl font-bold tracking-[0.3em]">{pair.pairing_code}</div>
            <p>No gateway, depois de instalar o pacote (veja <i>docs/gateway.md</i>):</p>
            <pre className="overflow-x-auto rounded-xl bg-bg p-3 text-xs">{pair.command || `sudo -u m2m-gateway m2m-gateway enroll --cloud <URL da API> --code ${pair.pairing_code}`}</pre>
          </div>
        )}
      </Modal>
      <Modal open={!!disc} onClose={() => setDisc(null)} title="Impressoras encontradas na rede" wide>
        {disc?.loading ? <Loading /> : (disc?.devices || []).length === 0 ? (
          <p className="text-sm text-ink-2">Nada encontrado. Bambu Lab anuncia por SSDP a cada poucos segundos — confirme que gateway e impressora estão na mesma rede/VLAN. Moonraker/OctoPrint são procurados nas portas 7125/80.</p>
        ) : (
          <Table head={["Tipo", "Modelo", "IP", "Série / nome"]}>
            {disc.devices.map((d: any, i: number) => (
              <tr key={i}><td className={td}>{d.adapter || d.source}</td><td className={td}>{d.model || "—"}</td><td className={td}>{d.host}</td><td className={td}>{d.serial || d.name || "—"}</td></tr>
            ))}
          </Table>
        )}
        <p className="mt-3 text-xs text-ink-3">Descoberta não cadastra nada automaticamente. Use “Cadastrar impressora” com o IP e o número de série acima.</p>
      </Modal>
    </>
  );
}
