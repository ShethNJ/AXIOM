import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";
import { mostRelevantJob, useJobs } from "./jobsApi";

/** ?job= selection that never leaves the page empty: with no job chosen, the most relevant one opens (URL replaced, not pushed). */
export function useSelectedJob(): [string | null, (id: string) => void] {
  const [params, setParams] = useSearchParams();
  const selected = params.get("job");
  const jobs = useJobs();
  const pick = mostRelevantJob(jobs.data);
  const set = (id: string, replace = false) =>
    setParams(
      (p) => {
        const n = new URLSearchParams(p);
        n.set("job", id);
        return n;
      },
      { replace },
    );
  useEffect(() => {
    if (!selected && pick) set(pick, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected, pick]);
  return [selected, (id: string) => set(id)];
}
