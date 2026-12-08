/** Plain-language explanations of the statistics shown in the Research Lab. */
export const EXPLAIN = {
  cluster:
    "Cluster bootstrap: resamples whole clusters (items generated from the same source instance) to get an interval that accounts for items not being independent.",
  posthoc:
    "Post hoc: a diagnostic column added AFTER the results were seen (PLAN.md Amendment 3), applied identically to every row. The official, pre-registered score remains the headline number.",
  diff: "Paired difference vs the reference system on the same items, with a bootstrap 95% interval. An interval that excludes zero is a real difference at that level.",
  mcnemar: "McNemar test: compares two systems on the same items using only the items where exactly one of them was right.",
} as const;
