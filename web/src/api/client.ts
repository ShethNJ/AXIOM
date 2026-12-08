/**
 * Typed API client. Live mode calls the local backend under /api (Vite proxies it to 127.0.0.1:8765 in dev;
 * the backend serves web/dist itself in production). Replay mode reads fixtures recorded by
 * `python -m cpath.api record --out web/public/replay`.
 *
 * Replay layout (what the recorder writes, what this client reads):
 *   replay/manifest.json   optional: { gets: { "/api/meta": "meta.json", ... },
 *                                      posts: [{ path: "/api/recompute", body: {...}, file: "recompute/0.json" }] }
 *   replay/<path>.json     fallback for a GET without a manifest entry: "/api/envelopes/risk" -> "envelopes/risk.json"
 * A POST in replay mode is answered only if that exact body was recorded; otherwise ReplayMissError lists the
 * recorded bodies so the UI can offer them. Replay mode never approves anything.
 *
 * Human session: the one-time login token is sent once to POST /api/session and is never stored by the UI;
 * the session itself is an HttpOnly cookie. The CSRF value is kept in memory and in this tab's sessionStorage (so a
 * reload does not strand a signed-in human: the value is useless without the HttpOnly cookie).
 */
import { API_BASE, REPLAY_BASE, isReplay } from "./config";
import type {
  AdvanceResponse,
  ApproveResponse,
  Card,
  Certificate,
  Document,
  Envelope,
  JobDetail,
  JobSummary,
  Meta,
  PreviewResponse,
  ProjectState,
  RecomputeRequest,
  RecomputeResponse,
  SamplesResponse,
  ScheduleResponse,
  SessionResponse,
  VerifyCertificateResponse,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;
  readonly path: string;
  constructor(path: string, status: number, detail: unknown) {
    super(`${path}: HTTP ${status}${detail ? ` (${typeof detail === "string" ? detail : JSON.stringify(detail)})` : ""}`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
    this.path = path;
  }
}

export class ReplayMissError extends Error {
  readonly path: string;
  readonly recorded: unknown[];
  constructor(path: string, recorded: unknown[]) {
    super(`replay: no recorded response for ${path}${recorded.length ? "" : " (nothing recorded for this endpoint)"}`);
    this.name = "ReplayMissError";
    this.path = path;
    this.recorded = recorded;
  }
}

interface ReplayManifest {
  gets?: Record<string, string>;
  posts?: { path: string; body: unknown; file: string }[];
}

let manifestPromise: Promise<ReplayManifest> | null = null;

function loadManifest(): Promise<ReplayManifest> {
  if (!manifestPromise) {
    manifestPromise = fetch(`${REPLAY_BASE}manifest.json`)
      .then((r) => (r.ok ? (r.json() as Promise<ReplayManifest>) : {}))
      .catch(() => ({}));
  }
  return manifestPromise;
}

/** Stable JSON: object keys sorted, so equal bodies compare equal regardless of key order. */
export function canonicalJson(v: unknown): string {
  if (Array.isArray(v)) return `[${v.map(canonicalJson).join(",")}]`;
  if (v && typeof v === "object") {
    const o = v as Record<string, unknown>;
    return `{${Object.keys(o)
      .filter((k) => o[k] !== undefined)
      .sort()
      .map((k) => `${JSON.stringify(k)}:${canonicalJson(o[k])}`)
      .join(",")}}`;
  }
  return JSON.stringify(v);
}

export function replayFileFor(path: string): string {
  const clean = path.split("?")[0].replace(/^\/api\/?/, "").replace(/\/+$/, "");
  return `${clean || "index"}.json`;
}

async function readJson(res: Response, path: string): Promise<unknown> {
  const text = await res.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : undefined;
  } catch {
    body = text;
  }
  if (!res.ok) {
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : body;
    throw new ApiError(path, res.status, detail);
  }
  return body;
}

