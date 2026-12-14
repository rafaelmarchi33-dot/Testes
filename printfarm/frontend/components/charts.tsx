"use client";
/* Gráficos SVG leves: marcas finas, eixo único, grade discreta, tooltip ao passar o mouse/tocar, e
   tabela alternativa. Cores categóricas em ordem fixa (paleta validada para o fundo escuro). */
import { useEffect, useRef, useState } from "react";

export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)", "var(--series-5)", "var(--series-6)"];

type Pt = { label: string; value: number };

function niceMax(v: number) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * p;
}

/** Marcas do eixo sem rótulos repetidos (ex.: 0, 0,5 e 1 formatados como inteiros). */
function axisTicks(max: number, format: (v: number) => string) {
  const seen = new Set<string>();
  return [max, max / 2, 0].filter((t) => { const k = format(t); if (seen.has(k)) return false; seen.add(k); return true; });
}

/** Largura real do contêiner, para o SVG não ampliar texto e linhas em telas largas. */
function useWidth(fallback = 600) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(fallback);
  useEffect(() => {
    const el = ref.current; if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))));
    ro.observe(el); return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function Tip({ x, y, children }: { x: number | string; y: number; children: React.ReactNode }) {
  return (
    <div className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-xs shadow-xl"
      style={{ left: x, top: y - 8 }}>{children}</div>
  );
}

/** Barras verticais de uma série (cor = acento da marca). */
export function BarChart({ data, format = (v: number) => String(v), height = 200, unit }: { data: Pt[]; format?: (v: number) => string; height?: number; unit?: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const [box, W] = useWidth();
  if (!data.length) return <p className="py-8 text-center text-sm text-ink-3">Sem dados no período.</p>;
  const H = height, padL = 44, padB = 24, padT = 8;
  const max = niceMax(Math.max(...data.map((d) => d.value)));
  const bw = (W - padL) / data.length;
  const barW = Math.max(2, Math.min(28, bw - 2));
  const y = (v: number) => padT + (H - padB - padT) * (1 - v / max);
  const ticks = axisTicks(max, format);
  const every = Math.ceil(data.length / Math.max(2, Math.floor(W / 70)));
  return (
    <div>
      <div className="mb-1 flex justify-end">
        <button className="text-xs text-ink-3 hover:text-ink" onClick={() => setTable(!table)}>{table ? "Ver gráfico" : "Ver tabela"}</button>
      </div>
      {table ? <DataTable rows={data.map((d) => [d.label, format(d.value)])} head={["", unit || "Valor"]} /> : (
        <div className="relative" ref={box}>
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Gráfico de barras" onMouseLeave={() => setHover(null)}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke="#2b2b36" strokeWidth={1} />
                <text x={padL - 6} y={y(t) + 4} textAnchor="end" fontSize={10} fill="#74748a">{format(t)}</text>
              </g>
            ))}
            {data.map((d, i) => {
              const x = padL + i * bw + (bw - barW) / 2;
              const h = Math.max(0, H - padB - y(d.value));
              return (
                <g key={i} onMouseEnter={() => setHover(i)} onTouchStart={() => setHover(i)}>
                  <rect x={padL + i * bw} y={padT} width={bw} height={H - padB - padT} fill="transparent" />
                  {h > 0 && <path d={roundTop(x, H - padB - h, barW, h, Math.min(4, barW / 2))} fill={hover === null || hover === i ? "#8b5cf6" : "#8b5cf680"} />}
                  {i % every === 0 && <text x={padL + i * bw + bw / 2} y={H - 8} textAnchor="middle" fontSize={10} fill="#74748a">{d.label}</text>}
                </g>
              );
            })}
          </svg>
          {hover !== null && (
            <Tip x={`${((padL + hover * bw + bw / 2) / W) * 100}%`} y={0}>
              <div className="text-ink-2">{data[hover].label}</div>
              <div className="num font-semibold">{format(data[hover].value)}</div>
            </Tip>
          )}
        </div>
      )}
    </div>
  );
}

