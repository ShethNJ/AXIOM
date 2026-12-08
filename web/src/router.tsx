import { lazy } from "react";
import { createBrowserRouter, type RouteObject } from "react-router-dom";
import { AppShell } from "@/components/shell/AppShell";
import { NotFound } from "@/components/NotFound";

const Briefing = lazy(() => import("@/pages/briefing"));
const ControlTower = lazy(() => import("@/pages/control-tower"));
const Workspace = lazy(() => import("@/pages/workspace"));
const Decision = lazy(() => import("@/pages/decision"));
const Judge = lazy(() => import("@/pages/judge"));
const Evidence = lazy(() => import("@/pages/evidence"));
const Research = lazy(() => import("@/pages/research"));
const Activity = lazy(() => import("@/pages/activity"));
const MissionControl = lazy(() => import("@/pages/mission/control"));
const DigitalTwin = lazy(() => import("@/pages/mission/twin"));
const DecisionIntelligence = lazy(() => import("@/pages/mission/decision"));
const RiskLab = lazy(() => import("@/pages/mission/risk"));
const TrustCenter = lazy(() => import("@/pages/mission/trust"));
const MissionJudge = lazy(() => import("@/pages/mission/judge"));

/** Route table: paths match components/shell/nav.ts. */
export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Briefing /> },
      { path: "missions", element: <MissionControl /> },
      { path: "digital-twin", element: <DigitalTwin /> },
      { path: "decision-intelligence", element: <DecisionIntelligence /> },
      { path: "risk-lab", element: <RiskLab /> },
      { path: "trust-center", element: <TrustCenter /> },
      { path: "judge-mode", element: <MissionJudge /> },
      { path: "control-tower", element: <ControlTower /> },
      { path: "workspace", element: <Workspace /> },
      { path: "decision", element: <Decision /> },
      { path: "judge", element: <Judge /> },
      { path: "evidence", element: <Evidence /> },
      { path: "research", element: <Research /> },
      { path: "activity", element: <Activity /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];

export const router = createBrowserRouter(routes);
