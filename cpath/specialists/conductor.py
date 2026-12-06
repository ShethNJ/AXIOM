"""Conductor (objective composite): runs a composite JobProgram's sub-jobs in order through the same route +
check-every-primitive path as the front door, and merges the results.

    run_program(state, program, events=None, store_dir=None) -> Envelope
        Any objective (the dispatch ROUTES plus the specialist objectives select_quote / coordinate_windows /
        monitor / composite), then the independent checker of EVERY primitive; a primitive without a checker or a
        failed check hands the job to a human.

Conditional sub-jobs: a sub-job (other than a monitor job) that carries Trigger primitives runs only when all
its triggers fire on the current state ("chase the vendor if the submittal slips"); otherwise it is reported as
"armed" with the trigger evaluations (and its triggers are still checked). A sub-job scoped to packages
(Scope.packages) sees only those packages' submittals (e.g. chase only the switchgear vendor).
"""
from __future__ import annotations

from typing import Optional

from cpath import registry
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Envelope, JobProgram, ProjectState, Scope, Trigger, Verdict
from cpath.specialists.common import digest, needs_human, norm_package

SPECIALIST_ROUTES = {"select_quote": "procurement", "coordinate_windows": "logistics", "monitor": "monitor",
                     "composite": "conductor"}


def _route(objective: str):
    from cpath import dispatch

    r = dispatch.ROUTES.get(objective)
    if r is not None:
        return r
    name = SPECIALIST_ROUTES.get(objective)
    if name is None:
        return None

    def run(state, program, **_):
        an = registry.ANALYZERS.get(name)
        if an is None:
            raise LookupError(f"analyzer {name!r} is not installed")
        return an.run(state, program)
    return run


def _scoped(state: ProjectState, program: JobProgram) -> ProjectState:
    pk = [norm_package(p) for s in program.constraints if isinstance(s, Scope) for p in s.packages]
    if not pk or program.objective != "chase":
        return state
    new = state.model_copy(deep=True)
    new.submittals = [s for s in new.submittals
                      if any(norm_package(s.package).endswith(k) or k.endswith(norm_package(s.package)) for k in pk)]
    return new


def scoped_state(state: ProjectState, program: JobProgram) -> ProjectState:
    """For dispatch: the state a chase job with Scope.packages should see (only those packages' submittals)."""
    return _scoped(state, program)


def problems(program: JobProgram, state: ProjectState) -> list[str]:
    from cpath.ir.compile import typecheck

    errs = typecheck(program, state)
    known = {m.id for m in state.milestones}
    for prim in program.constraints:
        ms = getattr(prim, "milestone", None)
        if ms is not None and ms not in known and not ms.endswith("-ORDER"):
            errs.append(f"this project has no milestone {ms!r} (known: {', '.join(sorted(known))})")
    return errs


def run_program(state: ProjectState, program: JobProgram, events: Optional[list] = None,
                store_dir=None, extra_result: Optional[dict] = None) -> Envelope:
    from cpath.dispatch import check_all

    registry.load_plugins()
    errs = problems(program, state)
    if errs:
        return needs_human("dispatch", "job does not fit this project: " + "; ".join(errs),
                           {"program": program.model_dump()})
    route = _route(program.objective)
    if route is None:
        return needs_human("dispatch", f"objective {program.objective!r} is not supported",
                           {"program": program.model_dump()})
    st = _scoped(state, program)
    try:
        env = route(st, program, events=events, store_dir=store_dir)
    except Exception as e:  # noqa: BLE001 - an engine failure is handed to a human
        return needs_human("dispatch", f"engine error while running {program.objective!r}: {type(e).__name__}: {e}",
                           {"program": program.model_dump()})
    if extra_result:
        env.result = {**env.result, **extra_result}
    verdicts = check_all(program, st, env.result)
    env.checks = list(env.checks) + verdicts
    env.result = {**env.result, "program": program.model_dump()}
    failed = [v for v in verdicts if not v.passed]
    if failed and not env.needs_human:
        env.needs_human = True
        env.reason = "constraint check failed: " + "; ".join(f"{v.check}: {v.detail}" for v in failed)
    return env


