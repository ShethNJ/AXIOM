import { useQuery } from "@tanstack/react-query";
import { C7_REPORT_URL, type C7Report } from "@/pages/mission/c7";
import { reportRows, type ReportRow } from "@/pages/research/parse";
import cibRaw from "./records/cib-summary.json?raw";
import diagnosticRaw from "./records/schedbench-diagnostic.json?raw";
import heldoutRaw from "./records/schedbench-heldout.json?raw";

export const cib = reportRows(JSON.parse(cibRaw));
export const sources = {
  cib: "results/runs/_report_floorfix/summary.json",
  heldout: "results/schedbench_v2/heldout/summary_first100_b5_s0.json",
  diagnostic: "results/schedbench_v2/diagnostic/summary_b5_s0.json",
  c7: "results/v6/c7-heldout-frozen-v1/report.json",
};

type Proportion = { k: number; rate: number; wilson95: [number, number] };
type Paired = { system_only: number; legacy_only: number; mcnemar_exact_p: number };
type ScheduleGroup = {
  n: number;
  joint: Proportion;
  feasible: Proportion;
  paired_vs_legacy: { n_pairs: number; joint: Paired; feasible: Paired };
};
type ScheduleReport = {
  JSPLib: ScheduleGroup & { primary_unexposed?: ScheduleGroup };
  "RCPSP-SM": ScheduleGroup;
};
const scheduling = {
  heldout: JSON.parse(heldoutRaw) as ScheduleReport,
  diagnostic: JSON.parse(diagnosticRaw) as ScheduleReport,
};

export function useC7Report() {
  return useQuery({
    queryKey: ["c7-heldout-frozen-v1"],
    queryFn: async ({ signal }) => {
      const response = await fetch(C7_REPORT_URL, { signal });
      if (!response.ok) throw new Error("C7 report unavailable");
      return (await response.json()) as C7Report;
    },
    staleTime: Infinity,
  });
}

export type Metric = "accuracy" | "regret" | "latency" | "joint" | "feasible" | "completion";
export type Split = "heldout" | "dev" | "diagnostic";
export type Point = { id: string; label: string; value: number; interval?: [number, number]; count?: string; primary?: boolean; raw: unknown };
type Topic = {
  id: string;
  label: string;
  question: string;
  method: string;
  limit: string;
  metrics: Metric[];
  splits: Split[];
  comparators: [string, string][];
};

