"""End-to-end demo on Project Alpha (synthetic): diagnose -> recover -> Kaya's chase job -> Decision Card.

    python -m cpath.demo                      # writes out/decision_card.html, prints a summary
    python -m cpath.demo --verify             # also asserts every DEMO_SPEC number, incl. the ones on screen
    python -m cpath.demo --crash-at 5         # kill the job after step 5, restart it: no duplicate email
    python -m cpath.demo --store DIR          # keep the job's event log / outbox in DIR (default: fresh temp dir)
    python -m cpath.demo --scene days [--crash-at K]   # scene 5: a vendor email makes the approval stale

No model is called on this path. If a module from another worker is missing, the demo still renders the card
with that panel marked unavailable; --verify then FAILS and names what is missing.
"""
from __future__ import annotations

import argparse
import importlib
import pkgutil
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from cpath.project import DEMO_PROJECT, ROOT, load_project, quote_ok
from cpath.schemas import Envelope, Event, ProjectState, SourceRef

JOB_TEXT = "Chase every submittal more than a week late"
APPROVER = "Procurement manager (simulated human, scripted demo)"
DEFAULT_OUT = ROOT / "out" / "decision_card.html"
FOCUS = "ENERGIZE-H2"
SCENE_SUBMITTAL = "SUB-SWGR-CS"
SCENES = ("chase", "days")

# ----------------------------------------------------------------------------- DEMO_SPEC expected numbers
EXPECTED = {
    "earliest_day": 102,
    "slip_days": 7,
    "required_day": 95,
    "certificate_total": -7,
    "floats": {"SUB-SWGR-SD-REV": -7, "SUB-SWGR-CS-REV": -4, "SUB-XFMR-REV": 3,
               "UPS-FAB": 30, "UPS-SHIP": 30, "UPS-INST": 30},
    "gains": {"L-UPS-AIR": (0, True), "L-SWGR-OT": (5, False), "L-SWGR-AIR": (9, False),
              "L-SWGR-CREW": (3, False), "L-SD-FAST": (3, False), "L-CS-FAST": (0, True)},
    "plan": (sorted(["L-SD-FAST", "L-CS-FAST", "L-SWGR-CREW"]), 13000.0, 95),
    "chased": sorted(["SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR", "SUB-BUSWAY", "SUB-TRAY", "SUB-LIGHT", "SUB-FA"]),
    "at_risk": sorted(["SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR"]),
    "skipped_must_include": ["SUB-BMS", "SUB-GEN"],
}


@dataclass
class DemoRun:
    state: Optional[ProjectState] = None
    envelopes: dict[str, Envelope] = field(default_factory=dict)
    missing: dict[str, str] = field(default_factory=dict)  # what is unavailable -> why
    store_dir: Optional[Path] = None
    mailbox: list[dict] = field(default_factory=list)
    crash_note: str = ""
    timings_ms: dict[str, int] = field(default_factory=dict)
    html: str = ""
    scene: str = "chase"
    chase: Any = None  # ChaseRun


def _err(e: BaseException) -> str:
    return f"{type(e).__name__}: {e}"


def _load_plugins(run: DemoRun) -> None:
    from cpath import registry

    try:
        registry.load_plugins()
        return
    except Exception as e:  # noqa: BLE001  one broken plugin must not hide the others
        run.missing["plugins"] = _err(e)
    for pkg_name in registry.PLUGIN_PACKAGES:
        try:
            pkg = importlib.import_module(pkg_name)
        except Exception:  # noqa: BLE001
            continue
        for mod in pkgutil.iter_modules(pkg.__path__):
            try:
                importlib.import_module(f"{pkg_name}.{mod.name}")
            except Exception as e:  # noqa: BLE001
                run.missing[f"{pkg_name}.{mod.name}"] = _err(e)


def _timed(run: DemoRun, name: str, fn):
    t = time.perf_counter()
    try:
        return fn()
    finally:
        run.timings_ms[name] = int((time.perf_counter() - t) * 1000)


def _run_analyzer(run: DemoRun, name: str) -> None:
    from cpath import registry

    an = registry.ANALYZERS.get(name)
    if an is None:
        run.missing[f"analyzer '{name}'"] = "not registered (cpath/analyzers/" + name + ".py missing or failed to import)"
        return
    try:
        run.envelopes[name] = _timed(run, name, lambda: an.run(run.state))
    except Exception as e:  # noqa: BLE001
        run.missing[f"analyzer '{name}'"] = _err(e)


def _load_chase(run: DemoRun):
    """(jobs module, compiled program) or None, recording what is missing."""
    try:
        from cpath.ir.compile import compile as compile_job
    except Exception as e:  # noqa: BLE001
        run.missing["cpath.ir.compile"] = _err(e)
        return None
    try:
        from cpath.runtime import jobs
    except Exception as e:  # noqa: BLE001
        run.missing["cpath.runtime.jobs"] = _err(e)
        return None
    try:
        program = compile_job(JOB_TEXT)
    except Exception as e:  # noqa: BLE001
        run.missing["job compiler"] = _err(e)
        return None
    if getattr(program, "objective", None) != "chase":
        run.missing["job compiler"] = f"compiled objective {getattr(program, 'objective', None)!r}, expected 'chase'"
        return None
    return jobs, program


