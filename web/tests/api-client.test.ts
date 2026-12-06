/**
 * API client (src/api/client.ts) against the brief: replay manifest resolution, canonical POST matching,
 * replay never approves, the human session (token sent once, CSRF held in memory only, X-CSRF on approve).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { freshClient, html, json, notFound, persistedText, stubFetch } from "./helpers";

const R = "/replay/"; // import.meta.env.BASE_URL ("/") + "replay/"

afterEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.history.replaceState({}, "", "/");
});

describe("replay mode: GET resolution", () => {
  it("uses the manifest entry when the path is listed", async () => {
    const calls = stubFetch({
      [`${R}manifest.json`]: () => json({ gets: { "/api/meta": "meta.recorded.json" } }),
      [`${R}meta.recorded.json`]: () => json({ mode: "replay", commit: "c0ffee1" }),
    });
    const c = await freshClient("?replay=1");
    expect(c.isReplay()).toBe(true);
    await expect(c.api.meta()).resolves.toMatchObject({ mode: "replay", commit: "c0ffee1" });
    expect(calls.map((x) => x.url)).toEqual([`${R}manifest.json`, `${R}meta.recorded.json`]);
  });

  it("falls back to <path>.json when the manifest has no entry", async () => {
    const calls = stubFetch({
      [`${R}manifest.json`]: () => json({ gets: {} }),
      [`${R}envelopes/risk.json`]: () => json({ analyzer: "risk" }),
    });
    const c = await freshClient("?replay=1");
    await expect(c.api.envelope("risk")).resolves.toMatchObject({ analyzer: "risk" });
    expect(calls.at(-1)!.url).toBe(`${R}envelopes/risk.json`);
  });

  it("falls back to <path>.json when there is no manifest at all, and strips the query string", async () => {
    const calls = stubFetch({ [`${R}card.json`]: () => json({ diagnose: {} }) });
    const c = await freshClient("?replay=1");
    await expect(c.apiGet("/api/card?project_path=")).resolves.toEqual({ diagnose: {} });
    expect(calls.map((x) => x.url)).toContain(`${R}card.json`);
  });

  it("maps paths to files the way the recorder writes them", async () => {
    const c = await freshClient();
    expect(c.replayFileFor("/api/meta")).toBe("meta.json");
    expect(c.replayFileFor("/api/jobs/abc/events")).toBe("jobs/abc/events.json");
    expect(c.replayFileFor("/api/schedule/")).toBe("schedule.json");
    expect(c.replayFileFor("/api")).toBe("index.json");
  });

  it("a missing fixture or the SPA's index.html is a ReplayMissError, never data", async () => {
    stubFetch({ [`${R}manifest.json`]: () => notFound(), [`${R}schedule.json`]: () => html() });
    const c = await freshClient("?replay=1");
    await expect(c.api.schedule()).rejects.toBeInstanceOf(c.ReplayMissError);
    await expect(c.api.project()).rejects.toBeInstanceOf(c.ReplayMissError);
  });

  it("never calls the live API", async () => {
    const calls = stubFetch({ [`${R}manifest.json`]: () => json({}) });
    const c = await freshClient("?replay=1");
    await Promise.allSettled([c.api.meta(), c.api.card(), c.api.jobs(), c.api.recompute({ target: 0.5 })]);
    expect(calls.filter((x) => x.url.startsWith("/api"))).toEqual([]);
  });

  it("the ?replay=1 flag survives in-app navigation and ?replay=0 turns it off", async () => {
    stubFetch({});
    const c = await freshClient("?replay=1");
    expect(c.isReplay()).toBe(true); // first render reads the URL flag
    window.history.replaceState({}, "", "/judge");
    expect(c.isReplay()).toBe(true);
    window.history.replaceState({}, "", "/judge?replay=0");
    expect(c.isReplay()).toBe(false);
  });
});

describe("replay mode: POST matched by canonical (sorted-key) JSON body", () => {
  const manifest = {
    posts: [
      { path: "/api/recompute", body: { target: 0.5, levers_off: ["L-A"], delay_cost: { usd_per_day: 1, cap_usd: 2 } }, file: "recompute/0.json" },
      { path: "/api/recompute", body: { deadline_day: 1 }, file: "recompute/1.json" },
      { path: "/api/compile", body: { text: "hello" }, file: "compile/0.json" },
    ],
  };

  it("matches regardless of key order, including nested objects", async () => {
    const calls = stubFetch({
      [`${R}manifest.json`]: () => json(manifest),
      [`${R}recompute/0.json`]: () => json({ hit: 0 }),
    });
    const c = await freshClient("?replay=1");
    const out = await c.api.recompute({ delay_cost: { cap_usd: 2, usd_per_day: 1 }, levers_off: ["L-A"], target: 0.5 });
    expect(out).toEqual({ hit: 0 });
    expect(calls.at(-1)!.url).toBe(`${R}recompute/0.json`);
  });

  it("ignores undefined keys but not array order or values", async () => {
    stubFetch({ [`${R}manifest.json`]: () => json(manifest), [`${R}recompute/1.json`]: () => json({ hit: 1 }) });
    const c = await freshClient("?replay=1");
    await expect(c.api.recompute({ deadline_day: 1, target: undefined })).resolves.toEqual({ hit: 1 });
    await expect(c.api.recompute({ deadline_day: 2 })).rejects.toBeInstanceOf(c.ReplayMissError);
  });

  it("an unrecorded body is a ReplayMissError listing the recorded bodies for that path only", async () => {
    stubFetch({ [`${R}manifest.json`]: () => json(manifest) });
    const c = await freshClient("?replay=1");
    const err = await c.api.recompute({ target: 0.6 }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(c.ReplayMissError);
    const miss = err as InstanceType<typeof c.ReplayMissError>;
    expect(miss.path).toBe("/api/recompute");
    expect(miss.recorded).toHaveLength(2);
    expect(miss.recorded).toContainEqual({ deadline_day: 1 });
  });

  it("a path match is required: the same body on another endpoint does not hit", async () => {
    stubFetch({ [`${R}manifest.json`]: () => json(manifest) });
    const c = await freshClient("?replay=1");
    await expect(c.api.compile("hello2")).rejects.toBeInstanceOf(c.ReplayMissError);
  });

  it("canonicalJson is key-order independent and drops undefined", async () => {
    const c = await freshClient();
    expect(c.canonicalJson({ b: 1, a: { d: [1, { y: 2, x: 1 }], c: undefined } })).toBe('{"a":{"d":[1,{"x":1,"y":2}]},"b":1}');
    expect(c.canonicalJson({ a: 1, b: 2 })).toBe(c.canonicalJson({ b: 2, a: 1 }));
    expect(c.canonicalJson([2, 1])).not.toBe(c.canonicalJson([1, 2]));
  });
});

describe("replay mode cannot open a session or approve", () => {
  it("login and approve throw without any network call", async () => {
    const calls = stubFetch({ [`${R}manifest.json`]: () => json({}) });
    const c = await freshClient("?replay=1");
    await expect(c.humanSession.login("not-a-real-token")).rejects.toThrow(/replay/i);
    await expect(c.humanSession.approve("job-1", "abcdef12")).rejects.toThrow(/replay/i);
    expect(calls.filter((x) => x.url.includes("session") || x.url.includes("approve"))).toEqual([]);
  });
});

describe("live mode", () => {
  it("GETs go to /api with same-origin credentials and errors carry status and detail", async () => {
    const calls = stubFetch({
      "/api/meta": () => json({ mode: "live" }),
      "/api/jobs/missing": () => json({ detail: "no job" }, 404),
    });
    const c = await freshClient();
    expect(c.isReplay()).toBe(false);
    await c.api.meta();
    expect(calls[0]).toMatchObject({ url: "/api/meta", method: "GET", credentials: "same-origin" });
    const err = await c.api.job("missing").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(c.ApiError);
    expect(err).toMatchObject({ status: 404, detail: "no job", path: "/api/jobs/missing" });
  });

  it("job ids are URL-encoded", async () => {
    const calls = stubFetch({});
    const c = await freshClient();
    await c.api.job("a/b").catch(() => undefined);
    expect(calls[0].url).toBe("/api/jobs/a%2Fb");
  });
});

describe("human session: token once, CSRF in memory only, X-CSRF on approve", () => {
  const TOKEN = "test-login-token-not-real";
  const CSRF = "test-csrf-value-not-real";

  function sessionRoutes() {
    return stubFetch({
      "POST /api/session": () => json({ authenticated: true, csrf: CSRF, csrf_token: CSRF, expires_at: 1 }),
      "DELETE /api/session": () => json({ authenticated: false }),
      "POST /api/jobs/job-1/approve": (call) =>
        (call.body as { plan_hash_prefix?: string }).plan_hash_prefix === "abcdef12"
          ? json({ approved: true, channel: "web" })
          : json({ detail: { reason: "type the first 8 characters", current_plan_hash: "abcdef12" + "0".repeat(56) } }, 409),
    });
  }

  it("login sends the token once to POST /api/session and stores neither token nor CSRF", async () => {
    const calls = sessionRoutes();
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const c = await freshClient();
    await c.humanSession.login(TOKEN);
    const login = calls.filter((x) => x.url === "/api/session");
    expect(login).toHaveLength(1);
    expect(login[0]).toMatchObject({ method: "POST", body: { token: TOKEN }, credentials: "same-origin" });
    const text = persistedText();
    expect(text).not.toContain(TOKEN);
    expect(text).not.toContain(CSRF);
    for (const [k, v] of setItem.mock.calls) {
      expect(`${k}=${v}`).not.toContain(TOKEN);
      expect(`${k}=${v}`).not.toContain(CSRF);
    }
  });

  it("approve sends X-CSRF from memory and the typed prefix, nothing else secret", async () => {
    const calls = sessionRoutes();
    const c = await freshClient();
    await c.humanSession.login(TOKEN);
    await expect(c.humanSession.approve("job-1", "abcdef12")).resolves.toMatchObject({ approved: true, channel: "web" });
    const ap = calls.find((x) => x.url === "/api/jobs/job-1/approve")!;
    expect(ap.method).toBe("POST");
    expect(ap.headers["x-csrf"]).toBe(CSRF);
    expect(ap.body).toEqual({ plan_hash_prefix: "abcdef12" });
    expect(JSON.stringify(ap)).not.toContain(TOKEN);
    expect(ap.credentials).toBe("same-origin");
  });

  it("a wrong prefix surfaces the 409 with the current plan hash", async () => {
    sessionRoutes();
    const c = await freshClient();
    await c.humanSession.login(TOKEN);
    const err = await c.humanSession.approve("job-1", "00000000").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(c.ApiError);
    expect((err as InstanceType<typeof c.ApiError>).status).toBe(409);
    expect(JSON.stringify((err as InstanceType<typeof c.ApiError>).detail)).toContain("current_plan_hash");
  });

  it("the CSRF value does not survive a reload (memory only) and logout forgets it", async () => {
    let calls = sessionRoutes();
    let c = await freshClient();
    await c.humanSession.login(TOKEN);
    await c.humanSession.logout();
    await c.humanSession.approve("job-1", "abcdef12").catch(() => undefined);
    expect(calls.find((x) => x.url.endsWith("/approve"))!.headers["x-csrf"]).toBeUndefined();

    calls = sessionRoutes();
    c = await freshClient();
    await c.humanSession.login(TOKEN);
    c = await freshClient("", { keepStorage: true }); // a reload: fresh modules, same storage
    await c.humanSession.approve("job-1", "abcdef12").catch(() => undefined);
    expect(calls.filter((x) => x.url.endsWith("/approve")).at(-1)!.headers["x-csrf"]).toBeUndefined();
  });

  it("CSRF is not sent with ordinary POSTs before login", async () => {
    const calls = stubFetch({ "POST /api/compile": () => json({ ok: true }) });
    const c = await freshClient();
    await c.api.compile("x");
    expect(calls[0].headers["x-csrf"]).toBeUndefined();
  });
});
