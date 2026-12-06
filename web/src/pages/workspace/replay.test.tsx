import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import WorkspacePage from "./index";
import { mockReplayFetch, renderPage } from "./test-utils";

afterEach(() => {
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
});

describe("AI Workspace in replay mode (recorded fixtures)", () => {
  it("an unrecorded prompt offers the recorded ones; a recorded prompt compiles from the recording", async () => {
    await mockReplayFetch();
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, { route: "/workspace" });
    expect(
      await screen.findByText(/Replay mode: only job runs recorded/),
    ).toBeInTheDocument();
    await user.type(
      screen.getByLabelText("Describe the job"),
      "something never recorded",
    );
    await user.click(screen.getByRole("button", { name: /Preview program/ }));
    expect(
      await screen.findByText("Not in the replay recording"),
    ).toBeInTheDocument();
    const offer = await screen.findByText(
      /This replay recording has responses for these jobs/,
    );
    const buttons = within(offer.parentElement!).getAllByRole("button");
    expect(buttons.length).toBeGreaterThan(0);
    await user.click(buttons[0]);
    await user.click(screen.getByRole("button", { name: /Preview program/ }));
    await waitFor(() =>
      expect(
        screen.queryByTestId("compile-preview") ??
          screen.queryByTestId("needs-human"),
      ).not.toBeNull(),
    );
  });

  it("lists the recorded jobs and opens one", async () => {
    await mockReplayFetch();
    renderPage(<WorkspacePage />, { route: "/workspace?job=replay-recover" });
    const detail = await screen.findByTestId("job-detail");
    expect(
      await within(detail).findAllByTestId("primitive-verdict"),
    ).not.toHaveLength(0);
  });
});
