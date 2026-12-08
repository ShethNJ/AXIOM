/**
 * Try it yourself (chat): the full mission lifecycle through the real backend, with its own server so the one-time
 * login token is fresh. No model key is configured here, so interpretation is deterministic and labelled as such;
 * the offline replay plays the recorded run (real API responses) without calling the mission API.
 */
import { test as base, expect } from "@playwright/test";
import { startBackend, type Backend } from "./fixtures";

const test = base.extend<object, { own: Backend }>({
  own: [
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
  baseURL: async ({ own }, provide) => provide(own.url),
});

test.describe.configure({ mode: "serial" });

test("a suggested objective runs the pipeline, waits for the human, then shows the result", async ({ page, own }) => {
  await page.goto("/try");
  await expect(page.locator(".cx-banner")).toContainText(/Deterministic|Live|replay/i);
  await page.getByRole("button", { name: /Hit a deadline with 90% confidence/ }).click();
  const turn = page.locator(".cx-turn").first();
  await expect(turn.locator(".cx-feed li").first()).toBeVisible();
  const card = turn.locator(".cx-approval");
  await expect(card).toContainText("Your approval is needed", { timeout: 90_000 });
  await expect(turn.locator('.cx-pipeline li[data-state="waiting"]')).toContainText("Your approval");
  // the token is typed by the human, sent once, and never kept by the page
  await card.locator("#cx-token").fill(own.loginToken);
  await card.getByRole("button", { name: "Sign in" }).click();
  const code = (await card.locator("label code").first().textContent())!.trim();
  await card.locator("#cx-code").fill("00000000");
  await expect(card.getByRole("button", { name: "Approve" })).toBeDisabled();
  await card.locator("#cx-code").fill(code);
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(turn.locator(".cx-result")).toContainText("Plan approved and executed", { timeout: 90_000 });
  await expect(turn.locator(".cx-kpi").first()).toContainText("$59,500");
  await expect(turn.getByRole("img", { name: /frontier/ })).toBeVisible();
  await expect(turn.locator('.cx-pipeline li[data-state="done"]')).toHaveCount(8);
  expect((await page.content()).includes(own.loginToken)).toBe(false);

  // a reload keeps the signed-in tab able to approve (the second prompt reuses the session)
  await page.reload();
  await page.getByRole("button", { name: /Chase every overdue submittal/ }).click();
  const chase = page.locator(".cx-turn").first();
  const approval = chase.locator(".cx-approval");
  await expect(approval.locator("#cx-code")).toBeVisible({ timeout: 90_000 });
  await approval.locator("#cx-code").fill((await approval.locator("label code").first().textContent())!.trim());
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(chase.locator(".cx-outbox li")).toHaveCount(9, { timeout: 90_000 });
});

test("offline replay plays the recorded DeepSeek run without calling the mission API", async ({ page }) => {
  const posts: string[] = [];
  page.on("request", (r) => { if (r.method() === "POST" && new URL(r.url()).pathname.startsWith("/api/")) posts.push(r.url()); });
  await page.goto("/try?replay=1");
  await expect(page.locator(".cx-banner")).toContainText("Replay mode");
  await page.getByRole("button", { name: /Hit a deadline with 90% confidence/ }).click();
  const turn = page.locator(".cx-turn").first();
  await expect(turn.locator(".cx-tag").first()).toHaveText("Recorded run");
  await expect(turn.locator(".cx-tag").nth(1)).toHaveText("Interpreted by DeepSeek V4.1 Flash");
  await turn.getByRole("button", { name: "Continue the replay" }).click({ timeout: 60_000 });
  await expect(turn.locator(".cx-result")).toContainText("Plan approved and executed", { timeout: 60_000 });
  expect(posts).toEqual([]);
  await page.goto("/try?replay=0");
});
