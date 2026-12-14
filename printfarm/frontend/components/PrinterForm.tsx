"use client";
import { useState } from "react";
import { api } from "@/lib/api";
import { Button, ErrorBox, Field, Input, Modal, Select, toast } from "./ui";

/** Cadastro de impressora real. Nada fica "online" até o gateway confirmar a comunicação. */
export function PrinterForm({ open, onClose, onSaved, catalog, gateways, initial }: {
  open: boolean; onClose: () => void; onSaved: (p: any) => void; catalog: any; gateways: any[]; initial?: any;
}) {
  const [f, setF] = useState<any>(initial || { name: "", model: "A1", brand: "Bambu Lab", adapter: "bambu_lan", gateway_id: gateways[0]?.id || "", serial: "", host: "", port: "", access_code: "", api_key: "", loaded_material: "PLA", loaded_color: "", start_url_scheme: "", power_watts: "", purchase_price: "", lifetime_hours: "", maintenance_cost_per_hour: "" });
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const models = Object.entries(catalog?.models || {}) as [string, any][];
  const adapters = Object.entries(catalog?.adapters || {}) as [string, any][];
  const ad = catalog?.adapters?.[f.adapter];
  const set = (k: string) => (e: any) => setF({ ...f, [k]: e.target.value });
  function pickModel(m: string) {
    const info = catalog.models[m];
    setF({ ...f, model: m, brand: info?.brand || f.brand, adapter: info?.adapter || f.adapter });
  }
  async function save() {
    setSaving(true); setErr(null);
    const credentials: Record<string, string> = {};
    if (f.access_code) credentials.access_code = f.access_code;
    if (f.api_key) credentials.api_key = f.api_key;
    const options: Record<string, string> = {};
    if (f.start_url_scheme) options.start_url_scheme = f.start_url_scheme;
    const body: any = { name: f.name, brand: f.brand, model: f.model, adapter: f.adapter, gateway_id: f.gateway_id || null,
      serial: f.serial || null, host: f.host || null, port: f.port ? Number(f.port) : null,
      loaded_material: f.loaded_material || null, loaded_color: f.loaded_color || null };
    for (const k of ["power_watts", "purchase_price", "lifetime_hours", "maintenance_cost_per_hour"]) if (f[k] !== "" && f[k] != null) body[k] = Number(f[k]);
    if (Object.keys(credentials).length) body.credentials = credentials;
    if (Object.keys(options).length) body.options = options;
    try {
      const p = initial?.id ? await api(`/printers/${initial.id}`, { method: "PATCH", json: body }) : await api("/printers", { method: "POST", json: body });
      toast(initial?.id ? "Impressora atualizada." : "Impressora cadastrada. Aguardando confirmação do gateway.", "good");
      onSaved(p);
    } catch (e: any) { setErr(e.message); } finally { setSaving(false); }
  }
  return (
    <Modal open={open} onClose={onClose} title={initial?.id ? "Editar impressora" : "Cadastrar impressora"} wide
      footer={<><Button variant="ghost" onClick={onClose}>Cancelar</Button><Button variant="primary" loading={saving} onClick={save} disabled={!f.name}>Salvar</Button></>}>
      <ErrorBox error={err} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Nome"><Input value={f.name} onChange={set("name")} placeholder="A1 Combo 01" /></Field>
        <Field label="Modelo"><Select value={f.model} onChange={(e) => pickModel(e.target.value)} options={[...models.map(([k, v]) => [k, `${v.brand} ${k}`] as [string, string]), ["Outro", "Outro"]]} /></Field>
        <Field label="Marca"><Input value={f.brand} onChange={set("brand")} /></Field>
        <Field label="Protocolo / adaptador"><Select value={f.adapter} onChange={set("adapter")} options={adapters.map(([k, v]) => [k, v.label] as [string, string])} /></Field>
        <Field label="Gateway responsável" hint="O gateway precisa estar na mesma rede local da impressora.">
          <Select value={f.gateway_id} onChange={set("gateway_id")} options={[["", "— selecione —"], ...gateways.map((g) => [g.id, `${g.name}${g.connected ? "" : " (desconectado)"}`] as [string, string])]} />
        </Field>
        <Field label="Endereço IP na rede local"><Input value={f.host} onChange={set("host")} placeholder="192.168.0.50" inputMode="decimal" /></Field>
        {f.adapter === "bambu_lan" ? (
          <>
            <Field label="Número de série" hint="Tela da impressora: Configurações → Dispositivo."><Input value={f.serial} onChange={set("serial")} /></Field>
            <Field label="Código de acesso LAN" hint={initial?.id ? "Deixe em branco para manter o atual." : "Tela: Configurações → Rede → LAN Only. Armazenado criptografado."}>
              <Input type="password" autoComplete="off" value={f.access_code} onChange={set("access_code")} />
            </Field>
            <Field label="Esquema de URL de início (avançado)" hint="Padrão automático: ftp:/// (A1/P1) ou file:///sdcard/ (X1). Altere só se a validação indicar.">
              <Select value={f.start_url_scheme} onChange={set("start_url_scheme")} options={[["", "Automático"], ["ftp:///", "ftp:///"], ["file:///sdcard/", "file:///sdcard/"], ["file:///mnt/sdcard/", "file:///mnt/sdcard/"]]} />
            </Field>
          </>
        ) : (
          <>
            <Field label="Porta" hint={f.adapter === "moonraker" ? "Moonraker: 7125" : "OctoPrint: 80/5000"}><Input value={f.port} onChange={set("port")} inputMode="numeric" /></Field>
            <Field label="Chave de API (se exigida)" hint="Armazenada criptografada."><Input type="password" autoComplete="off" value={f.api_key} onChange={set("api_key")} /></Field>
          </>
        )}
        <Field label="Material carregado"><Input value={f.loaded_material} onChange={set("loaded_material")} /></Field>
        <Field label="Cor carregada"><Input value={f.loaded_color} onChange={set("loaded_color")} /></Field>
        <Field label="Consumo médio (W)" hint="Vazio = valor típico do modelo."><Input type="number" value={f.power_watts} onChange={set("power_watts")} /></Field>
        <Field label="Valor de compra (R$)"><Input type="number" step="0.01" value={f.purchase_price} onChange={set("purchase_price")} /></Field>
        <Field label="Vida útil estimada (horas)"><Input type="number" value={f.lifetime_hours} onChange={set("lifetime_hours")} /></Field>
        <Field label="Manutenção (R$/hora)"><Input type="number" step="0.01" value={f.maintenance_cost_per_hour} onChange={set("maintenance_cost_per_hour")} /></Field>
      </div>
      {ad?.notes && <p className="mt-4 rounded-xl border border-line bg-bg p-3 text-xs text-ink-2">{ad.notes}</p>}
    </Modal>
  );
}
