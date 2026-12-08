/**
 * Words of the Research Lab: section structure, claims and negative results. Deliberately free of numbers: every
 * figure shown on the page is read from research/manifest.json and the figure CSVs, with its split label.
 * Figure ids follow orchestration/RESEARCH_LAB_BRIEF.md §2.
 */
import type { ReactNode } from "react";

/** Planned figures (brief §2), so a figure that is not generated yet is named as missing, not silently absent. */
export const PLANNED: Record<string, string> = {
  F01: "CIB capability coverage, C1–C8, Wilson 95 %",
  F02: "C5 economic regret across all policies (modeled $)",
  F03: "C5 architectural ablation: VOI, option reservations, deeper planning",
  F04: "C5 paired per-item regret differences and regret ECDFs",
  F05: "C8 verification-policy comparison and accuracy-vs-regret Pareto",
  F06: "C8 verification floor before and after (paired per item)",
  F07: "C4 calibration: reliability diagram and Brier score",
  F08: "SCHEDBench outcome stacks per system",
  F09: "SCHEDBench clean 44-item JSPLib paired comparison",
  F10: "SCHEDBench optimality-gap and runtime distributions",
  F11: "Natural Plan, TCP and SCHEDBench with protocol distinctions",
  F12: "C6 persistent-memory comparison (accuracy and latency)",
  F13: "API-equivalent cost vs accuracy; actual spend $0",
  F14: "SCHEDBench optimality certificates: proved bounds",
};

export interface SectionSpec {
  id: string;
  title: string;
  /** One-line purpose under the title. */
  lede: string;
  /** The idea, in plain words (what is computed and why it matters). */
  body: ReactNode;
  figures: string[];
}

export const SECTIONS: SectionSpec[] = [
  {
    id: "coverage",
    title: "Capability coverage",
    lede: "Eight CIB capabilities, held-out and dev reported separately, against baselines, ablations and an oracle.",
    body: (
      <>
        <p>
          The CriticalPath Interaction Benchmark (CIB) asks one question per capability, C1 to C8, on worlds generated from
          source instances. Axiom's rows read the structured project input and are deterministic: they are engine evaluations,
          not end-to-end agent evaluations, and they cost nothing to run.
        </p>
        <p>
          Intervals are Wilson 95 % for proportions. C1 and C3 are at ceiling for every system, so they cannot separate systems;
          they are shown because hiding them would flatter the others.
        </p>
      </>
    ),
    figures: ["F01"],
  },
  {
    id: "economics",
    title: "Economic decisions",
    lede: "C5: act, ask, reserve or wait, priced in modeled dollars of regret.",
    body: (
      <>
        <p>
          Each C5 world gives Axiom four moves: act now, ask a question, reserve an option, or wait. Axiom prices each one: the
          expected value of sample information of a question against its cost and delay, the option value of a reservation
          against its fee, and the expected loss of acting on current beliefs. It picks the move with the lowest expected loss.
        </p>
        <p>
          Regret is the policy's expected loss minus the expected loss of the exact dynamic-programming reference policy on the
          same world, in modeled dollars (synthetic outcomes, not money). The ablations remove one component at a time (value of
          information, option reservations, deeper planning) and are compared with Axiom on the same items as paired differences.
        </p>
      </>
    ),
    figures: ["F02", "F03", "F04"],
  },
  {
    id: "verification",
    title: "Verification budgets",
    lede: "C8: which claims are worth checking when every check costs money.",
    body: (
      <p>
        Verifying a supplier claim costs money and time; acting on an unverified false claim costs more. C8 asks which claims
        to verify under a budget, scored by accuracy and by regret in modeled dollars. The verification-floor fix
        (criticalpath-v5-floorfix) is compared item by item with the version before it. Its accuracy stays low after the fix:
        that is a negative result and it stays on this page.
      </p>
    ),
    figures: ["F05", "F06"],
  },
  {
    id: "calibration",
    title: "Calibration",
    lede: "C4: do Axiom's probabilities mean what they say?",
    body: (
      <p>
        Axiom's on-time probabilities come from chance-constrained Monte Carlo over task durations and are reported with a
        lower confidence bound. A reliability diagram compares the stated probability with the reference probability per
        item; the Brier score summarises the squared error. A well-calibrated system lies on the diagonal.
      </p>
    ),
    figures: ["F07"],
  },
  {
    id: "memory",
    title: "Persistent memory",
    lede: "C6: remembering what was already established, and what it buys.",
    body: (
      <p>
        With persistent memory Axiom reuses facts established in earlier sessions instead of re-deriving them. On C6 the
        accuracy of Axiom and of the no-memory ablation is tied (both answer every item correctly), so the comparison that
        remains is latency. The tie is stated, not hidden.
      </p>
    ),
    figures: ["F12"],
  },
  {
    id: "scheduling",
    title: "Scheduling optimisation",
    lede: "SCHEDBench: CP-SAT schedules with proved bounds, against the legacy engine and frontier models.",
    body: (
      <>
        <p>
          Axiom's scheduler parses the problem text into a scheduling model and solves it with CP-SAT under a fixed time budget.
          Besides a schedule it returns a proved lower bound, so every answer carries an optimality certificate: the gap between
          the makespan and the bound is an upper limit on how far from optimal it can be.
        </p>
        <p>
          The clean test is the paired comparison on the unexposed JSPLib items of the sealed held-out split (exact McNemar test
          on the joint outcome, paired bootstrap on the gap). The older 80 items were visible during development: results there
          are diagnostic, never a clean held-out win. Outcome stacks keep timeouts, classifier stops and quota stops (not
          attempted) apart from wrong answers. Some RCPSP-SM makespans fall below the best known solution because the released
          text can omit precedence arcs; those are flagged artifacts, not wins.
        </p>
      </>
    ),
    figures: ["F08", "F09", "F10", "F14"],
  },
  {
    id: "public",
    title: "Public benchmarks",
    lede: "Natural Plan, TCP and SCHEDBench, with the protocol each number was measured under.",
    body: (
      <>
        <p>
          The public numbers are not one protocol. Natural Plan uses the official scorer on a template parser with no language
          model. The TCP engine row solves the dataset's gold structure: a diagnostic of the solver, not an end-to-end score, and
          our answer extractor under-credits date-formatted model answers. SCHEDBench feasibility is checked by our checker, not
          the paper's verifier, which is unpublished.
        </p>
        <p>
          Model rows are vendor-CLI agent harnesses (Codex, Antigravity, Claude Code) with the requested model and effort; the
          model that served each call was not observed, and some rows stopped on quota. On the sampled Natural Plan and TCP items
          the frontier models tie or beat Axiom's pipelines.
        </p>
      </>
    ),
    figures: ["F11"],
  },
  {
    id: "cost",
    title: "Cost",
    lede: "What was spent, and what the same tokens would have cost at list prices.",
    body: (
      <p>
        No money was spent: every model row ran on subscription quota, and Axiom's engine runs on local CPU. API-equivalent cost
        is tokens multiplied by public list prices (results/RUNS_README.md §6). It shows scale, not spend.
      </p>
    ),
    figures: ["F13"],
  },
];

