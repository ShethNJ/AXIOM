import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { apiGet } from "@/api/client";
import { isReplay } from "@/api/config";
import { PageHeader } from "@/components/PageHeader";
import { ErrorState, LoadingState } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CliTab } from "./Cli";
import { LimitationsTab, PlanTab, RunsTab } from "./Docs";
import { SECTIONS } from "./lab/content";
import { InteractiveSlot } from "./lab/Interactive";
import { INTERACTIVE } from "./lab/interactiveSpec";
import { Figures, LabSection, Lead, NegativeResults, ReadingGuide, Reproducibility, Toc } from "./lab/Lab";
import { extraFigures, sectionFigures, useLabData } from "./lab/useLab";
import { isObj, num, reportRows, type BenchmarksOut, type LimitationsOut } from "./parse";
import { PublicTab } from "./Public";
import { AblationsTab, CostTab, RegretTab, TracksTab } from "./Tracks";

const mode = () => (isReplay() ? "replay" : "live");

/** "Records as committed": the record-level views (GET /api/benchmarks), kept under the section they evidence. */
function Records({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border bg-surface p-4" data-testid="records">
      <h3 className="text-sm font-semibold">
        {title} <span className="font-normal text-fg-muted">· records as committed, nothing recomputed</span>
      </h3>
      {children}
    </div>
  );
}

/** Spend vs API-equivalent cost, stated as facts of the protocol (results/RUNS_README.md §1.1), not as a chart. */
function CostFacts() {
  return (
    <div className="grid gap-3 sm:grid-cols-2" data-testid="cost-facts">
      <div className="rounded-lg border border-border bg-surface p-4">
        <div className="text-2xs font-medium tracking-wide text-fg-subtle uppercase">Actual spend</div>
        <div className="figure t-stat mt-1">$0</div>
        <p className="mt-1 text-xs text-fg-muted">
          Model rows ran on subscription quota (Codex CLI, Antigravity CLI, Claude Code); Axiom's engine runs on local CPU.
          Source: results/RUNS_README.md §1.1.
        </p>
      </div>
      <div className="rounded-lg border border-dashed border-border-strong bg-surface p-4">
        <div className="text-2xs font-medium tracking-wide text-fg-subtle uppercase">API-equivalent cost</div>
        <div className="mt-1 text-sm font-medium">Tokens × public list price, for scale only</div>
        <p className="mt-1 text-xs text-fg-muted">
          What the same token volume would cost on a pay-as-you-go key. It was not spent, and it is never shown as spend. Prices:
          results/RUNS_README.md §6.
        </p>
      </div>
    </div>
  );
}

/**
 * Research Lab (/research): what Axiom (criticalpath-v5) contributes mathematically and economically, and the evidence.
 * Figures come from research/manifest.json and their data CSVs (synced from results/research_lab); record-level
 * views come from GET /api/benchmarks and /api/limitations exactly as committed.
 */
