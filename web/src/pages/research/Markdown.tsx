import { Fragment, type ReactNode } from "react";
import { DataTable } from "@/pages/workspace/common/bits";

/** Inline markdown: `code` and **bold** only; everything else verbatim. */
function inline(text: string): ReactNode {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((p, i) =>
    p.startsWith("`") && p.endsWith("`") && p.length > 1 ? (
      <code key={i} className="rounded-sm bg-surface-2 px-1 font-mono text-[0.92em]">
        {p.slice(1, -1)}
      </code>
    ) : p.startsWith("**") && p.endsWith("**") && p.length > 3 ? (
      <strong key={i}>{p.slice(2, -2)}</strong>
    ) : (
      <Fragment key={i}>{p}</Fragment>
    ),
  );
}

/**
 * Minimal markdown for the repo's own docs (PLAN.md, LIMITATIONS.md, BENCHMARKS.md): headings, paragraphs,
 * bullet lists, pipe tables and code fences. Text is rendered verbatim; nothing is summarised.
 */
export function Markdown({ text, label }: { text: string; label: string }) {
  const lines = text.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let i = 0;
  let key = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    if (line.startsWith("```")) {
      const body: string[] = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      blocks.push(
        <pre key={key++} className="overflow-x-auto rounded-md bg-surface-2 px-3 py-2 font-mono text-2xs">
          {body.join("\n")}
        </pre>,
      );
      continue;
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line);
    if (h) {
      const lvl = h[1].length;
      const cls =
        lvl <= 1
          ? "text-base font-semibold"
          : lvl === 2
            ? "mt-2 text-sm font-semibold"
            : "text-xs font-semibold uppercase tracking-wide text-fg-muted";
      blocks.push(
        <div key={key++} role="heading" aria-level={Math.min(6, lvl + 2)} className={cls}>
          {inline(h[2])}
        </div>,
      );
      i++;
      continue;
    }
    if (line.trim().startsWith("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[i + 1])) {
      const split = (l: string) =>
        l
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const header = split(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(split(lines[i++]));
      blocks.push(
        <DataTable key={key++} label={`${label} table`}>
          <thead>
            <tr>
              {header.map((c, j) => (
                <th key={j} scope="col">
                  {inline(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri}>
                {r.map((c, j) => (
                  <td key={j}>{inline(c)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </DataTable>,
      );
      continue;
    }
    if (/^\s*[-*] /.test(line)) {
      const items: string[] = [];
      while (i < lines.length && (/^\s*[-*] /.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && items.length))) {
        if (/^\s*[-*] /.test(lines[i])) items.push(lines[i].replace(/^\s*[-*] /, ""));
        else items[items.length - 1] += " " + lines[i].trim();
        i++;
      }
      blocks.push(
        <ul key={key++} className="list-disc pl-5">
          {items.map((it, j) => (
            <li key={j}>{inline(it)}</li>
          ))}
        </ul>,
      );
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|\s*[-*] |\s*\|)/.test(lines[i])) para.push(lines[i++]);
    if (!para.length) para.push(lines[i++]);
    blocks.push(<p key={key++}>{inline(para.join(" "))}</p>);
  }
  return (
    <div className="flex flex-col gap-2 text-xs leading-relaxed" aria-label={label}>
      {blocks}
    </div>
  );
}
