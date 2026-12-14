"use client";
import { ReactNode, useEffect, useState } from "react";
import { STATUS_PT } from "@/lib/format";

export function cx(...c: (string | false | null | undefined)[]) { return c.filter(Boolean).join(" "); }

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-xl font-semibold tracking-tight md:text-2xl">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-2">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2 sm:max-w-[60%] sm:justify-end">{actions}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className, pad = true }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={cx("rounded-2xl border border-line bg-surface", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className={pad ? "p-4" : ""}>{children}</div>
    </section>
  );
}

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "danger" | "outline"; size?: "sm" | "md"; loading?: boolean };
export function Button({ variant = "outline", size = "md", loading, className, children, disabled, ...p }: BtnProps) {
  return (
    <button
      {...p}
      disabled={disabled || loading}
      className={cx(
        "inline-flex items-center justify-center gap-2 rounded-xl font-medium transition disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-3 text-xs" : "h-10 px-4 text-sm",
        variant === "primary" && "bg-accent text-white hover:bg-accent-3",
        variant === "outline" && "border border-line bg-surface-2 text-ink hover:border-accent/60",
        variant === "ghost" && "text-ink-2 hover:bg-surface-2 hover:text-ink",
        variant === "danger" && "bg-critical/90 text-white hover:bg-critical",
        className,
      )}
    >
      {loading && <span className="h-3 w-3 animate-spin rounded-full border-2 border-white/30 border-t-white" />}
      {children}
    </button>
  );
}

const TONES: Record<string, string> = {
  good: "bg-good/15 text-[#4fd166] ring-good/30",
  warning: "bg-warning/15 text-warning ring-warning/30",
  serious: "bg-serious/15 text-serious ring-serious/30",
  critical: "bg-critical/15 text-[#f07374] ring-critical/30",
  accent: "bg-accent/15 text-accent-2 ring-accent/30",
  neutral: "bg-surface-3 text-ink-2 ring-line",
};
export function Badge({ tone = "neutral", children, icon }: { tone?: keyof typeof TONES | string; children: ReactNode; icon?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", TONES[tone] || TONES.neutral)}>
      {icon && <span aria-hidden>{icon}</span>}{children}
    </span>
  );
}

const STATUS_TONE: Record<string, [string, string]> = {
  printing: ["accent", "▶"], idle: ["good", "●"], online: ["good", "●"], paused: ["warning", "❚❚"], finished: ["good", "✓"],
  error: ["critical", "!"], offline: ["neutral", "○"], maintenance: ["serious", "⚙"], preparing: ["accent", "…"], unknown: ["neutral", "?"],
};
/** Status sempre com ícone + texto (nunca só cor). */
export function StatusBadge({ status }: { status: string }) {
  const [tone, icon] = STATUS_TONE[status] || ["neutral", "•"];
  return <Badge tone={tone} icon={icon}>{STATUS_PT[status] || status}</Badge>;
}

const LEVEL: Record<string, [string, string, string]> = {
  info: ["neutral", "i", "Informação"], attention: ["warning", "▲", "Atenção"], alert: ["serious", "▲", "Alerta"], critical: ["critical", "⬣", "Crítico"],
};
export function LevelBadge({ level }: { level: string }) {
  const [t, i, l] = LEVEL[level] || LEVEL.info;
  return <Badge tone={t} icon={i}>{l}</Badge>;
}

export function BasisTag({ basis }: { basis?: string }) {
  if (!basis) return null;
  const map: Record<string, [string, string]> = { real: ["good", "Real"], estimated: ["warning", "Estimado"], demo: ["neutral", "Demonstrativo"] };
  const [t, l] = map[basis] || ["neutral", basis];
  return <Badge tone={t}>{l}</Badge>;
}

export function Field({ label, hint, children, className }: { label: string; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <label className={cx("flex flex-col gap-1.5", className)}>
      <span className="text-xs font-medium text-ink-2">{label}</span>
      {children}
      {hint && <span className="text-xs text-ink-3">{hint}</span>}
    </label>
  );
}
const baseInput = "h-10 rounded-xl border border-line bg-bg px-3 text-ink placeholder:text-ink-3 outline-none focus:border-accent focus:ring-2 focus:ring-accent/25";
export const inputCls = baseInput + " w-full";
/** Largura explícita (w-36, min-w-0…) substitui w-full em vez de competir com ela na ordem do CSS. */
const fieldCls = (c?: string) => cx(baseInput, /(^|\s)!?(w-|min-w-|flex-1)/.test(c || "") ? "" : "w-full", c);
export function Input(p: React.InputHTMLAttributes<HTMLInputElement>) { return <input {...p} className={fieldCls(p.className)} />; }
export function Select({ options, ...p }: React.SelectHTMLAttributes<HTMLSelectElement> & { options: (string | [string, string])[] }) {
  return (
    <select {...p} className={cx(fieldCls(p.className), "pr-8")}>
      {options.map((o) => { const [v, l] = Array.isArray(o) ? o : [o, o]; return <option key={v} value={v}>{l}</option>; })}
    </select>
  );
}
export function Textarea(p: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...p} className={cx(fieldCls(p.className), "h-auto min-h-20 py-2")} />;
}

