import { ArrowDownRight, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { SplitBadge, SplitBadges, ValidationBadge } from "./badges";
import { CLAIMS, NEGATIVE, PLANNED } from "./content";
import { FigureCard, MissingFigure } from "./FigureCard";
import { compareIds, validationFor, validationMeta } from "./schema";
import { TOC, type LabData } from "./useLab";

function FigureLink({ id, lab }: { id: string; lab: LabData }) {
  const f = lab.byId.get(id);
  return (
    <li className="flex flex-wrap items-center gap-1.5">
      <a
        href={`#fig-${id}`}
        className="inline-flex items-center gap-1 font-mono text-2xs text-accent underline-offset-2 hover:underline focus-visible:outline-2 focus-visible:outline-ring"
      >
        <ArrowDownRight className="size-3" aria-hidden />
        {id}
      </a>
      {f ? (
        <>
          <SplitBadges splits={f.splitLabels} compact />
          <ValidationBadge v={validationFor(lab.validation, id)} />
        </>
      ) : (
        <span className="text-2xs text-fg-subtle">not generated yet</span>
      )}
    </li>
  );
}

/** The lead: what Axiom contributes, each claim tied to its figures and their split labels. */
export function Lead({ lab }: { lab: LabData }) {
  return (
    <section aria-labelledby="lab-claims" className="flex flex-col gap-3">
      <h2 id="lab-claims" className="t-section">
        What Axiom contributes
      </h2>
      <ol className="grid gap-3 md:grid-cols-2 xl:grid-cols-3" data-testid="claims">
        {CLAIMS.map((c, i) => (
          <li key={c.title} className="flex flex-col gap-2 rounded-lg border border-border bg-surface p-4" data-testid="claim">
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-2xs text-fg-subtle">{i + 1}</span>
              <h3 className="text-sm font-semibold">
                <a href={`#${c.section}`} className="hover:underline focus-visible:outline-2 focus-visible:outline-ring">
                  {c.title}
                </a>
              </h3>
            </div>
            <p className="text-xs text-fg-muted">{c.text}</p>
            <ul className="mt-auto flex flex-col gap-1" aria-label={`Evidence for: ${c.title}`}>
              {c.figures.map((id) => (
                <FigureLink key={id} id={id} lab={lab} />
              ))}
            </ul>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** How to read the page: split labels, money labels, the engine/model divider, validation. */
export function ReadingGuide() {
  return (
    <section aria-labelledby="lab-guide" className="rounded-lg border border-border bg-surface-2/50 p-4">
      <h2 id="lab-guide" className="mb-2 text-sm font-semibold">
        How to read this page
      </h2>
      <dl className="grid gap-x-4 gap-y-2 text-xs md:grid-cols-[max-content_1fr]">
        <dt className="flex flex-wrap gap-1">
          <SplitBadge split="held-out" />
          <SplitBadge split="diagnostic" />
          <SplitBadge split="dev" />
        </dt>
        <dd className="text-fg-muted">
          Every number carries its split. Held-out items were sealed before development. Diagnostic items were visible during
          development, so a comparison on them is never a clean held-out win. Dev items are where rules were written.
        </dd>
        <dt className="font-medium">modeled $ · API-equivalent $</dt>
        <dd className="text-fg-muted">
          Regret and expected loss are modeled dollars from synthetic worlds. API-equivalent dollars are tokens at list price;
          they were never spent (actual spend: $0, subscription quota).
        </dd>
        <dt className="font-medium">Engine | model rows</dt>
        <dd className="text-fg-muted">
          Deterministic engine evaluations (structured input, no model in the loop) and end-to-end model rows (text in, model in
          the loop) are drawn apart, with a divider and labels. Axiom is amber; comparators are grey.
        </dd>
        <dt className="font-medium">Validation</dt>
        <dd className="text-fg-muted">
          Each figure's data rows are recomputed by an independent validator from the raw records. The badge on each figure says
          whether that happened and whether it matched.
        </dd>
      </dl>
    </section>
  );
}

export function Toc() {
  return (
    <nav aria-label="Research Lab sections" className="sticky top-14 z-20 -mx-1 border-b border-border bg-bg/95 px-1 py-2 backdrop-blur-sm">
      <ul className="flex gap-1 overflow-x-auto text-xs whitespace-nowrap">
        {TOC.map((t) => (
          <li key={t.id}>
            <a
              href={`#${t.id}`}
              className="block rounded-md px-2 py-1 text-fg-muted hover:bg-surface-2 hover:text-fg focus-visible:outline-2 focus-visible:outline-ring"
            >
              {t.title}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** A Research Lab section: title, lede, the idea in words, its figures (or their absence), then the committed records. */
export function LabSection({
  id,
  title,
  lede,
  body,
  children,
  className,
}: {
  id: string;
  title: string;
  lede: string;
  body?: ReactNode;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className={cn("flex scroll-mt-28 flex-col gap-4 border-t border-border pt-6", className)}>
      <header className="flex flex-col gap-1">
        <h2 id={`${id}-h`} className="t-page text-xl">
          {title}
        </h2>
        <p className="text-sm text-fg-muted">{lede}</p>
      </header>
      {body && <div className="flex max-w-4xl flex-col gap-2 text-sm leading-relaxed text-fg [&_p]:text-pretty">{body}</div>}
      {children}
    </section>
  );
}

/** The manifest figures of a section, in id order; planned figures that are absent are named as missing. */
export function Figures({ ids, lab }: { ids: string[]; lab: LabData }) {
  if (lab.state) return null; // the page-level notice already says the manifest is missing
  return (
    <div className="flex flex-col gap-4">
      {[...ids].sort(compareIds).map((id) => {
        const f = lab.byId.get(id);
        return f ? (
          <FigureCard key={id} entry={f} validation={validationFor(lab.validation, id)} />
        ) : (
          <MissingFigure key={id} id={id} title={PLANNED[id] ?? id} />
        );
      })}
    </div>
  );
}

export function NegativeResults({ lab }: { lab: LabData }) {
  return (
    <div className="rounded-lg border border-warning/40 bg-warning-soft/40 p-4" data-testid="negative-results">
      <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold">
        <TriangleAlert className="size-4 text-warning" aria-hidden />
        Negative results and limits, stated up front
      </h3>
      <ul className="flex flex-col gap-2 text-sm">
        {NEGATIVE.map((n) => (
          <li key={n.text} className="flex flex-col gap-1" data-testid="negative-result">
            <span>{n.text}</span>
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {n.figures.map((id) => (
                <FigureLink key={id} id={id} lab={lab} />
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </div>
  );
}

const COMMANDS: { cmd: string; what: string }[] = [
  { cmd: "make figures", what: "Regenerate every static figure (SVG, PNG, PDF), its data CSV and results/research_lab/manifest.json from the raw records." },
  { cmd: "npm run sync:research   # in web/", what: "Copy results/research_lab/{figures,data,manifest.json,validation.json} into web/public/research/ for this page." },
  { cmd: "OPENBLAS_NUM_THREADS=1 C:/dev/cp-venv/Scripts/python.exe check.py", what: "The repository gate: tests, contracts and lint." },
];

/** Commands, the manifest (every figure with its script, commit and validation) and the validation status. */
export function Reproducibility({ lab, children }: { lab: LabData; children?: ReactNode }) {
  const figs = [...lab.byId.values()].sort((a, b) => compareIds(a.id, b.id));
  const statuses = figs.map((f) => validationFor(lab.validation, f.id).status);
  const vm = validationMeta(lab.validation);
  const count = (s: string) => statuses.filter((x) => x === s).length;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold">Commands</h3>
        <ul className="flex flex-col gap-2">
          {[...COMMANDS, ...(vm.command ? [{ cmd: vm.command, what: "Independent validation (as recorded in validation.json)." }] : [])].map((c) => (
            <li key={c.cmd} className="flex flex-col gap-0.5">
              <code className="w-fit rounded-md border border-border bg-surface-2 px-2 py-1 font-mono text-xs">{c.cmd}</code>
              <span className="text-xs text-fg-muted">{c.what}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-col gap-2" data-testid="validation-summary">
        <h3 className="text-sm font-semibold">Validation status</h3>
        {lab.validation === null ? (
          <p className="text-xs text-fg-muted">
            research/validation.json is not in this build: no figure has an independent recomputation recorded yet, so every
            figure reads "not yet validated".
          </p>
        ) : (
          <p className="text-xs text-fg-muted">
            {count("pass")} figure(s) validated, {count("fail")} failed, {count("none")} not yet validated
            {vm.generatedAt && <> · validated {vm.generatedAt}</>}
            {vm.gitCommit && <> at commit <code className="font-mono">{vm.gitCommit.slice(0, 10)}</code></>}
            {vm.tolerance && <> · tolerance {vm.tolerance}</>}. The full report is results/research_lab/VALIDATION.md.
          </p>
        )}
      </div>
      <div className="flex flex-col gap-2">
        <h3 className="text-sm font-semibold">Figure manifest</h3>
        {figs.length === 0 ? (
          <p className="text-xs text-fg-muted">No figure manifest in this build.</p>
        ) : (
          <div className="overflow-x-auto rounded-md border border-border">
            <table
              className="w-full border-collapse text-left text-xs [&_td]:border-t [&_td]:border-border [&_td]:px-2.5 [&_td]:py-1.5 [&_td]:align-top [&_th]:bg-surface-2 [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:font-medium [&_th]:text-fg-muted"
              aria-label="Figure manifest"
            >
              <thead>
                <tr>
                  <th scope="col">id</th>
                  <th scope="col">title</th>
                  <th scope="col">split</th>
                  <th scope="col">validation</th>
                  <th scope="col">script</th>
                  <th scope="col">commit · generated</th>
                  <th scope="col">sources</th>
                </tr>
              </thead>
              <tbody>
                {figs.map((f) => (
                  <tr key={f.id} data-testid="manifest-row">
                    <td>
                      <a href={`#fig-${f.id}`} className="font-mono text-accent hover:underline">
                        {f.id}
                      </a>
                    </td>
                    <td className="min-w-64">{f.title}</td>
                    <td>
                      <SplitBadges splits={f.splitLabels} compact />
                    </td>
                    <td>
                      <ValidationBadge v={validationFor(lab.validation, f.id)} />
                    </td>
                    <td className="font-mono text-2xs">{f.script ?? "not recorded"}</td>
                    <td className="font-mono text-2xs whitespace-nowrap">
                      {f.gitCommit?.slice(0, 10) ?? "n/a"}
                      {f.generatedAt && <div className="text-fg-subtle">{f.generatedAt}</div>}
                    </td>
                    <td>{f.sources.length}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {lab.manifest?.syncedAt && (
          <p className="text-2xs text-fg-subtle">
            Synced into the web build {lab.manifest.syncedAt}
            {lab.manifest.sourceDir && <> from {lab.manifest.sourceDir}</>}.
          </p>
        )}
      </div>
      {children}
    </div>
  );
}
