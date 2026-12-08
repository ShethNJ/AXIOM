import * as Dialog from "@radix-ui/react-dialog";
import { ArrowUpRight, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { NAV, MISSION_NAV, PRIMARY_NAV } from "./nav";

export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const options = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const routes = [...PRIMARY_NAV, ...MISSION_NAV, ...NAV].filter((n) => (n.label + " " + n.description).toLowerCase().includes(filter.trim().toLowerCase()));

  function changeOpen(value: boolean) {
    setOpen(value);
    if (!value) setFilter("");
  }
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k" && !event.repeat) {
        event.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function activate(path: string) {
    const selected = new URLSearchParams(location.search).get("mission");
    const next = selected && MISSION_NAV.some((n) => n.to === path) ? path + "?mission=" + encodeURIComponent(selected) : path;
    void navigate(next);
    changeOpen(false);
  }

  return <Dialog.Root open={open} onOpenChange={changeOpen}>
    <Dialog.Trigger asChild><Button size="sm" variant="outline" aria-label="Open command palette" className="shrink-0 px-2">
      <Search /><span className="hidden xl:inline">Jump to</span><kbd className="hidden rounded border border-border bg-bg px-1 font-mono text-2xs text-fg-muted xl:inline">Ctrl K</kbd>
    </Button></Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-50 bg-black/45" />
      <Dialog.Content className="fixed top-[13vh] left-1/2 z-50 w-[min(35rem,calc(100%-2rem))] -translate-x-1/2 overflow-hidden rounded-xl border border-border-strong bg-surface shadow-2xl"
        onOpenAutoFocus={(e) => { e.preventDefault(); input.current?.focus(); }}
        onKeyDown={(e) => {
          if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
          e.preventDefault();
          const buttons = Array.from(options.current?.querySelectorAll<HTMLButtonElement>("button") ?? []);
          const index = buttons.findIndex((el) => el === document.activeElement);
          const next = e.key === "ArrowDown" ? index + 1 : index - 1;
          if (next < 0) input.current?.focus();
          else buttons[next]?.focus();
        }}>
        <Dialog.Title className="sr-only">Command palette</Dialog.Title>
        <Dialog.Description className="sr-only">Search workspaces and use the arrow keys or Tab to navigate results.</Dialog.Description>
        <label className="flex items-center gap-3 border-b border-border px-4">
          <Search size={17} className="shrink-0 text-fg-muted" aria-hidden />
          <input aria-label="Search workspaces" ref={input} className="h-13 min-w-0 flex-1 bg-surface outline-none" placeholder="Search workspaces…" value={filter}
            onChange={(e) => setFilter(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && routes[0]) activate(routes[0].to); }} />
        </label>
        <div ref={options} className="max-h-[55vh] overflow-auto p-2">
          {routes.map((route) => <button type="button" key={route.to} onClick={() => activate(route.to)}
            className="flex w-full items-center gap-3 rounded-lg p-2.5 text-left hover:bg-surface-2 focus-visible:bg-surface-2">
            <route.icon size={16} className="shrink-0 text-accent" aria-hidden />
            <span className="min-w-0 flex-1"><span className="block font-medium">{route.label}</span><span className="block text-xs text-fg-muted">{route.description}</span></span>
            <ArrowUpRight size={14} className="shrink-0 text-fg-muted" aria-hidden />
          </button>)}
          {!routes.length && <p role="status" className="p-3 text-sm text-fg-muted">No matching workspaces.</p>}
        </div>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>;
}
