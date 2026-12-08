import { Num } from "@/components/Num";
import { EmptyState } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import type { Envelope, Verdict } from "@/api/types";
import { DataTable, VerdictBadge } from "./common/bits";
import { RawValue, UnknownFields } from "./common/RawValue";
import { NeedsHumanCallout } from "./NeedsHuman";
import { PrimitiveFields } from "./Primitive";
import { VerifyCertificate } from "./common/VerifyCertificate";
import { verdictsByPrimitive, type JobProgram } from "./jobsApi";

const SPECIALIST_KNOWN = [
  "specialist",
  "model",
  "latency_ms",
  "input_hash",
  "output_hash",
] as const;

export function SpecialistCalls({
  calls,
  source,
}: {
  calls: Record<string, unknown>[] | null | undefined;
  source: string;
}) {
  if (!calls || calls.length === 0) {
    return (
      <EmptyState
        title="No specialist calls"
        reason="Envelope.specialist_calls is empty: this job ran on a single engine without the conductor's specialists."
      />
    );
  }
  return (
    <DataTable label="Specialist calls">
      <thead>
        <tr>
          <th scope="col">Specialist</th>
          <th scope="col">Model</th>
          <th scope="col">Latency</th>
          <th scope="col">Input hash</th>
          <th scope="col">Output hash</th>
          <th scope="col">Other</th>
        </tr>
      </thead>
      <tbody>
        {calls.map((c, i) => (
          <tr key={i}>
            <td className="font-medium">{String(c.specialist ?? "unnamed")}</td>
            <td>
              <code className="font-mono">
                {String(c.model ?? "not recorded")}
              </code>
            </td>
            <td>
              <Num
                value={
                  typeof c.latency_ms === "number" ? c.latency_ms : undefined
                }
                unit="count"
                source={`${source}[${i}].latency_ms`}
              />{" "}
              ms
            </td>
            <td>
              <code className="font-mono">{String(c.input_hash ?? "")}</code>
            </td>
            <td>
              <code className="font-mono">{String(c.output_hash ?? "")}</code>
            </td>
            <td>
              <RawValue
                value={Object.fromEntries(
                  Object.entries(c).filter(
                    ([k]) =>
                      !(SPECIALIST_KNOWN as readonly string[]).includes(k),
                  ),
                )}
                source={`${source}[${i}]`}
                depth={2}
              />
            </td>
          </tr>
        ))}
      </tbody>
    </DataTable>
  );
}

