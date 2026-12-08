"""Local HTTP API for the CriticalPath control tower (FastAPI). Binds 127.0.0.1 ONLY.

    python -m cpath.cli serve [--port 8765]          # prints a one-time human login token; serves web/dist
    python -m cpath.api record --out web/public/replay  # records the replay fixtures the UI's offline mode reads

API contract v1 (orchestration/UI_BRIEF.md), prefix /api, OpenAPI schema at /api/openapi.json:
  GET  /api/meta /api/project /api/schedule /api/card /api/envelopes/{analyzer} /api/analyzers
  POST /api/recompute            judge mode on a deep copy of the project (+ diff vs baseline); writes no file
  GET  /api/evidence/samples     prepared SYNTHETIC emails     POST /api/evidence/preview  one document
  POST /api/compile              text -> JobProgram or needs_human (no execution)
  POST /api/jobs  GET /api/jobs  GET /api/jobs/{id}  GET|POST /api/jobs/{id}/events
  GET  /api/jobs/{id}/actions /api/jobs/{id}/outbox   POST /api/jobs/{id}/restart (kill-and-restart, subprocess)
  GET|POST|DELETE /api/session   human session (one-time login token -> HttpOnly cookie + CSRF token)
  POST /api/jobs/{id}/approve    HUMAN approval: session cookie + X-CSRF + plan_hash_prefix (first 8 chars);
                                 or X-Human-Token (the CLI's channel). Refused in replay mode. RECORDS the
                                 approval (bound to the plan hash) and sends nothing: {"dispatch": "pending"}
  POST /api/jobs/{id}/advance    the dispatch step (same human auth): approvals are revalidated against the
                                 current plan hash right before sending; evidence that arrived after the
                                 approval re-plans and invalidates it, and nothing is sent
  GET  /api/benchmarks /api/limitations   recorded results and docs as committed (nothing recomputed)
  POST /api/verify_certificate   read-only re-check of any certificate (verify_any; job-aware with job_id)
  GET  /                         web/dist (the built UI) when present
Legacy routes (/project, /analyzers, /envelopes/{a}, /recompute, /jobs/{store}...) remain.

Neither the login token, the session id, nor var/human_token is ever returned by an endpoint; the MCP server
has no approval path at all.
"""
from __future__ import annotations

import os
import argparse
import functools
import json
import subprocess
import threading
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from cpath.project import ROOT
from cpath.runtime import human, judge, mission_input, records, service
from cpath.runtime.session import COOKIE, HumanSessions
from cpath.runtime.store import ConcurrentRunError
from cpath.schemas import DelayCost, Deadline, Envelope, JobProgram, Probability, ProjectState
from cpath.v6 import service as missions
from cpath.v6.interfaces import MissionView

HOST = os.environ.get("AXIOM_HOST", "127.0.0.1")  # loopback unless a deployment opts in
DEV_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]  # the Vite dev server only
WEB_DIST = ROOT / "web" / "dist"
_COMPUTE = threading.Lock()  # analyzers keep process-wide caches: one computation at a time


# --------------------------------------------------------------------------- response / request models


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class MetaOut(BaseModel):
    mode: Literal["live", "replay"]
    commit: str
    schema_version: int
    project_id: str
    project_name: str
    today: int
    day0_date: str
    recorded_at: Optional[str] = None
    api_version: str = "v1"
    human_login_available: bool = False  # this server issued a one-time human login token at start
    login_token_consumed: bool = False  # ...and it has been used (GET /api/session says if YOU are logged in)


class ScheduleOut(_Open):
    milestones: list[dict[str, Any]] = []
    schedule: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    needs_human: bool = False
    reason: Optional[str] = None


class CardOut(BaseModel):
    diagnose: Envelope
    recover: Envelope
    risk: Envelope
    ask: Envelope
    verify: Envelope
    evidence: Envelope


class DiffEntry(BaseModel):
    path: str
    before: Any = None
    after: Any = None
    status: Literal["added", "removed", "changed"]


class AnalyzerDiff(BaseModel):
    n_changed: int
    changed: list[DiffEntry]
    truncated: bool


class RecomputeOut(BaseModel):
    diagnose: Optional[Envelope] = None
    recover: Optional[Envelope] = None
    risk: Optional[Envelope] = None
    ask: Optional[Envelope] = None
    verify: Optional[Envelope] = None
    evidence: Optional[Envelope] = None
    overrides: dict[str, Any]
    applied: list[str]
    analyzers: list[str]
    diff: dict[str, AnalyzerDiff]
    note: str


class PreviewIn(BaseModel):
    document: dict[str, Any]
    project_path: str = ""


class PreviewOut(BaseModel):
    document: dict[str, Any]
    claims: list[dict[str, Any]]
    conflicts: list[dict[str, Any]]
    ambiguous: list[dict[str, Any]]
    changed_analyzers: list[str]
    diff: dict[str, AnalyzerDiff]
    evidence_needs_human: Optional[bool] = None
    note: str


class Sample(BaseModel):
    id: str
    label: str
    applies_to_project: bool
    description: str
    document: Optional[dict[str, Any]] = None


class SamplesOut(BaseModel):
    samples: list[Sample]
    label: str


class CompileIn(BaseModel):
    text: str
    project_path: str = ""


class CompileOut(BaseModel):
    ok: bool
    program: Optional[dict[str, Any]] = None
    needs_human: bool
    reason: Optional[str] = None
    question: Optional[str] = None


class JobIn(BaseModel):
    text: str
    job_id: Optional[str] = None  # default: the compiled job id (same text -> same durable job)
    project_path: str = ""


class JobOut(BaseModel):
    job_id: Optional[str]
    envelope: Envelope


class JobSummary(BaseModel):
    job_id: str
    text: Optional[str]
    objective: Optional[str]
    status: str
    updated_at: Optional[str]


class PendingApproval(_Open):
    plan_hash: str
    plan_diff: Optional[dict[str, Any]] = None
    actions: list[dict[str, Any]] = []
    how_to_approve: str = ""


