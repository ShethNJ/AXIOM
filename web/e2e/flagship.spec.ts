import { expect, test } from "./fixtures";

test.use({ launchOptions: { args: ["--enable-unsafe-swiftshader"] } });

test("the core, recorded walkthrough and prompt are connected", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /a supplier is late.*what now/i })).toBeVisible();
  const core = page.getByRole("group", { name: "Intelligence Core" });
  await core.getByRole("button", { name: "Trace the delay" }).hover();
  await expect(page.locator(".fx-core-caption")).toContainText("whether the final deadline moves");
  await core.getByRole("button", { name: "Choose a fix" }).click();
  await expect(core.getByRole("button", { name: "Choose a fix" })).toHaveAttribute("aria-pressed", "true");

  const walkthrough = page.locator("#walkthrough");
  await walkthrough.getByRole("button", { name: "Play walkthrough" }).click();
  await walkthrough.getByRole("button", { name: "Pause walkthrough" }).click();
  await walkthrough.getByRole("button", { name: "Next stage" }).click();
  await expect(walkthrough.getByRole("heading", { name: "Turn the objective into constraints" })).toBeVisible();
  await walkthrough.getByRole("slider", { name: "Walkthrough stage" }).press("End");
  await expect(walkthrough.getByRole("heading", { name: "Respond when the facts change" })).toBeVisible();
  await expect(walkthrough.getByText("Buy recovery now")).toBeVisible();
  await page.locator("#start-mission").getByRole("button", { name: "Chase every overdue submittal" }).click();
  await expect(page).toHaveURL(/\/try$/);
  await expect(page.locator(".cx-user")).toContainText("Please chase up every submittal that's overdue.");
});

test("the bridge compiles its reflection shaders, breaks apart on hover and reassembles", async ({ page }) => {
  const shaderErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error" && message.text().includes("Shader Error")) shaderErrors.push(message.text());
  });
  await page.goto("/");
  const scene = page.getByRole("group", { name: "Emerald bridge sculpture" });
  await expect(scene).toHaveAttribute("data-webgl", "ready");
  await expect(scene).toHaveAttribute("data-particles", "assembled");
  const bounds = await scene.boundingBox();
  if (!bounds) throw new Error("The bridge canvas has no visible bounds.");
  await page.mouse.move(bounds.x + bounds.width * .5, bounds.y + bounds.height * .54);
  await expect(scene).toHaveAttribute("data-particles", "scattered");
  await page.getByRole("heading", { level: 1 }).hover();
  await expect(scene).toHaveAttribute("data-particles", "assembled");
  await scene.getByRole("button", { name: "Scatter particles" }).press("Enter");
  await expect(scene).toHaveAttribute("data-particles", "scattered");
  await scene.getByRole("button", { name: "Reassemble" }).press("Enter");
  await expect(scene).toHaveAttribute("data-particles", "assembled");
  expect(shaderErrors).toEqual([]);
});

test("the same delay affects each delivery differently on the landing page", async ({ page, api }) => {
  const baseline = await (await api.get("/api/schedule")).json();
  const baseDay = baseline.milestones[0].earliest_day;
  await page.goto("/");
  await page.getByRole("link", { name: "Try a supplier delay" }).click();
  await expect(page).toHaveURL(/#delay-demo$/);
  const demo = page.locator("#delay-demo");
  await demo.getByRole("button", { name: /backup power delivery/i }).click();
  await expect(demo.getByRole("heading", { name: "The project date stays put." })).toBeVisible();
  await expect(demo.getByText(`Day ${baseDay}`, { exact: true }).last()).toBeVisible();
  const response = page.waitForResponse((result) => result.url().endsWith("/api/recompute") && result.request().method() === "POST");
  await demo.getByRole("button", { name: /switchgear fabrication/i }).click();
  const adjusted = await (await response).json();
  const adjustedDay = adjusted.diagnose.result.milestones[0].earliest_day;
  expect(adjustedDay).toBeGreaterThan(baseDay);
  await expect(demo.getByRole("heading", { name: `The project finishes ${adjustedDay - baseDay} days later.` })).toBeVisible();
  await demo.getByRole("button", { name: "Reset to baseline" }).click();
  await expect(demo.getByText(`Day ${baseDay}`, { exact: true })).toBeVisible();
});

test("decision landscape cells come from the server sweep and can be selected in 2D", async ({ page }) => {
  await page.goto("/decision-intelligence");
  const landscape = page.locator("#decision-landscape");
  await landscape.getByRole("button", { name: "2D view" }).click();
  const grid = landscape.getByLabel("Decision sweep heatmap");
  await expect(grid).toBeVisible();
  const cell = grid.getByRole("button").first();
  await cell.click();
  await expect(cell).toHaveAttribute("aria-pressed", "true");
  await expect(landscape.locator(".fx-point-report")).toContainText("Expected cost and loss");
  await landscape.getByRole("button", { name: "Model calls" }).click();
  await expect(landscape.locator(".fx-point-report")).toContainText("Value bound");
});

test("research and architecture expose real records and source explanations", async ({ page }) => {
  await page.goto("/research");
  await expect(page).toHaveURL(/\/how-it-works#benchmarks$/);
  await expect(page.getByRole("table", { name: "Benchmarks against frontier models" })).toContainText("SCHEDBench scheduling");
  await expect(page.getByText("Tested inside full missions.")).toBeVisible();
  await page.goto("/research/explore#benchmark-explorer");
  await page.getByRole("button", { name: "CP-SAT scheduling" }).click();
  await page.getByLabel("Dataset").selectOption({ label: "JSPLib" });
  await page.getByText("Inspect source record").click();
  await expect(page.getByText(/held-out/i).first()).toBeVisible();
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "How it works" }).click();
  await page.getByLabel("Architecture component").selectOption({ label: "CP-SAT optimizer" });
  await page.getByRole("button", { name: "Mathematics", exact: true }).click();
  await expect(page.getByRole("heading", { name: "CP-SAT optimizer" })).toBeVisible();
  await page.getByRole("button", { name: "Zoom in" }).first().click();
  await expect(page.getByText("115%", { exact: true })).toBeVisible();
});

test("mobile touch and reduced-motion fallback retain the story", async ({ browser, baseURL }) => {
  const mobile = await browser.newContext({ baseURL, viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, reducedMotion: "reduce", colorScheme: "dark" });
  await mobile.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, contextType: string, ...args: unknown[]) {
      if (contextType.startsWith("webgl")) return null;
      return Reflect.apply(original, this, [contextType, ...args]);
    } as typeof original;
  });
  const page = await mobile.newPage();
  await page.goto("/");
  await expect(page.locator("html")).toHaveClass(/dark/);
  await page.getByRole("button", { name: "Switch to light theme" }).tap();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await page.getByRole("group", { name: "Intelligence Core" }).getByRole("button", { name: "Choose a fix" }).tap();
  await expect(page.locator(".fx-core-caption")).toContainText("checked recommendation");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.getByRole("button", { name: "Open navigation" }).tap();
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Try it yourself" }).tap();
  await expect(page.getByRole("button", { name: /Hit a deadline with 90% confidence/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await mobile.close();
});
