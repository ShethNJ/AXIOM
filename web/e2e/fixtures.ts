/**
 * Worker-scoped backend: `python -m cpath.cli serve --port <free>` from the repo root, on 127.0.0.1, with a
 * temp job store (CPATH_JOBS_DIR) and a temp CLI human-token file. The one-time login token is parsed from the
 * server's stdout and kept in memory only: never printed, never written, never put in a URL.
 */
import { test as base, expect, type APIRequestContext } from "@playwright/test";
import { spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import os from "node:os";
import path from "node:path";

export const REPO = path.resolve(import.meta.dirname, "..", "..");
export const CHASE = "Chase every submittal more than a week late";

export interface Backend {
  url: string;
  /** one-time login token printed by `cpath.cli serve` (read from stdout) */
  loginToken: string;
  /** the CLI channel's X-Human-Token (temp file written before start); used only to SET UP an approved job */
  cliHumanToken: string;
  log: () => string;
}

function python(): string {
  if (process.env.CPATH_PYTHON) return process.env.CPATH_PYTHON;
  const venv = "C:/dev/cp-venv/Scripts/python.exe";
  return existsSync(venv) ? venv : "python";
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = createServer();
    s.unref();
    s.on("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const a = s.address();
      const port = typeof a === "object" && a ? a.port : 0;
      s.close(() => resolve(port));
    });
  });
}

const redact = (text: string, secrets: string[]) => secrets.reduce((t, s) => (s ? t.split(s).join("<redacted>") : t), text);

export async function startBackend(extraEnv: Record<string, string> = {}): Promise<{ backend: Backend; stop: () => void }> {
  const port = await freePort();
  const tmp = mkdtempSync(path.join(os.tmpdir(), "cpath-e2e-"));
  const cliHumanToken = randomBytes(32).toString("hex");
  writeFileSync(path.join(tmp, "human_token"), cliHumanToken, { encoding: "utf-8", mode: 0o600 });
  const proc: ChildProcess = spawn(python(), ["-m", "cpath.cli", "serve", "--port", String(port)], {
    cwd: REPO,
    env: {
      ...process.env,
      PYTHONUNBUFFERED: "1",
      PYTHONIOENCODING: "utf-8",
      CPATH_JOBS_DIR: path.join(tmp, "jobs"),
      CPATH_V6_MISSIONS: path.join(tmp, "missions"),
      CPATH_HUMAN_TOKEN_FILE: path.join(tmp, "human_token"),
      ...extraEnv,
    },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let out = "";
  let loginToken = "";
  proc.stdout!.setEncoding("utf-8").on("data", (d: string) => (out += d));
  proc.stderr!.setEncoding("utf-8").on("data", (d: string) => (out += d));
  const log = () => redact(out, [loginToken, cliHumanToken]);
  const url = `http://127.0.0.1:${port}`;
  const deadline = Date.now() + 90_000;
  for (;;) {
    if (proc.exitCode !== null) throw new Error(`cpath.cli serve exited (${proc.exitCode}):\n${log()}`);
    if (!loginToken) {
      const m = out.match(/One-time human login token[^\n]*\r?\n\s*(\S+)/);
      if (m) loginToken = m[1];
    }
    if (loginToken) {
      try {
        const r = await fetch(`${url}/api/meta`);
        if (r.ok) break;
      } catch {
        /* not listening yet */
      }
    }
    if (Date.now() > deadline) throw new Error(`backend not ready after 90 s (token printed: ${!!loginToken}):\n${log()}`);
    await new Promise((r) => setTimeout(r, 250));
  }
  const stop = () => {
    // keep the server output for diagnosis, secrets redacted (var/ is gitignored)
    try {
      const dir = path.join(REPO, "var", "e2e");
      mkdirSync(dir, { recursive: true });
      writeFileSync(path.join(dir, `server-${port}.log`), log(), "utf-8");
    } catch {
      /* diagnostics only */
    }
    proc.kill();
    rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  };
  return { backend: { url, loginToken, cliHumanToken, log }, stop };
}

export const test = base.extend<{ api: APIRequestContext }, { backend: Backend }>({
  backend: [
    // eslint-disable-next-line no-empty-pattern
    async ({}, provide) => {
      const { backend, stop } = await startBackend();
      try {
        await provide(backend);
      } finally {
        stop();
      }
    },
    { scope: "worker", timeout: 120_000 },
  ],
  baseURL: async ({ backend }, provide) => provide(backend.url),
  api: async ({ playwright, backend }, provide) => {
    // generous: the first analyzer computation after a cold start can take well over 15 s on this machine
    const ctx = await playwright.request.newContext({ baseURL: backend.url, timeout: 120_000 });
    await provide(ctx);
    await ctx.dispose();
  },
});

export { expect };

/** Create a chase job through the API (precondition for steps that do not depend on the Workspace page). */
export async function createChaseJob(api: APIRequestContext, jobId: string): Promise<{ jobId: string; planHash: string }> {
  const r = await api.post("/api/jobs", { data: { text: CHASE, job_id: jobId } });
  expect(r.ok(), await r.text()).toBeTruthy();
  const id = (await r.json()).job_id as string;
  const d = await (await api.get(`/api/jobs/${id}`)).json();
  expect(d.status).toBe("waiting_approval");
  return { jobId: id, planHash: d.pending_approval.plan_hash as string };
}

/** Set-up only: record an approval through the CLI's human channel (X-Human-Token), not through the page. */
export async function approveViaCliChannel(api: APIRequestContext, backend: Backend, jobId: string, planHash: string) {
  const r = await api.post(`/api/jobs/${jobId}/approve`, {
    data: { plan_hash: planHash, approved_by: "e2e set-up (CLI channel)" },
    headers: { "X-Human-Token": backend.cliHumanToken },
  });
  expect(r.status(), await r.text()).toBe(200);
  expect((await r.json()).dispatch).toBe("pending");
}

/** Set-up only: the dispatch step (POST /api/jobs/{id}/advance) through the CLI's human channel. */
export async function advanceViaCliChannel(api: APIRequestContext, backend: Backend, jobId: string) {
  const r = await api.post(`/api/jobs/${jobId}/advance`, { data: {}, headers: { "X-Human-Token": backend.cliHumanToken } });
  expect(r.status(), await r.text()).toBe(200);
  return r.json();
}
