/** The interactive models (brief §2, I1–I3, built by wRL-INT): ids, module names and what each shows. */
export const INTERACTIVE = [
  {
    id: "I1",
    name: "I1Frontier",
    title: "Cost-reliability frontier from the chance-constrained risk engine",
    what: "Every plan the risk engine (cpath.engine.chance) evaluates, as cost against the lower confidence bound on on-time probability. Moving the reliability target moves the accepted plan along the frontier.",
  },
  {
    id: "I2",
    name: "I2DecisionMap",
    title: "Ask / reserve / act / wait decision map from the value-of-information engine",
    what: "The action the decision engine (cpath.engine.voi and policies) takes across a grid of prior probability and cost of delay: where asking a question is worth its price, where an option reservation is, and where acting now is.",
  },
  {
    id: "I3",
    name: "I3Timeline",
    title: "Evidence-linked project timeline (demo project)",
    what: "The demo project's schedule with binding constraints, zero-impact interventions and recovery actions; every marker links to the evidence quote it rests on. The demo project's subcontractor 'Axiom Controls' is a fictional company in the demo data, unrelated to the Axiom engine.",
  },
] as const;
