import type { Certificate, Constraint, DiagnoseResult, Verdict } from "@/api/types";
import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { VerdictBadge } from "@/pages/workspace/common/bits";
import { UnknownFields } from "@/pages/workspace/common/RawValue";
import { VerifyCertificate } from "@/pages/workspace/common/VerifyCertificate";
import type { Focus } from "./DocumentText";
import { QuoteLink } from "./QuoteLink";

function ConstraintRow({ c, i, source, onOpen }: { c: Constraint; i: number; source: string; onOpen: (f: Focus) => void }) {
  return (
    <li className="flex flex-col gap-1 rounded-md border border-border px-3 py-2" data-testid="chain-link">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="tabular text-fg-subtle">{i + 1}.</span>
        <Badge variant="outline" className="normal-case">
          {c.kind}
        </Badge>
        <span className="font-medium">{c.description}</span>
        <span className="text-fg-muted">
          weight <Num value={c.weight} unit="none" source={`${source}.weight`} />
        </span>
      </div>
      {c.sources.length ? (
        <ul className="flex flex-col gap-1 pl-5">
          {c.sources.map((s, k) => (
            <li key={k}>
              <QuoteLink source={s} onOpen={onOpen} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="pl-5 text-xs text-fg-subtle">No source quote: a structural edge of the network.</p>
      )}
    </li>
  );
}

/** Binding chains: the constraints that force each milestone's earliest finish, each linked to its quotes. */
export function ChainsPanel({ diagnose, onOpen }: { diagnose: DiagnoseResult | undefined; onOpen: (f: Focus) => void }) {
  const ms = diagnose?.milestones ?? [];
  if (!ms.length) return <EmptyState title="No milestones diagnosed" reason="The diagnose envelope has no milestone results." />;
  return (
    <div className="flex flex-col gap-5">
      {ms.map((m, mi) => (
        <section key={m.milestone_id} className="flex flex-col gap-2" aria-label={`Binding chain for ${m.milestone_id}`}>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <h3 className="text-sm font-semibold">{m.milestone_id}</h3>
            <VerdictBadge passed={m.feasible}>{m.feasible ? "feasible" : "cannot be met"}</VerdictBadge>
            <span className="text-xs text-fg-muted">
              required <Num value={m.required_day} unit="day" source={`diagnose.milestones[${mi}].required_day`} /> · earliest{" "}
              <Num value={m.earliest_day} unit="day" source={`diagnose.milestones[${mi}].earliest_day`} /> · slip{" "}
              <Num value={m.slip_days} unit="days" source={`diagnose.milestones[${mi}].slip_days`} />
            </span>
          </div>
          {m.binding_chain.length ? (
            <ol className="flex flex-col gap-1.5">
              {m.binding_chain.map((c, i) => (
                <ConstraintRow key={i} c={c} i={i} source={`diagnose.milestones[${mi}].binding_chain[${i}]`} onOpen={onOpen} />
              ))}
            </ol>
          ) : (
            <EmptyState title="No binding chain" reason="No chain of constraints binds this milestone." />
          )}
        </section>
      ))}
    </div>
  );
}

interface CertEntry {
  key: string;
  label: string;
  cert: Certificate & { delta?: number };
  checkName: string;
  source: string;
}

function certificates(d: DiagnoseResult | undefined): CertEntry[] {
  if (!d) return [];
  const out: CertEntry[] = [];
  d.milestones.forEach((m, i) =>
    out.push({
      key: `m-${m.milestone_id}`,
      label: `Milestone ${m.milestone_id}`,
      cert: m.certificate,
      checkName: `certificate:${m.certificate.kind}:${m.milestone_id}`,
      source: `diagnose.milestones[${i}].certificate`,
    }),
  );
  for (const [ms, c] of Object.entries(d.relaxation ?? {}))
    out.push({
      key: `r-${ms}`,
      label: `Minimum relaxation for ${ms}`,
      cert: c,
      checkName: `certificate:${c.kind}:${ms}`,
      source: `diagnose.relaxation.${ms}`,
    });
  if (d.joint_relaxation)
    out.push({
      key: "joint",
      label: "Joint minimum relaxation",
      cert: d.joint_relaxation,
      checkName: `certificate:${d.joint_relaxation.kind}:joint`,
      source: "diagnose.joint_relaxation",
    });
  (d.conflicts ?? []).forEach((c, i) =>
    out.push({
      key: `c-${i}`,
      label: `Conflict ${i + 1}`,
      cert: c,
      checkName: `certificate:${c.kind}:conflict${i + 1}`,
      source: `diagnose.conflicts[${i}]`,
    }),
  );
  return out;
}

const CERT_SHOWN = ["kind", "claim", "constraints", "total", "delta"] as const;

/** Certificates behind the diagnosis, each with the independent-verify action and the recorded checker verdict. */
export function CertificatesPanel({
  diagnose,
  checks,
  onOpen,
}: {
  diagnose: DiagnoseResult | undefined;
  checks: Verdict[];
  onOpen: (f: Focus) => void;
}) {
  const certs = certificates(diagnose);
  if (!certs.length) return <EmptyState title="No certificates" reason="The diagnose envelope carries no certificate." />;
  return (
    <ul className="flex flex-col gap-4">
      {certs.map((e) => {
        const recorded = checks.filter((c) => c.check === e.checkName);
        return (
          <li key={e.key} className="flex flex-col gap-2 rounded-md border border-border px-4 py-3" data-testid="certificate">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-semibold">{e.label}</h3>
              <Badge variant="outline" className="normal-case font-mono">
                {e.cert.kind}
              </Badge>
              {e.cert.total != null && (
                <span className="text-xs text-fg-muted">
                  total <Num value={e.cert.total} unit="none" source={`${e.source}.total`} />
                </span>
              )}
              {e.cert.delta != null && (
                <span className="text-xs text-fg-muted">
                  Δ <Num value={e.cert.delta} unit="days" source={`${e.source}.delta`} />
                </span>
              )}
            </div>
            <p className="text-sm">{e.cert.claim}</p>
            {(e.cert.constraints ?? []).length > 0 && (
              <details>
                <summary className="cursor-pointer text-xs text-fg-muted focus-visible:outline-2 focus-visible:outline-ring">
                  The {(e.cert.constraints ?? []).length} constraints this certificate cites
                </summary>
                <ol className="mt-2 flex flex-col gap-1.5">
                  {(e.cert.constraints ?? []).map((c, i) => (
                    <ConstraintRow key={i} c={c} i={i} source={`${e.source}.constraints[${i}]`} onOpen={onOpen} />
                  ))}
                </ol>
              </details>
            )}
            <VerifyCertificate certificate={e.cert} recorded={recorded} />
            <UnknownFields obj={e.cert} known={CERT_SHOWN} source={e.source} title="Other certificate fields (raw)" />
          </li>
        );
      })}
    </ul>
  );
}
