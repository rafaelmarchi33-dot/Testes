"use client";
import { Fragment, ReactNode } from "react";

/** Renderizador mínimo e seguro (sem HTML bruto) para respostas do assistente. */
function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|_[^_]+_|`[^`]+`)/g;
  let last = 0, m: RegExpExecArray | null, i = 0;
  const clean = text.replace(/<\/?sub>/g, "");
  while ((m = re.exec(clean))) {
    if (m.index > last) out.push(clean.slice(last, m.index));
    const t = m[0];
    if (t.startsWith("**")) out.push(<b key={i++}>{t.slice(2, -2)}</b>);
    else if (t.startsWith("`")) out.push(<code key={i++} className="rounded bg-bg px-1">{t.slice(1, -1)}</code>);
    else out.push(<i key={i++} className="text-ink-2">{t.slice(1, -1)}</i>);
    last = m.index + t.length;
  }
  if (last < clean.length) out.push(clean.slice(last));
  return out;
}

export function Markdown({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: ReactNode[] = [];
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (l.trim().startsWith("|")) {
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        const cells = lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        if (!cells.every((c) => /^:?-+:?$/.test(c))) rows.push(cells);
        i++;
      }
      i--;
      blocks.push(
        <div key={i} className="my-2 overflow-x-auto"><table className="w-full text-xs">
          <thead><tr>{rows[0]?.map((c, j) => <th key={j} className="border-b border-line px-2 py-1 text-left font-medium text-ink-2">{inline(c)}</th>)}</tr></thead>
          <tbody>{rows.slice(1).map((r, k) => <tr key={k} className="border-b border-line/50">{r.map((c, j) => <td key={j} className="num px-2 py-1">{inline(c)}</td>)}</tr>)}</tbody>
        </table></div>,
      );
    } else if (/^\s*[-*] /.test(l)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*] /.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*] /, ""));
      i--;
      blocks.push(<ul key={i} className="my-1 list-disc pl-5">{items.map((t, k) => <li key={k}>{inline(t)}</li>)}</ul>);
    } else if (/^#{1,4} /.test(l)) {
      blocks.push(<p key={i} className="mt-2 font-semibold">{inline(l.replace(/^#+ /, ""))}</p>);
    } else if (l.trim()) {
      blocks.push(<p key={i} className="my-1">{inline(l)}</p>);
    } else blocks.push(<Fragment key={i} />);
  }
  return <div className="text-sm leading-relaxed">{blocks}</div>;
}
