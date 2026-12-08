import { useQuery } from "@tanstack/react-query";
import { REPLAY_BASE } from "@/api/config";

/** One recorded request in public/replay/INDEX.json (written by the recorder, not by the UI). */
export interface StoryEntry {
  method: string;
  path: string;
  label: string;
  request: unknown;
  file: string;
  status: number;
  description?: string;
}

export interface ReplayIndex {
  entries?: StoryEntry[];
  simulated_approvals?: string;
  [extra: string]: unknown;
}

export async function getStatic<T>(file: string): Promise<T> {
  const res = await fetch(`${REPLAY_BASE}${file}`);
  if (!res.ok) throw new Error(`${REPLAY_BASE}${file}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

export const useReplayIndex = (enabled: boolean) =>
  useQuery({
    queryKey: ["replay", "INDEX"],
    enabled,
    staleTime: Infinity,
    queryFn: () => getStatic<ReplayIndex>("INDEX.json"),
  });

export interface RecordedPrompt {
  text: string;
  /** "run" when the recording holds a job run for this text (job_id), "preview" when only a compile preview. */
  kind: "run" | "preview";
  jobId?: string;
  description?: string;
}

/** The prompts a replay recording can answer: POST /api/jobs runs first, then POST /api/compile previews. */
export function recordedPrompts(
  index: ReplayIndex | undefined,
): RecordedPrompt[] {
  const out: RecordedPrompt[] = [];
  for (const e of index?.entries ?? []) {
    if (e.method !== "POST") continue;
    const body = (e.request ?? {}) as { text?: string; job_id?: string };
    if (!body.text) continue;
    if (e.path === "/api/jobs")
      out.push({
        text: body.text,
        kind: "run",
        jobId: body.job_id,
        description: e.description,
      });
    else if (
      e.path === "/api/compile" &&
      !out.some((p) => p.text === body.text)
    )
      out.push({
        text: body.text,
        kind: "preview",
        description: e.description,
      });
  }
  return out;
}