def scene_email(state: ProjectState) -> dict:
    """Scripted, synthetic vendor email for the "days, not minutes" scene (labelled as such everywhere)."""
    sub = next(s for s in state.submittals if s.id == SCENE_SUBMITTAL)
    return {"doc_id": "D-SCENE-CS-REPLY", "kind": "email", "sender": sub.vendor_email, "sent_day": state.today,
            "subject": f"Re: overdue submittal {sub.id}: {sub.title}",
            "text": (f"Re {sub.id}: our engineer is finalising the {sub.title.lower()}; "
                     "we will submit it by 11 December 2026. (scripted synthetic demo email)")}


def _short(h: str) -> str:
    return (h or "?")[:10]


def _describe(a: dict) -> str:
    k, d = a.get("kind", ""), a.get("detail") or {}
    if k == "job_created":
        return f"job created: \"{d.get('raw_text', '')}\""
    if k == "init":
        return f"init: copied the submittal log ({d.get('submittals')} submittals, today = day {d.get('today')})"
    if k == "assess_risk":
        return (f"assess_risk: total float for {d.get('activities')} activities from the diagnose analyzer"
                + (f" (error: {d['error']})" if d.get("error") else ""))
    if k == "plan":
        inv = d.get("invalidated_approvals") or []
        line = (f"plan: {len(d.get('chases') or [])} chase emails drafted, plan hash {_short(d.get('plan_hash'))}"
                f" ({d.get('why')})")
        if inv:
            line += "; STALE approval(s) invalidated: " + ", ".join(f"{x[0]} for {_short(x[1])}" for x in inv)
        return line
    if k == "ingest_event":
        if d.get("kind") == "approval_given":
            return f"event {d.get('seq')} approval_given ({d.get('action_id')}): {d.get('approval')}"
        if d.get("kind") in ("email_received", "submittal_reply"):
            return (f"event {d.get('seq')} {d.get('kind')} about {', '.join(d.get('submittals') or [])}"
                    + (": the plan must change" if d.get("replans") else ""))
        return f"event {d.get('seq')} {d.get('kind')}"
    if k == "send_intent":
        return (f"send_intent {d.get('action_id')} -> {d.get('to')} (approved by {d.get('approved_by')}, "
                f"hash {_short(d.get('plan_hash'))})")
    if k == "send_delivered":
        return f"delivered {d.get('action_id')}: {d.get('outcome')}"
    if k == "send_failed":
        return f"send FAILED {d.get('action_id')}: {d.get('error')} (will retry)"
    if k == "send_cancelled":
        return f"cancelled stale intent {d.get('action_id')}"
    if k == "report":
        return f"report: status {d.get('status')}, emails sent {d.get('contacts_made')}, at risk {d.get('at_risk_count')}"
    return f"{k} {d}"


_FLOATS: dict[int, tuple] = {}


def _floats_memo(jobs):
    """The runtime's own diagnose_floats (diagnose analyzer), computed once per project state per process."""
    def fn(state: ProjectState) -> dict:
        hit = _FLOATS.get(id(state))
        if hit is None or hit[0] is not state:  # keep a reference so the id cannot be reused
            hit = _FLOATS[id(state)] = (state, jobs.diagnose_floats(state))
        return hit[1]
    return fn


@dataclass
class ChaseRun:
    env: Optional[Envelope] = None
    store_dir: Optional[Path] = None
    first_hash: str = ""  # the hash the approver approved first
    final_hash: str = ""
    crash_note: str = ""
    crashed_at: Optional[int] = None
    steps: int = 0
    mailbox: list = field(default_factory=list)
    actions: list = field(default_factory=list)


