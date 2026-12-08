/** The two pretested objectives (live-tested with DeepSeek V4.1 Flash and MiniMax M2.5; recorded for replay). */
export const PROMPTS = [
  {
    slug: "reliability",
    title: "Hit a deadline with 90% confidence",
    hint: "Chance-constrained recovery under a budget",
    objective: "Hall 2 has to be energized by day 95. I need at least 90% confidence we make it, and the spend cap is $80,000.",
  },
  {
    slug: "chase",
    title: "Chase every overdue submittal",
    hint: "Specialists find, draft and send (simulated)",
    objective: "Please chase up every submittal that's overdue.",
  },
] as const;

export type PromptSlug = (typeof PROMPTS)[number]["slug"];

/** Synthetic Project Alpha reference data used by the result visuals of the prebuilt missions. */
export const LEVERS: Record<string, { name: string; cost: number }> = {
  "L-UPS-AIR": { name: "Air-freight the UPS", cost: 40000 },
  "L-SWGR-OT": { name: "Switchgear factory overtime", cost: 18000 },
  "L-SWGR-AIR": { name: "Air-freight the switchgear", cost: 26000 },
  "L-SWGR-CREW": { name: "Second switchgear install crew", cost: 9000 },
  "L-SD-FAST": { name: "Expedited review: shop drawings", cost: 2500 },
  "L-CS-FAST": { name: "Expedited review: coordination study", cost: 1500 },
  "L-XFMR-EXPRESS": { name: "Express heavy haul for the transformer", cost: 22000 },
};

export const SUBMITTALS: Record<string, { title: string; daysOverdue: number }> = {
  "SUB-SWGR-SD": { title: "480 V switchgear shop drawings", daysOverdue: 12 },
  "SUB-SWGR-CS": { title: "Breaker coordination study", daysOverdue: 9 },
  "SUB-XFMR": { title: "2.5 MVA pad-mount transformer", daysOverdue: 10 },
  "SUB-BUSWAY": { title: "Busway", daysOverdue: 15 },
  "SUB-TRAY": { title: "Cable tray", daysOverdue: 8 },
  "SUB-LIGHT": { title: "Lighting fixtures", daysOverdue: 11 },
  "SUB-FA": { title: "Fire alarm", daysOverdue: 20 },
  "SUB-BMS": { title: "BMS points list", daysOverdue: 4 },
  "SUB-GEN": { title: "Standby generator", daysOverdue: 3 },
};

/** Without any recovery action (risk engine, 10,000 Monte Carlo samples): nominal finish and spread. */
export const BASELINE = { nominalDay: 102, p50Day: 105, p90Day: 109, pOnTime: 0 };

/** Cost–reliability frontier of the risk engine (2,000-sample search set): [cost USD, P(on time), lever set]. */
export const FRONTIER: [number, number, string][] = [
  [0, 0, ""], [13000, 0.3425, "L-SWGR-CREW+L-SD-FAST+L-CS-FAST"], [28500, 0.6385, "L-SWGR-AIR+L-SD-FAST"],
  [30000, 0.6485, "L-SWGR-AIR+L-SD-FAST+L-CS-FAST"], [37500, 0.743, "L-SWGR-AIR+L-SWGR-CREW+L-SD-FAST"],
  [46500, 0.7475, "L-SWGR-OT+L-SWGR-AIR+L-SD-FAST"], [48000, 0.7595, "L-SWGR-OT+L-SWGR-AIR+L-SD-FAST+L-CS-FAST"],
  [50500, 0.828, "L-SWGR-AIR+L-SD-FAST+L-XFMR-EXPRESS"], [52000, 0.838, "L-SWGR-AIR+L-SD-FAST+L-CS-FAST+L-XFMR-EXPRESS"],
  [59500, 0.9475, "L-SWGR-AIR+L-SWGR-CREW+L-SD-FAST+L-XFMR-EXPRESS"], [68500, 0.952, "L-SWGR-OT+L-SWGR-AIR+L-SD-FAST+L-XFMR-EXPRESS"],
  [70000, 0.964, "L-SWGR-OT+L-SWGR-AIR+L-SD-FAST+L-CS-FAST+L-XFMR-EXPRESS"],
  [79000, 0.9645, "L-SWGR-OT+L-SWGR-AIR+L-SWGR-CREW+L-SD-FAST+L-CS-FAST+L-XFMR-EXPRESS"],
];
