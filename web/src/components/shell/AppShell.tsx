import * as Dialog from "@radix-ui/react-dialog";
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
import { MISSION_NAV, NAV } from "./nav";
import { ThemeToggle } from "./ThemeToggle";
import { CommandPalette } from "./CommandPalette";

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-4 py-4">
      <svg viewBox="0 0 32 32" className="size-8 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="6" className="fill-fg" />
        <path d="M6 22h6l4-12 4 12h6" fill="none" stroke="#f59e0b" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <div className="leading-tight"><div className="text-base font-semibold tracking-tight">Axiom</div><div className="text-2xs text-fg-muted">CriticalPath</div></div>
    </div>
  );
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const loc = useLocation();
  const selected = new URLSearchParams(loc.search).get("mission");
  return (
    <nav aria-label="Primary" className="flex flex-col gap-0.5 px-2 pb-4">
      {[...MISSION_NAV, ...NAV].map((n) => (
        <NavLink
          key={n.to}
          to={selected && MISSION_NAV.includes(n) ? { pathname: n.to, search: new URLSearchParams({ mission: selected }).toString() } : n.to}
          end={n.to === "/"}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm text-fg-muted transition-colors hover:bg-surface-2 hover:text-fg",
              n.to === "/" && "mt-3 border-t border-border pt-3",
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
  const current = [...MISSION_NAV, ...NAV].find((n) => n.to === loc.pathname);
  return (
    <div className="flex h-full min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">
        Skip to content
      </a>
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col overflow-y-auto border-r border-border bg-surface lg:flex">
        <Brand />
        <NavList />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-1.5 border-b border-border bg-surface/95 px-2 backdrop-blur-sm sm:gap-3 sm:px-4">
          <Dialog.Root open={open} onOpenChange={setOpen}>
            <Dialog.Trigger asChild>
              <Button variant="ghost" size="icon" className="shrink-0 lg:hidden" aria-label="Open navigation"><Menu /></Button>
            </Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className="fixed inset-0 z-40 bg-black/40" />
              <Dialog.Content className="fixed inset-y-0 left-0 z-50 flex w-64 flex-col overflow-y-auto border-r border-border bg-surface">
                <Dialog.Title className="sr-only">Navigation</Dialog.Title>
                <Dialog.Description className="sr-only">Choose an Axiom workspace.</Dialog.Description>
                <div className="flex items-center justify-between pr-2">
                  <Brand />
                  <Dialog.Close asChild><Button variant="ghost" size="icon" aria-label="Close navigation"><X /></Button></Dialog.Close>
                </div>
                <NavList onNavigate={() => setOpen(false)} />
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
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
          <CommandPalette />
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
