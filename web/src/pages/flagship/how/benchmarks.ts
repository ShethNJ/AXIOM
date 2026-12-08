/**
 * Benchmarks against frontier models, read from committed records (sources named per row). Model rows ran through
 * vendor CLIs (agent harnesses, subscription quota); brackets in the source files are Wilson 95% intervals.
 */
export const SYSTEMS = ["Axiom engine", "GPT-6.2", "Gemini 4 Neon", "Claude Opus 5.5"] as const;

export interface Cell { k: number; n: number; note?: string }
export interface Row { suite: string; what: string; source: string; cells: [Cell, Cell, Cell, Cell]; footnote?: string }

export const MODEL_ROWS: Row[] = [
  {
    suite: "SCHEDBench scheduling", what: "80 held-out job-shop / project scheduling problems; correct = feasible and within 5% of the best known",
    source: "results/cli_runs/summary_schedbench.json",
    cells: [{ k: 26, n: 80, note: "v5 dispatch rule; feasible 80/80" }, { k: 4, n: 6, note: "74 not run (quota)" },
      { k: 34, n: 80, note: "feasible 76/80" }, { k: 28, n: 80, note: "feasible 48/80" }],
    footnote: "The newer CP-SAT engine solves 59/80 of the same items in 5 s, but those items were visible during its development, so it is a diagnostic, not a held-out score. On 44 never-seen JSPLib instances it scores 27/44.",
  },
  {
    suite: "Natural Plan · calendar", what: "30 held-out meeting-scheduling tasks, official scorer",
    source: "results/cli_runs/summary.json",
    cells: [{ k: 28, n: 30, note: "rules parser, no LLM" }, { k: 6, n: 30, note: "answer-format misses; 28/30 normalised" },
      { k: 27, n: 30 }, { k: 28, n: 30 }],
  },
  {
    suite: "TCP · temporal questions", what: "30 held-out temporal-constraint questions, our pre-registered extractor",
    source: "results/cli_runs/summary.json",
    cells: [{ k: 21, n: 30, note: "reads gold structure: not comparable" }, { k: 1, n: 30, note: "scorer artefact; 12/30 date-aware" },
      { k: 19, n: 30 }, { k: 23, n: 30 }],
  },
  {
    suite: "CIB C1 · delay diagnosis", what: "20 held-out synthetic networks: which chain binds the deadline",
    source: "results/cli_runs/summary.json",
    cells: [{ k: 20, n: 20 }, { k: 20, n: 20 }, { k: 20, n: 20 }, { k: 20, n: 20 }],
  },
  {
    suite: "CIB C3 · recovery plan", what: "20 held-out cases: cheapest set of actions that restores the date",
    source: "results/cli_runs/summary.json",
    cells: [{ k: 20, n: 20 }, { k: 20, n: 20 }, { k: 20, n: 20 }, { k: 20, n: 20 }],
  },
];

/** Development integration tests of the runtime model inside full missions (not a benchmark split). */
export const LIVE_TESTS = [
  { model: "DeepSeek V4.1 Flash", route: "Cline · default", live: 3, correct: 5, n: 5, cost: "≈ $0.003 per mission", latency: "11–14 s",
    note: "Two missions fell back to the rules path and are not counted: a document read hit the output limit, and the last run hit the $0.50 test cap.",
    source: "results/v6/live-deepseek-v4.1-flash/summary.json" },
  { model: "MiniMax M2.5", route: "Cline · tested option", live: 5, correct: 5, n: 5, cost: "≈ $0.008 per mission ($0.11 incl. debugging)", latency: "42–135 s",
    note: "All five objectives were understood live, including the messy supplier e-mail.",
    source: "results/v6/live-minimax-m2.5/summary.json" },
  { model: "Claude Opus 5.5", route: "Anthropic or Cline · configurable", live: null, correct: null, n: 0, cost: "—", latency: "—",
    note: "Configured as the higher-capability option; no live mission run recorded in this build.",
    source: "cpath/v6/runtime_model.py" },
];

export const LIMITS = [
  "Project Alpha is synthetic. Messages and orders go to a simulated outbox; nothing contacts a real supplier.",
  "Probabilities are modeled under stated duration distributions. They are estimates, not forecasts or guarantees.",
  "Model comparisons ran through vendor agent CLIs on 20–80 items: about ±17 points of uncertainty at n = 30, and the model that served each call was not observed.",
  "The engine ties frontier models on accuracy where both are scored fairly; its advantages are cost ($0), speed, determinism and checkable certificates.",
  "The 60/60 workflow-completion result used an evaluation bridge; the comparison against a model-driven conductor is still pending.",
  "Axiom handles a finite set of goal types (deadlines and reliability, recovery, chasing, diagnosis, quotes, delivery windows, monitoring). Anything else stops with a reason instead of guessing.",
];