def drive_chase(state: ProjectState, jobs, program, store_dir: Path, scene: str = "chase",
                crash_at: Optional[int] = None, echo: bool = False) -> ChaseRun:
    """Script the chase job through its events, as a human and the outside world would deliver them.

    chase: run -> waiting approval -> approval_given(H1) -> sends.
    days : run -> waiting approval -> approval_given(H1) + (before anything is sent) a vendor email that changes
           the plan -> H1 approval invalidated, nothing sent -> approval_given(H2) -> sends.
    crash_at=K kills the process after step K once (step numbers persist across runs) and restarts it.
    """
    cr = ChaseRun(store_dir=store_dir)
    crash = {"at": crash_at}
    kw = {"floats_fn": _floats_memo(jobs)}
    seen = {"n": 0, "killed": False}

    def say(msg: str) -> None:
        if echo:
            print(msg)

    def flush() -> None:
        acts = jobs.action_log(store_dir)
        for a in acts[seen["n"]:]:
            nxt = int((a.get("detail") or {}).get("resumed_at_step", 0)) + 1
            if a.get("kind") == "restart" and seen["killed"]:
                seen["killed"] = False
                say(f"    resumed at step {nxt} from the saved job state")
            elif a.get("kind") == "restart":
                say(f"    (job woken by new events; continues at step {nxt})")
            elif a.get("kind") in ("job_created", "report"):
                say(f"    {_describe(a)}")
            else:
                say(f"    step {a.get('step')}: {_describe(a)}")
        seen["n"] = len(acts)

    def go(events: list[Event], title: str) -> Envelope:
        say(f"\n  == {title}")
        if crash["at"] is not None:  # keep it armed until it fires
            try:
                env = jobs.run_job(state, program, events, store_dir=store_dir, crash_after_step=crash["at"], **kw)
                flush()
                return env
            except jobs.CrashForTest as e:
                flush()
                cr.crashed_at, crash["at"] = crash["at"], None
                seen["killed"] = True
                cr.crash_note = f"{e}; restarted from the saved job state"
                say(f"    KILLED at step {cr.crashed_at} (simulated process kill)")
                say("    restarting from saved state ...")
        env = jobs.run_job(state, program, events, store_dir=store_dir, **kw)
        flush()
        return env

    def current_hash(env: Envelope) -> str:
        js = jobs.Store(store_dir).load_state()  # the hash comes from the job's own waiting state
        return js.plan_hash if js is not None and js.plan_hash else env.result.get("plan_hash", "")

    env = go([], f"run \"{program.raw_text}\" (store {store_dir})")
    cr.first_hash = current_hash(env)
    say(f"  -> waiting for approval of plan {_short(cr.first_hash)}: {len(env.result.get('awaiting_approval') or [])} "
        f"emails drafted, none sent")
    events = [Event(seq=1, day=state.today, kind="approval_given",
                    payload={"action_id": "*", "plan_hash": cr.first_hash, "approved_by": APPROVER,
                             "channel": "cli:simulated", "simulated_human": True})]
    if scene == "days":
        events.append(Event(seq=2, day=state.today, kind="email_received",
                            payload={"document": scene_email(state), "submittal_id": SCENE_SUBMITTAL}))
        env = go(events, f"{APPROVER} approves plan {_short(cr.first_hash)}; before anything is sent, "
                         f"{SCENE_SUBMITTAL}'s vendor emails (scripted synthetic email)")
        h2 = current_hash(env)
        say(f"  -> plan changed {_short(cr.first_hash)} -> {_short(h2)}; "
            f"{len(env.result.get('invalidated_approvals') or [])} approval(s) invalidated; "
            f"emails sent so far: {env.result.get('contacts_made')}")
        events.append(Event(seq=3, day=state.today, kind="approval_given",
                            payload={"action_id": "*", "plan_hash": h2, "approved_by": APPROVER,
                                     "channel": "cli:simulated", "simulated_human": True}))
        env = go(events, f"{APPROVER} approves the NEW plan {_short(h2)}")
    else:
        env = go(events, f"{APPROVER} approves plan {_short(cr.first_hash)}")
    if crash["at"] is not None:
        js = jobs.Store(store_dir).load_state()
        cr.crash_note = f"--crash-at {crash['at']} never fired: the job finished after {js.step if js else '?'} steps"
        say(f"    ({cr.crash_note})")
    js = jobs.Store(store_dir).load_state()
    cr.steps = js.step if js else 0
    cr.final_hash = current_hash(env)
    cr.env = env
    cr.mailbox = jobs.mailbox(store_dir)
    cr.actions = jobs.action_log(store_dir)
    keys = [m.get("key") for m in cr.mailbox]
    say(f"\n  outbox: {len(keys)} messages, {len(keys) - len(set(keys))} duplicates")
    return cr


def _run_chase(run: DemoRun, store: Optional[str], crash_at: Optional[int], scene: str, echo: bool) -> None:
    loaded = _load_chase(run)
    if loaded is None:
        return
    jobs, program = loaded
    run.store_dir = Path(store) if store else Path(tempfile.mkdtemp(prefix="cpath-demo-"))
    try:
        t = time.perf_counter()
        cr = drive_chase(run.state, jobs, program, run.store_dir, scene=scene, crash_at=crash_at, echo=echo)
        run.timings_ms["job:chase"] = int((time.perf_counter() - t) * 1000)
        run.chase = cr
        run.crash_note = cr.crash_note
        run.mailbox = cr.mailbox
        cr.env.result["outbox_count"] = len(cr.mailbox)
        cr.env.result["actions_logged"] = len(cr.actions)
        run.envelopes["job:chase"] = cr.env
    except Exception as e:  # noqa: BLE001
        run.missing["chase job"] = _err(e)
        traceback.print_exc(limit=3)


def scene_days_checks(state: ProjectState, jobs, program, cr: ChaseRun, label: str) -> list[tuple[bool, str]]:
    """The 'days, not minutes' guarantees for one scripted run."""
    res = cr.env.result if cr.env else {}
    inval = res.get("invalidated_approvals") or []
    sends = [a for a in cr.actions if a.get("kind") == "send_intent"]
    keys = [m.get("key") for m in cr.mailbox]
    cs_body = next((m.get("body", "") for m in cr.mailbox if m.get("action_id") == f"chase:{SCENE_SUBMITTAL}"), "")
    return [
        (cr.first_hash != cr.final_hash and any(x.get("plan_hash") == cr.first_hash for x in inval),
         f"{label}: approval for {_short(cr.first_hash)} invalidated ({len(inval)}) after the plan changed"),
        (bool(sends) and all((a.get("detail") or {}).get("plan_hash") == cr.final_hash for a in sends),
         f"{label}: stale approval never executed ({len(sends)} sends, all under {_short(cr.final_hash)})"),
        ("11 December 2026" in cs_body, f"{label}: the {SCENE_SUBMITTAL} email sent reflects the vendor's reply"),
        (len(keys) == 7 and len(set(keys)) == 7, f"{label}: outbox {len(keys)} messages, {len(keys) - len(set(keys))} duplicates"),
    ]