const cibComparators = (others: [string, string][]): [string, string][] => [["criticalpath-v5", "Axiom v5"], ...others];
const cibSplits: Split[] = ["heldout", "dev"];
export const topics: Topic[] = [
  { id: "c1", label: "Temporal diagnosis", question: "Can Axiom identify which dependencies bind a deadline?", method: "CIB C1 checks schedule diagnosis against a reference on synthetic networks with structured project inputs.", limit: "The earlier deterministic engine already matched this held-out score. The task measures diagnosis on the provided network.", metrics: ["accuracy", "latency"], splits: cibSplits, comparators: cibComparators([["criticalpath-v3", "Axiom v3"]]) },
  { id: "c2", label: "Evidence reconciliation", question: "Does reconciling evidence beat taking the latest mention?", method: "CIB C2 scores conflicting evidence on synthetic documents and compares the evidence-aware engine with a recency baseline.", limit: "This suite isolates contradictions. Open-ended extraction quality and generalization to unfamiliar documents require separate evaluation.", metrics: ["accuracy", "latency"], splits: cibSplits, comparators: cibComparators([["baseline-latest-unquoted", "Latest unquoted date"]]) },
  { id: "c3", label: "Project recovery", question: "Does solving the whole recovery problem improve on greedy purchases?", method: "CIB C3 scores deterministic recovery using candidate levers. The greedy ablation makes local choices instead of searching combinations.", limit: "The recovery proof is relative to model constraints and the supplied actions. It cannot establish that the action catalog is complete.", metrics: ["accuracy", "latency"], splits: cibSplits, comparators: cibComparators([["ablation-greedy-levers", "Greedy lever selection"]]) },
  { id: "c4", label: "Risk calibration", question: "Does modeling uncertainty improve the recovery assessment?", method: "CIB C4 evaluates the stochastic engine against the suite’s calibration checks under specified synthetic duration distributions.", limit: "Case success measures the benchmark’s calibration criteria. The duration distributions are supplied assumptions about synthetic projects.", metrics: ["accuracy", "latency"], splits: cibSplits, comparators: cibComparators([["criticalpath-v3", "Axiom v3"]]) },
  { id: "c5", label: "Information & options", question: "Is it worth asking a question before committing?", method: "CIB C5 compares act, ask, reserve and wait policies. Regret is modeled loss above the reference policy, in synthetic dollars per case.", limit: "The two-step policy matches Axiom v5 in this held-out run. The one-step, no-reservation and no-information comparisons test different policy restrictions.", metrics: ["regret", "accuracy", "latency"], splits: cibSplits, comparators: cibComparators([["baseline-greedy-one-step", "Greedy one-step"], ["baseline-act-now", "Act immediately"], ["policy-two-step", "Two-step policy"], ["ablation-no-voi", "Without information value"], ["ablation-no-reservations", "Without reservations"], ["ablation-one-step", "One-step ablation"]]) },
  { id: "scheduling", label: "CP-SAT scheduling", question: "Can bounded optimization find better feasible schedules?", method: "SCHEDBench v2 scores schedules that are independently verified and within 5% of the reference makespan. The legacy rows use the same paired instances.", limit: "The primary result uses unexposed JSPLib instances within the first 100 scored cases. The diagnostic set was visible in development. RCPSP-SM claims are descriptive because text rendering produced some below-reference artifacts.", metrics: ["joint", "feasible"], splits: ["heldout", "diagnostic"], comparators: [] },
  { id: "c6", label: "Persistent memory", question: "Can a mission resume without rebuilding its work?", method: "CIB C6 compares persisted execution with a no-memory ablation, with final state and expected side effects scored independently.", limit: "Both arms hit the same held-out case score. The mean latency pertains to the benchmark hardware and workload.", metrics: ["latency", "accuracy"], splits: cibSplits, comparators: cibComparators([["ablation-no-persistent-memory", "Without persistent memory"]]) },
  { id: "c7", label: "Workflow completion", question: "Can a mission finish across changing simulated events?", method: "CIB C7 scores a frozen held-out set of simulated workflows using a deterministic agent configured with the C7 evaluation bridge.", limit: "The bridge has evaluation-specific context and a dedicated execution path. The planned comparison with a conventional model-based conductor is pending, and completion has only been demonstrated for these simulated workflows.", metrics: ["completion", "regret"], splits: ["heldout"], comparators: [["axiom-v6-deterministic", "Axiom v6 • C7 bridge"], ["v5", "Axiom v5 • rules agent"], ["do-nothing", "Do nothing • probe"], ["act-immediately", "Act immediately • probe"]] },
  { id: "c8", label: "Selective verification", question: "Which claims deserve verification under a fixed budget?", method: "CIB C8 compares allocating reviews by their likely decision impact. The floor-fix run measures optimization decisions and policy floors on the corrected suite.", limit: "Case accuracy remains modest. Some ablations have lower mean modeled regret and much lower case accuracy because the scoring criteria also check allocation quality.", metrics: ["regret", "accuracy", "latency"], splits: cibSplits, comparators: [["criticalpath-v5-floorfix", "Axiom v5 • floor fix"], ["baseline-verify-nothing", "Verify nothing"], ["ablation-allocate-only", "Allocation only"], ["ablation-exact-per-fact", "Exact per claim"]] },
];

export const journey = [
  { label: "Temporal reasoning", title: "Find the constraint that moves the date.", text: "The first engine traces a milestone back through the activities that control it. Recovery starts with the dependencies that actually bind the delivery date.", topic: "c3" },
  { label: "Stochastic recovery", title: "Give a schedule a range of possible outcomes.", text: "Duration distributions and shared risk factors let the engine compare the cost of recovery plans against their probability of finishing on time.", topic: "c4" },
  { label: "Option preservation", title: "Price a good question and the time to ask it.", text: "A faster shipment can expire while a project waits for confirmation. The decision engine evaluates paying to hold the option alongside asking, buying and waiting.", topic: "c5" },
  { label: "CP-SAT optimization", title: "Search better schedules within a fixed budget.", text: "An integer scheduling model captures assignment, precedence and capacity. An independent checker validates returned schedules and the solver reports its bound.", topic: "scheduling" },
  { label: "Persistent execution", title: "Keep the decision current when the project changes.", text: "A persistent mission ties evidence, approvals and actions to versions. New information can invalidate a proposal and trigger a new decision.", topic: "c7" },
];

