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

/** Route table: paths match components/shell/nav.ts. */
export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Briefing /> },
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
