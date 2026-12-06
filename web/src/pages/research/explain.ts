/** Plain-language explanations of the statistics shown in the Research Lab. */
export const EXPLAIN = {
  wilson:
    "Wilson score interval: a 95% confidence interval for a success rate k/n that stays inside [0, 1] and behaves well for small n and for rates near 0% or 100%. A score of k/n = 100% on a small n still has a lower bound well below 100%.",
  cluster:
    "Cluster bootstrap: resamples whole clusters (items generated from the same source instance) to get an interval that accounts for items not being independent.",
  posthoc:
    "Post hoc: a diagnostic column added AFTER the results were seen (PLAN.md Amendment 3), applied identically to every row. The official, pre-registered score remains the headline number.",
  regret:
    "Regret: how much more a policy's decisions cost than the reference policy's on the same items, in US dollars. Lower is better; zero means it matched the reference.",
  diff: "Paired difference vs the reference system on the same items, with a bootstrap 95% interval. An interval that excludes zero is a real difference at that level.",
  mcnemar: "McNemar test: compares two systems on the same items using only the items where exactly one of them was right.",
} as const;