export const metrics: Record<Metric, { label: string; axis: string; percent: boolean }> = {
  accuracy: { label: "Case accuracy", axis: "Case accuracy", percent: true },
  regret: { label: "Mean modeled regret", axis: "Modeled USD per case", percent: false },
  latency: { label: "Mean latency", axis: "Seconds per case", percent: false },
  joint: { label: "Feasible & near-reference", axis: "Within the benchmark’s quality threshold", percent: true },
  feasible: { label: "Feasible", axis: "Feasible schedules", percent: true },
  completion: { label: "Workflow completion", axis: "Workflows completed", percent: true },
};

export const splitLabel: Record<Split, string> = { heldout: "Held-out", diagnostic: "Diagnostic", dev: "Development" };
const dollar = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });
export function formatMetric(value: number, metric: Metric) {
  if (metrics[metric].percent) return percent.format(value);
  if (metric === "regret") return dollar.format(value);
  return value.toLocaleString("en-US", { maximumFractionDigits: 3, minimumFractionDigits: value !== 0 && value < 1 ? 3 : 0 }) + " s";
}

function cibPoint(row: ReportRow, label: string, metric: Metric, primary: boolean): Point[] {
  const value = metric === "regret" ? row.regret?.mean : metric === "latency" ? row.latency_ms_mean : row.accuracy;
  if (value === undefined) return [];
  const count = metric === "accuracy" && typeof row.raw.n_pass === "number" ? `${row.raw.n_pass}/${row.n_scored}` : undefined;
  const lo = metric === "regret" ? row.regret?.lo : metric === "accuracy" ? row.wilson_lo : undefined;
  const hi = metric === "regret" ? row.regret?.hi : metric === "accuracy" ? row.wilson_hi : undefined;
  const interval: Point["interval"] = lo !== undefined && hi !== undefined ? [lo, hi] : undefined;
  return [{ id: row.model_id, label, value: metric === "latency" ? value / 1000 : value, interval, count, primary, raw: row.raw }];
}

export function scheduleGroup(split: Split, dataset: "JSPLib" | "RCPSP-SM") {
  const report = split === "diagnostic" ? scheduling.diagnostic : scheduling.heldout;
  return dataset === "JSPLib" ? report.JSPLib.primary_unexposed ?? report.JSPLib : report[dataset];
}

export function getPoints(topic: Topic, split: Split, metric: Metric, dataset: "JSPLib" | "RCPSP-SM", c7?: C7Report): Point[] {
  if (topic.id === "scheduling") {
    const group = scheduleGroup(split, dataset);
    const key = metric === "feasible" ? "feasible" : "joint";
    const score = group[key];
    const paired = group.paired_vs_legacy[key];
    const legacy = score.k - paired.system_only + paired.legacy_only;
    return [
      { id: "cp-sat", label: "Axiom CP-SAT", value: score.rate, count: `${score.k}/${group.n}`, interval: score.wilson95, primary: true, raw: group },
      { id: "legacy", label: "Legacy scheduler", value: legacy / group.n, count: `${legacy}/${group.n}`, raw: { method: "Legacy count = system count − system-only + legacy-only", system_count: score.k, n_pairs: group.paired_vs_legacy.n_pairs, ...paired } },
    ];
  }
  if (topic.id === "c7") {
    return topic.comparators.flatMap(([id, label], index) => {
      const row = c7?.agents[id];
      if (!row) return [];
      const completion = row.objective_complete;
      const value = metric === "completion" ? completion.k / completion.n : row.mean_modeled_regret_usd;
      if (value === null || !Number.isFinite(value)) return [];
      return [{ id, label, value, interval: metric === "completion" ? completion.wilson_95 : undefined, count: metric === "completion" ? `${completion.k}/${completion.n}` : undefined, primary: index === 0, raw: row }];
    });
  }
  return topic.comparators.flatMap(([id, label], index) => {
    const row = cib.find((item) => item.suite === `cib-${topic.id}` && item.split === split && item.model_id === id);
    return row ? cibPoint(row, label, metric, index === 0) : [];
  });
}