def sweep_days_scene(state: ProjectState, jobs, program) -> list[tuple[bool, str]]:
    """Run the days scene uncrashed, then kill it after every step 1..N and check each restart."""
    base = drive_chase(state, jobs, program, Path(tempfile.mkdtemp(prefix="cpath-scene-")), scene="days")
    out = scene_days_checks(state, jobs, program, base, "scene days")
    bad = []
    for k in range(1, base.steps + 1):
        cr = drive_chase(state, jobs, program, Path(tempfile.mkdtemp(prefix="cpath-scene-")), scene="days",
                         crash_at=k)
        fails = [msg for ok, msg in scene_days_checks(state, jobs, program, cr, f"kill@{k}") if not ok]
        if cr.crashed_at != k:
            fails.append(f"kill@{k}: crash did not fire")
        bad.extend(fails)
    out.append((not bad and base.steps > 0,
                f"scene days: killed after every step 1..{base.steps}, each restart: approval invalidated, "
                f"stale approval never executed, 7 messages, 0 duplicates" + (f" (FAILED: {bad[:3]})" if bad else "")))
    return out


def run_demo(store: Optional[str] = None, crash_at: Optional[int] = None,
             project: Path = DEMO_PROJECT, scene: str = "chase", echo: bool = False) -> DemoRun:
    run = DemoRun(scene=scene)
    try:
        run.state = load_project(project)
    except Exception as e:  # noqa: BLE001
        run.missing["demo project"] = f"{project}: {_err(e)}"
        return run
    _load_plugins(run)
    _run_analyzer(run, "diagnose")
    _run_analyzer(run, "recover")
    try:  # every other plug-in analyzer whose data the project has (risk, ask, ...) runs too
        from cpath import registry

        for an in sorted(registry.applicable_analyzers(run.state), key=lambda a: a.name):
            if an.name not in run.envelopes:
                _run_analyzer(run, an.name)
    except Exception as e:  # noqa: BLE001
        run.missing["plug-in analyzers"] = _err(e)
    _run_chase(run, store, crash_at, scene, echo)
    try:
        from cpath.ui.render import render_page

        notes = [f"Timings: " + ", ".join(f"{k} {v} ms" for k, v in run.timings_ms.items())]
        if run.crash_note:
            notes.append(f"Restart test: {run.crash_note}.")
        if run.store_dir:
            notes.append(f"Job event log and outbox: {run.store_dir}")
        run.html = render_page(run.envelopes, run.state, {"unavailable": run.missing, "notes": notes})
    except Exception as e:  # noqa: BLE001
        run.missing["cpath.ui.render"] = _err(e)
    return run


# ----------------------------------------------------------------------------- verification


