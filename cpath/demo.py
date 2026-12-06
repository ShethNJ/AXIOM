"""End-to-end demo on Project Alpha (synthetic): diagnose -> recover -> Kaya's chase job -> Decision Card.

    python -m cpath.demo                      # writes out/decision_card.html, prints a summary
    python -m cpath.demo --verify             # also asserts every DEMO_SPEC number, incl. the ones on screen
    python -m cpath.demo --crash-at 5         # kill the job after step 5, restart it: no duplicate email
    python -m cpath.demo --store DIR          # keep the job's event log / outbox in DIR (default: fresh temp dir)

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
APPROVER = "Kaya (procurement manager)"
DEFAULT_OUT = ROOT / "out" / "decision_card.html"
FOCUS = "ENERGIZE-H2"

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


def _run_chase(run: DemoRun, store: Optional[str], crash_at: Optional[int]) -> None:
    try:
        from cpath.ir.compile import compile as compile_job
    except Exception as e:  # noqa: BLE001
        run.missing["cpath.ir.compile"] = _err(e)
        return
    try:
        from cpath.runtime import jobs
    except Exception as e:  # noqa: BLE001
        run.missing["cpath.runtime.jobs"] = _err(e)
        return
    try:
        program = compile_job(JOB_TEXT)
    except Exception as e:  # noqa: BLE001
        run.missing["job compiler"] = _err(e)
        return
    if getattr(program, "objective", None) != "chase":
        run.missing["job compiler"] = f"compiled objective {getattr(program, 'objective', None)!r}, expected 'chase'"
        return

    run.store_dir = Path(store) if store else Path(tempfile.mkdtemp(prefix="cpath-demo-"))
    crash = {"at": crash_at}

    def go(events: list[Event]) -> Envelope:
        """Run the job; if a crash is scheduled, kill it once and restart from the persisted state."""
        if crash["at"] is not None:  # step numbers persist across runs, so keep it armed until it fires
            try:
                return jobs.run_job(run.state, program, events, store_dir=run.store_dir,
                                    crash_after_step=crash["at"])
            except jobs.CrashForTest as e:
                crash["at"] = None
                run.crash_note = f"{e}; restarted from the saved job state"
        return jobs.run_job(run.state, program, events, store_dir=run.store_dir)

    try:
        t = time.perf_counter()
        first = go([])
        # the plan hash the human approves comes from the job's own waiting state
        js = jobs.Store(run.store_dir).load_state()
        h = js.plan_hash if js is not None and js.plan_hash else first.result.get("plan_hash", "")
        events = [Event(seq=1, day=run.state.today, kind="approval_given",
                        payload={"action_id": "*", "plan_hash": h, "approved_by": APPROVER})]
        env = go(events)
        if crash["at"] is not None:
            js = jobs.Store(run.store_dir).load_state()
            run.crash_note = (f"--crash-at {crash['at']} never fired: the job finished after "
                              f"{js.step if js else '?'} steps")
        run.timings_ms["job:chase"] = int((time.perf_counter() - t) * 1000)
        try:
            run.mailbox = jobs.mailbox(run.store_dir)
            env.result["outbox_count"] = len(run.mailbox)
            env.result["actions_logged"] = len(jobs.action_log(run.store_dir))
        except Exception as e:  # noqa: BLE001
            run.missing["outbox"] = _err(e)
        run.envelopes["job:chase"] = env
    except Exception as e:  # noqa: BLE001
        run.missing["chase job"] = _err(e)
        traceback.print_exc(limit=3)


def run_demo(store: Optional[str] = None, crash_at: Optional[int] = None,
             project: Path = DEMO_PROJECT) -> DemoRun:
    run = DemoRun()
    try:
        run.state = load_project(project)
    except Exception as e:  # noqa: BLE001
        run.missing["demo project"] = f"{project}: {_err(e)}"
        return run
    _load_plugins(run)
    _run_analyzer(run, "diagnose")
    _run_analyzer(run, "recover")
    _run_chase(run, store, crash_at)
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
    for k, v in want.items():
        rule(shown.get(k) == v, f"on screen {k} = {shown.get(k)!r} == {v!r}")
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
        zero = [e["lever_id"] for e in r.result["effects"] if e["zero_impact"]]
        bp = r.result.get("best_plan")
        print(f"  Spend  : zero-impact levers {zero}")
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
    args = ap.parse_args(argv)

    run = run_demo(store=args.store, crash_at=args.crash_at)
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