export default function ResearchPage() {
  const bench = useQuery({ queryKey: [mode(), "benchmarks"], queryFn: ({ signal }) => apiGet<BenchmarksOut>("/api/benchmarks", signal) });
  const lim = useQuery({ queryKey: [mode(), "limitations"], queryFn: ({ signal }) => apiGet<LimitationsOut>("/api/limitations", signal) });
  const lab = useLabData();
  const d = bench.data;
  const rows = reportRows(d?.runs_report?.summary?.content);
  const publicCosts = (d?.public ?? [])
    .filter((f) => isObj(f.content) && "inference_cost_usd" in f.content)
    .map((f) => ({ file: f.file, usd: num((f.content as Record<string, unknown>).inference_cost_usd) }));

  /** Record views need /api/benchmarks: one loading / error state each, never a blank. */
  const withRecords = (render: (b: BenchmarksOut) => ReactNode) =>
    bench.isLoading ? (
      <LoadingState label="Loading benchmark records" rows={4} />
    ) : bench.isError ? (
      <ErrorState error={bench.error} onRetry={() => void bench.refetch()} />
    ) : d ? (
      render(d)
    ) : null;

  const records: Record<string, ReactNode> = {
    coverage: <Records title="CIB tracks">{withRecords(() => <TracksTab rows={rows} />)}</Records>,
    economics: (
      <Records title="Regret, policies and ablations">
        {withRecords(() => (
          <Tabs defaultValue="regret">
            <TabsList aria-label="Economic decision records">
              <TabsTrigger value="regret">Regret & policies</TabsTrigger>
              <TabsTrigger value="ablations">Ablations</TabsTrigger>
            </TabsList>
            <TabsContent value="regret">
              <RegretTab rows={rows} />
            </TabsContent>
            <TabsContent value="ablations">
              <AblationsTab rows={rows} />
            </TabsContent>
          </Tabs>
        ))}
      </Records>
    ),
    public: (
      <Records title="Public benchmark records">
        {withRecords((b) => (
          <Tabs defaultValue="public">
            <TabsList aria-label="Public benchmark records">
              <TabsTrigger value="public">Public benchmarks</TabsTrigger>
              <TabsTrigger value="models">Model rows</TabsTrigger>
            </TabsList>
            <TabsContent value="public">
              <PublicTab files={b.public ?? []} />
            </TabsContent>
            <TabsContent value="models">
              <CliTab data={b} />
            </TabsContent>
          </Tabs>
        ))}
      </Records>
    ),
    cost: <Records title="Cost & latency">{withRecords(() => <CostTab rows={rows} publicCosts={publicCosts} />)}</Records>,
  };

  const additional = extraFigures(lab, "additional");

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6">
      <PageHeader
        title="Research Lab"
        description={
          <>
            The mathematical and economic contributions of Axiom (criticalpath-v5), and the evidence for each. Figures are
            generated from committed records, every number carries its split, and an independent validator recomputes each
            figure's data; its verdict is on every figure.
          </>
        }
      />
      {d?.note && (
        <p className="text-xs text-fg-muted" data-testid="records-note">
          API: {d.note}
        </p>
      )}
      <Lead lab={lab} />
      <ReadingGuide />
      <Toc />
      {lab.state && <div data-testid="lab-state">{lab.state}</div>}

      {SECTIONS.map((s) => (
        <LabSection key={s.id} id={s.id} title={s.title} lede={s.lede} body={s.body}>
          {s.id === "cost" && <CostFacts />}
          <Figures ids={sectionFigures(s, lab)} lab={lab} />
          {records[s.id]}
        </LabSection>
      ))}

      <LabSection
        id="interactive"
        title="Interactive models"
        lede="The engines themselves, explorable: the risk engine's frontier, the decision engine's map, and an evidence-linked timeline."
        body={
          <p>
            These are computed by the real engines (cpath.engine.chance, cpath.engine.voi) and exported with the inputs that
            produced them. They illustrate the mechanisms on the demo project; they are not benchmark results.
          </p>
        }
      >
        <div className="flex flex-col gap-4">
          {INTERACTIVE.map((i) => (
            <InteractiveSlot key={i.id} id={i.id} />
          ))}
        </div>
      </LabSection>

      {additional.length > 0 && (
        <LabSection id="additional" title="Additional figures" lede="Figures in the manifest beyond the planned set.">
          <Figures ids={additional} lab={lab} />
        </LabSection>
      )}

      <LabSection id="limitations" title="Limitations and negative results" lede="What did not work, what cannot be claimed, and why.">
        <NegativeResults lab={lab} />
        <Records title="LIMITATIONS.md and BENCHMARKS.md">
          {lim.isLoading ? (
            <LoadingState label="Loading LIMITATIONS.md and BENCHMARKS.md" />
          ) : lim.isError ? (
            <ErrorState error={lim.error} onRetry={() => void lim.refetch()} />
          ) : lim.data ? (
            <LimitationsTab limitations={lim.data.limitations} benchmarks={lim.data.benchmarks} />
          ) : null}
        </Records>
      </LabSection>

      <LabSection id="reproducibility" title="Reproducibility" lede="Commands, the figure manifest, validation status, runs and the pre-registered plan.">
        <Reproducibility lab={lab}>
          <Records title="Runs and plan">
            {withRecords((b) => (
              <Tabs defaultValue="runs">
                <TabsList aria-label="Run records">
                  <TabsTrigger value="runs">Runs</TabsTrigger>
                  <TabsTrigger value="plan">Plan & amendments</TabsTrigger>
                </TabsList>
                <TabsContent value="runs">
                  <RunsTab data={b} />
                </TabsContent>
                <TabsContent value="plan">
                  <PlanTab plan={b.cli_runs?.plan} />
                </TabsContent>
              </Tabs>
            ))}
          </Records>
        </Reproducibility>
      </LabSection>
    </div>
  );
}