class JobDetail(_Open):
    job_id: str
    text: str
    objective: str
    status: str
    step: int
    plan_hash: Optional[str] = None
    program: dict[str, Any]
    steps: list[dict[str, Any]]
    specialist_calls: list[dict[str, Any]] = []
    pending_approval: Optional[PendingApproval] = None
    invalidated_approvals: list[dict[str, Any]] = []
    rejected_approvals: list[dict[str, Any]] = []
    approved_awaiting_dispatch: list[dict[str, Any]] = []
    dispatch: Optional[str] = None
    updated_at: Optional[str] = None


class EventRow(BaseModel):
    seq: int
    day: int
    kind: str
    payload: dict[str, Any]
    source: Literal["input", "runtime"]
    duplicate_of: Optional[int] = None


class EventsOut(BaseModel):
    job_id: str
    events: list[EventRow]


class EventIn(BaseModel):
    kind: str
    day: Optional[int] = None
    payload: dict[str, Any] = {}


class EventOut(BaseModel):
    job_id: str
    plan_hash_before: Optional[str]
    plan_hash_after: Optional[str]
    replanned: bool
    invalidated_approvals: list[dict[str, Any]]
    envelope: Envelope


class ActionsOut(BaseModel):
    job_store: str
    job_id: str
    actions: list[dict[str, Any]]


class OutboxRow(BaseModel):
    action_id: Optional[str]
    key: Optional[str]
    to: Optional[str]
    subject: Optional[str]
    state: Optional[str]
    plan_hash: Optional[str]
    attempts: Optional[int]
    result: Optional[str]
    reason: Optional[str]


class OutboxOut(BaseModel):
    job_store: str
    job_id: str
    rows: list[OutboxRow]
    mailbox: list[dict[str, Any]]
    note: str


class RestartIn(BaseModel):
    crash_step: Optional[int] = None
    mode: Literal["after", "before"] = "after"


class RestartOut(_Open):
    job_id: str
    mode: str
    crash_step: int
    killed: bool
    resumed_at_step: Optional[int]
    final_status: Optional[str]
    mailbox_messages: int
    duplicate_messages: int
    faithful: bool


class SessionIn(BaseModel):
    token: str


class SessionOut(BaseModel):
    authenticated: bool
    csrf: Optional[str] = None  # returned ONCE, to the browser that just logged in; echo it as X-CSRF
    csrf_token: Optional[str] = None  # same value (alias)
    expires_at: Optional[float] = None
    cookie: str = COOKIE


class ApproveIn(BaseModel):
    plan_hash_prefix: Optional[str] = Field(default=None, description="the first 8 characters of the plan hash")
    plan_hash: Optional[str] = Field(default=None, description="X-Human-Token (CLI) channel only")
    approved_by: Optional[str] = None
    action_id: str = "*"


class ApproveOut(_Open):
    approved: bool
    job_store: str
    plan_hash: str
    action_id: str
    approved_by: str
    channel: str
    simulated_human: bool
    event_seq: int
    dispatch: Optional[str] = None  # "pending": recorded, nothing sent until POST /api/jobs/{id}/advance


class AdvanceIn(BaseModel):
    plan_hash_prefix: Optional[str] = Field(default=None, description=(
        "optional, informational: the plan the caller believes it is dispatching (first 8+ chars). The "
        "runtime decides from the CURRENT plan hash either way; the response says whether they match"))


class AdvanceOut(_Open):
    job_id: str
    status: str
    step: int
    plan_hash_before: Optional[str]
    plan_hash_after: Optional[str]
    approvals_consumed: list[dict[str, Any]]
    dispatched: int
    mailbox_messages: int
    duplicate_messages: int
    invalidated_approvals: list[dict[str, Any]]
    awaiting_approval: bool
    expected_plan_hash_prefix: Optional[str] = None
    plan_matches_expected: Optional[bool] = None
    envelope: Envelope


class BenchmarksOut(_Open):
    public: list[dict[str, Any]]
    cli_runs: dict[str, Any]
    runs: list[dict[str, Any]]
    runs_report: Optional[dict[str, Any]] = None
    note: str


class DocText(BaseModel):
    file: str
    text: Optional[str]
    missing: bool


class LimitationsOut(BaseModel):
    limitations: DocText
    benchmarks: DocText


class VerifyIn(BaseModel):
    certificate: dict[str, Any]
    job_id: Optional[str] = None
    project_path: str = ""


class VerifyOut(BaseModel):
    check: str
    passed: bool
    detail: str
    checked_by: str
    job_id: Optional[str] = None
    job_aware: bool
    project: str
    state_sha256: str
    commit: str


class MissionCreateIn(BaseModel):
    objective: str = Field(min_length=1)
    project_path: str = ""
    # None = the server's configured defaults (cpath.v6.runtime_model): CPATH_MISSION_MODEL_BUDGET_USD and the
    # runtime model route (Claude Opus 5.5, medium effort) when a provider key is configured; else deterministic.
    model_budget_usd: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False)
    interpreter_model: Optional[str] = None


class MissionRunIn(BaseModel):
    max_steps: int = Field(default=50, ge=1, le=1000)


class MissionEventIn(BaseModel):
    kind: str
    payload: dict = Field(default_factory=dict)


class MissionClarifyIn(BaseModel):
    ambiguity_id: str = Field(min_length=1)
    answer: str = Field(min_length=1)


class MissionVerifyIn(BaseModel):
    mission_id: str
    certificate: dict


class MissionApproveIn(BaseModel):
    plan_hash_prefix: str = Field(pattern=r"^[0-9a-fA-F]{8,64}$")


class MissionCancelIn(BaseModel):
    reason: str = Field(default="", max_length=300)


class SpecialistInvokeIn(BaseModel):
    inputs: dict = Field(default_factory=dict)
    mission_id: str = ""
    project_path: str = ""


class ScenarioModifyIn(BaseModel):
    modifications: list[dict] = Field(min_length=1, max_length=50)


