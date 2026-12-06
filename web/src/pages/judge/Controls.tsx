import { useQuery } from "@tanstack/react-query";
import { FilePlus2, RotateCcw, X } from "lucide-react";
import { useState, type Dispatch, type SetStateAction } from "react";
import { api } from "@/api/client";
import { isReplay } from "@/api/config";
import type { Document, ProjectState, RecomputeRequest } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Term } from "@/components/Term";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { dayToDate } from "@/lib/derive";
import { formatValue } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface Baseline {
  milestone: string;
  requiredDay: number;
  targetPct?: number;
  delayPerDay?: number;
}

export interface JudgeState {
  deadline?: number;
  targetPct?: number;
  leversOff: string[];
  prices: Record<string, number>;
  delayPerDay?: number;
  docs: Document[];
}

const DEADLINE_SPAN = 20; // days either side of the required day offered by the slider (a control range, not data)
const DELAY_SPAN = 4;
const TARGET_MIN = 50; // UI_BRIEF: reliability target slider 50-99%
const TARGET_MAX = 99; // the delay-cost slider goes up to this multiple of the project's own rate

function describe(body: RecomputeRequest, project?: ProjectState): string {
  const parts: string[] = [];
  if (body.deadline_day !== undefined) parts.push(`deadline day ${body.deadline_day}`);
  if (body.target !== undefined) parts.push(`target ${formatValue(body.target, "prob", 0)}`);
  for (const id of body.levers_off ?? []) parts.push(`without ${project?.levers.find((l) => l.id === id)?.name ?? id}`);
  for (const [id, v] of Object.entries(body.lever_prices ?? {}))
    parts.push(`${project?.levers.find((l) => l.id === id)?.name ?? id} at ${formatValue(v, "usd")}`);
  if (body.delay_cost) parts.push(`delay cost ${formatValue(body.delay_cost.usd_per_day, "usd")}/day`);
  if (body.documents?.length) parts.push(`${body.documents.length} injected document(s)`);
  return parts.length ? parts.join(", ") : "baseline (no change)";
}