function VerdictList({ verdicts }: { verdicts: Verdict[] }) {
  return (
    <ul className="flex flex-col gap-1">
      {verdicts.map((v, i) => (
        <li key={i} className="flex flex-wrap items-start gap-2 text-xs">
          <VerdictBadge passed={v.passed} />
          <code className="font-mono text-2xs text-fg-muted">{v.check}</code>
          {v.detail && (
            <span className="min-w-0 flex-1 text-fg break-words">
              {v.detail}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Per-primitive verdicts: every typed constraint and the independent checker verdict(s) for it. */
export function PrimitiveVerdicts({
  program,
  checks,
  source,
}: {
  program: JobProgram | null | undefined;
  checks: Verdict[] | null | undefined;
  source: string;
}) {
  const { perPrimitive, engine } = verdictsByPrimitive(program, checks);
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">
          Constraints and their checks
        </h3>
        {perPrimitive.length === 0 ? (
          <EmptyState
            title="No typed constraints"
            reason={
              program
                ? "The compiled program has no constraints."
                : "No program was compiled for this job."
            }
          />
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
            {perPrimitive.map(({ primitive, verdicts }, i) => (
              <li
                key={i}
                className="grid gap-2 px-3 py-2 sm:grid-cols-[minmax(12rem,1fr)_2fr]"
                data-testid="primitive-verdict"
              >
                <PrimitiveFields
                  p={primitive}
                  source={`${source}.program.constraints[${i}]`}
                />
                <div>
                  {verdicts.length ? (
                    <VerdictList verdicts={verdicts} />
                  ) : (
                    <Badge variant="danger" className="normal-case">
                      no checker verdict recorded
                    </Badge>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      {engine.length > 0 && (
        <div>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-fg-muted">
            Engine and certificate checks
          </h3>
          <VerdictList verdicts={engine} />
        </div>
      )}
    </div>
  );
}

/** The job's optimality certificate (recover: result.optimality), with the independent verify action. */
function JobCertificate({
  result,
  checks,
  jobId,
}: {
  result: Record<string, unknown>;
  checks: Verdict[];
  jobId?: string;
}) {
  const cert = result.optimality;
  if (!cert || typeof cert !== "object" || !("kind" in cert)) return null;
  const c = cert as { kind: string; claim?: string };
  return (
    <div className="flex flex-col gap-2 rounded-md border border-border px-3 py-2">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-fg-muted">
        Certificate: <code className="font-mono normal-case">{c.kind}</code>
      </h3>
      {c.claim && <p className="text-sm">{c.claim}</p>}
      <VerifyCertificate
        certificate={cert}
        jobId={jobId}
        recorded={checks.filter((v) =>
          v.check.startsWith(`certificate:${c.kind}`),
        )}
      />
    </div>
  );
}

const ENVELOPE_RESULT_SHOWN = ["program"] as const;

/** The structured decision behind one job: needs_human, per-primitive verdicts, scope, assumptions, usage. */
export function DecisionView({
  envelope,
  program,
  source,
  jobId,
}: {
  envelope: Envelope | null | undefined;
  program: JobProgram | null | undefined;
  source: string;
  jobId?: string;
}) {
  if (!envelope)
    return (
      <EmptyState
        title="No envelope recorded"
        reason="The job store has no saved envelope for this job (last_envelope is missing)."
      />
    );
  const result = (envelope.result ?? {}) as Record<string, unknown>;
  const compileError =
    typeof result.compile_error === "string" ? result.compile_error : null;
  return (
    <div className="flex flex-col gap-4">
      {envelope.needs_human ? (
        <NeedsHumanCallout
          reason={envelope.reason}
          question={
            typeof result.question === "string" ? result.question : undefined
          }
        >
          {compileError && (
            <p className="text-xs text-fg-muted">Compiler: {compileError}</p>
          )}
        </NeedsHumanCallout>
      ) : (
        <div className="flex items-center gap-2 text-sm">
          <VerdictBadge passed>accepted</VerdictBadge>
          <span className="text-fg-muted">
            Every constraint check passed; the result below is the engine's
            answer.
          </span>
        </div>
      )}
      <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-fg-muted">Analyzer</dt>
          <dd>
            <code className="font-mono">{envelope.analyzer}</code>
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Run id</dt>
          <dd>
            <code className="font-mono">{envelope.run_id}</code>
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Confidence</dt>
          <dd>
            <Num
              value={envelope.confidence}
              unit="ratio"
              source={`${source}.confidence`}
            />
          </dd>
        </div>
        <div>
          <dt className="text-fg-muted">Optimality scope</dt>
          <dd className="break-words">
            {envelope.optimality_scope || (
              <span className="text-fg-subtle">
                not stated by this analyzer
              </span>
            )}
          </dd>
        </div>
      </dl>
      <PrimitiveVerdicts
        program={program}
        checks={envelope.checks}
        source={source}
      />
      <JobCertificate result={result} checks={envelope.checks} jobId={jobId} />
      {envelope.assumptions?.length > 0 && (
        <div>
          <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-fg-muted">
            Assumptions
          </h3>
          <ul className="list-disc pl-5 text-xs">
            {envelope.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>
      )}
      <div>
        <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-fg-muted">
          Model usage
        </h3>
        {envelope.usage?.length ? (
          <RawValue value={envelope.usage} source={`${source}.usage`} />
        ) : (
          <p className="text-xs text-fg-muted">
            No model was called (Envelope.usage is empty): the answer is
            computed, not generated.
          </p>
        )}
      </div>
      <UnknownFields
        obj={result}
        known={ENVELOPE_RESULT_SHOWN}
        source={`${source}.result`}
        title="Engine result (raw)"
      />
    </div>
  );
}