export function Modal({ open, onClose, title, children, footer, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/70 backdrop-blur-sm sm:items-center sm:p-4" onClick={onClose}>
      <div role="dialog" aria-modal aria-label={title} onClick={(e) => e.stopPropagation()}
        className={cx("safe-b flex max-h-[92vh] w-full flex-col rounded-t-2xl border border-line bg-surface sm:rounded-2xl", wide ? "sm:max-w-3xl" : "sm:max-w-lg")}>
        <header className="flex items-center justify-between border-b border-line px-5 py-4">
          <h3 className="font-semibold">{title}</h3>
          <button onClick={onClose} className="rounded-lg p-1 text-ink-2 hover:bg-surface-2" aria-label="Fechar">✕</button>
        </header>
        <div className="overflow-y-auto p-5">{children}</div>
        {footer && <footer className="flex justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer>}
      </div>
    </div>
  );
}

/** Confirmação explícita para ações destrutivas/críticas. */
export function useConfirm() {
  const [state, setState] = useState<{ title: string; message: ReactNode; danger?: boolean; word?: string; resolve: (v: boolean) => void } | null>(null);
  const [typed, setTyped] = useState("");
  const confirm = (title: string, message: ReactNode, opts: { danger?: boolean; word?: string } = {}) =>
    new Promise<boolean>((resolve) => { setTyped(""); setState({ title, message, ...opts, resolve }); });
  const close = (v: boolean) => { state?.resolve(v); setState(null); };
  const dialog = (
    <Modal open={!!state} onClose={() => close(false)} title={state?.title || ""}
      footer={<>
        <Button variant="ghost" onClick={() => close(false)}>Voltar</Button>
        <Button variant={state?.danger ? "danger" : "primary"} disabled={!!state?.word && typed.trim().toUpperCase() !== state.word} onClick={() => close(true)}>Confirmar</Button>
      </>}>
      <div className="space-y-3 text-sm text-ink-2">
        {state?.message}
        {state?.word && <Field label={`Digite ${state.word} para confirmar`}><Input value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus /></Field>}
      </div>
    </Modal>
  );
  return { confirm, dialog };
}

let toastFn: ((m: string, tone?: string) => void) | null = null;
export function toast(m: string, tone: "good" | "critical" | "neutral" = "neutral") { toastFn?.(m, tone); }
export function Toaster() {
  const [items, setItems] = useState<{ id: number; m: string; tone: string }[]>([]);
  useEffect(() => {
    toastFn = (m, tone = "neutral") => {
      const id = Date.now() + Math.random();
      setItems((x) => [...x, { id, m, tone }]);
      setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 5000);
    };
    return () => { toastFn = null; };
  }, []);
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[60] flex max-w-sm flex-col gap-2" aria-live="polite">
      {items.map((i) => (
        <div key={i.id} className={cx("pointer-events-auto rounded-xl border px-4 py-3 text-sm shadow-xl",
          i.tone === "critical" ? "border-critical/40 bg-[#2a1416]" : i.tone === "good" ? "border-good/40 bg-[#11231a]" : "border-line bg-surface-2")}>
          {i.m}
        </div>
      ))}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-line px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mt-2 max-w-md text-sm text-ink-2">{children}</div>}
    </div>
  );
}

export function Loading() { return <div className="py-10 text-center text-sm text-ink-3">Carregando…</div>; }
export function ErrorBox({ error }: { error?: string | null }) {
  if (!error) return null;
  return <div className="mb-4 rounded-xl border border-critical/40 bg-critical/10 px-4 py-3 text-sm text-[#f3a0a1]">{error}</div>;
}

export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: boolean }) {
  return (
    <div className="-mx-4 overflow-x-auto px-4">
      <table className="w-full min-w-[600px] text-left text-sm">
        <thead><tr className="border-b border-line text-xs uppercase tracking-wide text-ink-3">{head.map((h, i) => <th key={i} className="px-2 py-2 font-medium">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-line/60">{children}</tbody>
      </table>
      {empty && <p className="py-6 text-center text-sm text-ink-3">Nenhum registro.</p>}
    </div>
  );
}
export const td = "px-2 py-2.5 align-middle";

export function Tabs({ tabs, value, onChange }: { tabs: [string, string][]; value: string; onChange: (v: string) => void }) {
  return (
    <div className="mb-4 flex gap-1 overflow-x-auto rounded-xl border border-line bg-surface p-1">
      {tabs.map(([k, l]) => (
        <button key={k} onClick={() => onChange(k)} className={cx("whitespace-nowrap rounded-lg px-3 py-1.5 text-sm", value === k ? "bg-accent text-white" : "text-ink-2 hover:text-ink")}>{l}</button>
      ))}
    </div>
  );
}

export function Kpi({ label, value, sub, basis }: { label: string; value: ReactNode; sub?: ReactNode; basis?: string }) {
  return (
    <div className="rounded-2xl border border-line bg-surface p-4">
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium text-ink-2">{label}</span>
        <BasisTag basis={basis} />
      </div>
      <div className="num mt-2 text-2xl font-semibold tracking-tight">{value}</div>
      {sub && <div className="mt-1 text-xs text-ink-3">{sub}</div>}
    </div>
  );
}

export function Progress({ value }: { value?: number | null }) {
  const v = Math.max(0, Math.min(100, value || 0));
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-3" role="progressbar" aria-valuenow={v} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full rounded-full bg-accent" style={{ width: `${v}%` }} />
    </div>
  );
}
