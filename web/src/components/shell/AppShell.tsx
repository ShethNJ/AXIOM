import { Menu, X } from "lucide-react";
import { Suspense, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useMeta } from "@/api/hooks";
import { dayToDate } from "@/lib/derive";
import { useScrollToHash } from "@/lib/useScrollToHash";
import { LoadingState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { ModeBadge } from "./ModeBadge";
import { NAV } from "./nav";
import { ThemeToggle } from "./ThemeToggle";

function Brand() {
  return (
    <div className="flex items-center gap-2 px-3 py-3">
      <svg viewBox="0 0 32 32" className="size-6 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="6" className="fill-fg" />
        <path d="M6 22h6l4-12 4 12h6" fill="none" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <div className="text-sm font-semibold leading-tight">Amber CriticalPath</div>
    </div>
  );
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex flex-col gap-0.5 px-2">
      {NAV.map((n) => (
        <NavLink
          key={n.to}
          to={n.to}
          end={n.to === "/"}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-fg-muted hover:bg-surface-2 hover:text-fg",
              isActive && "bg-surface-2 font-medium text-fg shadow-[inset_2px_0_0_var(--accent-fill)]",
            )
          }
        >
          <n.icon className="size-4 shrink-0" aria-hidden />
          {n.label}
        </NavLink>
      ))}
    </nav>
  );
}

export function AppShell() {
  const meta = useMeta();
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  useScrollToHash();
  const current = NAV.find((n) => (n.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(n.to)));
  return (
    <div className="flex h-full min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col overflow-y-auto border-r border-border bg-surface lg:flex">
        <Brand />
        <NavList />
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <button className="absolute inset-0 bg-black/40" aria-label="Close navigation" onClick={() => setOpen(false)} />
          <aside className="relative flex h-full w-64 flex-col border-r border-border bg-surface">
            <div className="flex items-center justify-between pr-2">
              <Brand />
              <Button variant="ghost" size="icon" onClick={() => setOpen(false)} aria-label="Close navigation">
                <X />
              </Button>
            </div>
            <NavList onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-surface/95 px-4 backdrop-blur-sm">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setOpen(true)} aria-label="Open navigation">
            <Menu />
          </Button>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-semibold" data-testid="project-name">
              {meta.data ? meta.data.project_name : meta.isError ? "Project unavailable" : "Loading project"}
            </div>
            <div className="truncate text-xs text-fg-muted" title={meta.data ? `project id ${meta.data.project_id}` : undefined}>
              {current?.label}
              {meta.data && (
                <>
                  {" "}· today is {dayToDate(meta.data.today, meta.data.day0_date) ?? `day ${meta.data.today}`} (project day {meta.data.today})
                </>
              )}
            </div>
          </div>
          <ModeBadge />
          <ThemeToggle />
        </header>
        <main id="main" className="min-w-0 flex-1 px-4 py-5 lg:px-8">
          <Suspense fallback={<LoadingState label="Loading page" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