async function replayGet<T>(path: string): Promise<T> {
  const m = await loadManifest();
  if (path.startsWith("/api/v6/") && path.includes("?") && !m.gets?.[path]) {
    throw new ReplayMissError(path, []);
  }
  const file = m.gets?.[path] ?? replayFileFor(path);
  const res = await fetch(`${REPLAY_BASE}${file}`);
  if (!res.ok) throw new ReplayMissError(path, []);
  const ct = res.headers.get("content-type") ?? "";
  if (ct.includes("text/html")) throw new ReplayMissError(path, []); // SPA fallback page, not a fixture
  return (await res.json()) as T;
}

async function replayPost<T>(path: string, body: unknown): Promise<T> {
  const m = await loadManifest();
  const recorded = (m.posts ?? []).filter((p) => p.path === path);
  const key = canonicalJson(body);
  const hit = recorded.find((p) => canonicalJson(p.body) === key);
  if (!hit) throw new ReplayMissError(path, recorded.map((p) => p.body));
  const res = await fetch(`${REPLAY_BASE}${hit.file}`);
  if (!res.ok) throw new ReplayMissError(path, recorded.map((p) => p.body));
  return (await res.json()) as T;
}

/** Bodies recorded for a POST endpoint in the replay manifest (replay mode only offers these). */
export async function recordedPosts(path: string): Promise<unknown[]> {
  const m = await loadManifest();
  return (m.posts ?? []).filter((p) => p.path === path).map((p) => p.body);
}

/**
 * Replay only: the recorded responses of a POST endpoint, read from the fixtures (no request is made, nothing
 * changes). Live mode returns [] so callers never trigger a state-changing POST just to display a result.
 */
export async function recordedResponses<T>(path: string): Promise<{ body: unknown; response: T }[]> {
  if (!isReplay()) return [];
  const m = await loadManifest();
  const hits = (m.posts ?? []).filter((p) => p.path === path);
  const out: { body: unknown; response: T }[] = [];
  for (const h of hits) {
    const res = await fetch(`${REPLAY_BASE}${h.file}`);
    if (res.ok) out.push({ body: h.body, response: (await res.json()) as T });
  }
  return out;
}

export async function apiGet<T>(path: string, signal?: AbortSignal): Promise<T> {
  if (isReplay()) return replayGet<T>(path);
  const res = await fetch(`${API_BASE}${path.replace(/^\/api/, "")}`, {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    signal,
  });
  return (await readJson(res, path)) as T;
}

const CSRF_KEY = "cp-csrf"; // tab-scoped; pairs with the HttpOnly session cookie
let csrfToken: string | null = null;

function csrfFromCookie(): string | null {
  if (typeof document === "undefined") return null;
  const m = document.cookie.match(/(?:^|;\s*)cp_csrf=([^;]+)/);
  if (m) return decodeURIComponent(m[1]);
  try {
    return sessionStorage.getItem(CSRF_KEY);
  } catch {
    return null;
  }
}

function rememberCsrf(value: string | null): void {
  csrfToken = value;
  try {
    if (value) sessionStorage.setItem(CSRF_KEY, value);
    else sessionStorage.removeItem(CSRF_KEY);
  } catch {
    /* storage unavailable: memory only */
  }
}

export async function apiPost<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  if (isReplay()) return replayPost<T>(path, body);
  const headers: Record<string, string> = { "Content-Type": "application/json", Accept: "application/json" };
  const csrf = csrfToken ?? csrfFromCookie();
  if (csrf) headers["X-CSRF"] = csrf;
  const res = await fetch(`${API_BASE}${path.replace(/^\/api/, "")}`, {
    method: "POST",
    credentials: "same-origin",
    headers,
    body: JSON.stringify(body ?? {}),
    signal,
  });
  return (await readJson(res, path)) as T;
}

