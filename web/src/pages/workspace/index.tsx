import { useSearchParams } from "react-router-dom";
import { PageHeader } from "@/components/PageHeader";
import { EmptyState } from "@/components/states";
import { Section } from "./common/bits";
import { useReplayMode } from "./common/mode";
import { Composer } from "./Composer";
import { JobDetailView } from "./JobDetail";
import { JobList, JobListHeader } from "./JobList";

/** AI Workspace (/workspace): natural-language job -> compile preview -> run -> durable job with its decision. */
export default function WorkspacePage() {
  const [params, setParams] = useSearchParams();
  const selected = params.get("job");
  const { replay } = useReplayMode();
  const select = (id: string) =>
    setParams((p) => {
      const n = new URLSearchParams(p);
      n.set("job", id);
      return n;
    });

  return (
    <div className="mx-auto flex max-w-7xl flex-col gap-5">
      <PageHeader
        title="AI Workspace"
        description="Type a job in plain English. CriticalPath compiles it to typed constraints, routes it to the right engine, checks every constraint independently, and hands it to a human when it cannot be sure."
      />
      <Section
        title="New job"
        description="POST /api/compile previews the typed program; POST /api/jobs runs it."
      >
        <Composer
          onRan={(out) => out.job_id && select(out.job_id)}
          readOnlyReason={
            replay
              ? "Replay mode: only job runs recorded by python -m cpath.api record can be shown."
              : null
          }
        />
      </Section>
      <div className="grid gap-5 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <Section
          title={<JobListHeader />}
          description="Durable job stores (GET /api/jobs), newest first."
          className="self-start"
        >
          <JobList selected={selected} onSelect={select} />
        </Section>
        <Section
          title="Job"
          description={
            selected
              ? `GET /api/jobs/${selected}`
              : "Select a job to see its decision."
          }
        >
          {selected ? (
            <JobDetailView jobId={selected} />
          ) : (
            <EmptyState
              title="No job selected"
              reason="Pick a job from the list, or run a new one above."
            />
          )}
        </Section>
      </div>
    </div>
  );
}
