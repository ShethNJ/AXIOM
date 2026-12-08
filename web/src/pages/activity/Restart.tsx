import { useMutation } from "@tanstack/react-query";
import { Loader2, RotateCcw } from "lucide-react";
import { useId, useState } from "react";
import { Num } from "@/components/Num";
import { EmptyState, ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { StatusBadge, VerdictBadge } from "@/pages/workspace/common/bits";
import { RawValue, UnknownFields } from "@/pages/workspace/common/RawValue";
import { jobsApi, type RestartOut } from "@/pages/workspace/jobsApi";

const KNOWN = [
  "job_id",
  "mode",
  "crash_step",
  "killed",
  "resumed_at_step",
  "final_status",
  "mailbox_messages",
  "duplicate_messages",
  "faithful",
  "identical",
  "differences",
  "note",
  "steps_in_original",
  "kill_exit_code",
  "final_step",
] as const;

export function RestartResult({ r }: { r: RestartOut }) {
  const noDuplicates = r.duplicate_messages === 0;
  return (
    <div className="flex flex-col gap-3" data-testid="restart-result">
      <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-fg-muted">Process 1 killed</dt>
          <dd>
            <VerdictBadge passed={r.killed}>
              {r.killed ? "killed" : "not killed"}
            </VerdictBadge>{" "}
            at step{" "}
            <Num
              value={r.crash_step}
              unit="count"
              source="restart.crash_step"
            />{" "}
            ({r.mode} the step committed)
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Resumed at step</dt>
          <dd>
            <Num
              value={r.resumed_at_step}
              unit="count"
              source="restart.resumed_at_step"
            />
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Final status</dt>
          <dd>
            <StatusBadge status={r.final_status} />
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Messages delivered</dt>
          <dd>
            <Num
              value={r.mailbox_messages}
              unit="count"
              source="restart.mailbox_messages"
            />
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Duplicate check</dt>
          <dd>
            <VerdictBadge passed={noDuplicates}>
              <Num
                value={r.duplicate_messages}
                unit="count"
                source="restart.duplicate_messages"
              />{" "}
              duplicate
              {r.duplicate_messages === 1 ? "" : "s"}
            </VerdictBadge>
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Faithful replay</dt>
          <dd>
            <VerdictBadge passed={r.faithful}>
              {r.faithful ? "faithful" : "diverged"}
            </VerdictBadge>
          </dd>
        </div>
        {r.identical !== undefined && (
          <div>
            <dt className="text-fg-muted">Identical action log</dt>
            <dd>
              <VerdictBadge passed={!!r.identical}>
                {r.identical ? "identical" : "differs"}
              </VerdictBadge>
            </dd>
          </div>
        )}
      </dl>
      {r.differences && r.differences.length > 0 && (
        <div>
          <div className="text-2xs font-medium uppercase tracking-wide text-fg-muted">
            Differences vs the original run
          </div>
          <RawValue value={r.differences} source="restart.differences" />
        </div>
      )}
      {r.note && <p className="text-xs text-fg-muted">{r.note}</p>}
      <UnknownFields obj={r} known={KNOWN} source="restart" />
    </div>
  );
}

/** Kill-and-restart simulation (POST /api/jobs/{id}/restart): runs on a scratch copy in subprocesses. */
export function RestartDemo({
  jobId,
  objective,
}: {
  jobId: string;
  objective: string;
}) {
  const id = useId();
  const [step, setStep] = useState("");
  const [mode, setMode] = useState<"after" | "before">("after");
  const m = useMutation({
    mutationFn: () => {
      // Defaults are omitted so the body is exactly what the server defaults to (and what a replay recorded).
      const body: { crash_step?: number; mode?: "after" | "before" } = {};
      if (step.trim()) body.crash_step = Number(step);
      if (mode !== "after") body.mode = mode;
      return jobsApi.restart(jobId, body);
    },
  });
  if (objective !== "chase") {
    return (
      <EmptyState
        title="Not applicable"
        reason={`Restart recovery applies to event-driven chase jobs; this job's objective is ${objective}, which is recomputed rather than resumed.`}
      />
    );
  }
  const stepInvalid = step.trim() !== "" && !/^\d+$/.test(step.trim());
  return (
    <div className="flex flex-col gap-3">
      <p className="text-xs text-fg-muted">
        Process 1 replays this job on a scratch copy of its event log and is
        hard-killed at a step; process 2 restarts from the saved state and
        finishes. The job itself is not modified. A correct runtime resumes
        where it stopped and sends no message twice.
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex flex-col gap-1">
          <Label htmlFor={`${id}-step`}>
            Crash at step (blank: the backend picks the middle)
          </Label>
          <Input
            id={`${id}-step`}
            inputMode="numeric"
            value={step}
            onChange={(e) => setStep(e.target.value)}
            className="w-32 font-mono"
            aria-invalid={stepInvalid || undefined}
          />
        </div>
        <fieldset className="flex flex-col gap-1">
          <legend className="text-xs font-medium text-fg-muted">Kill</legend>
          <div className="flex gap-3 text-sm">
            {(["after", "before"] as const).map((v) => (
              <label key={v} className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name={`${id}-mode`}
                  value={v}
                  checked={mode === v}
                  onChange={() => setMode(v)}
                  className="accent-[var(--accent-fill)]"
                />
                {v === "after" ? "after a step commits" : "mid-step"}
              </label>
            ))}
          </div>
        </fieldset>
        <Button
          type="button"
          variant="outline"
          onClick={() => m.mutate()}
          disabled={m.isPending || stepInvalid}
        >
          {m.isPending ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden
            />
          ) : (
            <RotateCcw aria-hidden />
          )}
          Kill and restart
        </Button>
      </div>
      <div aria-live="polite">
        {m.isPending && (
          <p className="text-xs text-fg-muted">
            Running two subprocesses; this can take a while.
          </p>
        )}
        {m.isError && <ErrorState error={m.error} />}
        {m.data && <RestartResult r={m.data} />}
      </div>
    </div>
  );
}
