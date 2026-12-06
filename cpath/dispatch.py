"""Track 01 front door: any job text -> typed JobProgram -> right engine -> every constraint checked -> one Envelope.

compile -> typecheck -> dispatch by objective -> run the registered checker for EVERY primitive -> accept only if all pass.
Unknown jobs, unknown primitives, failed checks and unsupported objectives return needs_human with the reason:
never a guess, never a crash. New objectives (V1 risk, V2 ask) plug in by adding a line to ROUTES.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from cpath import registry
from cpath.project import new_run_id
from cpath.schemas import Envelope, JobProgram, ProjectState, Verdict


def _diagnose(state: ProjectState, program: JobProgram, **_) -> Envelope:
    return registry.ANALYZERS["diagnose"].run(state, program)


def _recover(state: ProjectState, program: JobProgram, **_) -> Envelope:
    return registry.ANALYZERS["recover"].run(state, program)


def _chase(state: ProjectState, program: JobProgram, events=None, store_dir=None, **_) -> Envelope:
    from cpath.runtime import jobs
    from cpath.specialists.conductor import scoped_state

    # a chase with Scope.packages only chases those packages
    return jobs.run_job(scoped_state(state, program), program, events or [], store_dir=store_dir)


def _analyzer(name: str) -> Callable[..., Envelope]:
    """Route to a plug-in analyzer; if it is not installed the job is handed to a human (never guessed)."""
    def run(state: ProjectState, program: JobProgram, **_) -> Envelope:
        an = registry.ANALYZERS.get(name)
        if an is None:
            raise LookupError(f"analyzer {name!r} is not installed")
        return an.run(state, program)
    return run


# objective -> engine. New objectives plug in here.
ROUTES: dict[str, Callable[..., Envelope]] = {
    "diagnose_only": _diagnose,
    "min_cost": _recover,
    "chase": _chase,
    "max_p_on_time": _analyzer("risk"),       # V1: cheapest plan meeting a modeled reliability target
    "min_expected_loss": _analyzer("risk"),   # V1: minimise spend + expected delay cost
    "rank_risks": _analyzer("ask"),           # V2: act / ask / reserve / wait, ranked questions
    "select_quote": _analyzer("procurement"),        # cheapest compliant quote that keeps the date
    "coordinate_windows": _analyzer("logistics"),    # delivery / install windows, shared crane
    "monitor": _analyzer("monitor"),                 # typed triggers over an approved plan
    "composite": _analyzer("conductor"),             # several jobs in one sentence -> sub-jobs
}


def _needs_human(reason: str, program: Optional[JobProgram] = None, checks: Optional[list[Verdict]] = None) -> Envelope:
    return Envelope(run_id=new_run_id(), analyzer="dispatch", confidence=0.0, needs_human=True, reason=reason,
                    result={"program": program.model_dump() if program else None}, checks=checks or [])


def check_all(program: JobProgram, state: ProjectState, result: dict) -> list[Verdict]:
    """Run the independent checker of every primitive. A primitive without a checker is a failed check."""
    verdicts = []
    for prim in program.constraints:
        fn = registry.CHECKERS.get(prim.type)
        if fn is None:
            verdicts.append(Verdict(check=f"primitive:{prim.type}", passed=False,
                                    detail="no checker registered for this constraint type; cannot confirm it is met"))
        else:
            verdicts.append(fn(prim, state, result))
    return verdicts


def do_job(text: str, state: ProjectState, events: Optional[list] = None,
           store_dir: Optional[str | Path] = None) -> Envelope:
    registry.load_plugins()
    from cpath.ir.compile import NeedsHuman, compile as ir_compile, typecheck

    try:
        program = ir_compile(text, state)
    except NeedsHuman as e:
        return _needs_human(f"could not compile the job: {e}")
    errors = typecheck(program, state)
    known = {m.id for m in state.milestones}
    for prim in program.constraints:
        ms = getattr(prim, "milestone", None)
        if ms is not None and ms not in known and not str(ms).endswith("-ORDER"):  # <PKG>-ORDER: typechecked
            errors.append(f"this project has no milestone {ms!r} (known: {', '.join(sorted(known))})")
    if errors:
        return _needs_human("job does not fit this project: " + "; ".join(errors), program)
    route = ROUTES.get(program.objective)
    if route is None:
        return _needs_human(f"objective {program.objective!r} is not supported yet", program)
    try:
        env = route(state, program, events=events, store_dir=store_dir)
    except Exception as e:  # an engine failure is handed to a human, never shown as an answer
        return _needs_human(f"engine error while running {program.objective!r}: {type(e).__name__}: {e}", program)
    verdicts = check_all(program, state, {**env.result, "program": program.model_dump()})
    env.checks = list(env.checks) + verdicts
    env.result = {**env.result, "program": program.model_dump()}
    failed = [v for v in verdicts if not v.passed]
    if failed and not env.needs_human:
        env.needs_human = True
        env.reason = "constraint check failed: " + "; ".join(f"{v.check}: {v.detail}" for v in failed)
    return env
