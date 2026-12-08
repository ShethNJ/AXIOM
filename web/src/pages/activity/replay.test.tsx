import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ActivityPage from "./index";
import { mockReplayFetch, renderPage } from "../workspace/test-utils";

afterEach(() => {
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
});

describe("Activity & Approvals in replay mode (recorded fixtures)", () => {
  it("shows the recorded chase job, its invalidated approval, and replays the recorded inject + restart bodies", async () => {
    const { calls } = await mockReplayFetch();
    const user = userEvent.setup();
    renderPage(<ActivityPage />, { route: "/activity?job=replay-chase" });
    expect(await screen.findByTestId("session-blocked")).toHaveTextContent(
      /Replay mode/,
    );
    expect(
      (await screen.findAllByTestId("invalidated-approval")).length,
    ).toBeGreaterThan(0);
    const deliver = await screen.findByRole("button", {
      name: /Deliver to this job/,
    });
    await waitFor(() =>
      expect(screen.getByLabelText("About submittal")).not.toHaveValue(""),
    );
    await user.click(deliver);
    const live = document.getElementById("new-evidence")!;
    const inj = await within(live).findByTestId(
      "inject-result",
      {},
      { timeout: 5000 },
    );
    expect(inj).toHaveTextContent(/re-planned/);
    await user.click(screen.getByRole("button", { name: /Kill and restart/ }));
    const rs = document.getElementById("restart-recovery")!;
    expect(
      await within(rs).findByTestId("restart-result", {}, { timeout: 5000 }),
    ).toHaveTextContent(/duplicate/);
    expect(calls.some((c) => c.includes("/api/session"))).toBe(false);
    expect(screen.getByText("Nothing awaits approval")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve plan/ })).toBeNull();
  });

  it("opens the chase job by itself and tells its story: approve, new email voids it, nothing sent, re-approve, sent once, restart", async () => {
    const { calls } = await mockReplayFetch();
    renderPage(<ActivityPage />, { route: "/activity" });
    const story = await screen.findByTestId("job-story", {}, { timeout: 8000 });
    const steps = within(story).getAllByTestId("story-step");
    const text = steps.map((s) => s.textContent ?? "");
    const order = [
      "Plan approved",
      "New email",
      "no longer applies",
      "nothing was sent",
      "Plan approved",
      "messages sent",
      "Crash test",
      "Job finished",
    ];
    let at = -1;
    for (const want of order) {
      const next = text.findIndex((t, i) => i > at && t.includes(want));
      expect(next, `story step "${want}" after step ${at}`).toBeGreaterThan(at);
      at = next;
    }
    const sent = steps.find((s) => s.textContent?.includes("messages sent"))!;
    expect(sent).toHaveTextContent(/, 0 duplicates/);
    expect(sent.dataset.tone).toBe("done");
    expect(
      steps.find((s) => s.textContent?.includes("nothing was sent"))!.dataset
        .tone,
    ).toBe("blocked");
    expect(within(story).getByTestId("story-void-reason")).toHaveTextContent(
      /the plan changed/,
    );
    expect(screen.queryByTestId("awaiting-dispatch")).toBeNull();
    // the story only reads recorded files; nothing is posted and no session/approve is ever requested
    expect(calls.every((c) => c.includes("/replay/"))).toBe(true);
    expect(
      calls.some((c) => c.includes("approve") || c.includes("session")),
    ).toBe(false);
  });
});
