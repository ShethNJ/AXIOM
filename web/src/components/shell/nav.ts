import {
  Activity,
  Bot,
  BrainCircuit,
  FileSearch,
  FlaskConical,
  Gauge,
  SlidersHorizontal,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  description: string;
}

/** The 7 pages. Routes are stable: other workers and tests link to them. */
export const NAV: NavItem[] = [
  { to: "/", label: "Control Tower", icon: Gauge, description: "Health, reliability, schedule and recovery" },
  { to: "/workspace", label: "AI Workspace", icon: Bot, description: "Natural-language jobs, compiled and run" },
  { to: "/decision", label: "Decision Intelligence", icon: BrainCircuit, description: "Why, ask, reserve, spend, verify, act" },
  { to: "/judge", label: "Judge Mode", icon: SlidersHorizontal, description: "Change the inputs, watch the decision move" },
  { to: "/evidence", label: "Evidence Explorer", icon: FileSearch, description: "Documents, claims, ambiguity, certificates" },
  { to: "/research", label: "Research Lab", icon: FlaskConical, description: "Benchmarks, ablations, limitations" },
  { to: "/activity", label: "Activity & Approvals", icon: Activity, description: "Jobs, events, approvals, outbox" },
];
