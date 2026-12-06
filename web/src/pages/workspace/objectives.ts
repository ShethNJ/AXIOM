/** Plain-English names for JobProgram.objective (cpath/schemas.py). Unknown objectives are shown as written. */
const OBJECTIVE: Record<string, string> = {
  min_cost: "Find the cheapest way to recover the deadline",
  min_expected_loss: "Minimise the expected cost of being late",
  max_p_on_time: "Maximise the chance of finishing on time",
  diagnose_only: "Explain why the milestone is late",
  rank_risks: "Rank the risks to the milestone",
  chase: "Chase overdue submittals",
  select_quote: "Pick the best compliant quote",
  coordinate_windows: "Coordinate work windows",
  monitor: "Watch the plan and alert when it slips",
  composite: "Several jobs in one",
};
export const objectiveLabel = (o: string | null | undefined) =>
  o ? (OBJECTIVE[o] ?? o.replace(/_/g, " ")) : "unknown objective";