def _armed(state: ProjectState, sub: JobProgram) -> Optional[dict]:
    """None if the sub-job should run now; else the trigger evaluations that keep it waiting."""
    trigs = [p for p in sub.constraints if isinstance(p, Trigger)]
    if not trigs or sub.objective == "monitor":
        return None
    from cpath.ir.evaluate import evaluate_on_state

    rows, cache = [], {}
    for t in trigs:
        r = evaluate_on_state(t, state, cache).as_dict()
        r["note"] = ""
        rows.append(r)
    if all(r["status"] == "fired" for r in rows):
        return {"triggers": rows, "run": True}
    return {"triggers": rows, "run": False}


class Conductor:
    name = "conductor"
    description = ("Run a composite job: each sub-job (quote selection, recovery, chasing, window coordination, "
                   "monitoring) is routed to its engine or specialist and every constraint is checked independently.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None, events=None, store_dir=None) -> Envelope:
        import time

        t0 = time.perf_counter()
        if job is None or not job.sub_jobs:
            return needs_human(self.name, "composite job without sub-jobs")
        subs, checks, calls, srcs = [], [], [], {}
        reasons = []
        for i, sub in enumerate(job.sub_jobs):
            gate = _armed(state, sub)
            if gate is not None and gate["run"] is False:
                unknown = [r for r in gate["triggers"] if r["status"] == "unknown"]
                rec = {"index": i, "objective": sub.objective, "status": "armed", "result": {"triggers": gate["triggers"]},
                       "needs_human": bool(unknown), "reason": (unknown[0]["detail"] if unknown else
                                                                 "waiting: trigger has not fired")}
                from cpath.dispatch import check_all

                vs = [v for v, p in zip(check_all(sub, state, rec["result"]), sub.constraints) if isinstance(p, Trigger)]
                for v in vs:
                    v.check = f"sub{i + 1}:{v.check}"
                checks += vs
                if unknown:
                    reasons.append(f"sub-job {i + 1}: {unknown[0]['detail']}")
                subs.append(rec)
                continue
            env = run_program(state, sub, events=events, store_dir=store_dir,
                              extra_result={"triggers": gate["triggers"]} if gate is not None else None)
            for v in env.checks:
                checks.append(Verdict(check=f"sub{i + 1}:{v.check}", passed=v.passed, detail=v.detail))
            calls += env.specialist_calls
            for s in env.sources:
                srcs[(s.doc_id, s.start, s.end)] = s
            if env.needs_human:
                reasons.append(f"sub-job {i + 1} ({sub.objective}): {env.reason}")
            subs.append({"index": i, "objective": sub.objective, "analyzer": env.analyzer,
                         "status": "needs_human" if env.needs_human else "done", "result": env.result,
                         "needs_human": env.needs_human, "reason": env.reason})
        result = {"sub_results": subs, "n_sub_jobs": len(job.sub_jobs),
                  "all_done": all(s["status"] in ("done", "armed") and not s["needs_human"] for s in subs)}
        failed = [v for v in checks if not v.passed]
        env = Envelope(run_id=new_run_id(), analyzer=self.name, result=result, checks=checks,
                       sources=list(srcs.values()), needs_human=bool(reasons or failed),
                       reason="; ".join(reasons) if reasons else (
                           ("constraint check failed: " + "; ".join(v.detail for v in failed)) if failed else None),
                       specialist_calls=calls)
        env.specialist_calls.append({"specialist": self.name, "input_hash": digest(job.model_dump(mode="json")),
                                     "output_hash": digest(result), "latency_ms": int((time.perf_counter() - t0) * 1000),
                                     "model": "none"})
        return env


register_analyzer(Conductor())
