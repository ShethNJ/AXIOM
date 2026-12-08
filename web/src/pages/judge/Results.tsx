import { AlertOctagon, CheckCircle2, CircleSlash, Loader2, XCircle } from "lucide-react";
import { ReplayMissError } from "@/api/client";
import type { Card as CardData, ProjectState, RecomputeRequest, RecomputeResponse } from "@/api/types";
import { LeverChips } from "@/components/LeverChips";
import { Num } from "@/components/Num";
import { EmptyState, ErrorState } from "@/components/states";
import { Term } from "@/components/Term";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { WhyRight } from "@/components/WhyRight";
import { isNotAccepted, leverNames, sameSet } from "@/lib/derive";
import { formatDelta, isNum } from "@/lib/format";
import { cn } from "@/lib/utils";
import { claims, decisionText, isV1, METRICS } from "./metrics";

const ANALYZERS = ["diagnose", "recover", "risk", "ask", "verify", "evidence"] as const;

export function Results({
  before,
  after,
  body,
  isFetching,
  error,
  isPlaceholder,
  project,
  replayBaseline = false,
}: {
  before: CardData;
  after: RecomputeResponse | undefined;
  body: RecomputeRequest;
  isFetching: boolean;
  error: unknown;
  isPlaceholder: boolean;
  project: ProjectState;
  /** replay mode with unchanged inputs: "after" is the recorded GET /api/card, no recompute was posted */
  replayBaseline?: boolean;
}) {
  const v1 = after === undefined || isV1(after);
  const changedInputs = Object.keys(body).length;
  // Not in the recording is not a failure: neutral note, and the last recorded result stays on screen.
  const notRecorded = error instanceof ReplayMissError;
  const failed = !!error && !notRecorded;
  return (
    <div className="flex flex-col gap-4" aria-live="polite" aria-busy={isFetching}>
      <div
        className={cn(
          "flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-sm",
          failed ? "border-danger/40 bg-danger-soft" : "border-border bg-surface",
        )}
      >
        {isFetching ? (
          <>
            <Loader2 className="size-4 animate-spin motion-reduce:animate-none" aria-hidden /> Recomputing on a deep copy…
          </>
        ) : notRecorded ? (
          <>
            <CircleSlash className="size-4 text-fg-subtle" aria-hidden /> This combination of inputs was not recorded. Pick a recorded
            scenario{after && !replayBaseline ? "; the figures below are from the last recorded one" : ""}.
          </>
        ) : replayBaseline ? (
          <>
            <CheckCircle2 className="size-4 text-success" aria-hidden /> Baseline: the recorded GET /api/card. Pick a recorded scenario to
            see what moves.
          </>
        ) : failed ? (
          <>
            <XCircle className="size-4 text-danger" aria-hidden /> The last recompute failed. The results below are from the previous
            successful run.
          </>
        ) : (
          <>
            <CheckCircle2 className="size-4 text-success" aria-hidden />
            {changedInputs === 0 ? "Baseline inputs." : `${changedInputs} input(s) changed.`}{" "}
            <span className="text-fg-muted">{after?.note ?? ""}</span>
          </>
        )}
        {isPlaceholder && !isFetching && <Badge variant="neutral">showing previous result</Badge>}
        <code className="ml-auto max-w-full truncate rounded bg-surface-2 px-1.5 py-0.5 font-mono text-2xs text-fg-muted" title="Request body">
          POST /api/recompute {JSON.stringify(Object.fromEntries(Object.entries(body).filter(([k]) => k !== "documents")))}
          {body.documents?.length ? ` + ${body.documents.length} document(s)` : ""}
        </code>
      </div>
      {failed ? <ErrorState error={error} /> : null}
      {!v1 ? (
        <ErrorState
          error={
            new Error(
              "This backend answered POST /api/recompute in the pre-contract shape (no top-level diagnose/recover/risk). Its judge inputs are not comparable; update the backend to contract v1.",
            )
          }
        />
      ) : after ? (
        <>
          <Verdicts before={before} after={after} project={project} />
          <NeedsHuman after={after} />
          <DiffTable before={before} after={after} project={project} />
          <ServerDiff after={after} />
        </>
      ) : !failed ? (
        <EmptyState
          title={notRecorded ? "Not in the replay recording" : "Waiting for the first recompute"}
          reason={notRecorded ? "Replay mode only shows recompute responses recorded by python -m cpath.api record." : "The backend has not answered yet."}
        />
      ) : null}
    </div>
  );
}

