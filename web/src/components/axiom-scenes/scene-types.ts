import type { SweepCell } from "@/api/mission";

export type CoreStage = "evidence" | "specialists" | "decision";

export interface CoreProps {
  active?: CoreStage;
  scattered?: boolean;
  onSelect?: (stage: CoreStage) => void;
  onHover?: (stage: CoreStage | undefined) => void;
  onScatter?: () => void;
}

export interface TwinNode {
  id: string;
  label: string;
  group?: string;
  start?: number;
  finish?: number;
  baselineFinish?: number;
  critical?: boolean;
  kind?: "review" | "equipment" | "delivery" | "install" | "milestone";
}

export interface TwinEdge {
  from: string;
  to: string;
  binding?: boolean;
}

export interface ProjectTwinProps {
  nodes: readonly TwinNode[];
  edges: readonly TwinEdge[];
  selected?: string;
  onSelect?: (id: string) => void;
}

export interface DecisionLandscapeProps {
  cells: readonly SweepCell[];
  xLabel: string;
  yLabel: string;
  selected?: SweepCell;
  onSelect?: (cell: SweepCell) => void;
}

export const stages = [
  { id: "evidence", title: "Read the update", description: "A supplier says a delivery will be late. Axiom connects the update to the work waiting on that delivery." },
  { id: "specialists", title: "Trace the delay", description: "Axiom checks the schedule to see which tasks will be held up and whether the final deadline moves." },
  { id: "decision", title: "Choose a fix", description: "Axiom compares recovery options and shows its checked recommendation. A person decides whether to spend." },
] as const;

export function cellKey(cell: Pick<SweepCell, "x" | "y">) {
  return `${cell.x}:${cell.y}`;
}

export function policyKind(cell: SweepCell) {
  return cell.candidates?.find((candidate) => candidate.id === cell.choice)?.kind ?? cell.choice;
}

export function policyLabel(cell: SweepCell) {
  const kind = policyKind(cell);
  const labels: Record<string, string> = {
    act: "Act", act_now: "Act now", "act now": "Act now", ask: "Investigate", ask_then_act: "Investigate",
    reserve: "Reserve", reserve_and_ask: "Reserve and investigate", reserve_then_ask: "Reserve and investigate",
    "reserve+ask": "Reserve and investigate", "do nothing": "Wait", skip: "Skip model call",
    wait: "Wait", monitor: "Monitor", use_model: "Use model", invoke_llm: "Use model", deterministic: "Deterministic",
  };
  return labels[kind] ?? kind.replace(/_/g, " ").replace(/^./, (value) => value.toUpperCase());
}

export function policyColor(cell: SweepCell) {
  const kind = policyKind(cell);
  if (kind.includes("reserve")) return "#efbc79";
  if (kind.includes("ask") || kind.includes("investigat")) return "#83b1cd";
  if (kind.includes("act") || kind.includes("model") || kind === "invoke_llm") return "#7cdfaa";
  return "#a5b6a6";
}

export function sweepValue(cell: SweepCell) {
  const value = cell.value_usd ?? cell.voc_usd;
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}
