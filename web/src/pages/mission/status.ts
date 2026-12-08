import type { MissionStatus, MissionView } from "@/api/mission";

export const numericTerm = (m: MissionView, kind: string, key: string) => {
  const value = m.contract.terms.find((term) => term.kind === kind)?.params[key];
  return typeof value === "number" ? value : undefined;
};

export const statusLabels: Record<MissionStatus, string> = {
  interpreting: "Interpreting", needs_clarification: "Awaiting clarification", planning: "Planning",
  waiting_approval: "Awaiting approval", executing: "Ready to execute", waiting_event: "Awaiting evidence",
  monitoring: "Monitoring", done: "Complete", needs_human: "Needs review", failed: "Failed",
  waiting_evidence: "Awaiting evidence", infeasible: "Infeasible as stated", cancelled: "Cancelled",
};

export function checkedStatus(mission: MissionView): MissionStatus {
  if (mission.status !== "done") return mission.status;
  // An older persisted mission may have reported completion even when its specialist did not succeed.
  const failedAnalysis = mission.trace.some((step) =>
    step.detail.needs_human === true || /no deterministic specialist|\(needs_human=True\)|^G\d+: .* failed:/.test(step.summary));
  return failedAnalysis ? "needs_human" : "done";
}
