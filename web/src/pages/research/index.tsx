import { useQuery } from "@tanstack/react-query";
import { apiGet } from "@/api/client";
import { isReplay } from "@/api/config";
import { PageHeader } from "@/components/PageHeader";
import { ErrorState, LoadingState } from "@/components/states";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Section } from "@/pages/workspace/common/bits";
import { CliTab } from "./Cli";
import { LimitationsTab, PlanTab, RunsTab } from "./Docs";
import { isObj, num, reportRows, type BenchmarksOut, type LimitationsOut } from "./parse";
import { PublicTab } from "./Public";
import { AblationsTab, CostTab, RegretTab, TracksTab } from "./Tracks";

const mode = () => (isReplay() ? "replay" : "live");

/** Research Lab (/research): benchmark and run records exactly as committed (GET /api/benchmarks, /api/limitations). */
export default function ResearchPage() {
  const bench = useQuery({ queryKey: [mode(), "benchmarks"], queryFn: ({ signal }) => apiGet<BenchmarksOut>("/api/benchmarks", signal) });
  const lim = useQuery({ queryKey: [mode(), "limitations"], queryFn: ({ signal }) => apiGet<LimitationsOut>("/api/limitations", signal) });
  const d = bench.data;
  const rows = reportRows(d?.runs_report?.summary?.content);
  const publicCosts = (d?.public ?? [])
    .filter((f) => isObj(f.content) && "inference_cost_usd" in f.content)
    .map((f) => ({ file: f.file, usd: num((f.content as Record<string, unknown>).inference_cost_usd) }));

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-5">
      <PageHeader
        title="Research Lab"
        description="Benchmark results as committed in results/: nothing on this page is recomputed. Labels, model ids and run ids are shown exactly as the records write them; pending tracks say why."
      />
      {d?.note && (
        <p className="text-xs text-fg-muted" data-testid="records-note">
          API: {d.note}
        </p>
      )}
      <Section title="Records" description="GET /api/benchmarks and GET /api/limitations.">
        {bench.isLoading ? (
          <LoadingState label="Loading benchmark records" rows={6} />
        ) : bench.isError ? (
          <ErrorState error={bench.error} onRetry={() => void bench.refetch()} />
        ) : d ? (
          <Tabs defaultValue="public">
            <TabsList aria-label="Research views">
              <TabsTrigger value="public">Public benchmarks</TabsTrigger>
              <TabsTrigger value="models">Model rows</TabsTrigger>
              <TabsTrigger value="tracks">CIB tracks</TabsTrigger>
              <TabsTrigger value="regret">Regret & policies</TabsTrigger>
              <TabsTrigger value="ablations">Ablations</TabsTrigger>
              <TabsTrigger value="cost">Cost & latency</TabsTrigger>
              <TabsTrigger value="plan">Plan & amendments</TabsTrigger>
              <TabsTrigger value="runs">Runs</TabsTrigger>
              <TabsTrigger value="limitations">Limitations</TabsTrigger>
            </TabsList>
            <TabsContent value="public">
              <PublicTab files={d.public ?? []} />
            </TabsContent>
            <TabsContent value="models">
              <CliTab data={d} />
            </TabsContent>
            <TabsContent value="tracks">
              <TracksTab rows={rows} />
            </TabsContent>
            <TabsContent value="regret">
              <RegretTab rows={rows} />
            </TabsContent>
            <TabsContent value="ablations">
              <AblationsTab rows={rows} />
            </TabsContent>
            <TabsContent value="cost">
              <CostTab rows={rows} publicCosts={publicCosts} />
            </TabsContent>
            <TabsContent value="plan">
              <PlanTab plan={d.cli_runs?.plan} />
            </TabsContent>
            <TabsContent value="runs">
              <RunsTab data={d} />
            </TabsContent>
            <TabsContent value="limitations">
              {lim.isLoading ? (
                <LoadingState label="Loading LIMITATIONS.md and BENCHMARKS.md" />
              ) : lim.isError ? (
                <ErrorState error={lim.error} onRetry={() => void lim.refetch()} />
              ) : lim.data ? (
                <LimitationsTab limitations={lim.data.limitations} benchmarks={lim.data.benchmarks} />
              ) : null}
            </TabsContent>
          </Tabs>
        ) : null}
      </Section>
    </div>
  );
}
