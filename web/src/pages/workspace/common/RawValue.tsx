import type { ReactNode } from "react";
import { Num } from "@/components/Num";
import { cn } from "@/lib/utils";

/**
 * Renders any JSON value from the API as-is, so fields the UI has no dedicated view for are shown raw, never
 * dropped. Numbers go through <Num> (unit "none", source = the JSON path); nothing is reformatted or rounded.
 */
export function RawValue({
  value,
  source,
  depth = 0,
  className,
}: {
  value: unknown;
  source: string;
  depth?: number;
  className?: string;
}): ReactNode {
  if (value === null || value === undefined) {
    return (
      <span className={cn("font-mono text-xs text-fg-subtle", className)}>
        {value === null ? "null" : "undefined"}
      </span>
    );
  }
  if (typeof value === "number")
    return (
      <Num
        value={value}
        unit="none"
        source={source}
        className={cn("font-mono text-xs", className)}
      />
    );
  if (typeof value === "boolean")
    return (
      <span className={cn("font-mono text-xs", className)}>
        {String(value)}
      </span>
    );
  if (typeof value === "string")
    return (
      <span className={cn("break-words text-xs", className)}>{value}</span>
    );
  if (Array.isArray(value)) {
    if (value.length === 0)
      return <span className="font-mono text-xs text-fg-subtle">[]</span>;
    if (
      value.every(
        (v) => v === null || ["string", "number", "boolean"].includes(typeof v),
      )
    ) {
      return (
        <span className={cn("text-xs", className)}>
          [
          {value.map((v, i) => (
            <span key={i}>
              {i > 0 && ", "}
              <RawValue
                value={v}
                source={`${source}[${i}]`}
                depth={depth + 1}
              />
            </span>
          ))}
          ]
        </span>
      );
    }
    return (
      <Collapsible
        label={`${value.length} item${value.length === 1 ? "" : "s"}`}
        open={depth < 1}
      >
        <ol className="flex flex-col gap-1 border-l border-border pl-3">
          {value.map((v, i) => (
            <li key={i} className="text-xs">
              <RawValue
                value={v}
                source={`${source}[${i}]`}
                depth={depth + 1}
              />
            </li>
          ))}
        </ol>
      </Collapsible>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    if (entries.length === 0)
      return <span className="font-mono text-xs text-fg-subtle">{"{}"}</span>;
    const body = (
      <dl
        className={cn(
          "grid grid-cols-[minmax(6rem,max-content)_1fr] gap-x-3 gap-y-0.5",
          depth > 0 && "border-l border-border pl-3",
          className,
        )}
      >
        {entries.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="font-mono text-2xs text-fg-muted break-all">{k}</dt>
            <dd className="min-w-0">
              <RawValue value={v} source={`${source}.${k}`} depth={depth + 1} />
            </dd>
          </div>
        ))}
      </dl>
    );
    return depth < 2 ? (
      body
    ) : (
      <Collapsible
        label={`${entries.length} field${entries.length === 1 ? "" : "s"}`}
      >
        {body}
      </Collapsible>
    );
  }
  return <span className="font-mono text-xs">{String(value)}</span>;
}

function Collapsible({
  label,
  open,
  children,
}: {
  label: string;
  open?: boolean;
  children: ReactNode;
}) {
  return (
    <details open={open} className="group">
      <summary className="cursor-pointer select-none font-mono text-2xs text-fg-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-ring">
        {label}
      </summary>
      <div className="mt-1">{children}</div>
    </details>
  );
}

/** Fields of `obj` not in `known`: what a dedicated view does not render yet, shown raw instead of dropped. */
export function UnknownFields({
  obj,
  known,
  source,
  title = "Other fields (raw)",
}: {
  obj: unknown;
  known: readonly string[];
  source: string;
  title?: string;
}) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return null;
  const rest = Object.fromEntries(
    Object.entries(obj as Record<string, unknown>).filter(
      ([k]) => !known.includes(k),
    ),
  );
  if (Object.keys(rest).length === 0) return null;
  return (
    <details
      className="rounded-md border border-border bg-surface-2/40 px-3 py-2"
      data-testid="unknown-fields"
    >
      <summary className="cursor-pointer text-xs font-medium text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
        {title}: {Object.keys(rest).join(", ")}
      </summary>
      <div className="mt-2">
        <RawValue value={rest} source={source} />
      </div>
    </details>
  );
}
