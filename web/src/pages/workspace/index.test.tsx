import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import WorkspacePage from "./index";
import { mockFetch, renderPage } from "./test-utils";
import meta from "./__fixtures__/meta.json";
import jobs from "./__fixtures__/jobs.json";
import compileOk from "./__fixtures__/compile_ok.json";
import compileNh from "./__fixtures__/compile_nh.json";
import jobNh from "./__fixtures__/job_nh.json";
import jobWhy from "./__fixtures__/job_why.json";
import detailWhy from "./__fixtures__/job_detail_why.json";
import detailMon from "./__fixtures__/job_detail_mon.json";

afterEach(() => vi.unstubAllGlobals());

const base = {
  "/api/meta": { body: meta },
  "/api/jobs": { body: jobs },
  [`/api/jobs/${detailWhy.job_id}`]: { body: detailWhy },
  [`/api/jobs/${detailMon.job_id}`]: { body: detailMon },
};

describe("AI Workspace", () => {
  it("lists the persistent jobs from GET /api/jobs", async () => {
    mockFetch(base);
    renderPage(<WorkspacePage />, { route: "/workspace" });
    const list = await screen.findByRole("list", { name: "Jobs" });
    for (const j of jobs)
      expect(within(list).getByText(j.text)).toBeInTheDocument();
  });

  it("shows an honest empty state when there are no jobs", async () => {
    mockFetch({ ...base, "/api/jobs": { body: [] } });
    renderPage(<WorkspacePage />, { route: "/workspace" });
    expect(await screen.findByText("No jobs yet")).toBeInTheDocument();
  });

  it("example chips fill the job box; preview shows the compiled program and primitives", async () => {
    const { calls } = mockFetch({
      ...base,
      "POST /api/compile": { body: compileOk },
    });
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, { route: "/workspace" });
    const examples = screen.getByRole("list", { name: "Example jobs" });
    await user.click(
      within(examples).getByRole("button", {
        name: /Chase every submittal more than a week late/,
      }),
    );
    expect(screen.getByLabelText("Describe the job")).toHaveValue(
      compileOk.program.raw_text,
    );
    await user.click(screen.getByRole("button", { name: /Preview program/ }));
    const preview = await screen.findByTestId("compile-preview");
    expect(
      within(preview).getByText(compileOk.program.objective),
    ).toBeInTheDocument();
    for (const c of compileOk.program.constraints)
      expect(within(preview).getByText(c.type)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      text: compileOk.program.raw_text,
    });
  });

  it("renders needs_human from compile as a first-class outcome with its reason", async () => {
    mockFetch({ ...base, "POST /api/compile": { body: compileNh } });
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, { route: "/workspace" });
    await user.type(
      screen.getByLabelText("Describe the job"),
      "Paint the fence green",
    );
    await user.click(screen.getByRole("button", { name: /Preview program/ }));
    const nh = await screen.findByTestId("needs-human");
    expect(within(nh).getByText(compileNh.reason!)).toBeInTheDocument();
  });

  it("shows the clarifying question prominently when the compiler asks one", async () => {
    const question =
      "Did you mean the Hall 2 energization milestone or the switchgear order milestone?";
    mockFetch({
      ...base,
      "POST /api/compile": { body: { ...compileNh, question } },
    });
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, { route: "/workspace" });
    await user.type(screen.getByLabelText("Describe the job"), "Order it");
    await user.click(screen.getByRole("button", { name: /Preview program/ }));
    expect(await screen.findByTestId("clarifying-question")).toHaveTextContent(
      question,
    );
  });

  it("running an unsupported job shows the dispatcher's needs_human envelope (no job store)", async () => {
    mockFetch({ ...base, "POST /api/jobs": { body: jobNh } });
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, { route: "/workspace" });
    await user.type(
      screen.getByLabelText("Describe the job"),
      "Paint the fence green",
    );
    await user.click(screen.getByRole("button", { name: /Run job/ }));
    const res = await screen.findByTestId("run-result");
    expect(within(res).getByTestId("needs-human")).toHaveTextContent(
      jobNh.envelope.reason!,
    );
  });

  it("running a job selects it and shows per-primitive verdicts", async () => {
    mockFetch({ ...base, "POST /api/jobs": { body: jobWhy } });
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, { route: "/workspace" });
    await user.type(screen.getByLabelText("Describe the job"), detailWhy.text);
    await user.click(screen.getByRole("button", { name: /Run job/ }));
    const detail = await screen.findByTestId("job-detail");
    const rows = await within(detail).findAllByTestId("primitive-verdict");
    expect(rows).toHaveLength(detailWhy.program.constraints.length);
    const scopeCheck = detailWhy.checks.find((c) => c.check === "scope")!;
    expect(within(rows[0]).getByText(scopeCheck.detail)).toBeInTheDocument();
    expect(within(detail).getByText("accepted")).toBeInTheDocument();
  });

  it("a monitor job whose trigger fired is shown as needs_human with specialist calls", async () => {
    mockFetch(base);
    const user = userEvent.setup();
    renderPage(<WorkspacePage />, {
      route: `/workspace?job=${detailMon.job_id}`,
    });
    const detail = await screen.findByTestId("job-detail");
    expect(within(detail).getByTestId("needs-human")).toHaveTextContent(
      detailMon.reason,
    );
    await user.click(
      within(detail).getByRole("tab", { name: /Specialist calls/ }),
    );
    const table = await within(detail).findByRole("table", {
      name: "Specialist calls",
    });
    expect(
      within(table).getByText(String(detailMon.specialist_calls[0].specialist)),
    ).toBeInTheDocument();
    expect(
      within(table).getByText(detailMon.specialist_calls[0].input_hash),
    ).toBeInTheDocument();
  });

  it("keeps API failures visible", async () => {
    mockFetch({
      ...base,
      "/api/jobs": { status: 500, body: { detail: "boom" } },
    });
    renderPage(<WorkspacePage />, { route: "/workspace" });
    expect(await screen.findByRole("alert")).toHaveTextContent("HTTP 500");
  });

  it("disables Run in replay mode and says why", async () => {
    mockFetch({ ...base, "/api/meta": { body: { ...meta, mode: "replay" } } });
    renderPage(<WorkspacePage />, { route: "/workspace" });
    expect(
      await screen.findByText(/Replay mode: only job runs recorded/),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Run job/ })).toBeDisabled(),
    );
  });
});
