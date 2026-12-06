import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Loader2, MailPlus } from "lucide-react";
import { useId, useMemo, useState } from "react";
import { useProject } from "@/api/hooks";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Hash, StatusBadge, VerdictBadge } from "@/pages/workspace/common/bits";
import {
  jobKeys,
  jobsApi,
  useEvidenceSamples,
  type EventOut,
} from "@/pages/workspace/jobsApi";
import { NeedsHumanCallout } from "@/pages/workspace/NeedsHuman";
import { ApprovalRecords } from "./Approval";

const selectCls =
  "h-9 w-full max-w-xl rounded-md border border-border-strong bg-surface px-2 text-sm focus-visible:outline-2 focus-visible:outline-ring";

export function InjectResult({ r }: { r: EventOut }) {
  return (
    <div className="flex flex-col gap-3" data-testid="inject-result">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <VerdictBadge passed={!r.replanned}>
          {r.replanned ? "re-planned: plan hash changed" : "plan unchanged"}
        </VerdictBadge>
        <span className="text-fg-muted">before</span>{" "}
        <Hash value={r.plan_hash_before} />
        <span className="text-fg-muted">after</span>{" "}
        <Hash value={r.plan_hash_after} />
        <StatusBadge
          status={(r.envelope.result as { status?: string })?.status}
        />
      </div>
      <div>
        <div className="mb-1 text-2xs font-medium uppercase tracking-wide text-fg-muted">
          Approvals invalidated by this event
        </div>
        <ApprovalRecords
          rows={r.invalidated_approvals}
          kind="invalidated"
          source="inject.invalidated_approvals"
        />
      </div>
      {r.envelope.needs_human && (
        <NeedsHumanCallout reason={r.envelope.reason} />
      )}
    </div>
  );
}

/**
 * Inject an incoming document into a chase job (POST /api/jobs/{id}/events): the job re-plans, and any approval
 * bound to the old plan hash becomes invalid. Documents come from the backend's prepared SYNTHETIC samples.
 */
export function InjectEvent({
  jobId,
  objective,
}: {
  jobId: string;
  objective: string;
}) {
  const id = useId();
  const qc = useQueryClient();
  const samples = useEvidenceSamples();
  const project = useProject();
  const usable = useMemo(
    () =>
      (samples.data?.samples ?? []).filter(
        (s) => s.applies_to_project && s.document,
      ),
    [samples.data],
  );
  const [sampleId, setSampleId] = useState<string>("");
  const sample = usable.find((s) => s.id === sampleId) ?? usable[0];
  const submittalIds = useMemo(
    () =>
      ((project.data?.submittals ?? []) as { id?: string }[])
        .map((s) => s.id)
        .filter((x): x is string => !!x),
    [project.data],
  );
  const text = String(
    (sample?.document as { text?: string } | undefined)?.text ?? "",
  );
  const detected = submittalIds.find((s) => text.includes(s)) ?? "";
  const [submittal, setSubmittal] = useState<string | null>(null);
  const chosenSubmittal = submittal ?? detected;

  const m = useMutation({
    mutationFn: () => {
      const doc = sample!.document as Record<string, unknown>;
      const payload: Record<string, unknown> = { document: doc };
      if (chosenSubmittal) payload.submittal_id = chosenSubmittal;
      return jobsApi.inject(jobId, {
        kind: doc.kind === "email" ? "email_received" : "document_ingested",
        payload,
      });
    },
    onSettled: () => {
      for (const k of [
        jobKeys.detail(jobId),
        jobKeys.events(jobId),
        jobKeys.actions(jobId),
        jobKeys.outbox(jobId),
        jobKeys.all(),
      ])
        void qc.invalidateQueries({ queryKey: k });
    },
  });

  if (objective !== "chase")
    return (
      <EmptyState
        title="Not applicable"
        reason={`Only chase jobs consume events; this job's objective is ${objective}.`}
      />
    );
  if (samples.isLoading)
    return <LoadingState label="Loading prepared documents" rows={1} />;
  if (samples.isError)
    return (
      <ErrorState
        error={samples.error}
        onRetry={() => void samples.refetch()}
      />
    );
  if (!usable.length)
    return (
      <EmptyState
        title="No prepared documents"
        reason="GET /api/evidence/samples has no sample that applies to this project."
      />
    );

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <Label htmlFor={`${id}-sample`}>Incoming document</Label>
        <select
          id={`${id}-sample`}
          className={selectCls}
          value={sample?.id}
          onChange={(e) => {
            setSampleId(e.target.value);
            setSubmittal(null);
          }}
        >
          {usable.map((s) => (
            <option key={s.id} value={s.id}>
              {s.description}
            </option>
          ))}
        </select>
        {sample && (
          <div className="flex flex-col gap-1 rounded-md border border-border bg-surface-2/40 px-3 py-2 text-xs">
            <Badge variant="accent" className="self-start normal-case">
              {sample.label}
            </Badge>
            <div className="font-medium">
              {String((sample.document as { subject?: string }).subject ?? "")}
            </div>
            <p className="whitespace-pre-wrap">{text}</p>
          </div>
        )}
      </div>
      <div className="flex flex-col gap-1">
        <Label htmlFor={`${id}-sub`}>About submittal</Label>
        <select
          id={`${id}-sub`}
          className={selectCls}
          value={chosenSubmittal}
          onChange={(e) => setSubmittal(e.target.value)}
        >
          <option value="">(let the runtime decide from the text)</option>
          {submittalIds.map((s) => (
            <option key={s} value={s}>
              {s}
              {s === detected ? " (named in the document)" : ""}
            </option>
          ))}
        </select>
      </div>
      <Button
        type="button"
        variant="outline"
        className="self-start"
        disabled={!sample || m.isPending}
        onClick={() => m.mutate()}
      >
        {m.isPending ? (
          <Loader2
            className="animate-spin motion-reduce:animate-none"
            aria-hidden
          />
        ) : (
          <MailPlus aria-hidden />
        )}
        Deliver to this job
      </Button>
      <div aria-live="polite">
        {m.isError && <ErrorState error={m.error} />}
        {m.data && <InjectResult r={m.data} />}
      </div>
    </div>
  );
}