def _walk_sources(obj: Any):
    if isinstance(obj, dict):
        if {"doc_id", "start", "end", "quote"} <= set(obj):
            yield obj
        for v in obj.values():
            yield from _walk_sources(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_sources(v)


def verify(run: DemoRun) -> list[tuple[bool, str]]:
    out: list[tuple[bool, str]] = []

    def rule(ok: bool, msg: str) -> None:
        out.append((bool(ok), msg))

    for what, why in run.missing.items():
        rule(False, f"available: {what} ({why})")
    if run.state is None:
        return out
    st = run.state
    d = run.envelopes.get("diagnose")
    r = run.envelopes.get("recover")
    j = run.envelopes.get("job:chase")

    # --- diagnose
    if d is None:
        rule(False, "diagnose envelope present")
    else:
        m = next((x for x in d.result.get("milestones", []) if x.get("milestone_id") == FOCUS), None)
        rule(m is not None, f"diagnose reports milestone {FOCUS}")
        if m:
            rule(m["earliest_day"] == EXPECTED["earliest_day"], f"earliest finish {m['earliest_day']} == 102")
            rule(m["slip_days"] == EXPECTED["slip_days"], f"Δ* {m['slip_days']} == 7")
            rule(m["required_day"] == EXPECTED["required_day"], f"required day {m['required_day']} == 95")
            cert = m.get("certificate") or {}
            rule(cert.get("total") == EXPECTED["certificate_total"], f"certificate total {cert.get('total')} == -7")
            try:
                from cpath.engine.checker import verify_certificate
                from cpath.schemas import Certificate

                v = verify_certificate(Certificate.model_validate(cert), st)
                rule(v.passed, f"certificate re-verified by independent checker ({v.detail})")
            except Exception as e:  # noqa: BLE001
                rule(False, f"independent checker available ({_err(e)})")
        rows = {x["activity_id"]: x["total_float"] for x in d.result.get("schedule", [])}
        for a, f in EXPECTED["floats"].items():
            rule(rows.get(a) == f, f"float {a} {rows.get(a)} == {f:+d}")
        try:
            from cpath.engine.checker import total_float

            indep = total_float(st)
            rule(all(indep.get(a) == f for a, f in EXPECTED["floats"].items()),
                 "floats re-derived by the independent checker")
        except Exception as e:  # noqa: BLE001
            rule(False, f"independent float check available ({_err(e)})")

    # --- recover
    if r is None:
        rule(False, "recover envelope present")
    else:
        eff = {e["lever_id"]: e for e in r.result.get("effects", [])}
        for lid, (gain, zero) in EXPECTED["gains"].items():
            e = eff.get(lid)
            got = (e["days_gained"], e["zero_impact"]) if e else None
            rule(got == (gain, zero), f"lever {lid} gains {got} == {(gain, zero)}"
                                      + (" ZERO-IMPACT" if zero else ""))
        bp = r.result.get("best_plan") or {}
        ids, cost, fin = EXPECTED["plan"]
        rule(sorted(bp.get("lever_ids") or []) == ids, f"cheapest plan {sorted(bp.get('lever_ids') or [])} == {ids}")
        rule(bp.get("cost_usd") == cost, f"cheapest plan cost {bp.get('cost_usd')} == 13000")
        rule(bp.get("new_earliest_day") == fin, f"cheapest plan finish {bp.get('new_earliest_day')} == 95")
        try:  # optimality and relaxation certificates, re-checked; then the independent oracle in gen/
            from cpath.engine.checker import verify_any
            from gen import oracle as orc

            opt = r.result.get("optimality") or {}
            pre = opt.get("preceding") or []
            v = verify_any(opt, st)
            rule(v.passed and opt.get("n_subsets") == 128 and len(pre) == 7 and all(p.get("reason") for p in pre),
                 f"optimality certificate: {opt.get('n_subsets')} subsets, {len(pre)} no costlier than $13,000 "
                 f"each fail with a reason; re-verified ({v.detail})")
            jr = (d.result.get("joint_relaxation") if d is not None else None) or {}
            vj = verify_any(jr, st)
            rule(vj.passed and jr.get("delta") == 7, f"joint relaxation {jr.get('delta')} == 7, re-verified ({vj.detail})")
            pj = Path(DEMO_PROJECT)
            raw = orc.load(pj / "project.json" if pj.is_dir() else pj)
            oc = orc.cheapest_recovery(raw)
            rule(oc.get("cost_usd") == 13000 and orc.delta_star(raw, FOCUS) == 7,
                 f"independent oracle (gen/): Δ* {orc.delta_star(raw, FOCUS)} == 7, cheapest recovery "
                 f"${oc.get('cost_usd')} == $13,000")
        except Exception as e:  # noqa: BLE001
            rule(False, f"optimality / oracle cross-check available ({_err(e)})")

    # --- chase job
    if j is None:
        rule(False, "chase job envelope present")
    else:
        chased = j.result.get("chased") or []
        ids = sorted(c.get("id") or c.get("submittal_id") for c in chased)
        rule(ids == EXPECTED["chased"], f"chased {len(ids)} == 7 ({', '.join(ids)})")
        risk = sorted(c.get("id") or c.get("submittal_id") for c in chased if c.get("at_risk"))
        rule(risk == EXPECTED["at_risk"] and j.result.get("at_risk_count") == 3,
             f"at risk {risk} (count {j.result.get('at_risk_count')}) == SD/CS/XFMR")
        skipped = {s.get("id") or s.get("submittal_id") for s in j.result.get("skipped") or []}
        rule(all(s in skipped for s in EXPECTED["skipped_must_include"]), "SUB-BMS and SUB-GEN skipped with reasons")
        rule(all(c.get("sent") for c in chased), "every chase sent only after approval_given for the plan hash")
        keys = [m.get("key") for m in run.mailbox]
        rule(len(keys) == 7 and len(set(keys)) == 7,
             f"outbox: {len(keys)} messages, {len(set(keys))} unique keys (no duplicates"
             + (" after kill/restart)" if "restarted" in run.crash_note else ")"))
        if run.scene == "days" and run.chase is not None:
            for ok, msg in scene_days_checks(st, None, None, run.chase, "this run"):
                rule(ok, msg)

    # --- Phase B: risk (props 9, 12) and ask/reserve (props 7, 8, 10); see DEMO_SPEC
    rk = run.envelopes.get("risk")
    ak = run.envelopes.get("ask")
    if rk is None:
        rule(False, "risk envelope present")
    else:
        from cpath.analyzers.risk import demo_properties

        rr = rk.result
        p9 = demo_properties(rr)["9"]
        rule(p9["holds"], f"prop 9: deterministic plan {p9['deterministic_lever_ids']} has modeled P(on time) "
                          f"{p9['deterministic_p_on_time']} < 0.70; reliable plan is a different set "
                          f"{p9['reliable_lever_ids']}")
        det, best = rr.get("deterministic_plan") or {}, rr.get("best_plan") or {}
        rule(sorted(det.get("lever_ids") or []) == EXPECTED["plan"][0],
             "risk: the deterministic plan is the certified cheapest plan from recover")
        rule((best.get("p_on_time_lcb") or 0) >= (rr.get("minimum") or 1),
             f"risk: reliable plan LCB {best.get('p_on_time_lcb')} >= target {rr.get('minimum')}")
        try:  # independent cross-check: exact enumeration in gen/ (no cpath code) vs the Monte Carlo estimate
            from gen import oracle as orc

            pj = Path(DEMO_PROJECT)
            raw = orc.load(pj / "project.json" if pj.is_dir() else pj)
            for name, plan in (("deterministic", det), ("reliable", best)):
                exact = orc.p_on_time_exact(raw, FOCUS, plan.get("lever_ids") or [])["p_on_time"]
                n = int(plan.get("n") or 10000)
                p = plan.get("p_on_time")
                se = max((exact * (1 - exact) / n) ** 0.5, 1e-9)
                rule(p is not None and abs(p - exact) <= 4 * se,
                     f"risk: {name} plan P(on time) {p} within 4 SE of the oracle's exact {exact:.5f} (n={n})")
        except Exception as e:  # noqa: BLE001
            rule(False, f"independent exact P(on time) available ({_err(e)})")
        try:  # prop 12 via judge mode: same cached tensor, target 0.91
            from cpath.engine import chance

            rc = chance.recompute(st, 0.91, [])
            p12 = demo_properties({"minimum": 0.91, "chance": rc.get("chance")})["12"]
            na = p12["not_accepted"]
            rule(p12["holds"], "prop 12 (judge mode, target 0.91): a candidate with point estimate >= 0.91 but "
                               "LCB < 0.91 is reported 'not accepted'"
                               + (f": {na[0]['lever_ids']} search estimate {na[0]['p_on_time_search']}, "
                                  f"validation estimate {na[0]['p_hat_validation']}, LCB {na[0]['lcb']:.4f}"
                                  if na else ""))
        except Exception as e:  # noqa: BLE001
            rule(False, f"judge-mode recompute available ({_err(e)})")
    if ak is None:
        rule(False, "ask envelope present")
    else:
        a = ak.result
        qs = {q["question_id"]: q for q in a.get("ask") or []}
        dc = {x["question_id"]: x for x in a.get("dont_chase") or []}
        rule(dc.get("Q-UPS-ETA", {}).get("reason") == "no_flip",
             f"prop 7: Q-UPS-ETA is not worth chasing (reason {dc.get('Q-UPS-ETA', {}).get('reason')!r} == 'no_flip')")
        w = qs.get("Q-XFMR-WITNESS") or {}
        rule((w.get("net_value") or 0) > 0, f"prop 8: Q-XFMR-WITNESS net value {w.get('net_value')} > 0")
        dec = a.get("decision") or {}
        until = {e["lever_id"]: e.get("valid_until_day") for e in a.get("expiring") or []}
        held = dec.get("reserve") or []
        rule(dec.get("choice") == "reserve+ask" and bool(held)
             and all(until.get(x) is not None and until[x] < (w.get("answer_day") or 0) for x in held)
             and (dec.get("saving_vs_act") or 0) > 0,
             f"prop 10: decision {dec.get('choice')!r} holds {held} (offer ends day "
             f"{[until.get(x) for x in held]} < answer day {w.get('answer_day')}), saves {dec.get('saving_vs_act')}")
        vals = [o["value"] for o in a.get("comparison") or []]
        rule(bool(vals) and dec.get("value") == min(vals),
             f"ask: chosen option value {dec.get('value')} is the minimum of the compared options {vals}")
        act = (a.get("act") or {}).get("value")
        rule(act is not None and dec.get("value") is not None
             and abs((act - dec["value"]) - (dec.get("saving_vs_act") or 0)) < 0.01,
             "ask: saving = value(act now) - value(decision)")

    ev = run.envelopes.get("evidence")
    if ev is None:
        rule(False, "evidence envelope present")
    else:  # the ambiguous 03/04 date keeps BOTH readings (never silently resolved)
        amb = [x for x in ev.result.get("ambiguous") or [] if x.get("doc_id") == "D-BUSWAY-02"]
        rd = sorted(((r["value"].get("date"), r["probability"]) for r in (amb[0]["readings"] if amb else [])),
                    key=lambda t: -t[1])
        rule(len(rd) == 2 and abs(sum(p for _, p in rd) - 1) < 1e-9 and rd[0][0] == "2027-03-04"
             and rd[1][0] == "2027-04-03",
             f"evidence: '03/04' in D-BUSWAY-02 keeps both readings {rd}")
        rule(not ev.result.get("conflicts"), f"evidence: {len(ev.result.get('conflicts') or [])} unresolved conflicts "
                                             "on Alpha == 0")

    vf = run.envelopes.get("verify")  # prop 11: decision-critical verification (computed, not chosen for the demo)
    if vf is None:
        rule(False, "verify envelope present")
    else:
        p11 = (vf.result.get("demo_properties") or {}).get("11") or {}
        ev_ = p11.get("evpi") or {}
        rule(p11.get("attic_0304_evpi_usd") == 0.0 and "skipped" in str(p11.get("attic_0304_status")),
             f"prop 11: the ambiguous '03/04' fact has EVPI ${p11.get('attic_0304_evpi_usd')} and is skipped "
             f"({p11.get('attic_0304_status')!r})")
        top = max(ev_, key=ev_.get) if ev_ else None
        rule(top == "F-RANGE-XFMR-FAB" and p11.get("critical_count", 0) >= 1,
             f"prop 11: {p11.get('critical_count')} facts can change today's decision; largest EVPI is {top} "
             f"(${ev_.get(top) if top else None})")
        items = {i.get("fact_id"): i for i in vf.result.get("items") or [] if isinstance(i, dict)}
        xf = items.get("F-RANGE-XFMR-FAB") or {}
        bm = xf.get("best_method") or {}
        wq = next((q for q in (ak.result.get("ask") if ak is not None else []) or []
                   if q["question_id"] == "Q-XFMR-WITNESS"), {})
        rule(isinstance(bm, dict) and bm.get("net_usd") is not None and wq.get("net_value") is not None
             and abs(bm["net_usd"] - wq["net_value"]) < 0.01,
             f"prop 11: verifying the transformer test via Q-XFMR-WITNESS nets {bm.get('net_usd') if isinstance(bm, dict) else bm}"
             f" == ask panel {wq.get('net_value')} (one loss model)")
        tp = vf.result.get("todays_plan") or {}
        rule(ak is not None and abs((tp.get("expected_loss_usd") or 0) - (ak.result.get("act") or {}).get("value", -1)) < 0.01,
             f"verify: today's plan expected cost {tp.get('expected_loss_usd')} == ask 'act now' value")

    # --- scene 5 "days, not minutes": stale approval + kill after every step
    loaded = _load_chase(DemoRun(state=st))
    if loaded is None:
        rule(False, "scene days: chase job runtime available")
    else:
        try:
            for ok, msg in sweep_days_scene(st, *loaded):
                rule(ok, msg)
        except Exception as e:  # noqa: BLE001
            rule(False, f"scene days ran ({_err(e)})")

    # --- trust rules across every envelope
    n_src, bad = 0, []
    for name, env in run.envelopes.items():
        for s in list(env.sources) + [SourceRef.model_validate(x) for x in _walk_sources(env.result)]:
            n_src += 1
            if not quote_ok(st, s):
                bad.append(f"{name}:{s.doc_id}[{s.start}:{s.end}]")
    rule(not bad and n_src > 0, f"{n_src} SourceRefs pass quote_ok" + (f" (bad: {bad[:3]})" if bad else ""))
    for name, env in run.envelopes.items():
        failed = [v.check for v in env.checks if not v.passed]
        rule(not failed, f"{name}: all {len(env.checks)} checks passed" + (f" (failed: {failed})" if failed else ""))

    # --- what the card displays
    if not run.html:
        rule(False, "decision card rendered")
        return out
    from cpath.ui.render import extract_displayed_numbers

    shown = extract_displayed_numbers(run.html)
    rule(bool(shown), "displayed-numbers block present in the HTML")
    want: dict[str, Any] = {}
    if d is not None:
        want.update({"status.earliest_day": 102, "status.slip_days": 7, "status.required_day": 95,
                     "status.feasible": False, "status.required_date": "12 March 2027",
                     "status.earliest_date": "19 March 2027",
                     "why.certificate_total": -7, "why.verified": True})
        for a in ("SUB-SWGR-SD-REV", "SUB-SWGR-CS-REV", "SUB-XFMR-REV", "UPS-FAB"):
            want[f"float.{a}"] = EXPECTED["floats"][a]
    if r is not None:
        for lid, (gain, zero) in EXPECTED["gains"].items():
            want[f"spend.{lid}.days_gained"] = gain
            want[f"spend.{lid}.zero_impact"] = zero
        want["spend.L-UPS-AIR.cost_usd"] = 40000.0
        want["spend.best_plan.lever_ids"] = EXPECTED["plan"][0]
        want["spend.best_plan.cost_usd"] = 13000.0
        want["spend.best_plan.new_earliest_day"] = 95
        want["spend.best_plan.finish_date"] = "12 Mar 2027"
    if j is not None:
        want.update({"act.chased_count": 7, "act.chased": EXPECTED["chased"], "act.at_risk_count": 3,
                     "act.at_risk": EXPECTED["at_risk"], "act.outbox_count": 7})
        for sid, a in (("SUB-SWGR-SD", -7), ("SUB-SWGR-CS", -4), ("SUB-XFMR", 3)):
            want[f"act.float.{sid}"] = a
    if rk is not None:  # on-screen risk numbers equal the envelope (no re-typed literals)
        det, best = rk.result.get("deterministic_plan") or {}, rk.result.get("best_plan") or {}
        want["risk.deterministic.cost_usd"] = det.get("cost_usd")
        want["risk.deterministic.p_on_time"] = det.get("p_on_time")
        want["risk.best.cost_usd"] = best.get("cost_usd")
    if ak is not None:
        a = ak.result
        dec = a.get("decision") or {}
        w = next((q for q in a.get("ask") or [] if q["question_id"] == "Q-XFMR-WITNESS"), {})
        want["ask.decision.value"] = dec.get("value")
        want["ask.decision.reserve"] = dec.get("reserve")
        want["ask.act.value"] = (a.get("act") or {}).get("value")
        want["ask.Q-XFMR-WITNESS.net_value"] = w.get("net_value")
        want["ask.Q-XFMR-WITNESS.answer_day"] = w.get("answer_day")
        want["ask.dont_chase.Q-UPS-ETA.reason"] = "no_flip"
        want["reserve.compare.reserve+ask"] = dec.get("value")
        want["reserve.L-XFMR-EXPRESS.valid_until_day"] = next(
            (e.get("valid_until_day") for e in a.get("expiring") or [] if e["lever_id"] == "L-XFMR-EXPRESS"), None)
    for k, v in want.items():
        rule(shown.get(k) == v, f"on screen {k} = {shown.get(k)!r} == {v!r}")
    if j is not None and run.scene == "days":
        n = shown.get("act.invalidated_approvals")
        rule(isinstance(n, int) and n >= 1, f"on screen act.invalidated_approvals = {n!r} >= 1")
    if j is not None:
        rule(all(s in (shown.get("act.skipped") or []) for s in EXPECTED["skipped_must_include"]),
             "on screen: SUB-BMS and SUB-GEN listed as not chased")
    return out


# ----------------------------------------------------------------------------- console


def _summary(run: DemoRun, out_path: Optional[Path]) -> None:
    st = run.state
    print("CriticalPath demo · Project Alpha (synthetic data)")
    d, r, j = (run.envelopes.get(k) for k in ("diagnose", "recover", "job:chase"))
    if d is not None and st is not None:
        m = next((x for x in d.result["milestones"] if x["milestone_id"] == FOCUS), d.result["milestones"][0])
        ok = all(v.passed for v in d.checks)
        print(f"  Status : {m['milestone_id']} earliest day {m['earliest_day']} vs required {m['required_day']}"
              f" -> {m['slip_days']} days late; certificate total {m['certificate'].get('total')}"
              f" ({'verified' if ok else 'NOT verified'})")
    if r is not None:
        bp = r.result.get("best_plan")
        in_plan = set((bp or {}).get("lever_ids") or [])
        zero = [e["lever_id"] for e in r.result["effects"] if e["zero_impact"] and e["lever_id"] not in in_plan]
        combo = [e["lever_id"] for e in r.result["effects"] if e["zero_impact"] and e["lever_id"] in in_plan]
        print(f"  Spend  : zero-impact levers {zero}" + (f"; 0 days alone but pay off in combination {combo}"
                                                          if combo else ""))
        if bp:
            print(f"           cheapest certified plan {bp['lever_ids']} ${bp['cost_usd']:,.0f}"
                  f" -> finish day {bp['new_earliest_day']}")
    if j is not None:
        res = j.result
        print(f"  Act    : chased {len(res.get('chased', []))}, at risk {res.get('at_risk_count')}, "
              f"emails sent {res.get('contacts_made')}, outbox {res.get('outbox_count', '?')}")
        if run.crash_note:
            print(f"           restart test: {run.crash_note}")
    for what, why in run.missing.items():
        print(f"  UNAVAILABLE: {what}: {why}")
    usage = [u for e in run.envelopes.values() for u in e.usage]
    print(f"  Models : {'no model calls in this run' if not usage else ', '.join(sorted({u.model for u in usage}))}")
    if run.store_dir:
        print(f"  Store  : {run.store_dir}")
    if out_path:
        print(f"  Card   : {out_path}")


def main(argv: Optional[list[str]] = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser(prog="python -m cpath.demo", description=__doc__.splitlines()[0])
    ap.add_argument("--verify", action="store_true", help="assert every DEMO_SPEC number (exit 0/1)")
    ap.add_argument("--out", default=None, help=f"HTML output path (default {DEFAULT_OUT.relative_to(ROOT)})")
    ap.add_argument("--crash-at", type=int, default=None, metavar="K",
                    help="kill the chase job after step K, then restart it from its saved state")
    ap.add_argument("--store", default=None, help="job store directory (default: a fresh temp dir)")
    ap.add_argument("--scene", choices=SCENES, default="chase",
                    help="chase: approve then send (default). days: an approval goes stale when a vendor email "
                         "changes the plan before anything is sent; re-approve; send")
    args = ap.parse_args(argv)

    echo = args.scene == "days" or args.crash_at is not None
    if echo:
        print(f"CriticalPath · scene '{args.scene}'" + (f" · kill after step {args.crash_at}" if args.crash_at else "")
              + " · Project Alpha (synthetic data)")
    run = run_demo(store=args.store, crash_at=args.crash_at, scene=args.scene, echo=echo)
    if echo:
        print()
    out_path: Optional[Path] = None
    if run.html:
        out_path = Path(args.out) if args.out else DEFAULT_OUT
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(run.html, encoding="utf-8")
    _summary(run, out_path)

    if not args.verify:
        return 0 if run.html else 1
    results = verify(run)
    print("\nDemo verification (DEMO_SPEC):")
    for ok, msg in results:
        print(("  PASS " if ok else "  FAIL ") + msg)
    n_fail = sum(1 for ok, _ in results if not ok)
    print(f"\nDEMO-VERIFY {'PASS' if n_fail == 0 and results else 'FAIL'} "
          f"({len(results) - n_fail}/{len(results)} passed)")
    return 0 if n_fail == 0 and results else 1


if __name__ == "__main__":
    sys.exit(main())
