/**
 * The full user journey through the control tower against the real backend serving the built UI.
 * Selectors are accessible roles / labels / visible text only (the pages are built by wUI-shell and wUI-pages
 * against the brief, not against these tests). Expected values come from the API, never from this file.
 *
 * Steps are separate tests so the report says which step passes; steps after the Workspace build their
 * precondition (a chase job) through the API, so one missing page does not hide the others.
 */
import type { Page, Response } from "@playwright/test";
import { CHASE, advanceViaCliChannel, approveViaCliChannel, createChaseJob, expect, test } from "./fixtures";

async function go(page: Page, label: RegExp, url: RegExp) {
  await page.getByRole("button", { name: "Open command palette" }).click();
  await page.getByRole("dialog", { name: "Command palette" }).getByRole("button", { name: new RegExp(`^${label.source}`, label.flags) }).click();
  await expect(page).toHaveURL(url);
}

const isPost = (suffix: string | RegExp) => (r: Response) =>
  r.request().method() === "POST" && (typeof suffix === "string" ? new URL(r.url()).pathname.endsWith(suffix) : suffix.test(new URL(r.url()).pathname));

// job ids avoid words that also name controls ("approve", "restart"), so a role query never hits the job list
const uid = (p: string) => `${p}-${Date.now().toString(36)}`;

/** Select a job on the Activity page (a row, link or button that names its id). */
async function openJob(page: Page, jobId: string) {
  await page.goto("/activity");
  await expect(page.getByRole("heading", { name: /activity/i }).first()).toBeVisible();
  await page.getByText(jobId, { exact: false }).first().click();
}

