export const TZ = "America/Sao_Paulo";
const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });
const n0 = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const n1 = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

export const money = (v?: number | null) => (v == null || Number.isNaN(v) ? "—" : brl.format(v));
export const num = (v?: number | null, d = 0) => (v == null ? "—" : (d ? n1 : n0).format(v));
export const pct = (v?: number | null) => (v == null ? "—" : `${n1.format(v)}%`);
export const grams = (v?: number | null) => (v == null ? "—" : v >= 1000 ? `${n1.format(v / 1000)} kg` : `${n0.format(v)} g`);

export function dateTime(v?: string | null) {
  if (!v) return "—";
  return new Date(v).toLocaleString("pt-BR", { timeZone: TZ, day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" });
}
export function date(v?: string | null) {
  if (!v) return "—";
  return new Date(v).toLocaleDateString("pt-BR", { timeZone: TZ });
}
export function duration(s?: number | null) {
  if (s == null) return "—";
  const h = Math.floor(s / 3600), m = Math.round((s % 3600) / 60);
  return h ? `${h}h ${String(m).padStart(2, "0")}min` : `${m}min`;
}
export function ago(v?: string | null) {
  if (!v) return "nunca";
  const s = (Date.now() - new Date(v).getTime()) / 1000;
  if (s < 60) return "agora";
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
  return `há ${Math.floor(s / 86400)} d`;
}
/** datetime-local (horário de Brasília) -> ISO UTC */
export function localToIso(v: string) { return v ? new Date(v).toISOString() : null; }

export const STATUS_PT: Record<string, string> = {
  online: "Online", offline: "Offline", printing: "Imprimindo", idle: "Ociosa", paused: "Pausada",
  finished: "Concluída", error: "Erro", maintenance: "Manutenção", preparing: "Preparando", unknown: "Desconhecido",
};