# --------------------------------------------------------------------------- helpers


@functools.lru_cache(maxsize=1)
def git_commit() -> str:
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                           timeout=10)
        return r.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except service.ServiceError as e:
        raise HTTPException(status_code=404 if str(e).startswith(("no job", "job store")) else 400,
                            detail=str(e)) from e
    except judge.OverrideError as e:
        raise HTTPException(status_code=422, detail=e.problems) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=f"not found: {e.filename}") from e


def _compute(fn, *a, **kw):
    with _COMPUTE:
        return _call(fn, *a, **kw)


def _mission_call(fn, *args, conflict: bool = False):
    try:
        return mission_input.call(fn, *args)
    except mission_input.MissionUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ConcurrentRunError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail="mission or project not found") from error
    except PermissionError as error:
        raise HTTPException(status_code=403, detail="mission operation is not authorized") from error
    except ValueError as error:
        raise HTTPException(status_code=409 if conflict else 400, detail=str(error)) from error


def _recorded_mission_mode(data):
    if isinstance(data, list):
        return [_recorded_mission_mode(item) for item in data]
    if isinstance(data, dict) and {"mission_id", "status", "contract", "mode"} <= data.keys():
        return {**data, "mode": "replay"}
    return data


def _baseline_card(project_path: str = "") -> dict[str, dict]:
    path = service.resolve_project(project_path)
    return judge.baseline_card(path, service.load_state(project_path))


# --------------------------------------------------------------------------- legacy (pre-v1) judge mode body


class ApproveBody(BaseModel):
    plan_hash: str
    approved_by: str
    action_id: str = "*"


class Overrides(BaseModel):
    milestone: Optional[str] = None  # default: the project's first milestone
    deadline_day: Optional[int] = None  # the milestone's required day
    reliability_target: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    levers_off: list[str] = []  # removed from the candidate set (every analyzer)
    levers_on: list[str] = []  # the toggled lever set judge mode reports numbers for (risk engine)
    price_overrides: dict[str, float] = {}  # lever id -> USD (replaces its price schedule)
    delay_cost_usd_per_day: Optional[float] = Field(default=None, ge=0.0)


class RecomputeBody(BaseModel):
    project_path: str = ""
    analyzers: list[str] = []  # default: every registered analyzer applicable to the project
    overrides: Overrides = Overrides()


def apply_overrides(state: ProjectState, ov: Overrides) -> tuple[ProjectState, Optional[JobProgram], list[str]]:
    """-> (deep copy with overrides applied, job program carrying the primitives, problems). Never mutates `state`."""
    s = state.model_copy(deep=True)
    problems: list[str] = []
    ms_ids = [m.id for m in s.milestones]
    ms = ov.milestone or (ms_ids[0] if ms_ids else None)
    if ms is not None and ms not in ms_ids:
        problems.append(f"unknown milestone {ms!r}")
    lever_ids = {lv.id for lv in s.levers}
    for lid in list(ov.levers_off) + list(ov.levers_on) + list(ov.price_overrides):
        if lid not in lever_ids:
            problems.append(f"unknown lever {lid!r}")
    if set(ov.levers_off) & set(ov.levers_on):
        problems.append("a lever cannot be both on and off")
    if problems:
        return s, None, problems
    for lv in s.levers:
        if lv.id in ov.price_overrides:
            lv.cost_usd = float(ov.price_overrides[lv.id])
            lv.cost_schedule = None
    s.levers = [lv for lv in s.levers if lv.id not in set(ov.levers_off)]
    cons = []
    if ov.deadline_day is not None and ms is not None:
        next(m for m in s.milestones if m.id == ms).required_day = int(ov.deadline_day)
        cons.append(Deadline(milestone=ms, day=int(ov.deadline_day)))
    if ov.reliability_target is not None and ms is not None:
        cons.append(Probability(milestone=ms, minimum=float(ov.reliability_target)))
    if ov.delay_cost_usd_per_day is not None and ms is not None:
        cons.append(DelayCost(milestone=ms, usd_per_day=float(ov.delay_cost_usd_per_day)))
    if not cons:
        return s, None, []
    objective = ("min_expected_loss" if ov.delay_cost_usd_per_day is not None else
                 "max_p_on_time" if ov.reliability_target is not None else "min_cost")
    return s, JobProgram(job_id="judge-mode", raw_text="judge mode overrides", objective=objective,
                         constraints=cons, compiler="judge"), []


def recompute(body: RecomputeBody) -> dict:
    from cpath import registry

    registry.load_plugins()
    base = service.load_state(body.project_path)
    state, job, problems = apply_overrides(base, body.overrides)
    if problems:
        raise HTTPException(status_code=422, detail=problems)
    names = body.analyzers or [a.name for a in registry.applicable_analyzers(state)]
    unknown = [n for n in names if n not in registry.ANALYZERS]
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown analyzers: {unknown}")
    envelopes = {}
    for n in names:
        try:
            envelopes[n] = registry.ANALYZERS[n].run(state, job).model_dump()
        except Exception as e:  # noqa: BLE001 - an engine failure is a needs_human envelope, never a 500
            envelopes[n] = Envelope(run_id="error", analyzer=n, result={}, confidence=0.0, needs_human=True,
                                    reason=f"{type(e).__name__}: {e}").model_dump()
    out = {"overrides": body.overrides.model_dump(), "job": job.model_dump() if job else None,
           "envelopes": envelopes, "note": "computed on a deep copy of the project; no file was written"}
    ov = body.overrides
    if ov.levers_on or ov.reliability_target is not None:
        try:
            from cpath.engine import chance

            out["judge"] = chance.recompute(state, target=ov.reliability_target, levers_on=ov.levers_on,
                                            delay_cost=ov.delay_cost_usd_per_day, milestone=ov.milestone)
        except Exception as e:  # noqa: BLE001
            out["judge"] = {"needs_human": True, "reason": f"{type(e).__name__}: {e}"}
    return out



# --------------------------------------------------------------------------- the app


