import {
  Activity,
  Bot,
  BrainCircuit,
  Crosshair,
  FileSearch,
  FlaskConical,
  Gauge,
  GanttChartSquare,
  Newspaper,
  RadioTower,
  ShieldCheck,
  SlidersHorizontal,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  description: string;
}

export const PRIMARY_NAV: NavItem[] = [
  { to: "/", label: "Home", icon: Newspaper, description: "Explore Axiom decision intelligence" },
  { to: "/try", label: "Try it yourself", icon: SlidersHorizontal, description: "Give Axiom an objective and watch the agents, the maths and the result" },
  { to: "/how-it-works", label: "How it works", icon: BrainCircuit, description: "Architecture, benchmarks against frontier models, and limitations" },
];

export const MISSION_NAV: NavItem[] = [
  { to: "/missions", label: "Mission Control", icon: Crosshair, description: "Objectives, agent execution, and human review" },
  { to: "/digital-twin", label: "Digital Twin", icon: GanttChartSquare, description: "Equipment schedules, recovery, and dependencies" },
  { to: "/decision-intelligence", label: "Decision boundaries", icon: BrainCircuit, description: "Decision Intelligence, action values, and counterfactuals" },
  { to: "/risk-lab", label: "Risk & Optimization Lab", icon: FlaskConical, description: "Modeled completion dates and the cost–reliability frontier" },
  { to: "/trust-center", label: "Evidence & Trust Center", icon: ShieldCheck, description: "Source evidence, world graph, and independent checks" },
  { to: "/judge-mode", label: "Mission judge", icon: RadioTower, description: "Judge Mode with backend events and replanning" },
];

export const NAV: NavItem[] = [
  { to: "/briefing", label: "Briefing", icon: Newspaper, description: "The project in six findings, each with its proof" },
  { to: "/control-tower", label: "Control Tower", icon: Gauge, description: "Health, reliability, schedule and recovery" },
  { to: "/workspace", label: "AI Workspace", icon: Bot, description: "Natural-language jobs, compiled and run" },
  { to: "/decision", label: "Decision Intelligence", icon: BrainCircuit, description: "Why, ask, reserve, spend, verify, act" },
  { to: "/judge", label: "Judge Mode", icon: SlidersHorizontal, description: "Change the inputs, watch the decision move" },
  { to: "/evidence", label: "Evidence Explorer", icon: FileSearch, description: "Documents, claims, ambiguity, certificates" },
  { to: "/research/lab", label: "Research Lab", icon: FlaskConical, description: "Benchmarks, ablations, limitations" },
  { to: "/research/explore", label: "Benchmark explorer", icon: FlaskConical, description: "Interactive benchmark figures and methods" },
  { to: "/activity", label: "Activity & Approvals", icon: Activity, description: "Jobs, events, approvals, outbox" },
];
