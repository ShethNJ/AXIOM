"""Local HTTP API for the web UI and judge mode (FastAPI). Binds 127.0.0.1 only.

    python -m cpath.api [--port 8765]

Read endpoints (never return the human token):
    GET  /project?project_path=            the ProjectState (synthetic demo project by default)
    GET  /analyzers                        registered analyzers
    GET  /envelopes/{analyzer}?project_path=   that analyzer's Envelope on the project
    GET  /jobs/{job_store}                 job status        GET /jobs/{job_store}/actions   action log
    GET  /jobs/{job_store}/outbox          outbox rows + simulated mailbox
    GET  /jobs/{job_store}/pending         what a human must review before approving
Judge mode:
    POST /recompute   overrides (deadline day, reliability target, levers on/off, price overrides, delay cost)
                      applied to a DEEP COPY of the project; analyzers re-run on the copy. Files are never written.
Human channel:
    POST /jobs/{job_store}/approve   requires header X-Human-Token == the local token in var/human_token
                                     (cpath.runtime.human). The MCP server has no equivalent.
"""
from __future__ import annotations

import argparse
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from cpath.runtime import human, service
from cpath.schemas import DelayCost, Deadline, Envelope, JobProgram, Probability, ProjectState

HOST = "127.0.0.1"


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


def _call(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except service.ServiceError as e:
        raise HTTPException(status_code=404 if "no job" in str(e) else 400, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=f"not found: {e.filename}") from e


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


def create_app() -> FastAPI:
    app = FastAPI(title="CriticalPath local API", version="0.2.0",
                  description="Local only (127.0.0.1). Approvals require the local human token.")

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
            return an.run(state).model_dump()
        except Exception as e:  # noqa: BLE001
            return Envelope(run_id="error", analyzer=analyzer, result={}, confidence=0.0, needs_human=True,
                            reason=f"{type(e).__name__}: {e}").model_dump()

    @app.post("/recompute")
    def post_recompute(body: RecomputeBody) -> dict:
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
        if not x_human_token:
            raise HTTPException(status_code=401, detail="missing X-Human-Token: approvals come from a human only")
        if not human.check_token(x_human_token):
            raise HTTPException(status_code=403, detail="wrong human token")
        out = _call(human.grant_approval, job_store, body.plan_hash, body.approved_by, "api",
                    action_id=body.action_id)
        if not out["approved"]:
            raise HTTPException(status_code=409, detail=out)
        return out

    return app


def main(argv: Optional[list[str]] = None) -> int:
    import uvicorn

    ap = argparse.ArgumentParser(prog="python -m cpath.api")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args(argv)
    human.ensure_token()
    print(f"CriticalPath API on http://{HOST}:{args.port} (local only). Human token file: {human.token_path()}")
    uvicorn.run(create_app(), host=HOST, port=args.port)  # never 0.0.0.0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
