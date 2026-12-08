/**
 * Example job prompts offered as chips. Each is a phrasing the rule compiler (cpath/ir/compile.py) and the
 * dispatcher (cpath/dispatch.py ROUTES) actually handle, taken from its docstring and tests/test_*.py; the
 * outcome noted is what the backend returned for it on the demo project when this list was written. They are
 * inputs a user would type, not results: the page shows only what the API answers for them.
 */
export interface ExamplePrompt {
  text: string;
  /** What kind of job it is (objective the compiler produces), shown as a hint. */
  kind: string;
}

export const EXAMPLE_PROMPTS: readonly ExamplePrompt[] = [
  {
    text: "Chase every submittal more than a week late",
    kind: "chase (needs approval)",
  },
  { text: "Why is Hall 2 late?", kind: "diagnose" },
  {
    text: "Find the cheapest way to energize Hall 2 with a 2-day buffer",
    kind: "recover (min cost)",
  },
  {
    text: "Get Hall 2 energized on time with 90% confidence for under $80k",
    kind: "reliability target",
  },
  {
    text: "What should I ask before spending on Hall 2?",
    kind: "ask / reserve",
  },
  {
    text: "Monitor the approved Hall 2 plan and alert me if P(on time) drops below 80%",
    kind: "monitor",
  },
  {
    text: "Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget $50k",
    kind: "order (supplier quote example)",
  },
  {
    text: "Book the crane for Tuesday and buy lunch for the crew",
    kind: "unsupported: needs a human",
  },
];
