/**
 * Public demonstration mode (AXIOM_PUBLIC_DEMO=1): a visitor runs a mission and approves its simulated actions in the
 * browser without the server-terminal token. The typed plan code is still required; a second visitor cannot see the
 * first visitor's mission; nothing privileged reaches the page.
 */
import { test as base, expect } from "@playwright/test";
import { startBackend, type Backend } from "./fixtures";

const test = base.extend<object, { demo: Backend }>({
  demo: [
    // eslint-disable-next-line no-empty-pattern
    async ({}, provide) => {
      const { backend, stop } = await startBackend({ AXIOM_PUBLIC_DEMO: "1" });
      try {
        await provide(backend);
      } finally {
        stop();
      }
    },
    { scope: "worker", timeout: 120_000 },
  ],
  baseURL: async ({ demo }, provide) => provide(demo.url),
});

test.describe.configure({ mode: "serial" });

test("a public visitor approves a simulated mission without the server token, isolated from others", async ({ page, browser, demo }) => {
  const sessionPosts: string[] = [];
  page.on("request", (r) => { if (r.method() === "POST" && new URL(r.url()).pathname.startsWith("/api/session")) sessionPosts.push(new URL(r.url()).pathname); });
  await page.goto("/try");
  await page.getByRole("button", { name: /Hit a deadline with 90% confidence/ }).click();
  const turn = page.locator(".cx-turn").first();
  const card = turn.locator(".cx-approval");
  await expect(card).toContainText("Your approval is needed", { timeout: 90_000 });
  // the visitor is already in an isolated demo session: no token field, a clear simulated-only notice
  await expect(card.locator("#cx-token")).toHaveCount(0);
  await expect(card).toContainText("Public demo");
  expect(sessionPosts).toEqual(["/api/session/demo"]);
  const code = (await card.locator("label code").first().textContent())!.trim();
  await card.locator("#cx-code").fill("00000000");
  await expect(card.getByRole("button", { name: "Approve" })).toBeDisabled();
  await card.locator("#cx-code").fill(code);
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(turn.locator(".cx-result")).toContainText("Plan approved and executed", { timeout: 90_000 });
  await expect(turn.locator('.cx-pipeline li[data-state="done"]')).toHaveCount(8);
  expect((await page.content()).includes(demo.loginToken)).toBe(false);

  // another visitor (fresh browser context) sees none of it
  const mine = (await (await page.request.get("/api/v6/missions")).json()) as { mission_id: string }[];
  expect(mine.length).toBe(1);
  const other = await browser.newContext({ baseURL: demo.url });
  const theirs = await other.request.get("/api/v6/missions");
  expect(await theirs.json()).toEqual([]);
  expect((await other.request.get(`/api/v6/missions/${mine[0].mission_id}`)).status()).toBe(404);
  // and a demo session is refused on production (v1 job) approvals
  const s = await other.request.post("/api/session/demo");
  const csrf = ((await s.json()) as { csrf: string }).csrf;
  const prod = await other.request.post("/api/jobs/J-ANY/approve", { data: { plan_hash_prefix: "00000000" }, headers: { "X-CSRF": csrf } });
  expect(prod.status()).toBe(403);
  await other.close();
});
