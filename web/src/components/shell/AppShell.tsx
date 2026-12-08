import { Menu, X } from "lucide-react";
import { Suspense, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useMeta } from "@/api/hooks";
import { useScrollToHash } from "@/lib/useScrollToHash";
import { LoadingState } from "@/components/states";
import { CommandPalette } from "./CommandPalette";
import { ModeBadge } from "./ModeBadge";
import { MISSION_NAV, NAV, PRIMARY_NAV } from "./nav";
import { ThemeToggle } from "./ThemeToggle";

function Brand() {
  return <Link to="/" className="fx-brand" aria-label="Axiom home">
    <svg viewBox="0 0 34 34" width="34" height="34" aria-hidden="true">
      <rect width="34" height="34" rx="8" fill="currentColor" />
      <path d="M8 24 17 8l9 16M12 19h10" fill="none" stroke="var(--fx-bg)" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
    <span>axiom<span aria-hidden="true">.</span></span>
  </Link>;
}

function MissionTools() {
  const { pathname, search } = useLocation();
  const meta = useMeta();
  const isMission = MISSION_NAV.some((item) => item.to === pathname);
  const links = isMission ? MISSION_NAV : NAV.filter((item) => item.to !== "/briefing" && item.to !== "/research/lab");
  const selection = new URLSearchParams(search).get("mission");
  return <div className="fx-tool-bar">
    <div className="fx-wrap fx-tool-inner">
      <span className="fx-workspace-project" data-testid="project-name">{meta.data?.project_name ?? (meta.isError ? "Project unavailable" : "Loading project")}</span>
      <nav aria-label="Workspace tools">
        {links.map(({ to, label }) => <NavLink key={to} to={{ pathname: to, search: isMission && selection ? new URLSearchParams({ mission: selection }).toString() : "" }}>{label}</NavLink>)}
      </nav>
      <ModeBadge />
    </div>
  </div>;
}

export function AppShell() {
  const [menuPath, setMenuPath] = useState<string>();
  const { pathname, search } = useLocation();
  const open = menuPath === pathname;
  const workspace = [...MISSION_NAV, ...NAV].some((item) => item.to === pathname) && pathname !== "/research/lab";
  const mission = new URLSearchParams(search).get("mission");
  const missionUrl = mission ? "/missions?mission=" + encodeURIComponent(mission) : "/missions";
  useScrollToHash();
  return <div className="fx-shell">
    <a href="#main" className="fx-skip">Skip to content</a>
    <header className="fx-header">
      <div className="fx-wrap fx-header-inner">
        <Brand />
        <nav id="primary-navigation" className={"fx-primary" + (open ? " fx-primary-open" : "")} aria-label="Primary">
          {PRIMARY_NAV.map(({ to, label }) => <NavLink key={to} to={to} end={to === "/"} onClick={() => setMenuPath(undefined)}>{label}</NavLink>)}
        </nav>
        <div className="fx-header-tools">
          <CommandPalette />
          <ThemeToggle />
          <Link to={missionUrl} className="fx-header-launch">Launch mission</Link>
          <button type="button" className="fx-menu" aria-label={open ? "Close navigation" : "Open navigation"} aria-expanded={open} aria-controls="primary-navigation" onClick={() => setMenuPath(open ? undefined : pathname)}>{open ? <X size={19} /> : <Menu size={19} />}</button>
        </div>
      </div>
      {workspace ? <MissionTools /> : <span className="sr-only"><ModeBadge /></span>}
    </header>
    <main id="main" className={workspace || pathname === "/research/lab" ? "fx-wrap fx-workspace-content" : undefined}>
      <Suspense fallback={<div className="fx-wrap fx-page-loading"><LoadingState label="Loading page" /></div>}>
        <Outlet />
      </Suspense>
    </main>
    <footer className="fx-footer"><div className="fx-wrap fx-footer-inner">
      <Brand />
      <small>Decision intelligence for complex projects.</small>
      <nav aria-label="Footer"><Link to="/try">Try it yourself</Link><Link to="/research">Research</Link><Link to="/under-the-hood">Under the hood</Link></nav>
    </div></footer>
  </div>;
}
