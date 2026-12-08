/**
 * Mission drivers for the chat page.
 *
 * live:     the real mission API. `run` opens the server-sent event stream first, so recorded trace steps appear
 *           while the backend is still working, then reconciles with GET /events after the run returns.
 * recorded: offline replay of web/public/replay/chat/<slug>.json, written by web/scripts/record-chat.py from real
 *           API responses (backend REPLAY=1 with recorded DeepSeek replies). Nothing is computed or approved here.
 */
import { apiPost } from "@/api/client";
import { missions, type Approval, type MissionEventRecord, type MissionView } from "@/api/mission";
import { PROMPTS } from "./prompts";

export type OnEvent = (event: MissionEventRecord) => void;

export interface Driver {
  kind: "live" | "recorded";
  create(objective: string): Promise<MissionView>;
  run(id: string, after: number, onEvent: OnEvent, signal?: AbortSignal): Promise<MissionView>;
  approve(id: string, approval: Approval, prefix: string): Promise<MissionView>;
  clarify(id: string, ambiguityId: string, answer: string): Promise<MissionView>;
  cancel(id: string): Promise<MissionView>;
}

export const liveDriver: Driver = {
  kind: "live",
  create: (objective) => missions.createWithServerModel(objective),
  async run(id, after, onEvent, signal) {
    let last = after;
    const emit = (event: MissionEventRecord) => {
      if (event.seq > last) {
        last = event.seq;
        onEvent(event);
      }
    };
    let stream: EventSource | null = null;
    if (typeof EventSource !== "undefined") {
      stream = new EventSource(missions.streamUrl(id, after));
      stream.addEventListener("step", (message) => emit(JSON.parse((message as MessageEvent<string>).data) as MissionEventRecord));
      stream.addEventListener("end", () => stream?.close());
      stream.onerror = () => stream?.close();
    }
    try {
      const view = await apiPost<MissionView>(`/api/v6/missions/${encodeURIComponent(id)}/run`, {}, signal);
      (await missions.events(id, last, signal)).events.forEach(emit);
      return view;
    } finally {
      stream?.close();
    }
  },
  approve: (id, approval, prefix) => missions.approve(id, approval, prefix),
  clarify: (id, ambiguityId, answer) => missions.clarify(id, ambiguityId, answer),
  cancel: (id) => missions.cancel(id, "stopped from the chat"),
};

interface RecordedStep {
  action: "create" | "run" | "approve";
  view: MissionView;
  events?: MissionEventRecord[];
}
export interface Recording {
  label: string;
  objective: string;
  steps: RecordedStep[];
}

/** A replay of one recorded mission. Steps are consumed in order; approvals are the recorded human's. */
export async function recordedDriver(objective: string): Promise<Driver> {
  const prompt = PROMPTS.find((item) => item.objective === objective.trim());
  if (!prompt) throw new Error("Replay mode can only show the two recorded missions. Pick one of the suggestions, or start the backend for live missions.");
  const response = await fetch(`${import.meta.env.BASE_URL}replay/chat/${prompt.slug}.json`);
  if (!response.ok || !response.headers.get("content-type")?.includes("json")) throw new Error("The recorded mission could not be loaded.");
  const record = (await response.json()) as Recording;
  let cursor = 0;
  let buffered: MissionEventRecord[] = [];
  const next = (action: RecordedStep["action"]) => {
    const index = record.steps.findIndex((step, position) => position >= cursor && step.action === action);
    if (index < 0) throw new Error("The recording has no further steps.");
    cursor = index + 1;
    return record.steps[index];
  };
  const refuse = () => Promise.reject(new Error("Replay mode cannot change a mission."));
  return {
    kind: "recorded",
    create: async () => next("create").view,
    async run(_id, _after, onEvent) {
      const step = next("run");
      [...buffered, ...(step.events ?? [])].forEach(onEvent);
      buffered = [];
      return step.view;
    },
    async approve() {
      const step = next("approve");
      buffered = step.events ?? [];
      return step.view;
    },
    clarify: refuse,
    cancel: refuse,
  };
}