export interface Claim {
  title: string;
  text: string;
  figures: string[];
  section: string;
}

/** What Axiom contributes: each claim points at the figures that carry its evidence (and their split labels). */
export const CLAIMS: Claim[] = [
  {
    title: "Decisions priced in money",
    text: "Axiom chooses between acting, asking, reserving and waiting by value of information and option value, and is scored by modeled regret against an exact reference policy, every baseline and every ablation.",
    figures: ["F02", "F03", "F04"],
    section: "economics",
  },
  {
    title: "Verification under a budget",
    text: "Which claims to check is an economic decision too. The verification-policy comparison and the paired before/after of the floor fix show what checking buys, including where accuracy stays low.",
    figures: ["F05", "F06"],
    section: "verification",
  },
  {
    title: "Schedules that carry a proof",
    text: "The CP-SAT scheduler returns a proved lower bound with each schedule, and is tested against the legacy engine on unexposed held-out JSPLib items with an exact paired test.",
    figures: ["F09", "F14"],
    section: "scheduling",
  },
  {
    title: "Probabilities that can be checked",
    text: "On-time probabilities come from chance-constrained simulation with a lower confidence bound, and are compared with reference probabilities in a reliability diagram.",
    figures: ["F07"],
    section: "calibration",
  },
  {
    title: "Engine at zero marginal cost",
    text: "Axiom's engine runs locally at $0. Model rows are shown at API-equivalent cost for scale; actual spend was $0.",
    figures: ["F13"],
    section: "cost",
  },
];

/** Negative results and limits: always visible, each tied to the figure that shows it. */
export const NEGATIVE: { text: string; figures: string[] }[] = [
  { text: "C8 verification: accuracy stays low after the verification-floor fix; regret improves, accuracy does not follow.", figures: ["F05", "F06"] },
  { text: "C6 persistent memory: accuracy ties the no-memory ablation (both answer every item); the measured benefit is latency only.", figures: ["F12"] },
  { text: "CIB C1 and C3 are at ceiling for every system, including the frontier-model rows, and cannot separate systems.", figures: ["F01", "F11"] },
  {
    text: "Natural Plan and TCP: Claude Opus 5.5 and Gemini 4 Neon tie or beat Axiom's pipelines on the sampled held-out items. The TCP engine row is a gold-structure diagnostic, not an end-to-end score.",
    figures: ["F11"],
  },
  { text: "The legacy SCHEDBench engine (one-pass dispatch heuristics) is far from optimal on JSPLib; that gap is why the CP-SAT scheduler exists.", figures: ["F08", "F09"] },
  { text: "The engine's SCHEDBench result on the old 80 items is diagnostic: those items were visible during development.", figures: ["F08"] },
  { text: "RCPSP-SM: some text-feasible makespans fall below the best known solution because the released text omits precedence arcs. They are flagged artifacts, not wins.", figures: ["F10", "F14"] },
  {
    text: "Model rows are vendor-CLI agent harnesses, not bare API calls. Some SCHEDBench rows stopped on vendor quota (shown as not attempted, never as zero), and the Claude row on P1/P3/C1/C3 answered in batches with file access, so it is not like-for-like.",
    figures: ["F08", "F11", "F13"],
  },
];