function Verdicts({ before, after, project }: { before: CardData; after: RecomputeResponse; project: ProjectState }) {
  const ch = after.risk?.result?.chance;
  const list = claims(after);
  const notAcc = list.filter((c) => isNotAccepted(c.verdict));
  const beforeAccepted = before.risk?.result?.chance?.accepted;
  if (!ch) {
    return (
      <EmptyState
        title="No reliability verdict"
        reason={after.risk?.reason ?? "The risk analyzer returned no chance-constrained result for these inputs."}
      />
    );
  }
  const accepted = ch.accepted;
  return (
    <Card className={cn(notAcc.length > 0 && "border-danger/50")}>
      <CardHeader>
        <CardTitle className="text-base">
          Reliability verdicts at target <Num value={ch.minimum} unit="prob" digits={0} source="risk.result.chance.minimum" />
        </CardTitle>
        <CardDescription>
          At most {ch.k_claims ?? "k"} candidates, fixed before validation, each validated on a fresh sample with a one-sided{" "}
          <Term id="wilson">Wilson</Term> bound at α/k (<Term id="bonferroni">Bonferroni</Term>, z ={" "}
          <Num value={ch.z} unit="ratio" digits={3} source="risk.result.chance.z" />
          ). Status: <span className="font-medium">{ch.status}</span>.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {notAcc.length > 0 && (
          <div role="alert" className="rounded-md border-2 border-danger bg-danger-soft px-4 py-3">
            <div className="flex items-center gap-2 text-base font-semibold text-danger">
              <AlertOctagon className="size-5" aria-hidden /> NOT ACCEPTED: {notAcc.length} candidate{notAcc.length > 1 ? "s" : ""}
            </div>
            {notAcc.map((c) => (
              <div key={c.rank} className="mt-2 text-sm">
                <LeverChips ids={c.lever_ids} project={project} />
                <div className="mt-1">
                  <Num value={c.cost_usd} unit="usd" source={`risk.result.chance.claims[${c.rank}].cost_usd`} />: its search estimate was{" "}
                  <Num value={c.p_on_time_search} unit="prob" source={`risk.result.chance.claims[${c.rank}].p_on_time_search`} />. On a fresh
                  sample of <Num value={c.validation.n} unit="count" source={`risk.result.chance.claims[${c.rank}].validation.n`} />, p̂ was{" "}
                  <Num value={c.validation.p_hat} unit="prob" source={`risk.result.chance.claims[${c.rank}].validation.p_hat`} /> with a{" "}
                  <Term id="lcb">LCB</Term> of{" "}
                  <Num value={c.validation.lcb} unit="prob" digits={2} source={`risk.result.chance.claims[${c.rank}].validation.lcb`} className="font-semibold text-danger" />
                  , below the target of <Num value={ch.minimum} unit="prob" digits={0} source="risk.result.chance.minimum" />. A point estimate at or
                  above the target does not prove the target is met, so the plan is not accepted.
                </div>
              </div>
            ))}
          </div>
        )}
        {accepted ? (
          <div className="rounded-md border border-success/50 bg-success-soft px-4 py-3 text-sm">
            <div className="flex items-center gap-2 font-semibold text-success">
              <CheckCircle2 className="size-4" aria-hidden /> ACCEPTED:{" "}
              <Num value={accepted.cost_usd} unit="usd" source="risk.result.chance.accepted.cost_usd" />
              {beforeAccepted && !sameSet(beforeAccepted.lever_ids, accepted.lever_ids) && <Badge variant="accent">plan changed</Badge>}
            </div>
            <LeverChips ids={accepted.lever_ids} project={project} className="mt-1" />
            <div className="mt-1">
              <Term id="lcb">LCB</Term> <Num value={accepted.validation.lcb} unit="prob" digits={2} source="risk.result.chance.accepted.validation.lcb" /> ≥ target (p̂{" "}
              <Num value={accepted.validation.p_hat} unit="prob" source="risk.result.chance.accepted.validation.p_hat" />, n ={" "}
              <Num value={accepted.validation.n} unit="count" source="risk.result.chance.accepted.validation.n" />)
            </div>
          </div>
        ) : (
          <div role="alert" className="rounded-md border-2 border-danger bg-danger-soft px-4 py-3 text-sm">
            <div className="flex items-center gap-2 font-semibold text-danger">
              <AlertOctagon className="size-4" aria-hidden /> No plan is accepted at this target
            </div>
            <div className="mt-1">{ch.reason ?? "No validated candidate's lower bound reached the target."}</div>
            {ch.best_achievable && (
              <div className="mt-1 text-fg-muted">
                Best achievable with every valid lever set:{" "}
                <Num value={ch.best_achievable.p_on_time} unit="prob" source="risk.result.chance.best_achievable.p_on_time" /> (search sample, not
                validated) for <Num value={ch.best_achievable.cost_usd} unit="usd" source="risk.result.chance.best_achievable.cost_usd" />.
              </div>
            )}
          </div>
        )}
        {list.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-xs tabular">
              <caption className="sr-only">Every validated candidate</caption>
              <thead className="text-left text-fg-subtle">
                <tr className="border-b border-border">
                  <th className="py-1.5 pr-3 font-medium">Rank</th>
                  <th className="px-2 font-medium">Levers</th>
                  <th className="px-2 font-medium">Cost</th>
                  <th className="px-2 font-medium">Search p̂</th>
                  <th className="px-2 font-medium">Validation p̂</th>
                  <th className="px-2 font-medium">LCB</th>
                  <th className="px-2 font-medium">Verdict</th>
                </tr>
              </thead>
              <tbody>
                {list.map((c) => {
                  const na = isNotAccepted(c.verdict);
                  return (
                    <tr key={c.rank} className={cn("border-b border-border", na && "bg-danger-soft/60", c.verdict === "accepted" && "bg-success-soft/40")}>
                      <td className="py-1.5 pr-3">{c.rank}</td>
                      <td className="px-2"><LeverChips ids={c.lever_ids} project={project} /></td>
                      <td className="px-2"><Num value={c.cost_usd} unit="usd" source={`claims[${c.rank}].cost_usd`} /></td>
                      <td className="px-2"><Num value={c.p_on_time_search} unit="prob" source={`claims[${c.rank}].p_on_time_search`} /></td>
                      <td className="px-2"><Num value={c.validation.p_hat} unit="prob" source={`claims[${c.rank}].validation.p_hat`} /></td>
                      <td className={cn("px-2 font-medium", na && "text-danger")}><Num value={c.validation.lcb} unit="prob" digits={2} source={`claims[${c.rank}].validation.lcb`} /></td>
                      <td className="px-2">
                        <Badge variant={na ? "danger" : c.verdict === "accepted" ? "success" : "neutral"}>{c.verdict}</Badge>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function NeedsHuman({ after }: { after: RecomputeResponse }) {
  const flagged = ANALYZERS.map((n) => [n, after[n]] as const).filter(([, e]) => e && e.needs_human);
  if (!flagged.length) return null;
  return (
    <div role="alert" className="rounded-md border-2 border-danger bg-danger-soft px-4 py-3 text-sm">
      <div className="flex items-center gap-2 font-semibold text-danger">
        <AlertOctagon className="size-4" aria-hidden /> needs_human from {flagged.map(([n]) => n).join(", ")}
      </div>
      {flagged.map(([n, e]) => (
        <div key={n} className="mt-1">
          <span className="font-mono text-xs">{n}</span>: {e?.reason ?? "no reason given"}
        </div>
      ))}
    </div>
  );
}

function DiffTable({ before, after, project }: { before: CardData; after: RecomputeResponse; project: ProjectState }) {
  const decBefore = decisionText(before);
  const decAfter = decisionText(after);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Before and after</CardTitle>
        <CardDescription>
          "Before" is GET /api/card on the unchanged project. "After" is this recompute. The change column is the after value minus the before
          value, computed in the browser from those two API values.
        </CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <table className="w-full text-sm tabular">
          <thead className="text-left text-xs text-fg-subtle">
            <tr className="border-b border-border">
              <th className="py-1.5 pr-3 font-medium">Figure</th>
              <th className="px-2 font-medium">Before</th>
              <th className="px-2 font-medium">After</th>
              <th className="px-2 font-medium">Change</th>
            </tr>
          </thead>
          <tbody>
            {METRICS.map((m) => {
              const b = m.get(before);
              const a = m.get(after);
              const lb = m.levers?.(before);
              const la = m.levers?.(after);
              const leversChanged = m.levers && !sameSet(lb, la);
              const changed = (isNum(a) && isNum(b) && a !== b) || isNum(a) !== isNum(b) || leversChanged;
              const delta = isNum(a) && isNum(b) ? a - b : undefined;
              const good = delta !== undefined && delta !== 0 && m.better !== "none" && (m.better === "lower" ? delta < 0 : delta > 0);
              const bad = delta !== undefined && delta !== 0 && m.better !== "none" && !good;
              return (
                <tr key={m.key} className={cn("border-b border-border align-top", changed && "bg-accent-soft/50")}>
                  <td className="py-1.5 pr-3">{m.glossary ? <Term id={m.glossary}>{m.label}</Term> : m.label}</td>
                  <td className="px-2">
                    <Num value={b} unit={m.unit} digits={m.digits} source={`card.${m.source}`} />
                    {m.levers && <div className="mt-0.5 text-xs font-normal text-fg-muted">{leverNames(lb, project)}</div>}
                  </td>
                  <td className={cn("px-2", changed && "font-semibold")}>
                    <Num value={a} unit={m.unit} digits={m.digits} source={`recompute.${m.source}`} />
                    {m.levers && <div className="mt-0.5 text-xs font-normal text-fg-muted">{leverNames(la, project)}</div>}
                  </td>
                  <td className={cn("px-2 text-xs", good && "text-success", bad && "text-danger")}>
                    {delta !== undefined && delta !== 0 ? formatDelta(delta, m.unit, m.digits) : changed ? "changed" : <span className="text-fg-subtle">same</span>}
                    {leversChanged && <div className="text-fg-muted">lever set changed</div>}
                  </td>
                </tr>
              );
            })}
            <tr className={cn("border-b border-border", decBefore !== decAfter && "bg-accent-soft/50")}>
              <td className="py-1.5 pr-3">Ask / reserve decision</td>
              <td className="px-2 text-xs">{decBefore ?? <span className="text-fg-subtle">n/a</span>}</td>
              <td className={cn("px-2 text-xs", decBefore !== decAfter && "font-semibold")}>{decAfter ?? <span className="text-fg-subtle">n/a</span>}</td>
              <td className="px-2 text-xs">{decBefore !== decAfter ? "changed" : <span className="text-fg-subtle">same</span>}</td>
            </tr>
          </tbody>
        </table>
        <WhyRight title="How to read this">
          <p>
            Tightening the deadline or raising the target can only cost more, or end in "not accepted". Switching off a lever that is in a plan
            forces the next-cheapest certified set. Raising a lever's price can move the optimum to a different set. A higher delay cost moves
            the expected-loss plan toward more expensive, more reliable sets.
          </p>
          <p>
            Every "after" figure is a fresh backend result on a copy of the project. The backend recomputes the certificates and the validation
            samples, so a "not accepted" verdict here is the engine's own verdict.
          </p>
        </WhyRight>
      </CardContent>
    </Card>
  );
}

function ServerDiff({ after }: { after: RecomputeResponse }) {
  const d = after.diff;
  if (!d) return null;
  const entries = Object.entries(d);
  const total = entries.reduce((n, [, v]) => n + (v?.n_changed ?? 0), 0);
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Every changed field (the backend's own diff)</CardTitle>
        <CardDescription>
          {total === 0
            ? "The backend reports no change against the unchanged project."
            : `${total} field(s) changed across ${entries.filter(([, v]) => v.n_changed > 0).length} analyzer(s). Expand one to see every path.`}
          {after.applied?.length ? ` Applied: ${after.applied.join("; ")}.` : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-1.5">
        {entries.map(([name, v]) => (
          <details key={name} className="rounded-md border border-border px-3 py-1.5 text-xs">
            <summary className="cursor-pointer">
              <span className="font-mono font-medium">{name}</span>{" "}
              <span className={v.n_changed ? "text-fg" : "text-fg-subtle"}>
                {v.n_changed} change{v.n_changed === 1 ? "" : "s"}
                {v.truncated ? " (truncated by the backend)" : ""}
              </span>
            </summary>
            {v.changed.length > 0 && (
              <div className="mt-1.5 max-h-80 overflow-auto">
                <table className="w-full">
                  <thead className="text-left text-fg-subtle">
                    <tr className="border-b border-border">
                      <th className="py-1 pr-3 font-medium">Path</th>
                      <th className="px-2 font-medium">Before</th>
                      <th className="px-2 font-medium">After</th>
                    </tr>
                  </thead>
                  <tbody>
                    {v.changed.map((r, i) => (
                      <tr key={i} className="border-b border-border align-top">
                        <td className="py-1 pr-3 font-mono">
                          {r.path} {r.status !== "changed" && <Badge variant="neutral">{r.status}</Badge>}
                        </td>
                        <td className="max-w-xs break-words px-2 font-mono text-fg-muted">{JSON.stringify(r.before)}</td>
                        <td className="max-w-xs break-words px-2 font-mono">{JSON.stringify(r.after)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </details>
        ))}
      </CardContent>
    </Card>
  );
}
