import { screen, waitFor } from "@testing-library/react";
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
    expect(await screen.findByTestId("session-blocked")).toHaveTextContent(/Replay mode/);
    expect((await screen.findAllByTestId("invalidated-approval")).length).toBeGreaterThan(0);
    const deliver = await screen.findByRole("button", { name: /Deliver to this job/ });
    await waitFor(() => expect(screen.getByLabelText("About submittal")).not.toHaveValue(""));
    await user.click(deliver);
    const inj = await screen.findByTestId("inject-result", {}, { timeout: 5000 });
    expect(inj).toHaveTextContent(/re-planned/);
    await user.click(screen.getByRole("button", { name: /Kill and restart/ }));
    expect(await screen.findByTestId("restart-result", {}, { timeout: 5000 })).toHaveTextContent(/duplicate/);
    expect(calls.some((c) => c.includes("/api/session"))).toBe(false);
    expect(screen.getByText("Nothing awaits approval")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve plan/ })).toBeNull();
  });
});