test.describe("journey (live)", () => {
  test("1. Control Tower shows Δ* and the binding chain", async ({ page, api }) => {
    const sched = await (await api.get("/api/schedule")).json();
    const ms = sched.milestones[0];
    const chainIds = [
      ...new Set(
        (ms.binding_chain as { frm: string; to: string }[])
          .flatMap((e) => [e.frm, e.to])
          .map((n) => n.split(".")[0])
          .filter((n) => n && n !== "Z"),
      ),
    ];
    expect(chainIds.length).toBeGreaterThan(0);

    await page.goto("/control-tower");
    await expect(page.getByTestId("mode-badge")).toHaveText(/^LIVE · backend/);
    await expect(page.getByRole("heading", { name: /control tower/i }).first()).toBeVisible();
    // Δ* with the API's slip next to it
    const delta = page.locator("section, article, [role=region], div").filter({ hasText: /Δ\*/ }).filter({ hasText: new RegExp(`\\b${ms.slip_days}\\b`) });
    await expect(delta.first(), "a block showing Δ* with the API's slip").toBeVisible();
    // the binding chain, with every activity of it
    await expect(page.getByRole("heading", { name: /binding chain|critical (path|dependenc)/i }).first()).toBeVisible();
    for (const id of chainIds) await expect(page.getByText(id).first(), `binding-chain activity ${id}`).toBeVisible();
  });

  test("2. Workspace: type a chase job, compile, run it", async ({ page }) => {
    await page.goto("/");
    await go(page, /AI Workspace/, /\/workspace$/);
    const box = page.getByRole("textbox", { name: /job/i });
    await box.fill(CHASE);
    const compile = page.getByRole("button", { name: /compile|preview/i });
    if (await compile.count()) {
      const c = page.waitForResponse(isPost("/api/compile"));
      await compile.first().click();
      expect((await c).ok()).toBeTruthy();
      await expect(page.getByText(/chase/i).first()).toBeVisible();
    }
    const run = page.waitForResponse(isPost("/api/jobs"));
    await page.getByRole("button", { name: /^run|run job/i }).first().click();
    const r = await run;
    expect(r.ok()).toBeTruthy();
    const { job_id } = await r.json();
    expect(job_id).toBeTruthy();
    await expect(page.getByText(job_id).first(), "the new job is listed").toBeVisible();
    await expect(page.getByText(/waiting.?(for.)?approval|awaiting approval/i).first()).toBeVisible();
  });

  test("3. Evidence Explorer: inspect a quoted span", async ({ page, api }) => {
    const sched = await (await api.get("/api/schedule")).json();
    const project = await (await api.get("/api/project")).json();
    const src = sched.milestones[0].binding_chain.flatMap((e: { sources: unknown[] }) => e.sources)[0] as {
      doc_id: string;
      quote: string;
    };
    const doc = project.documents.find((d: { doc_id: string }) => d.doc_id === src.doc_id);
    await page.goto("/");
    await go(page, /Evidence Explorer/, /\/evidence$/);
    // open the cited document from the page's document list (by id or subject)
    const name = new RegExp(`${escapeRe(src.doc_id)}|${escapeRe(doc.subject)}`);
    const opener = page
      .getByRole("button", { name })
      .or(page.getByRole("tab", { name }))
      .or(page.getByRole("link", { name }))
      .first();
    await expect(opener, `a control that opens ${src.doc_id}`).toBeVisible();
    await opener.click();
    const mark = page.locator("mark", { hasText: src.quote.slice(0, 40) });
    await expect(mark.first(), "the quoted span is highlighted").toBeVisible();
    await mark.first().click();
    await expect(page.getByText(src.doc_id).first(), "inspecting the span shows its source document").toBeVisible();
  });

  test("4. Judge Mode: move the deadline, recompute, see the diff", async ({ page, api }) => {
    const sched = await (await api.get("/api/schedule")).json();
    const required = sched.milestones[0].required_day as number;
    await page.goto("/");
    await go(page, /Judge Mode/, /\/judge$/);
    const slider = page.getByRole("slider", { name: /deadline/i });
    await expect(slider).toBeVisible();
    const rec = page.waitForResponse((response) => isPost("/api/recompute")(response) && typeof response.request().postDataJSON()?.deadline_day === "number");
    await slider.focus();
    for (let i = 0; i < 3; i++) await page.keyboard.press("ArrowRight");
    const r = await rec;
    expect(r.ok(), await r.text()).toBeTruthy();
    const body = r.request().postDataJSON();
    expect(body.deadline_day, "the slider sends a moved deadline").not.toBe(required);
    const out = await r.json();
    expect(Object.values(out.diff as Record<string, { n_changed: number }>).some((d) => d.n_changed > 0)).toBeTruthy();
    await expect(page.getByText(/before/i).first()).toBeVisible();
    await expect(page.getByText(/after/i).first()).toBeVisible();
    await expect(page.getByText(/changed|diff/i).first()).toBeVisible();
  });

  test("5. Activity: log in with the token, wrong prefix rejected, correct prefix approves, dispatch sends", async ({ page, api, backend }) => {
    const { jobId, planHash } = await createChaseJob(api, uid("e2e-ap"));
    await openJob(page, jobId);
    await page.getByRole("textbox", { name: /login token|one-time token|token/i }).fill(backend.loginToken);
    const login = page.waitForResponse(isPost("/api/session"));
    await page.getByRole("button", { name: /log ?in|sign ?in/i }).click();
    expect((await login).status()).toBe(200);
    // the token is not kept anywhere in the page
    const persisted = await page.evaluate(() => [document.cookie, JSON.stringify(localStorage), JSON.stringify(sessionStorage)].join("|"));
    expect(persisted.includes(backend.loginToken), "token persisted in browser storage").toBe(false);
    expect((await page.content()).includes(backend.loginToken), "token still in the DOM").toBe(false);

    const prefix = page.getByRole("textbox", { name: /plan hash|hash prefix|first 8/i });
    const approve = page.getByRole("button", { name: /^approve/i });
    const wrong = planHash.startsWith("00000000") ? "ffffffff" : "00000000";
    await prefix.fill(wrong);
    // rejected either in the page (approve stays disabled, the mismatch is said) or by the server (409 shown)
    if (await approve.isDisabled()) {
      await expect(page.getByText(/do(es)? not match|doesn.t match|mismatch/i).first()).toBeVisible();
    } else {
      const refused = page.waitForResponse(isPost(/\/approve$/));
      await approve.click();
      expect((await refused).status()).toBe(409);
      await expect(page.getByRole("alert").filter({ hasText: /409|reject|does not match|current plan hash/i })).toBeVisible();
    }
    expect((await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox).toHaveLength(0);

    await prefix.fill(planHash.slice(0, 8));
    await expect(approve).toBeEnabled();
    const resp = page.waitForResponse(isPost(/\/approve$/));
    await approve.click();
    const ok = await resp;
    expect(ok.status(), await ok.text()).toBe(200);
    expect((await ok.json()).channel).toBe("web");
    // approving records; nothing is sent until the human dispatches
    await expect(page.getByText(/approved, waiting to dispatch|awaiting dispatch/i).first()).toBeVisible();
    expect((await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox).toHaveLength(0);
    const nActions = (await (await api.get(`/api/jobs/${jobId}`)).json()).pending_approval.actions.length;
    const adv = page.waitForResponse(isPost(/\/(advance|dispatch)$/));
    await page.getByRole("button", { name: /dispatch|advance/i }).first().click();
    const a = await adv;
    expect(a.status(), await a.text()).toBe(200);
    expect((await a.json()).dispatched).toBe(nActions);
    const mb = (await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox;
    expect(mb).toHaveLength(nActions);
  });

  test("6. Evidence after approval: dispatch sends nothing, old approval invalidated; re-approve, dispatch once", async ({ page, api, backend }) => {
    const { jobId, planHash } = await createChaseJob(api, uid("e2e-ev"));
    await approveViaCliChannel(api, backend, jobId, planHash); // set-up: a recorded approval, nothing sent yet
    const samples = (await (await api.get("/api/evidence/samples")).json()).samples;
    const doc = samples.find((s: { applies_to_project: boolean; document: unknown }) => s.applies_to_project && s.document).document;
    const r = await api.post(`/api/jobs/${jobId}/events`, { data: { kind: "email_received", payload: { document: doc } } });
    expect(r.ok(), await r.text()).toBeTruthy();
    const out = await r.json();
    expect(out.replanned, "the plan changes after the vendor email").toBe(true);
    expect(out.invalidated_approvals.map((a: { plan_hash: string }) => a.plan_hash), "the old approval is invalidated").toContain(planHash);
    const newHash = out.plan_hash_after as string;
    const first = await advanceViaCliChannel(api, backend, jobId);
    expect(first.dispatched, "dispatch after the change sends nothing").toBe(0);
    expect((await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox).toHaveLength(0);
    // the page shows the invalidated approval (old hash) and the new plan awaiting approval
    await openJob(page, jobId);
    const table = page.getByRole("table", { name: /invalidated/i });
    await expect(table.getByRole("row").filter({ hasText: planHash.slice(0, 8) }), "Activity lists the invalidated approval").toBeVisible();
    await expect(page.getByRole("main").getByText(newHash.slice(0, 8)).filter({ visible: true }).first(), "the new plan is pending").toBeVisible();
    // the old prefix can no longer approve
    const stale = await api.post(`/api/jobs/${jobId}/approve`, {
      data: { plan_hash: planHash.slice(0, 8), approved_by: "e2e set-up (CLI channel)" },
      headers: { "X-Human-Token": backend.cliHumanToken },
    });
    expect(stale.status()).toBe(409);
    // re-approve the new plan, dispatch: every action once
    const nActions = (await (await api.get(`/api/jobs/${jobId}`)).json()).pending_approval.actions.length;
    await approveViaCliChannel(api, backend, jobId, newHash);
    const second = await advanceViaCliChannel(api, backend, jobId);
    expect(second.dispatched).toBe(nActions);
    expect(second.duplicate_messages).toBe(0);
    const mb = (await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox as { key: string }[];
    expect(mb).toHaveLength(nActions);
    expect(new Set(mb.map((m) => m.key)).size).toBe(mb.length);
    const rs = await (await api.post(`/api/jobs/${jobId}/restart`, { data: {}, timeout: 120_000 })).json();
    expect(rs.duplicate_messages, "restart after the re-approved dispatch").toBe(0);
    expect(rs.mailbox_messages).toBe(nActions);
  });

  test("6b. New evidence BEFORE approval replans: the page asks for the new hash, the old prefix is refused", async ({ page, api }) => {
    const { jobId, planHash } = await createChaseJob(api, uid("e2e-eb"));
    const samples = (await (await api.get("/api/evidence/samples")).json()).samples;
    const doc = samples.find((s: { applies_to_project: boolean; document: unknown }) => s.applies_to_project && s.document).document;
    const out = await (await api.post(`/api/jobs/${jobId}/events`, { data: { kind: "email_received", payload: { document: doc } } })).json();
    expect(out.replanned).toBe(true);
    const newHash = out.plan_hash_after as string;
    expect(newHash).not.toBe(planHash);
    await openJob(page, jobId);
    const panel = page.getByRole("main");
    await expect(panel.getByText(newHash.slice(0, 8)).filter({ visible: true }).first(), "the pending plan shown is the new one").toBeVisible();
    await page.getByRole("textbox", { name: /plan hash|hash prefix|first 8/i }).fill(planHash.slice(0, 8));
    await expect(page.getByRole("button", { name: /^approve/i }), "the old prefix cannot approve").toBeDisabled();
    // and the server agrees (no session needed to see that nothing was sent)
    expect((await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox).toHaveLength(0);
  });

  test("7. Restart the job: resumed, no duplicate delivery", async ({ page, api, backend }) => {
    const { jobId, planHash } = await createChaseJob(api, uid("e2e-rs"));
    await approveViaCliChannel(api, backend, jobId, planHash);
    await advanceViaCliChannel(api, backend, jobId);
    const sent = (await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox.length;
    expect(sent).toBeGreaterThan(0);
    await openJob(page, jobId);
    const rs = page.waitForResponse(isPost(/\/restart$/), { timeout: 120_000 });
    await page.getByRole("main").getByRole("button", { name: /restart/i }).first().click();
    const r = await rs;
    expect(r.ok(), await r.text()).toBeTruthy();
    const out = await r.json();
    expect(out.duplicate_messages).toBe(0);
    expect(out.faithful).toBe(true);
    await expect(page.getByText(/no duplicate|0 duplicate|duplicates?:?\s*0/i).first()).toBeVisible({ timeout: 30_000 });
    expect((await (await api.get(`/api/jobs/${jobId}/outbox`)).json()).mailbox.length).toBe(sent);
  });
});

test.describe("journey (replay)", () => {
  test("?replay=1 shows the REPLAY badge, calls no live API and cannot approve", async ({ page }) => {
    const live: string[] = [];
    page.on("request", (req) => {
      const u = new URL(req.url());
      if (u.pathname.startsWith("/api/")) live.push(`${req.method()} ${u.pathname}`);
    });
    await page.goto("/?replay=1");
    await expect(page.locator("#delay-demo").getByText("Recorded baseline", { exact: true })).toBeVisible();
    await go(page, /Activity/, /\/activity/);
    await expect(page.getByTestId("mode-badge"), "replay survives in-app navigation").toHaveText(/^REPLAY/);
    await expect(page.getByText(/replay.*(cannot|can.t|nobody can|disabled).*(approve|log in)/i).first()).toBeVisible();
    const noEnabledHumanControl = async () => {
      for (const b of await page.getByRole("main").getByRole("button", { name: /^approve|log ?in|sign ?in/i }).all())
        await expect(b).toBeDisabled();
      for (const t of await page.getByRole("textbox", { name: /token|plan hash|hash prefix|first 8/i }).all()) await expect(t).toBeDisabled();
    };
    await noEnabledHumanControl();
    // every recorded job, opened: still no way to approve
    const jobs = page.getByRole("list", { name: "Jobs" }).getByRole("button");
    const n = await jobs.count();
    expect(n, "the recording lists jobs").toBeGreaterThan(0);
    for (let i = 0; i < n; i++) {
      await jobs.nth(i).click();
      await noEnabledHumanControl();
    }
    expect(live, "replay mode must not call the live API").toEqual([]);
  });
});

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
