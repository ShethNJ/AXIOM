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
import advanceOk from "./__fixtures__/advance_ok.json";
import advanceStale from "./__fixtures__/advance_stale.json";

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
const open = () =>
  renderPage(<ActivityPage />, { route: `/activity?job=${J}` });

describe("Activity & Approvals", () => {
  it("shows the pending plan hash, the plan diff and the drafted messages", async () => {
    mockFetch(routes());
    open();
    const panel = await screen.findByTestId("approval-panel");
    expect(within(panel).getAllByTitle(HASH).length).toBeGreaterThan(0);
    for (const a of pending.pending_approval!.actions)
      expect(within(panel).getByText(a.subject!)).toBeInTheDocument();
    expect(
      within(panel).getByText(/First plan of this job/),
    ).toBeInTheDocument();
  });

  it("replay mode: login and approve are disabled with an explanation", async () => {
    const { calls } = mockFetch(routes({ "/api/meta": { body: metaReplay } }));
    open();
    expect(await screen.findByTestId("session-blocked")).toHaveTextContent(
      /Replay mode/,
    );
    const panel = await screen.findByTestId("approval-panel");
    expect(within(panel).getByRole("textbox")).toBeDisabled();
    expect(
      within(panel).getByRole("button", { name: /Approve plan/ }),
    ).toBeDisabled();
    expect(within(panel).getByTestId("approve-why")).toHaveTextContent(
      /Replay mode/,
    );
    expect(screen.queryByLabelText("One-time login token")).toBeNull();
    expect(calls.some((c) => c.url.startsWith("/api/session"))).toBe(false);
  });

  it("login: a wrong token shows 401; the token is cleared and never stored or put in the URL", async () => {
    const { calls } = mockFetch(
      routes({ "POST /api/session": { status: 401, body: loginBad } }),
    );
    const user = userEvent.setup();
    open();
    const input = await screen.findByLabelText("One-time login token");
    expect(input).toHaveAttribute("type", "password");
    await user.type(input, "secret-one-time-token");
    await user.click(screen.getByRole("button", { name: /^Sign in$/ }));
    expect(
      await screen.findByText(/Sign-in refused \(HTTP 401\)/),
    ).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      token: "secret-one-time-token",
    });
    const stored =
      JSON.stringify({ ...window.localStorage }) +
      JSON.stringify({ ...window.sessionStorage }) +
      window.location.href;
    expect(stored).not.toContain("secret-one-time-token");
    expect(calls.every((c) => !c.url.includes("secret-one-time-token"))).toBe(
      true,
    );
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
    await user.type(
      await screen.findByLabelText("One-time login token"),
      "tok",
    );
    await user.click(screen.getByRole("button", { name: /^Sign in$/ }));
    expect(await screen.findByTestId("session-active")).toBeInTheDocument();

    const panel = screen.getByTestId("approval-panel");
    const prefixBox = within(panel).getByLabelText(
      /Type the first 8 characters/,
    );
    const approve = within(panel).getByRole("button", { name: /Approve plan/ });
    await user.type(prefixBox, "00000000");
    expect(approve).toBeDisabled();
    expect(within(panel).getByTestId("approve-why")).toHaveTextContent(
      /do not match/,
    );

    await user.clear(prefixBox);
    await user.type(prefixBox, HASH.slice(0, 8));
    await waitFor(() => expect(approve).toBeEnabled());
    await user.click(approve);
    expect(await within(panel).findByTestId("approve-ok")).toHaveTextContent(
      approveOk.approved_by,
    );
    const call = calls.find((c) => c.url === `/api/jobs/${J}/approve`)!;
    expect(call.body).toEqual({ plan_hash_prefix: HASH.slice(0, 8) });
    expect(call.headers["X-CSRF"]).toBe("csrf-test-value");
  });

  it.each([
    [401, approveNoSession, /HTTP 401: no human session/],
    [403, approveBadCsrf, /HTTP 403: refused/],
    [409, approveMismatch, /HTTP 409: plan changed/],
  ])("shows the backend's %i on approve", async (status, body, title) => {
    mockFetch(
      routes({
        "/api/session": authed,
        [`POST /api/jobs/${J}/approve`]: { status, body },
      }),
    );
    const user = userEvent.setup();
    open();
    const panel = await screen.findByTestId("approval-panel");
    await waitFor(() =>
      expect(within(panel).getByTestId("approve-why")).toHaveTextContent(
        /Prefix|Type|match/,
      ),
    );
    await user.type(
      within(panel).getByLabelText(/Type the first 8 characters/),
      HASH.slice(0, 8),
    );
    await user.click(
      within(panel).getByRole("button", { name: /Approve plan/ }),
    );
    const err = await within(panel).findByTestId("approve-error");
    expect(err).toHaveTextContent(title);
    if (status === 409)
      expect(
        within(err).getByTitle(approveMismatch.detail.current_plan_hash),
      ).toBeInTheDocument();
  });

  it("lists invalidated approvals with the runtime's reason", async () => {
    const id = invalidated.job_id;
    mockFetch(
      routes({
        [`/api/jobs/${id}`]: { body: invalidated },
        [`/api/jobs/${id}/events`]: { body: { job_id: id, events: [] } },
      }),
    );
    renderPage(<ActivityPage />, { route: `/activity?job=${id}` });
    const rows = await screen.findAllByTestId("invalidated-approval");
    expect(rows).toHaveLength(invalidated.invalidated_approvals.length);
    expect(rows[0]).toHaveTextContent(
      invalidated.invalidated_approvals[0].reason!,
    );
    expect(
      await screen.findByText("Nothing awaits approval"),
    ).toBeInTheDocument();
    // the story shows the voided approval with the same reason, word for word
    expect(await screen.findByTestId("story-void-reason")).toHaveTextContent(
      invalidated.invalidated_approvals[0].reason!,
    );
  });

  it("renders the event log (signature redacted by the API) and the outbox states", async () => {
    mockFetch(routes());
    const user = userEvent.setup();
    open();
    const ob = await screen.findAllByTestId("outbox-row");
    expect(ob).toHaveLength(outbox.rows.length);
    expect(ob[0]).toHaveTextContent(outbox.rows[0].state);
    await user.click(screen.getByRole("tab", { name: "Events" }));
    const rows = await screen.findAllByTestId("event-row");
    expect(rows).toHaveLength(events.events.length);
    expect(rows[0]).toHaveTextContent(events.events[0].kind);
  });

  it("restart recovery shows where it resumed and the duplicate check", async () => {
    const { calls } = mockFetch(
      routes({ [`POST /api/jobs/${J}/restart`]: { body: restart } }),
    );
    const user = userEvent.setup();
    open();
    await user.click(
      await screen.findByRole("button", { name: /Kill and restart/ }),
    );
    const res = await screen.findByTestId("restart-result");
    expect(res).toHaveTextContent(`${restart.duplicate_messages} duplicates`);
    expect(res).toHaveTextContent("faithful");
    expect(calls.find((c) => c.url.endsWith("/restart"))!.body).toEqual({});
  });

  it("delivering a prepared document re-plans and shows the approvals it invalidated", async () => {
    const { calls } = mockFetch(
      routes({ [`POST /api/jobs/${J}/events`]: { body: inject } }),
    );
    const user = userEvent.setup();
    open();
    await user.click(
      await screen.findByRole("button", { name: /Deliver to this job/ }),
    );
    const res = await screen.findByTestId("inject-result");
    expect(res).toHaveTextContent(/re-planned/);
    expect(within(res).getByTestId("invalidated-approval")).toHaveTextContent(
      inject.invalidated_approvals[0].reason,
    );
    const body = calls.find(
      (c) => c.method === "POST" && c.url.endsWith("/events"),
    )!.body as {
      kind: string;
      payload: { document: unknown };
    };
    expect(body.kind).toBe("email_received");
    expect(body.payload.document).toEqual(samples.samples[0].document);
  });

  it("approve records the approval as 'awaiting dispatch'; dispatch now calls advance with the approved prefix and shows the counts", async () => {
    let approved = false;
    const approvedRow = {
      action_id: "A1",
      plan_hash: HASH,
      approved_by: approveOk.approved_by,
      channel: approveOk.channel,
      day: 0,
    };
    const sent = {
      ...advanceOk,
      job_id: J,
      plan_hash_before: HASH,
      plan_hash_after: HASH,
      expected_plan_hash_prefix: HASH.slice(0, 8),
    };
    const { calls } = mockFetch(
      routes({
        "/api/session": authed,
        [`/api/jobs/${J}`]: () => ({
          body: approved
            ? {
                ...pending,
                pending_approval: null,
                dispatch: "pending",
                approved_awaiting_dispatch: [approvedRow],
              }
            : pending,
        }),
        [`POST /api/jobs/${J}/approve`]: () => {
          approved = true;
          return {
            body: { ...approveOk, event_seq: undefined, dispatch: "pending" },
          };
        },
        [`POST /api/jobs/${J}/advance`]: { body: sent },
      }),
    );
    const user = userEvent.setup();
    open();
    const panel = await screen.findByTestId("approval-panel");
    await user.type(
      within(panel).getByLabelText(/Type the first 8 characters/),
      HASH.slice(0, 8),
    );
    await waitFor(() =>
      expect(
        within(panel).getByRole("button", { name: /Approve plan/ }),
      ).toBeEnabled(),
    );
    await user.click(
      within(panel).getByRole("button", { name: /Approve plan/ }),
    );
    const wait = await screen.findByTestId("awaiting-dispatch");
    expect(wait).toHaveTextContent(/Approved, awaiting dispatch/);
    expect(wait).toHaveTextContent(/voided/);
    const btn = within(wait).getByRole("button", {
      name: /Dispatch now \(simulated\)/,
    });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    const res = await screen.findByTestId("advance-result");
    expect(within(res).getByTestId("dispatched")).toHaveTextContent(
      String(advanceOk.dispatched),
    );
    expect(res).toHaveTextContent(`${advanceOk.duplicate_messages} duplicates`);
    const call = calls.find(
      (c) => c.method === "POST" && c.url === `/api/jobs/${J}/advance`,
    )!;
    expect(call.body).toEqual({ plan_hash_prefix: HASH.slice(0, 8) });
  });

  it("a stale dispatch sends nothing and says the plan changed; approvals voided at dispatch show their reason verbatim", async () => {
    const reason = invalidated.invalidated_approvals[0].reason;
    const voided = {
      ...advanceStale,
      job_id: J,
      invalidated_approvals: [invalidated.invalidated_approvals[0]],
    };
    mockFetch(
      routes({
        "/api/session": authed,
        [`/api/jobs/${J}`]: {
          body: {
            ...pending,
            dispatch: "pending",
            approved_awaiting_dispatch: [invalidated.invalidated_approvals[0]],
          },
        },
        [`POST /api/jobs/${J}/advance`]: { body: voided },
      }),
    );
    const user = userEvent.setup();
    open();
    const wait = await screen.findByTestId("awaiting-dispatch");
    const btn = within(wait).getByRole("button", { name: /Dispatch now/ });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    const res = await within(wait).findByTestId("advance-result");
    expect(within(res).getByTestId("dispatched")).toHaveTextContent("0");
    expect(res).toHaveTextContent(/plan changed since approval/);
    expect(res).toHaveTextContent(/Nothing was sent/);
    expect(within(res).getByTestId("invalidated-approval")).toHaveTextContent(
      reason!,
    );
  });

  it("dispatch needs a human session and shows the backend's 401", async () => {
    mockFetch(
      routes({
        [`/api/jobs/${J}`]: { body: { ...pending, dispatch: "pending" } },
        [`POST /api/jobs/${J}/advance`]: {
          status: 401,
          body: { detail: "no human session" },
        },
      }),
    );
    open();
    const wait = await screen.findByTestId("awaiting-dispatch");
    await waitFor(() =>
      expect(within(wait).getByTestId("dispatch-why")).toHaveTextContent(
        /sign in with the one-time token/,
      ),
    );
    expect(
      within(wait).getByRole("button", { name: /Dispatch now/ }),
    ).toBeDisabled();
  });

  it("GET /api/session is the truth: a consumed login token does not hide an active session", async () => {
    mockFetch(
      routes({
        "/api/meta": {
          body: {
            ...meta,
            human_login_available: false,
            login_token_consumed: true,
          },
        },
        "/api/session": authed,
      }),
    );
    open();
    expect(await screen.findByTestId("session-active")).toBeInTheDocument();
  });

  it("a consumed login token is explained next to the login form", async () => {
    mockFetch(
      routes({
        "/api/meta": { body: { ...meta, login_token_consumed: true } },
      }),
    );
    open();
    expect(await screen.findByTestId("login-hint")).toHaveTextContent(
      /already been used/,
    );
    expect(screen.getByLabelText("One-time login token")).toBeEnabled();
  });
});