export function Controls({
  state,
  setState,
  baseline,
  project,
  replayBodies,
  onPreset,
  onReset,
}: {
  state: JudgeState;
  setState: Dispatch<SetStateAction<JudgeState>>;
  baseline: Baseline;
  project: ProjectState;
  replayBodies?: RecomputeRequest[];
  onPreset: (b: RecomputeRequest) => void;
  onReset: () => void;
}) {
  const dl = state.deadline ?? baseline.requiredDay;
  const lo = Math.max(1, baseline.requiredDay - DEADLINE_SPAN);
  const hi = baseline.requiredDay + DEADLINE_SPAN;
  return (
    <div className="flex flex-col gap-4 xl:sticky xl:top-20">
      {replayBodies && (
        <Card>
          <CardHeader>
            <CardTitle>Recorded scenarios</CardTitle>
            <CardDescription>
              Replay mode can only show recompute responses that were recorded from the real API. Pick one, or set the controls to match one.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex max-h-80 flex-col gap-1 overflow-y-auto">
            {replayBodies.length === 0 ? (
              <EmptyState title="No recorded scenarios" reason="The replay manifest has no POST /api/recompute recordings." />
            ) : (
              replayBodies.map((b, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => onPreset(b)}
                  className="rounded-md px-2 py-1.5 text-left text-xs hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring"
                >
                  {describe(b, project)}
                </button>
              ))
            )}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle>Inputs</CardTitle>
            <Button size="sm" variant="ghost" onClick={onReset}>
              <RotateCcw /> Reset
            </Button>
          </div>
          <CardDescription>
            Each change is sent to POST /api/recompute after half a second. Only fields that differ from the project are sent.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-5">
          <div className="flex flex-col gap-2">
            <div className="flex items-baseline justify-between">
              <Label htmlFor="judge-deadline">Deadline for {baseline.milestone}</Label>
              <span className="text-sm font-medium tabular">
                day {dl} <span className="text-xs font-normal text-fg-muted">({dayToDate(dl, project.day0_date) ?? "date n/a"})</span>
              </span>
            </div>
            <Slider
              id="judge-deadline"
              aria-label="Deadline day"
              min={lo}
              max={hi}
              step={1}
              value={[dl]}
              onValueChange={([v]) => setState((s) => ({ ...s, deadline: v }))}
            />
            <div className="text-2xs text-fg-subtle">the project requires day {baseline.requiredDay}</div>
          </div>

          <div className="flex flex-col gap-2">
            <div className="flex items-baseline justify-between">
              <Label htmlFor="judge-target">
                Reliability target (<Term id="lcb">LCB</Term> must reach it)
              </Label>
              <span className="text-sm font-medium tabular">{state.targetPct !== undefined ? `${state.targetPct}%` : "n/a"}</span>
            </div>
            <Slider
              id="judge-target"
              aria-label="Reliability target in percent"
              min={TARGET_MIN}
              max={TARGET_MAX}
              step={1}
              value={[state.targetPct ?? TARGET_MIN]}
              onValueChange={([v]) => setState((s) => ({ ...s, targetPct: v }))}
            />
            <div className="text-2xs text-fg-subtle">
              {baseline.targetPct !== undefined ? `the project's target is ${baseline.targetPct}%` : "the project states no target"}
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <div className="flex items-baseline justify-between">
              <Label htmlFor="judge-delay">Delay cost per day late</Label>
              <span className="text-sm font-medium tabular">
                {state.delayPerDay !== undefined ? formatValue(state.delayPerDay, "usd") : "n/a"}
              </span>
            </div>
            {baseline.delayPerDay ? (
              <Slider
                id="judge-delay"
                aria-label="Delay cost in US dollars per day"
                min={0}
                max={baseline.delayPerDay * DELAY_SPAN}
                step={baseline.delayPerDay / 40}
                value={[state.delayPerDay ?? baseline.delayPerDay]}
                onValueChange={([v]) => setState((s) => ({ ...s, delayPerDay: v }))}
              />
            ) : (
              <Input
                id="judge-delay"
                type="number"
                min={0}
                inputMode="decimal"
                value={state.delayPerDay ?? ""}
                onChange={(e) => setState((s) => ({ ...s, delayPerDay: e.target.value === "" ? undefined : Number(e.target.value) }))}
              />
            )}
            <div className="text-2xs text-fg-subtle">
              {baseline.delayPerDay !== undefined ? `the project's rate is ${formatValue(baseline.delayPerDay, "usd")}/day` : "the project states no delay cost"}
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Levers</CardTitle>
          <CardDescription>Switch a lever off to remove it from every analyzer's candidate set, or edit its price.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col divide-y divide-border">
          {project.levers.map((lv) => {
            const off = state.leversOff.includes(lv.id);
            const price = state.prices[lv.id] ?? lv.cost_usd;
            return (
              <div key={lv.id} className={cn("flex items-center gap-3 py-2", off && "opacity-60")}>
                <Switch
                  id={`lever-${lv.id}`}
                  checked={!off}
                  onCheckedChange={(on) =>
                    setState((s) => ({ ...s, leversOff: on ? s.leversOff.filter((x) => x !== lv.id) : [...s.leversOff, lv.id] }))
                  }
                  aria-label={`${lv.name}: ${off ? "off" : "on"}`}
                />
                <label htmlFor={`lever-${lv.id}`} className="min-w-0 flex-1 text-xs">
                  <span className="block truncate font-medium">{lv.name}</span>
                  <span className="text-fg-subtle">
                    {lv.kind} {lv.target} by {lv.effect_days} d{lv.valid_until_day != null && `; until day ${lv.valid_until_day}`}
                  </span>
                </label>
                <PriceInput
                  value={price}
                  base={lv.cost_usd}
                  disabled={off}
                  label={`Price of ${lv.name} in US dollars`}
                  onCommit={(v) => setState((s) => ({ ...s, prices: { ...s.prices, [lv.id]: v } }))}
                />
              </div>
            );
          })}
        </CardContent>
      </Card>

      <EvidenceInjector state={state} setState={setState} project={project} />
    </div>
  );
}

function PriceInput({ value, base, disabled, label, onCommit }: { value: number; base: number; disabled: boolean; label: string; onCommit: (v: number) => void }) {
  const [text, setText] = useState(String(value));
  const [last, setLast] = useState(value);
  if (value !== last) {
    setLast(value);
    setText(String(value));
  }
  const commit = () => {
    const v = Number(text);
    if (text.trim() !== "" && Number.isFinite(v) && v >= 0) onCommit(v);
    else setText(String(value));
  };
  return (
    <div className="flex items-center gap-1">
      <span className="text-xs text-fg-subtle">$</span>
      <Input
        aria-label={label}
        className={cn("h-8 w-24 text-right text-xs tabular", value !== base && "border-accent")}
        inputMode="decimal"
        value={text}
        disabled={disabled}
        onChange={(e) => setText(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
        }}
      />
    </div>
  );
}

function sampleList(data: unknown): Document[] {
  const arr = Array.isArray(data) ? data : data && typeof data === "object" ? (data as { samples?: unknown }).samples : undefined;
  return Array.isArray(arr) ? (arr as Document[]).filter((d) => d && typeof d.text === "string") : [];
}

function EvidenceInjector({ state, setState, project }: { state: JudgeState; setState: Dispatch<SetStateAction<JudgeState>>; project: ProjectState }) {
  const samples = useQuery({ queryKey: [isReplay() ? "replay" : "live", "evidence-samples"], queryFn: ({ signal }) => api.evidenceSamples(signal), retry: false });
  const [subject, setSubject] = useState("");
  const [sender, setSender] = useState("");
  const [text, setText] = useState("");
  const [preview, setPreview] = useState<{ doc: string; data?: unknown; error?: unknown } | null>(null);
  const list = sampleList(samples.data);
  const add = (d: Document) => setState((s) => ({ ...s, docs: [...s.docs.filter((x) => x.doc_id !== d.doc_id), d] }));
  const nextId = `JUDGE-${state.docs.length + 1}`;
  async function runPreview(d: Document) {
    setPreview({ doc: d.doc_id });
    try {
      setPreview({ doc: d.doc_id, data: await api.evidencePreview(d) });
    } catch (e) {
      setPreview({ doc: d.doc_id, error: e });
    }
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Inject evidence</CardTitle>
        <CardDescription>Add a synthetic email to the project copy. Preview what it changes, then recompute with it.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div>
          <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Prepared samples (from the backend)</div>
          {samples.isLoading ? (
            <LoadingState label="Loading samples (GET /api/evidence/samples)" rows={1} />
          ) : samples.isError ? (
            <ErrorState error={samples.error} />
          ) : list.length === 0 ? (
            <EmptyState title="No prepared samples" reason="The backend returned no sample documents." />
          ) : (
            <ul className="flex flex-col gap-1.5">
              {list.map((d) => (
                <li key={d.doc_id} className="rounded-md border border-border px-2.5 py-2 text-xs">
                  <div className="font-medium">{d.subject || d.doc_id}</div>
                  <div className="line-clamp-2 text-fg-muted">{d.text}</div>
                  <div className="mt-1 flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => void runPreview(d)}>
                      Preview
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => add(d)} disabled={state.docs.some((x) => x.doc_id === d.doc_id)}>
                      <FilePlus2 /> Inject
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!text.trim()) return;
            add({ doc_id: nextId, kind: "email", sender: sender.trim() || "judge@example.invalid", sent_day: project.today, subject: subject.trim(), text });
            setText("");
            setSubject("");
          }}
        >
          <div className="text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Free text (synthetic email)</div>
          <Label htmlFor="ev-sender">Sender</Label>
          <Input id="ev-sender" value={sender} onChange={(e) => setSender(e.target.value)} placeholder="vendor@example.invalid" />
          <Label htmlFor="ev-subject">Subject</Label>
          <Input id="ev-subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
          <Label htmlFor="ev-text">Body</Label>
          <Textarea id="ev-text" value={text} onChange={(e) => setText(e.target.value)} rows={4} />
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!text.trim()}
              onClick={() => void runPreview({ doc_id: nextId, kind: "email", sender: sender.trim() || "judge@example.invalid", sent_day: project.today, subject, text })}
            >
              Preview
            </Button>
            <Button type="submit" size="sm" variant="accent" disabled={!text.trim()}>
              <FilePlus2 /> Inject as {nextId}
            </Button>
          </div>
        </form>
        {preview && (
          <div className="rounded-md border border-border px-2.5 py-2 text-xs">
            <div className="mb-1 font-medium">Preview of {preview.doc} (POST /api/evidence/preview)</div>
            {preview.error ? <ErrorState error={preview.error} /> : preview.data === undefined ? <LoadingState rows={1} /> : <PreviewBody data={preview.data} />}
          </div>
        )}
        {state.docs.length > 0 && (
          <div>
            <div className="mb-1 text-2xs font-semibold uppercase tracking-wide text-fg-subtle">Injected into this recompute</div>
            <ul className="flex flex-col gap-1">
              {state.docs.map((d) => (
                <li key={d.doc_id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate">
                    <span className="font-mono">{d.doc_id}</span> {d.subject}
                  </span>
                  <Button size="icon" variant="ghost" aria-label={`Remove ${d.doc_id}`} onClick={() => setState((s) => ({ ...s, docs: s.docs.filter((x) => x.doc_id !== d.doc_id) }))}>
                    <X />
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function PreviewBody({ data }: { data: unknown }) {
  if (!data || typeof data !== "object") return <div className="text-fg-muted">Empty preview.</div>;
  const o = data as Record<string, unknown>;
  const claims = Array.isArray(o.claims) ? (o.claims as { id?: string; subject?: string; attribute?: string; value?: unknown; source?: { quote?: string } }[]) : [];
  const listKeys = Object.entries(o).filter(([k, v]) => k !== "claims" && Array.isArray(v)) as [string, unknown[]][];
  return (
    <div className="flex flex-col gap-1.5">
      <div className="text-fg-muted">{claims.length} claim(s) extracted</div>
      {claims.slice(0, 6).map((c, i) => (
        <div key={c.id ?? i} className="border-l-2 border-accent pl-2">
          <span className="font-medium">
            {c.subject}.{c.attribute}
          </span>{" "}
          {c.source?.quote && <span className="text-fg-muted">“{c.source.quote}”</span>}
        </div>
      ))}
      {listKeys.map(([k, v]) => (
        <div key={k} className="text-fg-muted">
          {k}: {v.length === 0 ? "none" : v.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).join("; ")}
        </div>
      ))}
    </div>
  );
}
