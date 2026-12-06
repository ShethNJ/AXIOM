import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Eye, Loader2, Play, Sparkles } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { ReplayMissError } from "@/api/client";
import { Num } from "@/components/Num";
import { ErrorState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { DecisionView } from "./Decision";
import { EXAMPLE_PROMPTS } from "./examples";
import {
  jobKeys,
  jobsApi,
  type CompileOut,
  type JobOut,
  type JobProgram,
} from "./jobsApi";
import { NeedsHumanCallout } from "./NeedsHuman";
import { PrimitiveFields } from "./Primitive";

function recordedTexts(err: unknown): string[] {
  if (!(err instanceof ReplayMissError)) return [];
  return err.recorded
    .map((b) =>
      b && typeof b === "object" && "text" in b
        ? String((b as { text: unknown }).text)
        : null,
    )
    .filter((t): t is string => !!t);
}

function ProgramPreview({
  program,
  source,
}: {
  program: JobProgram;
  source: string;
}) {
  return (
    <div
      className="flex flex-col gap-3 rounded-md border border-border px-4 py-3"
      data-testid="compile-preview"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-fg-muted">
        <span>
          objective{" "}
          <code className="font-mono text-sm font-semibold text-fg">
            {program.objective}
          </code>
        </span>
        <span>
          compiler <code className="font-mono text-fg">{program.compiler}</code>
        </span>
        <span>
          confidence{" "}
          <Num
            value={program.confidence}
            unit="ratio"
            source={`${source}.confidence`}
          />
        </span>
        <span>
          job id <code className="font-mono text-fg">{program.job_id}</code>
        </span>
      </div>
      <div>
        <div className="mb-1.5 text-2xs font-medium uppercase tracking-wide text-fg-muted">
          Primitives ({program.constraints.length})
        </div>
        {program.constraints.length ? (
          <ul className="grid gap-2 sm:grid-cols-2">
            {program.constraints.map((c, i) => (
              <li
                key={i}
                className="rounded-md border border-border bg-surface-2/40 px-3 py-2"
              >
                <PrimitiveFields p={c} source={`${source}.constraints[${i}]`} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-fg-muted">
            No typed constraints: the objective alone defines this job.
          </p>
        )}
      </div>
      {program.sub_jobs?.length > 0 && (
        <div>
          <div className="mb-1.5 text-2xs font-medium uppercase tracking-wide text-fg-muted">
            Sub-jobs ({program.sub_jobs.length})
          </div>
          <ol className="flex flex-col gap-2 border-l border-border pl-3">
            {program.sub_jobs.map((s, i) => (
              <li key={i}>
                <p className="text-xs italic">{s.raw_text}</p>
                <ProgramPreview
                  program={s}
                  source={`${source}.sub_jobs[${i}]`}
                />
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

export function CompileResult({ out }: { out: CompileOut }) {
  if (out.needs_human || !out.ok || !out.program) {
    return (
      <NeedsHumanCallout
        title="Not compiled: needs a human"
        reason={out.reason}
        question={out.question ?? null}
      />
    );
  }
  return <ProgramPreview program={out.program} source="compile.program" />;
}

/** Natural-language job box: preview (POST /api/compile, no execution) and run (POST /api/jobs). */
export function Composer({
  onRan,
  readOnlyReason,
}: {
  onRan: (out: JobOut) => void;
  readOnlyReason?: string | null;
}) {
  const qc = useQueryClient();
  const id = useId();
  const [text, setText] = useState("");
  const compile = useMutation({
    mutationFn: (t: string) => jobsApi.compile(t),
  });
  const run = useMutation({
    mutationFn: (t: string) => jobsApi.run(t),
    onSuccess: (out) => {
      void qc.invalidateQueries({ queryKey: jobKeys.all() });
      if (out.job_id)
        void qc.invalidateQueries({ queryKey: jobKeys.detail(out.job_id) });
      onRan(out);
    },
  });
  const busy = compile.isPending || run.isPending;
  const trimmed = text.trim();

  const pick = (t: string) => {
    setText(t);
    compile.reset();
    run.reset();
  };
  const onPreview = (e: FormEvent) => {
    e.preventDefault();
    if (trimmed) compile.mutate(trimmed);
  };
  const recorded = [
    ...recordedTexts(compile.error),
    ...recordedTexts(run.error),
  ];

  return (
    <form
      onSubmit={onPreview}
      className="flex flex-col gap-3"
      aria-describedby={`${id}-hint`}
    >
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${id}-text`}>Describe the job</Label>
        <Textarea
          id={`${id}-text`}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="e.g. Chase every submittal more than a week late"
          rows={3}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && trimmed) {
              e.preventDefault();
              compile.mutate(trimmed);
            }
          }}
        />
        <p id={`${id}-hint`} className="text-xs text-fg-muted">
          Preview compiles the text to a typed program without running anything
          (Ctrl+Enter). Run executes it on the backend; actions that contact
          anyone wait for a human approval.
        </p>
      </div>
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-1.5 text-2xs font-medium uppercase tracking-wide text-fg-muted">
          <Sparkles className="size-3.5" aria-hidden /> Example jobs the
          compiler understands
        </div>
        <ul className="flex flex-wrap gap-1.5" aria-label="Example jobs">
          {EXAMPLE_PROMPTS.map((ex) => (
            <li key={ex.text} className="max-w-full">
              <button
                type="button"
                onClick={() => pick(ex.text)}
                className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-border-strong bg-surface px-2.5 py-1 text-left text-xs hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-ring"
                title={ex.kind}
              >
                <span className="truncate">{ex.text}</span>
                <span className="shrink-0 text-2xs text-fg-subtle">
                  {ex.kind}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="outline" disabled={!trimmed || busy}>
          {compile.isPending ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden
            />
          ) : (
            <Eye aria-hidden />
          )}
          Preview program
        </Button>
        <Button
          type="button"
          variant="accent"
          disabled={!trimmed || busy || !!readOnlyReason}
          onClick={() => trimmed && run.mutate(trimmed)}
        >
          {run.isPending ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden
            />
          ) : (
            <Play aria-hidden />
          )}
          Run job
        </Button>
        {readOnlyReason && (
          <span className="text-xs text-fg-muted">{readOnlyReason}</span>
        )}
      </div>
      <div aria-live="polite" className="flex flex-col gap-3">
        {compile.isError && <ErrorState error={compile.error} />}
        {compile.data && <CompileResult out={compile.data} />}
        {run.isError && <ErrorState error={run.error} />}
        {run.data && !run.data.job_id && (
          <div className="flex flex-col gap-2" data-testid="run-result">
            <Badge variant="neutral" className="self-start normal-case">
              not stored: the job did not compile, so no job store was created
            </Badge>
            <DecisionView
              envelope={run.data.envelope}
              program={null}
              source="run.envelope"
            />
          </div>
        )}
        {recorded.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <div className="text-xs text-fg-muted">
              This replay recording has responses for these jobs:
            </div>
            <div className="flex flex-wrap gap-1.5">
              {[...new Set(recorded)].map((t) => (
                <Button
                  key={t}
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => pick(t)}
                >
                  {t}
                </Button>
              ))}
            </div>
          </div>
        )}
      </div>
    </form>
  );
}
