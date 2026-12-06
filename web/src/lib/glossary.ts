/**
 * Glossary of the maths behind CriticalPath, written from INTERFACES.md, CONTRACT.md, ARCHITECTURE.md,
 * KICKOFF_v5 (sections 4-5) and BENCHMARKS.md. Definitions only: no project figures appear here.
 */
export interface GlossaryEntry {
  term: string;
  short: string;
  body: string;
  formula?: string;
}

export const GLOSSARY = {
  delta_star: {
    term: "Δ* (days late)",
    short: "How many days the milestone is late in the stated network.",
    body:
      "The earliest finish is computed from the stated durations, precedences and release dates. Δ* is the minimum relaxation: the smallest number of days the required date would have to move for every constraint to hold. A negative cycle of total −Δ* proves it.",
    formula: "Δ* = max(0, earliest finish − required day)",
  },
  total_float: {
    term: "Total float",
    short: "How many days an activity can slip before a milestone becomes later than its required day.",
    body:
      "Late start minus early start, measured against the milestones' required days. Zero means the activity is critical. A negative value means it already sits on a chain that misses the date by that many days. Shortening an activity with positive float gains nothing until the float is used up.",
    formula: "TF = LS − ES = LF − EF",
  },
  binding_chain: {
    term: "Binding chain",
    short: "The constraints that fix the milestone's earliest finish.",
    body:
      "The chain runs through durations, precedences and release dates from day 0 to the milestone. Its weights add up to the earliest finish. Every link quotes the document it came from, and code checks each quote against its source span. Only a change on this chain can move the date.",
  },
  certificate: {
    term: "Certificate",
    short: "A machine-checkable proof attached to an answer.",
    body:
      "Each constraint is an edge t[to] − t[from] ≤ weight. The certificate kinds are:\n- Infeasible: a cycle of edges whose weights sum to a negative total. Adding the inequalities around the cycle gives 0 ≤ total < 0, a contradiction.\n- Feasible: a schedule that satisfies every edge.\n- Zero-impact: the lever's target keeps enough float, so the milestone does not move.\n- Minimum relaxation: the smallest change to the deadline that makes the network feasible.\n- Optimal over candidates: every cheaper lever combination fails.\nAn independent checker re-derives each certificate from the raw project data.",
  },
  lcb: {
    term: "LCB (lower confidence bound)",
    short: "A one-sided 95% lower bound on the modelled P(on time).",
    body:
      "Each candidate plan is re-simulated on a fresh validation sample that was not used to choose it. The Wilson lower bound on that sample is the LCB. A plan is accepted only if its LCB is at or above the reliability target. A plan whose point estimate meets the target but whose LCB does not is reported as not accepted.",
    formula: "accept ⇔ LCB(successes, n, z_{α/k}) ≥ target",
  },
  wilson: {
    term: "Wilson interval",
    short: "A confidence interval for a success rate (successes out of n).",
    body:
      "The Wilson score interval stays inside [0, 1] and behaves well near 0% and 100%, where the normal approximation p̂ ± z·√(p̂(1−p̂)/n) breaks down. It is used for benchmark success rates and for P(on time) bounds.",
    formula: "(p̂ + z²/2n ± z·√(p̂(1−p̂)/n + z²/4n²)) / (1 + z²/n)",
  },
  bonferroni: {
    term: "Bonferroni correction",
    short: "Each of k simultaneous claims is tested at α/k.",
    body:
      "At most k candidate plans (k = 3) are fixed before any validation. Each is validated at level α/k, so the chance that any accepted claim is wrong stays at or below α (5%). The one-sided z rises from 1.645 to z_{1−α/k}, which is about 2.13 for k = 3.",
    formula: "z = Φ⁻¹(1 − α/k)",
  },
  evpi: {
    term: "EVPI (expected value of perfect information)",
    short: "What it is worth, in dollars, to know which reading of a fact is true before deciding.",
    body:
      "EVPI is the expected loss of today's plan minus the expected loss if each reading's best plan could be chosen knowing that reading. It equals the probability-weighted regret of today's plan. A fact with an EVPI of $0 cannot change today's decision, so it is skipped rather than verified.",
    formula: "EVPI = Σᵣ P(r) · [loss(today's plan | r) − loss(best plan for r | r)]",
  },
  evsi: {
    term: "EVSI (expected value of sample information)",
    short: "The net value of asking a real question: one that is imperfect, delayed and costly.",
    body:
      "Asking is compared with acting now. The answer arrives after the question's delay and is only as reliable as its reliability matrix, and the levers it could change may expire first. Holding an option with a reservation can keep a lever open. If the answer arrives after every lever it could change has expired, the EVSI is 0. A question is worth asking only if its net value is positive.",
    formula: "net value(q) = Q_act − min Q_ask(q)",
  },
  regret: {
    term: "Regret",
    short: "The dollars lost relative to the best decision available with the same information.",
    body:
      "Regret is E[loss of the policy] − E[loss of the exact reference policy] (expectimax), with the same information, actions and timing. For one reading of a fact, it is the loss of today's plan minus the loss of the plan that would be best if that reading were true. Lower is better, and 0 is optimal.",
    formula: "regret = E[loss(policy)] − E[loss(reference)]",
  },
  plan_hash: {
    term: "Plan hash",
    short: "A SHA-256 fingerprint of exactly what will be sent or done.",
    body:
      "The hash covers the canonical JSON of every drafted action in the plan. An approval is valid only for the hash it names. When new evidence changes the plan, the hash changes: older approvals are reported as invalidated and are never executed. To approve, a human types the first 8 characters of the hash.",
  },
  p_on_time: {
    term: "P(on time)",
    short: "The modelled probability that the milestone finishes by its required day.",
    body:
      "P(on time) is estimated by simulating the stated (synthetic) duration distributions and shared risk factors, with a FIXED lever set chosen today. It is a statistical estimate under the model, not a forecast or a guarantee. It is computed by Monte Carlo, with a Wilson interval, or by exact enumeration.",
  },
  zero_impact: {
    term: "Zero-impact lever",
    short: "A lever that cannot move the milestone, with a proof.",
    body:
      "The lever's target activity has at least as much total float as the days the lever removes. The binding chain is unchanged, so the earliest finish stays the same. The money buys nothing for this milestone.",
  },
  expected_loss: {
    term: "Expected loss",
    short: "The price of the levers bought plus the expected cost of lateness.",
    body:
      "Expected loss = lever cost + E[delay cost per day × days late], subject to a cap if the contract states one. The decision panels compare options by expected loss: act now, ask first, reserve and ask, or wait.",
    formula: "loss(A) = c_A + E[L(days late) | A]",
  },
  q_values: {
    term: "Q_act / Q_ask",
    short: "The expected loss of acting now versus asking a question first.",
    body:
      "Q_act is the best lever set bought now, with its expected delay loss. Q_ask is the question's cost, plus any levers committed or reserved now, plus the expected loss of the best plan after the answer arrives. The lower value wins.",
  },
} as const satisfies Record<string, GlossaryEntry>;

export type GlossaryId = keyof typeof GLOSSARY;
