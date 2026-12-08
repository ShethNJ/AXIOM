import { expect, test, type Page } from "@playwright/test";

const routes = [
  ["/missions", "Mission Control", "Execution graph"],
  ["/digital-twin", "Digital Twin", "Schedule model"],
  ["/decision-intelligence", "Decision Intelligence", "Project policy comparison"],
  ["/risk-lab", "Risk & Optimization Lab", "Cost–reliability frontier"],
  ["/trust-center", "Evidence & Trust Center", "Project evidence graph"],
  ["/judge-mode", "Judge Mode", "Recorded project scenarios"],
] as const;

async function open(page: Page, path: string, title: string) {
  await page.goto(path);
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
  await expect(page.getByTestId("mode-badge")).toHaveAttribute("data-mode", "replay");
}

test("Mission Control opens from the command palette and shows unobserved phases", async ({ page }) => {
  await open(page, "/digital-twin", "Digital Twin");
  await page.keyboard.press("Control+k");
  await page.getByRole("textbox", { name: "Search workspaces" }).fill("Mission Control");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/missions$/);
  await page.getByRole("textbox", { name: "Mission objective" }).fill("Find a recovery for the energization milestone.");
  await expect(page.getByRole("button", { name: "Create mission" })).toBeDisabled();
  await page.getByRole("button", { name: "replan Unobserved" }).click();
  await expect(page.getByText("No execution recorded for this phase")).toBeVisible();
  await expect(page.getByText("Mission API not recorded")).toBeVisible();
});

test("Digital Twin compares recovery, pans a dependency graph and inspects evidence", async ({ page }) => {
  await open(page, "/digital-twin", "Digital Twin");
  const timeline = page.getByRole("region", { name: "Schedule timeline" });
  await expect(timeline).toBeVisible();
  await page.getByRole("button", { name: "Zoom timeline in" }).click();
  await page.getByRole("checkbox", { name: "Critical path only" }).check();
  await timeline.getByRole("button").first().click();
  const inspector = page.locator("section").filter({ has: page.getByRole("heading", { name: "Activity inspector" }) });
  await inspector.getByRole("button").first().click();
  await inspector.getByText("Show exact span in document").click();
  await expect(inspector.locator("mark")).toBeVisible();
  await page.getByRole("button", { name: "Dependencies", exact: true }).click();
  const graph = page.getByRole("region", { name: "Schedule dependency graph" });
  await graph.focus();
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => graph.evaluate((e) => e.scrollLeft)).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Focus neighbors" }).click();
  await expect(page.getByRole("button", { name: "Focus neighbors" })).toHaveAttribute("aria-pressed", "true");
});

test("Decision Intelligence compares recorded counterfactuals", async ({ page }) => {
  await open(page, "/decision-intelligence", "Decision Intelligence");
  await expect(page.getByText("Decision sweep not recorded")).toBeVisible();
  await page.getByLabel("Scenario", { exact: true }).selectOption({ index: 1 });
  await expect(page.getByText("Baseline choice", { exact: false })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Δ from baseline" })).toBeVisible();
  await page.getByLabel("Sweep policy").selectOption("voc");
  await expect(page.getByLabel("Horizontal sweep axis")).toHaveValue("p_misinterpretation");
  await expect(page.getByRole("heading", { name: "Expiring options" })).toBeVisible();
});

test("Risk Lab switches recorded results and screens the frontier by budget", async ({ page }) => {
  await open(page, "/risk-lab", "Risk & Optimization Lab");
  await expect(page.getByLabel("Recorded scenario")).toBeVisible();
  await expect(page.getByLabel("Recorded scenario").locator("option")).not.toHaveCount(1);
  await page.getByLabel("Recorded scenario").selectOption({ index: 1 });
  await expect(page.getByText("Applied scenario changes")).toBeVisible();
  await page.getByLabel("View plans within budget (USD)").fill("0");
  await expect(page.getByText("Recomputed scenario", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Reset" }).click();
  await expect(page.getByLabel("Recorded scenario")).toHaveValue("{}");
  await expect(page.getByRole("heading", { name: "Validation results" })).toBeVisible();
});

test("Trust Center opens exact evidence and runs the recorded certificate check", async ({ page }) => {
  await open(page, "/trust-center", "Evidence & Trust Center");
  const graph = page.getByRole("region", { name: "Evidence dependency graph" });
  await expect(graph).toBeVisible();
  await page.getByText("Show exact span in document").click();
  await expect(page.locator("mark")).toBeVisible();
  await page.getByRole("button", { name: "Verify independently" }).click();
  await expect(page.getByText("Verified", { exact: false }).first()).toBeVisible();
});

test("Judge Mode keeps event mutation unavailable and opens real recorded scenarios", async ({ page }) => {
  await open(page, "/judge-mode", "Judge Mode");
  await expect(page.getByText("Event replay is read-only")).toBeVisible();
  await expect(page.getByRole("button", { name: "Inject event" })).toHaveCount(0);
  const choice = page.getByLabel("Recorded change");
  await expect(choice).toBeVisible();
  await choice.selectOption({ index: 1 });
  await expect(choice).toHaveValue("1");
  await expect(page.getByRole("heading", { name: "Replanning trace" })).toBeVisible();
});

for (const [path, title, anchor] of routes) {
  test("responsive screenshots · " + title, async ({ page }) => {
    for (const [width, height] of [[1440, 900], [1024, 768], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await open(page, path, title);
      await expect(page.getByRole("heading", { name: anchor, exact: true })).toBeVisible();
      for (const theme of ["light", "dark"]) {
        const dark = await page.locator("html").evaluate((el) => el.classList.contains("dark"));
        if (dark !== (theme === "dark")) await page.getByRole("button", { name: "Switch to " + theme + " theme" }).click();
        expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
        await page.screenshot({ path: "test-results/screenshots/" + path.slice(1) + "-" + width + "x" + height + "-" + theme + ".png", animations: "disabled" });
      }
    }
  });
}