def create_app(mode: Literal["live", "replay"] = "live", login_token: Optional[str] = None,
               serve_ui: Optional[bool] = None, replay_dir: Optional[Path] = None) -> FastAPI:
    """mode='replay' refuses every approval. login_token: the one-time human login token (only its hash is
    kept). serve_ui: serve web/dist at / (default: when web/dist/index.html exists)."""
    app = FastAPI(title="CriticalPath local API", version="1.0.0",
                  description="Local only (127.0.0.1). Approvals are a human channel: session cookie + CSRF + "
                              "typed plan-hash prefix, or the CLI's X-Human-Token.",
                  openapi_url="/api/openapi.json", docs_url="/api/docs", redoc_url=None)
    app.state.mode = mode
    app.state.sessions = HumanSessions.with_token(login_token)
    sessions: HumanSessions = app.state.sessions

    if mode == "replay":
        from cpath.runtime.replay import recorded_response

        fixtures = replay_dir if replay_dir is not None else ROOT / "web" / "public" / "replay"

        @app.middleware("http")
        async def mission_replay(request: Request, call_next):
            path = request.url.path
            if not path.startswith("/api/v6/") or request.method not in {"GET", "POST"}:
                return await call_next(request)
            if request.method == "POST" and (path.rstrip("/").endswith("/clarify") or "/approvals/" in path):
                return JSONResponse({"detail": "replay mode cannot authorize human decisions"}, status_code=403)
            try:
                raw = await request.body() if request.method == "POST" else b""
                body = json.loads(raw) if raw else ({} if request.method == "POST" else None)
            except ValueError:
                return JSONResponse({"detail": "invalid replay request body"}, status_code=400)
            try:
                match = recorded_response(fixtures, request.method, str(request.url), body)
            except (OSError, ValueError, KeyError, TypeError):
                return JSONResponse({"detail": "recorded mission fixture is unavailable"}, status_code=503)
            if match is None:
                return JSONResponse({"detail": "no recorded response for this mission request"}, status_code=404)
            status, data = match
            return JSONResponse(_recorded_mission_mode(data), status_code=status)

    app.add_middleware(CORSMiddleware, allow_origins=DEV_ORIGINS, allow_credentials=True,
                       allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Content-Type", "X-CSRF", "X-Human-Token"])

    def _human(request: Request, x_csrf: Optional[str], x_human_token: Optional[str]) -> tuple[human.MissionChannel, str]:
        """-> (channel, default approver) for a human request, or 401/403."""
        if x_human_token is not None:  # the CLI's channel
            if not human.check_token(x_human_token):
                raise HTTPException(status_code=403, detail="wrong human token")
            return "api", "human (X-Human-Token)"
        state = sessions.check(request.cookies.get(COOKIE), x_csrf)
        if state == "no_session":
            raise HTTPException(status_code=401, detail="no human session: log in with the token printed by "
                                                        "`python -m cpath.cli serve`")
        if state == "bad_csrf":
            raise HTTPException(status_code=403, detail="missing or wrong X-CSRF header")
        return "web", "human (web session)"

    # ------------------------------------------------------------------ project / analyzers
    @app.get("/api/meta", response_model=MetaOut)
    def meta(project_path: str = Query(default="")) -> dict:
        from cpath.schemas import SCHEMA_VERSION

        s = _call(service.load_state, project_path)
        return {"mode": app.state.mode, "commit": git_commit(), "schema_version": SCHEMA_VERSION,
                "project_id": s.project_id, "project_name": s.name, "today": s.today, "day0_date": s.day0_date,
                "human_login_available": sessions.issued,
                "login_token_consumed": sessions.login_token_consumed}

    @app.get("/api/project")
    def project_v1(project_path: str = Query(default="")) -> dict:
        return _call(service.load_state, project_path).model_dump()

    @app.get("/api/schedule", response_model=ScheduleOut)
    def schedule(project_path: str = Query(default="")) -> dict:
        env = _compute(_baseline_card, project_path)["diagnose"]
        return {**env["result"], "checks": env["checks"], "needs_human": env["needs_human"],
                "reason": env["reason"], "run_id": env["run_id"]}

    @app.get("/api/card", response_model=CardOut)
    def card(project_path: str = Query(default="")) -> dict:
        return _compute(_baseline_card, project_path)

    @app.get("/api/analyzers")
    def analyzers_v1() -> dict:
        return analyzers()

    @app.get("/api/envelopes/{analyzer}", response_model=Envelope)
    def envelope_v1(analyzer: str, project_path: str = Query(default="")) -> dict:
        if analyzer in judge.CARD:
            return _compute(_baseline_card, project_path)[analyzer]
        return envelope(analyzer, project_path)

    # ------------------------------------------------------------------ judge mode / evidence
    @app.post("/api/recompute", response_model=RecomputeOut)
    def recompute_v1(body: judge.JudgeOverrides) -> dict:
        unknown = [a for a in body.analyzers if a not in judge.CARD]
        if unknown:
            raise HTTPException(status_code=422, detail=f"unknown analyzers {unknown}; card: {list(judge.CARD)}")
        return _compute(judge.recompute, body)

    @app.get("/api/evidence/samples", response_model=SamplesOut)
    def evidence_samples(project_path: str = Query(default="")) -> dict:
        return _call(judge.samples, project_path)

    @app.post("/api/evidence/preview", response_model=PreviewOut)
    def evidence_preview(body: PreviewIn) -> dict:
        return _compute(judge.evidence_preview, body.document, body.project_path)

    # ------------------------------------------------------------------ jobs
    @app.post("/api/compile", response_model=CompileOut)
    def compile_v1(body: CompileIn) -> dict:
        from cpath.ir.compile import NeedsHuman, compile_job

        state = _call(service.load_state, body.project_path)
        try:
            with _COMPUTE:
                prog = compile_job(body.text, state)
        except NeedsHuman as e:
            return {"ok": False, "needs_human": True, "reason": e.reason, "question": getattr(e, "question", None)}
        return {"ok": True, "needs_human": False, "program": prog.model_dump()}

    @app.post("/api/jobs", response_model=JobOut)
    def create_job(body: JobIn) -> dict:
        env = _compute(service.run_any, body.text, [], body.job_id or "", body.project_path)
        return {"job_id": (env.get("result") or {}).get("job_store"), "envelope": env}

    @app.get("/api/jobs", response_model=list[JobSummary])
    def jobs_list() -> list:
        return service.list_jobs()

    @app.get("/api/jobs/{job_id}", response_model=JobDetail)
    def job_get(job_id: str) -> dict:
        return _call(service.job_detail, job_id)

    @app.get("/api/jobs/{job_id}/events", response_model=EventsOut)
    def job_events(job_id: str) -> dict:
        return _call(service.job_events, job_id)

    @app.post("/api/jobs/{job_id}/events", response_model=EventOut)
    def job_inject(job_id: str, body: EventIn) -> dict:
        ev = {"kind": body.kind, "payload": body.payload}
        if body.day is not None:
            ev["day"] = body.day
        return _compute(service.inject_event, job_id, ev)

    @app.get("/api/jobs/{job_id}/actions", response_model=ActionsOut)
    def job_actions_v1(job_id: str) -> dict:
        return _call(service.list_actions, job_id)

    @app.get("/api/jobs/{job_id}/outbox", response_model=OutboxOut)
    def job_outbox_v1(job_id: str) -> dict:
        return _call(service.outbox, job_id)

    @app.post("/api/jobs/{job_id}/restart", response_model=RestartOut)
    def job_restart(job_id: str, body: RestartIn = Body(default_factory=RestartIn)) -> dict:
        return _compute(service.restart_sim, job_id, body.crash_step, body.mode)

    # ------------------------------------------------------------------ human session + approval
    @app.get("/api/session", response_model=SessionOut)
    def session_status(request: Request) -> dict:
        return {"authenticated": sessions.active(request.cookies.get(COOKIE))}

    @app.post("/api/session", response_model=SessionOut)
    def session_login(body: SessionIn, response: Response) -> dict:
        got = sessions.login(body.token)
        if got is None:
            raise HTTPException(status_code=401, detail="invalid or already used login token")
        sid, csrf, exp = got
        response.set_cookie(COOKIE, sid, httponly=True, samesite="strict", secure=False, path="/",
                            max_age=sessions.ttl_s)  # secure=False: plain http on 127.0.0.1 only
        return {"authenticated": True, "csrf": csrf, "csrf_token": csrf, "expires_at": exp}

    @app.delete("/api/session", response_model=SessionOut)
    def session_logout(request: Request, response: Response) -> dict:
        sessions.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=False)
        return {"authenticated": False}

    @app.post("/api/jobs/{job_id}/approve", response_model=ApproveOut)
    def approve_v1(job_id: str, body: ApproveIn, request: Request,
                   x_csrf: Optional[str] = Header(default=None),
                   x_human_token: Optional[str] = Header(default=None)) -> dict:
        if app.state.mode == "replay":
            raise HTTPException(status_code=403, detail="replay mode cannot approve")
        channel, who = _human(request, x_csrf, x_human_token)
        given = (body.plan_hash or body.plan_hash_prefix) if channel == "api" else body.plan_hash_prefix
        who = body.approved_by or who
        pending = _call(service.pending_approval, job_id)
        current = pending["plan_hash"]
        if not given or len(given.strip()) < 8 or human.resolve_hash(given, current) is None:
            raise HTTPException(status_code=409, detail={
                "reason": "type the first 8 characters of the CURRENT plan hash (it may have changed)",
                "current_plan_hash": current})
        if not pending["actions"]:
            raise HTTPException(status_code=409, detail={"reason": "nothing awaits approval",
                                                         "current_plan_hash": current})
        if any(a["plan_hash"] == current for a in service.staged_approvals(job_id)):
            raise HTTPException(status_code=409, detail={
                "reason": "this plan is already approved and awaits dispatch: POST /api/jobs/{id}/advance",
                "current_plan_hash": current})
        with _COMPUTE:  # record only: nothing is sent until the explicit advance step
            out = _call(human.stage_approval, job_id, current, who, channel, action_id=body.action_id)
        if not out["approved"]:
            raise HTTPException(status_code=409, detail=out)
        return {**out, "dispatch": "pending"}

    @app.post("/api/jobs/{job_id}/advance", response_model=AdvanceOut)
    def advance(job_id: str, request: Request, body: AdvanceIn = Body(default_factory=AdvanceIn),
                x_csrf: Optional[str] = Header(default=None),
                x_human_token: Optional[str] = Header(default=None)) -> dict:
        """The dispatch step. Every recorded approval is revalidated against the CURRENT plan hash immediately
        before sending; an approval of a plan that has since changed is invalidated and nothing is sent for it.
        Human session (+X-CSRF) or X-Human-Token; refused in replay mode."""
        if app.state.mode == "replay":
            raise HTTPException(status_code=403, detail="replay mode cannot dispatch")
        _human(request, x_csrf, x_human_token)
        out = _compute(service.advance, job_id)
        if body.plan_hash_prefix:
            p = body.plan_hash_prefix.strip()
            out["expected_plan_hash_prefix"] = p
            out["plan_matches_expected"] = bool(out["plan_hash_before"]) and len(p) >= 8                 and str(out["plan_hash_before"]).startswith(p)
        return out

    # ------------------------------------------------------------------ v6 missions
    @app.post("/api/v6/missions", response_model=MissionView)
    def mission_create(body: MissionCreateIn) -> MissionView:
        project_path = _mission_call(mission_input.public_project, body.project_path)
        from cpath.v6 import runtime_model

        budget = runtime_model.default_budget() if body.model_budget_usd is None else body.model_budget_usd
        model = runtime_model.mission_model() if body.interpreter_model is None else body.interpreter_model
        return _mission_call(missions.create_mission, body.objective, project_path, budget, model)

    @app.get("/api/v6/missions", response_model=list[MissionView])
    def mission_list() -> list[MissionView]:
        return _mission_call(missions.list_missions)

    @app.get("/api/v6/missions/{mission_id}", response_model=MissionView)
    def mission_status(mission_id: str) -> MissionView:
        return _mission_call(missions.get_view, _mission_call(mission_input.plain_id, mission_id))

    @app.post("/api/v6/missions/{mission_id}/step", response_model=MissionView)
    def mission_step(mission_id: str) -> MissionView:
        return _mission_call(missions.step, _mission_call(mission_input.plain_id, mission_id))

    @app.post("/api/v6/missions/{mission_id}/run", response_model=MissionView)
    def mission_run(mission_id: str, body: MissionRunIn = Body(default_factory=MissionRunIn)) -> MissionView:
        return _mission_call(missions.run_until_blocked, _mission_call(mission_input.plain_id, mission_id),
                             body.max_steps)

    @app.post("/api/v6/missions/{mission_id}/events", response_model=MissionView)
    def mission_event(mission_id: str, body: MissionEventIn) -> MissionView:
        return _mission_call(missions.inject_event, _mission_call(mission_input.plain_id, mission_id),
                             _mission_call(mission_input.event_kind, body.kind), body.payload)

    @app.post("/api/v6/missions/{mission_id}/clarify", response_model=MissionView)
    def mission_clarify(mission_id: str, body: MissionClarifyIn, request: Request,
                        x_csrf: Optional[str] = Header(default=None),
                        x_human_token: Optional[str] = Header(default=None)) -> MissionView:
        channel, who = _human(request, x_csrf, x_human_token)
        mission_id = _mission_call(mission_input.plain_id, mission_id)
        with human._verified_mission_human(who, channel, mission_id):
            return _mission_call(missions.clarify, mission_id, body.ambiguity_id, body.answer, who)

    @app.post("/api/v6/missions/{mission_id}/approvals/{approval_id}", response_model=MissionView)
    def mission_approve(mission_id: str, approval_id: str, body: MissionApproveIn, request: Request,
                        x_csrf: Optional[str] = Header(default=None),
                        x_human_token: Optional[str] = Header(default=None)) -> MissionView:
        channel, who = _human(request, x_csrf, x_human_token)
        mission_id = _mission_call(mission_input.plain_id, mission_id)
        prefix = body.plan_hash_prefix.lower()
        with human._verified_mission_human(who, channel, mission_id, approval_id=approval_id, plan_hash_prefix=prefix):
            return _mission_call(missions.approve, mission_id, approval_id, who, prefix, conflict=True)

    @app.get("/api/v6/missions/{mission_id}/world")
    def mission_world(mission_id: str) -> dict:
        return _mission_call(missions.world_graph, _mission_call(mission_input.plain_id, mission_id))

    @app.get("/api/v6/missions/{mission_id}/decision")
    def mission_decision(mission_id: str) -> Optional[dict]:
        return _mission_call(missions.decision_view, _mission_call(mission_input.plain_id, mission_id))

    @app.get("/api/v6/specialists")
    def mission_specialists() -> dict:
        list_specialists = getattr(missions, "list_specialists", None)
        if list_specialists is None:
            raise HTTPException(status_code=503, detail="mission service does not yet expose specialist stats")
        return _mission_call(list_specialists)

    @app.post("/api/v6/verify_certificate")
    def mission_verify_certificate(body: MissionVerifyIn) -> dict:
        return _mission_call(missions.verify_certificate, _mission_call(mission_input.plain_id, body.mission_id),
                             body.certificate)

    @app.get("/api/v6/decision/sweep")
    def mission_sweep(param_x: str, param_y: str, fixed: str = "{}", n: int = Query(default=21, ge=2, le=101)) -> dict:
        fixed_values = _mission_call(json.loads, fixed)
        if not isinstance(fixed_values, dict):
            raise HTTPException(status_code=400, detail="fixed must be a JSON object")
        return _mission_call(missions.decision_sweep, param_x, param_y, fixed_values, n)

    # ------------------------------------------------------------------ v6 lifecycle, events, workflows
    @app.post("/api/v6/missions/{mission_id}/cancel", response_model=MissionView)
    def mission_cancel(mission_id: str, request: Request, body: MissionCancelIn = Body(default_factory=lambda: MissionCancelIn()),
                       x_csrf: Optional[str] = Header(default=None),
                       x_human_token: Optional[str] = Header(default=None)) -> MissionView:
        _, who = _human(request, x_csrf, x_human_token)
        return _mission_call(missions.cancel, _mission_call(mission_input.plain_id, mission_id), who, body.reason)

    @app.get("/api/v6/missions/{mission_id}/events")
    def mission_events(mission_id: str, after: int = Query(default=0, ge=0)) -> dict:
        mid = _mission_call(mission_input.plain_id, mission_id)
        return {"mission_id": mid, "events": _mission_call(missions.events, mid, after)}

    @app.get("/api/v6/missions/{mission_id}/events/stream")
    async def mission_event_stream(mission_id: str, request: Request, after: int = Query(default=0, ge=0),
                                   timeout_s: int = Query(default=300, ge=1, le=3600)):
        """Server-sent events: one `event: step` per recorded trace step (no fabricated progress, no model
        reasoning, no credentials), `: keepalive` comments, and `event: end` when the mission reaches a resting
        state or the timeout passes. Resume with ?after=<last seq> (or the Last-Event-ID header)."""
        import asyncio

        mid = _mission_call(mission_input.plain_id, mission_id)
        _mission_call(missions.get_view, mid)  # 404 before streaming
        last = request.headers.get("last-event-id")
        seq0 = int(last) if last and last.isdigit() else after

        async def gen():
            seq, waited, idle = seq0, 0.0, 0
            resting = {"done", "failed", "infeasible", "cancelled"}
            while waited < timeout_s:
                if await request.is_disconnected():
                    return
                evs = await asyncio.to_thread(missions.events, mid, seq)
                for ev in evs:
                    seq = ev["seq"]
                    yield f"id: {seq}\nevent: step\ndata: {json.dumps(ev, default=str)}\n\n"
                status = (await asyncio.to_thread(missions.get_view, mid)).status
                if status in resting and not evs:
                    yield f"event: end\ndata: {json.dumps({'mission_id': mid, 'status': status})}\n\n"
                    return
                idle = 0 if evs else idle + 1
                if idle and idle % 15 == 0:
                    yield ": keepalive\n\n"
                await asyncio.sleep(1.0)
                waited += 1.0
            yield f"event: end\ndata: {json.dumps({'mission_id': mid, 'reason': 'timeout'})}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/v6/workflows")
    def mission_workflows(objective: Optional[str] = None) -> dict:
        return _mission_call(missions.workflow_contracts, objective)

    @app.post("/api/v6/specialists/{name}/invoke")
    def specialist_invoke(name: str, body: SpecialistInvokeIn) -> dict:
        mid = _mission_call(mission_input.plain_id, body.mission_id) if body.mission_id else ""
        try:
            return _mission_call(missions.invoke_specialist, name, body.inputs, mid,
                                 _mission_call(mission_input.public_project, body.project_path))
        except KeyError as error:
            raise HTTPException(status_code=404, detail=f"unknown specialist {name}") from error

    @app.get("/api/v6/runtime")
    def runtime_status() -> dict:
        return missions.runtime_status()

    # ------------------------------------------------------------------ v6 interactive mathematics
    def _math(fn, session: Optional[str], *args, **kw):
        from pydantic_core import to_jsonable_python

        from cpath.v6 import scenario

        try:
            state = scenario.state(session)
            with _COMPUTE:
                return to_jsonable_python(fn(state, *args, **kw))
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    def _ids(levers: str) -> list[str]:
        return [x for x in (levers or "").split(",") if x]

    @app.get("/api/v6/math/schedule")
    def math_schedule(levers: str = "", session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.schedule, session, _ids(levers))

    @app.get("/api/v6/math/graph")
    def math_graph(milestone: Optional[str] = None, session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.graph, session, milestone)

    @app.get("/api/v6/math/propagate")
    def math_propagate(activity: str, delay_days: int = Query(ge=1, le=365), milestone: Optional[str] = None,
                       session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.propagate, session, activity, delay_days, milestone)

    @app.get("/api/v6/math/recovery")
    def math_recovery(milestone: Optional[str] = None, required_day: Optional[int] = Query(default=None, ge=0, le=2000),
                      budget_usd: Optional[float] = Query(default=None, ge=0, le=1e7),
                      session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.recovery, session, milestone, required_day, budget_usd)

    @app.get("/api/v6/math/frontier")
    def math_frontier(milestone: Optional[str] = None, required_day: Optional[int] = Query(default=None, ge=0, le=2000),
                      budget_usd: Optional[float] = Query(default=None, ge=0, le=1e7),
                      n_search: int = Query(default=2000, ge=200, le=20000), session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.frontier, session, milestone, required_day, budget_usd, n_search)

    @app.get("/api/v6/math/distribution")
    def math_distribution(levers: str = "", milestone: Optional[str] = None,
                          n_search: int = Query(default=2000, ge=200, le=20000), session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.distribution, session, _ids(levers), milestone, n_search)

    @app.get("/api/v6/math/decision")
    def math_decision(delay_cost_usd_per_day: float = Query(ge=0, le=1e6), day: Optional[int] = Query(default=None, ge=0, le=2000),
                      milestone: Optional[str] = None, budget_usd: Optional[float] = Query(default=None, ge=0, le=1e7),
                      session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.decision, session, delay_cost_usd_per_day, day, milestone, budget_usd)

    @app.get("/api/v6/math/voi")
    def math_voi(delay_cost_usd_per_day: float = Query(ge=0, le=1e6), day: Optional[int] = Query(default=None, ge=0, le=2000),
                 milestone: Optional[str] = None, session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.voi_ranking, session, delay_cost_usd_per_day, day, milestone)

    @app.get("/api/v6/math/verification")
    def math_verification(budget_usd: Optional[float] = Query(default=None, ge=0, le=1e7),
                          session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.verification, session, budget_usd)

    @app.get("/api/v6/math/counterfactuals")
    def math_counterfactuals(milestone: Optional[str] = None, levers: str = "", session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.counterfactuals, session, milestone, _ids(levers))

    @app.get("/api/v6/math/infeasibility")
    def math_infeasibility(milestone: Optional[str] = None, required_day: Optional[int] = Query(default=None, ge=0, le=2000),
                           p: Optional[float] = Query(default=None, ge=0.5, le=0.999),
                           budget_usd: Optional[float] = Query(default=None, ge=0, le=1e7),
                           session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        return _math(math_api.infeasibility, session, milestone, required_day, p, budget_usd)

    @app.get("/api/v6/math/sweep")
    def math_sweep(parameter: str, values: str, milestone: Optional[str] = None,
                   budget_usd: Optional[float] = Query(default=None, ge=0, le=1e7), session: Optional[str] = None) -> dict:
        from cpath.v6 import math_api
        try:
            vals = [float(v) for v in values.split(",") if v]
        except ValueError as error:
            raise HTTPException(status_code=422, detail="values must be comma-separated numbers") from error
        return _math(math_api.sweep, session, parameter, vals, milestone, budget_usd)

    @app.get("/api/v6/math/solver_stats")
    def math_solver_stats() -> dict:
        from cpath.v6 import math_api
        return math_api.solver_stats()

    # ------------------------------------------------------------------ v6 flagship scenario (Project Alpha)
    @app.get("/api/v6/scenario")
    def scenario_describe() -> dict:
        from cpath.v6 import scenario
        return scenario.describe()

    @app.post("/api/v6/scenario/sessions")
    def scenario_create() -> dict:
        from cpath.v6 import scenario
        return scenario.create()

    @app.get("/api/v6/scenario/sessions/{session_id}")
    def scenario_view(session_id: str) -> dict:
        from cpath.v6 import scenario
        try:
            return scenario.view(session_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.post("/api/v6/scenario/sessions/{session_id}/modify")
    def scenario_modify(session_id: str, body: ScenarioModifyIn) -> dict:
        from pydantic import ValidationError

        from cpath.v6 import scenario
        try:
            return scenario.modify(session_id, body.modifications)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except (ValueError, ValidationError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/api/v6/scenario/sessions/{session_id}/reset")
    def scenario_reset(session_id: str) -> dict:
        from cpath.v6 import scenario
        try:
            return scenario.reset(session_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    # ------------------------------------------------------------------ v6 research and architecture
    @app.get("/api/v6/research")
    def v6_research() -> dict:
        from cpath.v6 import research
        return research.research()

    @app.get("/api/v6/architecture")
    def v6_architecture() -> dict:
        from cpath.v6 import research
        return research.architecture()

    # ------------------------------------------------------------------ records
    @app.get("/api/benchmarks", response_model=BenchmarksOut)
    def benchmarks() -> dict:
        return records.benchmarks()

    @app.get("/api/limitations", response_model=LimitationsOut)
    def limitations() -> dict:
        return records.limitations()

    @app.post("/api/verify_certificate", response_model=VerifyOut)
    def verify_certificate_v1(body: VerifyIn) -> dict:
        """Read-only independent re-check (cpath.engine.checker.verify_any); job-aware when job_id is given."""
        from pydantic import ValidationError

        from cpath.schemas import Certificate

        try:
            Certificate.model_validate(body.certificate)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=f"not a certificate: {e.errors(include_url=False)}")
        out = _call(service.verify_certificate, body.certificate, body.job_id, body.project_path)
        return {**out, "commit": git_commit()}

    # ------------------------------------------------------------------ legacy routes (pre-v1)
    @app.get("/project")
    def project(project_path: str = Query(default="")) -> dict:
        return _call(service.load_state, project_path).model_dump()

    @app.get("/analyzers")
    def analyzers() -> dict:
        from cpath import registry

        registry.load_plugins()
        return {"analyzers": [{"name": a.name, "description": a.description, "needs": sorted(a.needs)}
                              for a in registry.ANALYZERS.values()]}

    @app.get("/envelopes/{analyzer}")
    def envelope(analyzer: str, project_path: str = Query(default="")) -> dict:
        from cpath import registry

        registry.load_plugins()
        an = registry.ANALYZERS.get(analyzer)
        if an is None:
            raise HTTPException(status_code=404, detail=f"no analyzer {analyzer!r}")
        state = _call(service.load_state, project_path)
        try:
            with _COMPUTE:
                return an.run(state).model_dump()
        except Exception as e:  # noqa: BLE001
            return Envelope(run_id="error", analyzer=analyzer, result={}, confidence=0.0, needs_human=True,
                            reason=f"{type(e).__name__}: {e}").model_dump()

    @app.post("/recompute")
    def post_recompute(body: RecomputeBody) -> dict:
        with _COMPUTE:
            return _call(recompute, body)

    @app.get("/jobs/{job_store}")
    def job_status(job_store: str) -> dict:
        return _call(service.job_status, job_store)

    @app.get("/jobs/{job_store}/actions")
    def job_actions(job_store: str) -> dict:
        return _call(service.list_actions, job_store)

    @app.get("/jobs/{job_store}/outbox")
    def job_outbox(job_store: str) -> dict:
        return _call(service.outbox, job_store)

    @app.get("/jobs/{job_store}/pending")
    def job_pending(job_store: str) -> dict:
        return _call(service.pending_approval, job_store)

    @app.post("/jobs/{job_store}/approve")
    def approve(job_store: str, body: ApproveBody, x_human_token: Optional[str] = Header(default=None)) -> dict:
        if app.state.mode == "replay":
            raise HTTPException(status_code=403, detail="replay mode cannot approve")
        if not x_human_token:
            raise HTTPException(status_code=401, detail="missing X-Human-Token: approvals come from a human only")
        if not human.check_token(x_human_token):
            raise HTTPException(status_code=403, detail="wrong human token")
        with _COMPUTE:
            out = _call(human.grant_approval, job_store, body.plan_hash, body.approved_by, "api",
                        action_id=body.action_id)
        if not out["approved"]:
            raise HTTPException(status_code=409, detail=out)
        return out

    # ------------------------------------------------------------------ the built UI
    if serve_ui is None:
        serve_ui = (WEB_DIST / "index.html").exists()
    if serve_ui:
        dist = WEB_DIST.resolve()

        @app.get("/{full_path:path}", include_in_schema=False)
        def ui(full_path: str):
            if full_path.startswith("api/") or full_path == "api":
                raise HTTPException(status_code=404, detail="no such API route")
            f = (dist / full_path).resolve()
            if full_path and dist in f.parents and f.is_file():
                return FileResponse(f)
            return FileResponse(dist / "index.html")  # single-page app: client-side routes

    return app


def serve(port: int = 8765, login_token: Optional[str] = None) -> int:
    """Run the live app on 127.0.0.1 (never 0.0.0.0)."""
    import uvicorn

    uvicorn.run(create_app(mode="live", login_token=login_token), host=HOST, port=port)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cpath.api")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="same as `python -m cpath.cli serve`")
    s.add_argument("--port", type=int, default=8765)
    r = sub.add_parser("record", help="record the replay fixtures the UI's offline mode reads")
    r.add_argument("--out", default="web/public/replay")
    args = ap.parse_args(argv)
    if args.cmd == "record":
        from cpath.runtime.recorder import record

        index = record(Path(args.out))
        print(f"recorded {len(index['entries'])} responses to {args.out} (commit {index['meta']['commit']})")
        return 0
    from cpath import cli

    return cli.main(["serve", "--port", str(getattr(args, "port", 8765))])


if __name__ == "__main__":
    raise SystemExit(main())
