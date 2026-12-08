import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, ShieldCheck, XCircle } from "lucide-react";
import { api } from "@/api/client";
import type { Certificate } from "@/api/types";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";

/**
 * "Verify independently": POST /api/verify_certificate re-checks a certificate against the raw project data with
 * the independent checker (cpath.engine.checker.verify_any). Read-only. Shows the checker's own verdict.
 */
export function VerifyCertificate({ certificate, jobId, label = "Verify independently" }: { certificate: Certificate | Record<string, unknown>; jobId?: string; label?: string }) {
  const m = useMutation({ mutationFn: () => api.verifyCertificate(certificate, jobId) });
  return (
    <div className="flex flex-col gap-2">
      <Button size="sm" variant="outline" onClick={() => m.mutate()} disabled={m.isPending} className="self-start">
        <ShieldCheck /> {m.isPending ? "Checking" : label}
      </Button>
      {m.isError && <ErrorState error={m.error} />}
      {m.data && (
        <div className={`rounded-md border px-3 py-2 text-xs ${m.data.passed ? "border-success/40 bg-success-soft" : "border-danger/40 bg-danger-soft"}`} role="status">
          <div className="flex items-center gap-1.5 font-semibold">
            {m.data.passed ? <CheckCircle2 className="size-3.5 text-success" aria-hidden /> : <XCircle className="size-3.5 text-danger" aria-hidden />}
            {m.data.passed ? "Verified" : "REJECTED"} by {m.data.checked_by}
            <span className="font-mono font-normal text-fg-muted">{m.data.check}</span>
          </div>
          <div className="mt-0.5">{m.data.detail}</div>
          <div className="mt-0.5 break-all text-fg-subtle">
            project {m.data.project} · state sha256 {m.data.state_sha256.slice(0, 12)}… · commit {m.data.commit}
            {m.data.job_aware && m.data.job_id ? ` · job-aware (${m.data.job_id})` : ""}
          </div>
        </div>
      )}
    </div>
  );
}