function roundTop(x: number, y: number, w: number, h: number, r: number) {
  r = Math.min(r, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/** Barras horizontais (ranking/comparação entre categorias). Texto em tinta neutra, não na cor da série. */
export function HBars({ data, format = (v: number) => String(v), color = "#8b5cf6" }: { data: Pt[]; format?: (v: number) => string; color?: string }) {
  if (!data.length) return <p className="py-8 text-center text-sm text-ink-3">Sem dados no período.</p>;
  const max = Math.max(...data.map((d) => Math.abs(d.value)), 1);
  return (
    <ul className="space-y-2.5">
      {data.map((d) => (
        <li key={d.label} className="group" title={`${d.label}: ${format(d.value)}`}>
          <div className="mb-1 flex justify-between gap-2 text-xs">
            <span className="truncate text-ink-2">{d.label}</span>
            <span className="num font-medium text-ink">{format(d.value)}</span>
          </div>
          <div className="h-2 rounded-full bg-surface-3">
            <div className="h-2 rounded-full" style={{ width: `${(Math.abs(d.value) / max) * 100}%`, background: d.value < 0 ? "#dc3c3d" : color }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Proporção (barra empilhada única) com legenda — no lugar de pizza. */
export function ShareBar({ data, format = (v: number) => String(v) }: { data: Pt[]; format?: (v: number) => string }) {
  const total = data.reduce((s, d) => s + d.value, 0);
  if (!total) return <p className="py-8 text-center text-sm text-ink-3">Sem dados no período.</p>;
  const top = data.slice(0, 5);
  const rest = data.slice(5).reduce((s, d) => s + d.value, 0);
  const items = rest > 0 ? [...top, { label: "Outros", value: rest }] : top;
  return (
    <div>
      <div className="flex h-3 gap-[2px] overflow-hidden rounded-full">
        {items.map((d, i) => <div key={d.label} title={`${d.label}: ${format(d.value)}`} style={{ width: `${(d.value / total) * 100}%`, background: d.label === "Outros" ? "#4a4a58" : SERIES[i] }} />)}
      </div>
      <ul className="mt-3 grid grid-cols-1 gap-1.5 text-xs sm:grid-cols-2">
        {items.map((d, i) => (
          <li key={d.label} className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: d.label === "Outros" ? "#4a4a58" : SERIES[i] }} />
            <span className="truncate text-ink-2">{d.label}</span>
            <span className="num ml-auto text-ink">{format(d.value)} · {Math.round((d.value / total) * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Linha temporal (telemetria). Uma ou duas séries com legenda; crosshair + tooltip. */
export function LineChart({ series, height = 180, format = (v: number) => v.toFixed(1), xFormat = (t: number) => new Date(t).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" }) }:
  { series: { name: string; points: { t: number; v: number }[]; dashed?: boolean }[]; height?: number; format?: (v: number) => string; xFormat?: (t: number) => string }) {
  const [hx, setHx] = useState<number | null>(null);
  const [box, W] = useWidth();
  const all = series.flatMap((s) => s.points);
  if (all.length < 2) return <p className="py-8 text-center text-sm text-ink-3">Telemetria insuficiente para o gráfico.</p>;
  const H = height, padL = 40, padB = 22, padT = 8;
  const t0 = Math.min(...all.map((p) => p.t)), t1 = Math.max(...all.map((p) => p.t));
  const max = niceMax(Math.max(...all.map((p) => p.v)));
  const x = (t: number) => padL + ((W - padL - 4) * (t - t0)) / Math.max(1, t1 - t0);
  const y = (v: number) => padT + (H - padB - padT) * (1 - v / max);
  const colors = ["#8b5cf6", "var(--series-2)", "var(--series-3)"];
  const nearest = (pts: { t: number; v: number }[], t: number) => pts.reduce((a, b) => (Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a), pts[0]);
  return (
    <div className="relative" ref={box}>
      {series.length > 1 && (
        <div className="mb-2 flex flex-wrap gap-3 text-xs text-ink-2">
          {series.map((s, i) => <span key={s.name} className="flex items-center gap-1.5"><span className="h-0.5 w-4" style={{ background: colors[i] }} />{s.name}</span>)}
        </div>
      )}
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full touch-none" role="img" aria-label="Gráfico de linha"
        onPointerMove={(e) => { const r = (e.currentTarget as SVGElement).getBoundingClientRect(); const px = ((e.clientX - r.left) / r.width) * W; setHx(t0 + ((px - padL) / (W - padL - 4)) * (t1 - t0)); }}
        onPointerLeave={() => setHx(null)}>
        {axisTicks(max, format).map((t) => (
          <g key={t}><line x1={padL} x2={W} y1={y(t)} y2={y(t)} stroke="#2b2b36" /><text x={padL - 6} y={y(t) + 4} textAnchor="end" fontSize={10} fill="#74748a">{format(t)}</text></g>
        ))}
        {xTicks(t0, t1, xFormat).map(([t, i]) => <text key={i} x={x(t)} y={H - 6} textAnchor={i === 0 ? "start" : i === 2 ? "end" : "middle"} fontSize={10} fill="#74748a">{xFormat(t)}</text>)}
        {series.map((s, i) => (
          <path key={s.name} d={s.points.map((p, j) => `${j ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join("")} fill="none" stroke={colors[i]} strokeWidth={2} strokeDasharray={s.dashed ? "4 4" : undefined} strokeLinejoin="round" />
        ))}
        {hx !== null && hx >= t0 && hx <= t1 && <line x1={x(hx)} x2={x(hx)} y1={padT} y2={H - padB} stroke="#a9a9b8" strokeWidth={1} strokeDasharray="2 3" />}
        {hx !== null && series.map((s, i) => { const p = s.points.length ? nearest(s.points, hx) : null; return p && <circle key={s.name} cx={x(p.t)} cy={y(p.v)} r={4} fill={colors[i]} stroke="#16161c" strokeWidth={2} />; })}
      </svg>
      {hx !== null && hx >= t0 && hx <= t1 && (
        <div className="pointer-events-none absolute top-6 rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-xs shadow-xl" style={{ left: `min(calc(${((x(hx)) / W) * 100}% + 8px), calc(100% - 140px))` }}>
          <div className="text-ink-2">{xFormat(hx)}</div>
          {series.map((s) => { const p = s.points.length ? nearest(s.points, hx) : null; return p && <div key={s.name} className="num">{s.name}: <b>{format(p.v)}</b></div>; })}
        </div>
      )}
    </div>
  );
}

/** Início, meio e fim do eixo de tempo, sem rótulos iguais sobrepostos. */
function xTicks(t0: number, t1: number, f: (t: number) => string): [number, number][] {
  const out: [number, number][] = [[t0, 0]];
  if (f((t0 + t1) / 2) !== f(t0) && f((t0 + t1) / 2) !== f(t1)) out.push([(t0 + t1) / 2, 1]);
  if (f(t1) !== f(t0)) out.push([t1, 2]);
  return out;
}

export function DataTable({ head, rows }: { head: string[]; rows: (string | number)[][] }) {
  return (
    <div className="max-h-64 overflow-auto">
      <table className="w-full text-xs">
        <thead><tr className="text-ink-3">{head.map((h) => <th key={h} className="px-2 py-1 text-left font-medium">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i} className="border-t border-line/60">{r.map((c, j) => <td key={j} className="num px-2 py-1">{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}
