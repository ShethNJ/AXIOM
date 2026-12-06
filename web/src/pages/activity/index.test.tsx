import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ActivityPage from "./index";
import { mockFetch, renderPage, type Handler } from "../workspace/test-utils";
import meta from "./__fixtures__/meta.json";
import metaReplay from "./__fixtures__/meta_replay.json";
import jobs from "./__fixtures__/jobs.json";
import pending from "./__fixtures__/job_detail_pending.json";
import invalidated from "./__fixtures__/job_detail_invalidated.json";
import events from "./__fixtures__/events.json";
import actions from "./__fixtures__/actions.json";
import outbox from "./__fixtures__/outbox.json";
import restart from "./__fixtures__/restart.json";
import inject from "./__fixtures__/inject.json";
import samples from "./__fixtures__/samples.json";
import session0 from "./__fixtures__/session0.json";
import login from "./__fixtures__/login.json";
import loginBad from "./__fixtures__/login_bad.json";
import approveOk from "./__fixtures__/approve_ok.json";
import approveNoSession from "./__fixtures__/approve_nosession.json";
import approveBadCsrf from "./__fixtures__/approve_badcsrf.json";
import approveMismatch from "./__fixtures__/approve_mismatch.json";
import project from "./__fixtures__/project.json";

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
  window.sessionStorage.clear();
});

const J = pending.job_id;
const HASH = pending.pending_approval!.plan_hash;

function routes(extra: Record<string, Handler> = {}): Record<string, Handler> {
  return {
    "/api/meta": { body: meta },
    "/api/jobs": { body: jobs },
    "/api/project": { body: project },
    "/api/evidence/samples": { body: samples },
    "/api/session": { body: session0 },
    [`/api/jobs/${J}`]: { body: pending },
    [`/api/jobs/${J}/events`]: { body: events },
    [`/api/jobs/${J}/actions`]: { body: actions },
    [`/api/jobs/${J}/outbox`]: { body: outbox },
    ...extra,
  };
}

const authed = { body: { ...session0, authenticated: true } };
const open = () => renderPage(<ActivityPage />, { route: `/activity?job=${J}` });

