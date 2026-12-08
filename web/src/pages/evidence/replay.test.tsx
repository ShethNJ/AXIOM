import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import EvidencePage from "./index";
import { mockReplayFetch, renderPage } from "../workspace/test-utils";

afterEach(() => {
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
});

describe("Evidence Explorer in replay mode (recorded fixtures)", () => {
  it("independent verification of the first milestone certificate matches the recorded body", async () => {
    await mockReplayFetch();
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Certificates" }));
    const cert = (await screen.findAllByTestId("certificate"))[0];
    const btn = within(cert).getByRole("button", { name: /Independently verify/ });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    const res = await within(cert).findByTestId("verify-result");
    expect(res).toHaveTextContent("verified");
    expect(res).toHaveTextContent("cpath.engine.checker.verify_any");
  });

  it("previewing the recorded SYNTHETIC sample replays its recorded response", async () => {
    await mockReplayFetch();
    const user = userEvent.setup();
    renderPage(<EvidencePage />, { route: "/evidence" });
    await user.click(await screen.findByRole("tab", { name: "Preview a document" }));
    await screen.findByTestId("sample");
    await user.click(screen.getByRole("button", { name: /Preview evidence/ }));
    expect(await screen.findByTestId("preview-result")).toBeInTheDocument();
  });
});
