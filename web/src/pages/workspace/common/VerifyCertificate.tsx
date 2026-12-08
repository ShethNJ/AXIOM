import { useMutation } from "@tanstack/react-query";
import { Loader2, ShieldCheck } from "lucide-react";
import { ApiError, ReplayMissError, apiPost } from "@/api/client";
import type { Verdict } from "@/api/types";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Hash, VerdictBadge } from "./bits";
import { VERIFY_PATH, useVerifyAvailable, type VerifyOut } from "./verifyApi";

/**
 * "Independently verify": sends the certificate exactly as the API returned it ({certificate} or
 * {certificate, job_id}, no other keys, so a replay recording of the same body matches) and shows the
 * verdict, who checked it, and the hash of the project state it was checked against. Falls back to the
 * verdicts recorded with the envelope when the endpoint is missing.
 */
export function VerifyCertificate({
  certificate,
  jobId,
  recorded,
  label = "Independently verify",
}: {
  certificate: unknown;
  jobId?: string;
  recorded?: Verdict[];
  label?: string;
}) {
  const avail = useVerifyAvailable();
  const m = useMutation({
    mutationFn: () =>
      apiPost<VerifyOut>(
        VERIFY_PATH,
        jobId ? { certificate, job_id: jobId } : { certificate },
      ),
  });
  const missingEndpoint =
    m.error instanceof ApiError &&
    m.error.status === 404 &&
    (m.error.detail === "Not Found" || !m.error.detail);
  const notRecorded = m.error instanceof ReplayMissError;
  const disabledReason = avail.available === false ? avail.reason : null;
  const showRecorded =
    !!recorded?.length &&
    (!!disabledReason || missingEndpoint || notRecorded || !m.data);
  const v = m.data;

  return (
    <div className="flex flex-col gap-2" data-testid="verify-certificate">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!!disabledReason || m.isPending || avail.available === null}
          onClick={() => m.mutate()}
        >
          {m.isPending ? (
            <Loader2
              className="animate-spin motion-reduce:animate-none"
              aria-hidden
            />
          ) : (
            <ShieldCheck aria-hidden />
          )}
          {label}
        </Button>
        {disabledReason && (
          <span
            className="text-xs text-fg-muted"
            data-testid="verify-disabled-reason"
          >
            {disabledReason}
          </span>
        )}
      </div>
      <div aria-live="polite">
        {v && (
          <div
            className="flex flex-col gap-1 rounded-md border border-border px-3 py-2 text-xs"
            data-testid="verify-result"
          >
            <div className="flex flex-wrap items-center gap-2">
              <VerdictBadge passed={v.passed}>
                {v.passed ? "verified" : "verification failed"}
              </VerdictBadge>
              <code className="font-mono text-2xs text-fg-muted">
                {v.check}
              </code>
            </div>
            {v.detail && (
              <p
                className={
                  v.passed
                    ? "text-fg break-words"
                    : "font-medium text-danger break-words whitespace-pre-wrap"
                }
              >
                {v.detail}
              </p>
            )}
            <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 text-2xs text-fg-muted">
              <dt>checked by</dt>
              <dd>
                <code className="font-mono text-fg">
                  {v.checked_by ?? "not stated"}
                </code>
              </dd>
              <dt>state sha256</dt>
              <dd>
                <Hash value={v.state_sha256} full />
              </dd>
              {v.project && (
                <>
                  <dt>project</dt>
                  <dd>
                    <code className="font-mono">{v.project}</code>
                  </dd>
                </>
              )}
              <dt>job-aware</dt>
              <dd>{v.job_aware ? `yes (${v.job_id})` : "no"}</dd>
              {v.commit && (
                <>
                  <dt>commit</dt>
                  <dd>
                    <code className="font-mono">{v.commit}</code>
                  </dd>
                </>
              )}
            </dl>
          </div>
        )}
        {missingEndpoint && (
          <p className="text-xs text-fg-muted">
            POST {VERIFY_PATH} returned 404: this backend does not serve it.
            Showing the recorded verdicts.
          </p>
        )}
        {notRecorded && (
          <p className="text-xs text-fg-muted">
            Replay: no verification of this exact certificate was recorded.
            Showing the verdicts recorded with the envelope.
          </p>
        )}
        {m.isError && !missingEndpoint && !notRecorded && (
          <ErrorState error={m.error} />
        )}
      </div>
      {showRecorded && (
        <div className="flex flex-col gap-1">
          <div className="text-2xs font-medium uppercase tracking-wide text-fg-muted">
            Checker verdicts recorded with the envelope
          </div>
          <ul className="flex flex-col gap-1">
            {recorded!.map((r, i) => (
              <li key={i} className="flex flex-wrap items-start gap-2 text-xs">
                <VerdictBadge passed={r.passed} />
                <code className="font-mono text-2xs text-fg-muted">
                  {r.check}
                </code>
                {r.detail && (
                  <span className="min-w-0 flex-1 break-words">{r.detail}</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