describe("Activity & Approvals", () => {
  it("shows the pending plan hash, the plan diff and the drafted messages", async () => {
    mockFetch(routes());
    open();
    const panel = await screen.findByTestId("approval-panel");
    expect(within(panel).getAllByTitle(HASH).length).toBeGreaterThan(0);
    for (const a of pending.pending_approval!.actions) expect(within(panel).getByText(a.subject!)).toBeInTheDocument();
    expect(within(panel).getByText(/First plan of this job/)).toBeInTheDocument();
  });

  it("replay mode: login and approve are disabled with an explanation", async () => {
    const { calls } = mockFetch(routes({ "/api/meta": { body: metaReplay } }));
    open();
    expect(await screen.findByTestId("session-blocked")).toHaveTextContent(/Replay mode/);
    const panel = await screen.findByTestId("approval-panel");
    expect(within(panel).getByRole("textbox")).toBeDisabled();
    expect(within(panel).getByRole("button", { name: /Approve plan/ })).toBeDisabled();
    expect(within(panel).getByTestId("approve-why")).toHaveTextContent(/Replay mode/);
    expect(screen.queryByLabelText("One-time login token")).toBeNull();
    expect(calls.some((c) => c.url.startsWith("/api/session"))).toBe(false);
  });

  it("login: a wrong token shows 401; the token is cleared and never stored or put in the URL", async () => {
    const { calls } = mockFetch(routes({ "POST /api/session": { status: 401, body: loginBad } }));
    const user = userEvent.setup();
    open();
    const input = await screen.findByLabelText("One-time login token");
    expect(input).toHaveAttribute("type", "password");
    await user.type(input, "secret-one-time-token");
    await user.click(screen.getByRole("button", { name: /Log in as a human/ }));
    expect(await screen.findByText(/Login refused \(HTTP 401\)/)).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ token: "secret-one-time-token" });
    const stored = JSON.stringify({ ...window.localStorage }) + JSON.stringify({ ...window.sessionStorage }) + window.location.href;
    expect(stored).not.toContain("secret-one-time-token");
    expect(calls.every((c) => !c.url.includes("secret-one-time-token"))).toBe(true);
  });

  it("login succeeds, then the typed prefix must match the plan hash before approve is possible", async () => {
    let authenticated = false;
    const { calls } = mockFetch(
      routes({
        "/api/session": () => ({ body: { ...session0, authenticated } }),
        "POST /api/session": () => {
          authenticated = true;
          return { body: { ...login, csrf: "csrf-test-value" } };
        },
        [`POST /api/jobs/${J}/approve`]: { body: approveOk },
      }),
    );
    const user = userEvent.setup();
    open();
    await user.type(await screen.findByLabelText("One-time login token"), "tok");
    await user.click(screen.getByRole("button", { name: /Log in as a human/ }));
    expect(await screen.findByTestId("session-active")).toBeInTheDocument();

    const panel = screen.getByTestId("approval-panel");
    const prefixBox = within(panel).getByLabelText(/Type the first 8 characters/);
    const approve = within(panel).getByRole("button", { name: /Approve plan/ });
    await user.type(prefixBox, "00000000");
    expect(approve).toBeDisabled();
    expect(within(panel).getByTestId("approve-why")).toHaveTextContent(/do not match/);

    await user.clear(prefixBox);
    await user.type(prefixBox, HASH.slice(0, 8));
    await waitFor(() => expect(approve).toBeEnabled());
    await user.click(approve);
    expect(await within(panel).findByTestId("approve-ok")).toHaveTextContent(approveOk.approved_by);
    const call = calls.find((c) => c.url === `/api/jobs/${J}/approve`)!;
    expect(call.body).toEqual({ plan_hash_prefix: HASH.slice(0, 8) });
    expect(call.headers["X-CSRF"]).toBe("csrf-test-value");
  });

  it.each([
    [401, approveNoSession, /HTTP 401: no human session/],
    [403, approveBadCsrf, /HTTP 403: refused/],
    [409, approveMismatch, /HTTP 409: plan changed/],
  ])("shows the backend's %i on approve", async (status, body, title) => {
    mockFetch(routes({ "/api/session": authed, [`POST /api/jobs/${J}/approve`]: { status, body } }));
    const user = userEvent.setup();
    open();
    const panel = await screen.findByTestId("approval-panel");
    await waitFor(() => expect(within(panel).getByTestId("approve-why")).toHaveTextContent(/Prefix|Type|match/));
    await user.type(within(panel).getByLabelText(/Type the first 8 characters/), HASH.slice(0, 8));
    await user.click(within(panel).getByRole("button", { name: /Approve plan/ }));
    const err = await within(panel).findByTestId("approve-error");
    expect(err).toHaveTextContent(title);
    if (status === 409) expect(within(err).getByTitle(approveMismatch.detail.current_plan_hash)).toBeInTheDocument();
  });

  it("lists invalidated approvals with the runtime's reason", async () => {
    const id = invalidated.job_id;
    mockFetch(routes({ [`/api/jobs/${id}`]: { body: invalidated }, [`/api/jobs/${id}/events`]: { body: { job_id: id, events: [] } } }));
    renderPage(<ActivityPage />, { route: `/activity?job=${id}` });
    const rows = await screen.findAllByTestId("invalidated-approval");
    expect(rows).toHaveLength(invalidated.invalidated_approvals.length);
    expect(rows[0]).toHaveTextContent(invalidated.invalidated_approvals[0].reason!);
    expect(await screen.findByText("Nothing awaits approval")).toBeInTheDocument();
    expect(await screen.findByText("No events yet")).toBeInTheDocument();
  });

  it("renders the event log (signature redacted by the API) and the outbox states", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    const rows = await screen.findAllByTestId("event-row");
    expect(rows).toHaveLength(events.events.length);
    expect(rows[0]).toHaveTextContent(events.events[0].kind);
    await user.click(screen.getByRole("tab", { name: "Outbox" }));
    const ob = await screen.findAllByTestId("outbox-row");
    expect(ob).toHaveLength(outbox.rows.length);
    expect(ob[0]).toHaveTextContent(outbox.rows[0].state);
  });

  it("restart recovery shows where it resumed and the duplicate check", async () => {
    const { calls } = mockFetch(routes({ [`POST /api/jobs/${J}/restart`]: { body: restart } }));
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: /Kill and restart/ }));
    const res = await screen.findByTestId("restart-result");
    expect(res).toHaveTextContent(`${restart.duplicate_messages} duplicates`);
    expect(res).toHaveTextContent("faithful");
    expect(calls.find((c) => c.url.endsWith("/restart"))!.body).toEqual({});
  });

  it("delivering a prepared document re-plans and shows the approvals it invalidated", async () => {
    const { calls } = mockFetch(routes({ [`POST /api/jobs/${J}/events`]: { body: inject } }));
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: /Deliver to this job/ }));
    const res = await screen.findByTestId("inject-result");
    expect(res).toHaveTextContent(/re-planned/);
    expect(within(res).getByTestId("invalidated-approval")).toHaveTextContent(inject.invalidated_approvals[0].reason);
    const body = calls.find((c) => c.method === "POST" && c.url.endsWith("/events"))!.body as {
      kind: string;
      payload: { document: unknown };
    };
    expect(body.kind).toBe("email_received");
    expect(body.payload.document).toEqual(samples.samples[0].document);
  });

  it("approve with deferred dispatch shows 'approved, waiting to dispatch' and dispatches via the advertised step", async () => {
    const dispatched = { job_id: J, dispatched: true };
    const { calls } = mockFetch(
      routes({
        "/api/session": authed,
        "/api/openapi.json": { body: { paths: { "/api/jobs/{job_id}/advance": { post: {} } } } },
        [`POST /api/jobs/${J}/approve`]: { body: { ...approveOk, event_seq: undefined, dispatch: "pending" } },
        [`POST /api/jobs/${J}/advance`]: { body: dispatched },
      }),
    );
    const user = userEvent.setup();
    open();
    const panel = await screen.findByTestId("approval-panel");
    await user.type(within(panel).getByLabelText(/Type the first 8 characters/), HASH.slice(0, 8));
    await waitFor(() => expect(within(panel).getByRole("button", { name: /Approve plan/ })).toBeEnabled());
    await user.click(within(panel).getByRole("button", { name: /Approve plan/ }));
    const wait = await within(panel).findByTestId("awaiting-dispatch");
    expect(wait).toHaveTextContent(/invalidated/);
    const btn = within(wait).getByRole("button", { name: /Dispatch now \(simulated\)/ });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    expect(await within(wait).findByTestId("dispatch-result")).toBeInTheDocument();
    expect(calls.some((c) => c.method === "POST" && c.url === `/api/jobs/${J}/advance`)).toBe(true);
  });

  it("without a dispatch step in the API the dispatch action is disabled with the reason", async () => {
    mockFetch(
      routes({
        "/api/session": authed,
        [`/api/jobs/${J}`]: { body: { ...pending, dispatch: "pending" } },
        "/api/openapi.json": { body: { paths: {} } },
      }),
    );
    open();
    const wait = await screen.findByTestId("awaiting-dispatch");
    await waitFor(() => expect(within(wait).getByText(/no dispatch step in its API yet/)).toBeInTheDocument());
    expect(within(wait).getByRole("button", { name: /Dispatch now/ })).toBeDisabled();
  });

  it("GET /api/session is the truth: a consumed login token does not hide an active session", async () => {
    mockFetch(
      routes({ "/api/meta": { body: { ...meta, human_login_available: false, login_token_consumed: true } }, "/api/session": authed }),
    );
    open();
    expect(await screen.findByTestId("session-active")).toBeInTheDocument();
  });

  it("a consumed login token is explained next to the login form", async () => {
    mockFetch(routes({ "/api/meta": { body: { ...meta, login_token_consumed: true } } }));
    open();
    expect(await screen.findByTestId("login-hint")).toHaveTextContent(/already been used/);
    expect(screen.getByLabelText("One-time login token")).toBeEnabled();
  });
});