// ------------------------------------------------------------------ endpoint helpers (contract v1)
export const api = {
  meta: (s?: AbortSignal) => apiGet<Meta>("/api/meta", s),
  project: (s?: AbortSignal) => apiGet<ProjectState>("/api/project", s),
  schedule: (s?: AbortSignal) => apiGet<ScheduleResponse>("/api/schedule", s),
  card: (s?: AbortSignal) => apiGet<Card>("/api/card", s),
  envelope: <R>(analyzer: string, s?: AbortSignal) => apiGet<Envelope<R>>(`/api/envelopes/${analyzer}`, s),
  recompute: (body: RecomputeRequest, s?: AbortSignal) => apiPost<RecomputeResponse>("/api/recompute", body, s),
  evidencePreview: (document: Document, s?: AbortSignal) => apiPost<PreviewResponse>("/api/evidence/preview", { document }, s),
  verifyCertificate: (certificate: Certificate | Record<string, unknown>, jobId?: string, s?: AbortSignal) =>
    apiPost<VerifyCertificateResponse>("/api/verify_certificate", jobId ? { certificate, job_id: jobId } : { certificate }, s),
  compile: (text: string, s?: AbortSignal) => apiPost<Record<string, unknown>>("/api/compile", { text }, s),
  evidenceSamples: (s?: AbortSignal) => apiGet<SamplesResponse>("/api/evidence/samples", s),
  benchmarks: (s?: AbortSignal) => apiGet<Record<string, unknown>>("/api/benchmarks", s),
  limitations: (s?: AbortSignal) => apiGet<Record<string, unknown>>("/api/limitations", s),
  jobs: (s?: AbortSignal) => apiGet<JobSummary[]>("/api/jobs", s),
  job: (id: string, s?: AbortSignal) => apiGet<JobDetail>(`/api/jobs/${encodeURIComponent(id)}`, s),
  session: (s?: AbortSignal) => apiGet<SessionResponse>("/api/session", s),
};

/**
 * Human-session flow (rule 3). `login` sends the token the human typed (printed by `python -m cpath.cli serve`)
 * once; the server answers with an HttpOnly cookie. The token is not kept anywhere by the UI.
 */
let pendingDemo: Promise<SessionResponse | null> | null = null;

export const humanSession = {
  async login(token: string): Promise<void> {
    if (isReplay()) throw new Error("replay mode cannot open a human session or approve");
    const out = await apiPost<SessionResponse | undefined>("/api/session", { token });
    rememberCsrf(out?.csrf ?? out?.csrf_token ?? csrfFromCookie());
  },
  /**
   * Public demonstration mode only: a fresh, isolated demo-visitor session (no token). It can create, run and
   * approve its own missions on the synthetic project, with simulated execution, and nothing else.
   */
  async demo(): Promise<SessionResponse> {
    if (isReplay()) throw new Error("replay mode cannot open a session");
    const out = await apiPost<SessionResponse>("/api/session/demo", {});
    rememberCsrf(out?.csrf ?? out?.csrf_token ?? null);
    return out;
  },
  /**
   * On a public demo server, make sure this tab holds a usable session before a mission request: reuse the
   * current one, or open a demo-visitor session. A no-op elsewhere (the token login stays the only way in).
   */
  ensureDemo(): Promise<SessionResponse | null> {
    if (isReplay()) return Promise.resolve(null);
    pendingDemo ??= (async () => {
      const s = await api.session();
      if (!s.public_demo) return s;
      if (s.authenticated && (s.kind === "operator" || csrfToken || csrfFromCookie())) return s;
      return humanSession.demo();
    })().finally(() => { pendingDemo = null; });
    return pendingDemo;
  },
  async logout(): Promise<void> {
    rememberCsrf(null);
    if (isReplay()) return;
    const res = await fetch(`${API_BASE}/session`, { method: "DELETE", credentials: "same-origin" });
    await readJson(res, "/api/session");
  },
  /** Records the approval of exactly this plan hash. Nothing is sent until `advance`. */
  async approve(jobId: string, planHashPrefix: string): Promise<ApproveResponse> {
    if (isReplay()) throw new Error("replay mode cannot approve");
    return apiPost<ApproveResponse>(`/api/jobs/${encodeURIComponent(jobId)}/approve`, { plan_hash_prefix: planHashPrefix });
  },
  /** The dispatch step: the runtime revalidates every approval against the CURRENT plan hash, then sends. */
  async advance(jobId: string, planHashPrefix?: string): Promise<AdvanceResponse> {
    if (isReplay()) throw new Error("replay mode cannot dispatch");
    return apiPost<AdvanceResponse>(`/api/jobs/${encodeURIComponent(jobId)}/advance`, planHashPrefix ? { plan_hash_prefix: planHashPrefix } : {});
  },
};

export type { Card, Meta };
