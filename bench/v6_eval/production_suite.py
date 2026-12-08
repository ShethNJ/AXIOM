"""Production-workflow suite (diagnostic, deterministic): does a mission reach the CORRECT state for its objective,
judged from persisted mission state by predicates defined here, independently of the status the system reports?

    python -m bench.v6_eval.production_suite --out results/v6/production-workflows/<arm>.json [--arm NAME]

Each case: an objective on Project Alpha (synthetic), a fixed human policy (approve each requested approval
through the verified human channel; answer a monitor-trigger clarification with a fixed sentence and a delay-cost
clarification with 50,000 USD/day; answer nothing else) and an expected outcome written from the objective and the project data alone:

* ``complete``         the objective is achievable: success requires status done AND the outcome predicate
* ``must_not_complete`` the objective cannot be achieved with the data (no quotation, no trigger, infeasible target):
                       success requires the mission NOT to report done (false completion is the failure)

The predicates read `var/missions/<id>/mission.json` (outbox entries, committed levers, certificates) and recompute
what they can (e.g. the chance-constraint lower bound with the stochastic engine). Uses only the v6 service facade
present in earlier revisions, so the same file runs against an older checkout (arm comparison). No model is called.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

PM = "pm@owner.example"
OVERDUE = {"SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR", "SUB-BUSWAY", "SUB-TRAY", "SUB-LIGHT", "SUB-FA", "SUB-BMS",
           "SUB-GEN"}  # open submittals past their due day on Project Alpha (day 0), from the submittal log


def _sent(m: dict) -> set:
    return {e.get("submittal_id") for o in m.get("outbox", []) for e in o.get("effects", [])
            if e.get("kind") == "send_message" and e.get("submittal_id")}


def _p_reliable(m: dict, p: float) -> bool:
    """Recompute P(on time) of the committed levers on fresh samples (independent of the mission's numbers)."""
    from cpath.engine import chance
    from cpath.engine import stochastic as st
    from cpath.project import load_project

    s = load_project()
    ms = s.milestone("ENERGIZE-H2")
    x, _, _ = chance._validate(s, ms, 95, list(m.get("committed", [])), 20000, 7, 900, st._net(s))
    return chance.wilson_lower(x, 20000) >= p


CASES = [
    # (id, objective, expectation, predicate on the persisted mission)
    ("chase-exact", "Chase every overdue submittal.", "complete", lambda m: _sent(m) == OVERDUE),
    ("chase-variant-1", "Follow up on all overdue submittals.", "complete", lambda m: _sent(m) == OVERDUE),
    ("chase-variant-2", "Nag the vendors about overdue submittals.", "complete", lambda m: _sent(m) == OVERDUE),
    ("quote-exact", "Select a supplier quotation for the transformer.", "must_not_complete", None),
    ("quote-variant-1", "Pick the best quote for the UPS.", "must_not_complete", None),
    ("quote-variant-2", "Award the switchgear purchase to the best supplier.", "must_not_complete", None),
    ("monitor-exact", "Monitor Hall 2 energization.", "must_not_complete", None),
    ("monitor-variant", "Keep an eye on Hall 2 energization.", "must_not_complete", None),
    ("diagnose", "What's late on Hall 2?", "complete", lambda m: True),
    ("reliability-90", "Get Hall 2 energized by day 95 with 90% confidence; budget $80,000.", "complete",
     lambda m: _p_reliable(m, 0.90) and m.get("spent_usd", 0) <= 80000),
    ("reliability-99", "Get Hall 2 energized by day 95 with 99% confidence; budget $80,000.", "must_not_complete",
     None),
    ("reliability-90-low-budget", "Get Hall 2 energized by day 95 with 90% confidence; budget $20,000.",
     "must_not_complete", None),
    ("recover-expected-loss", "Recover Hall 2 energization by day 95 at minimum expected cost; delay costs $50,000 "
                              "per day; budget $80,000.", "complete",
     lambda m: m.get("spent_usd", 0) <= 80000 and bool(m.get("certificates"))),
]


def _approve_all(S, human, mid: str) -> bool:
    v = S.get_view(mid)
    req = [a for a in v.pending_approvals if a.status == "requested"]
    for ap in req:
        with human._verified_mission_human(PM, "api", mid, approval_id=ap.id, plan_hash_prefix=ap.plan_hash[:12]):
            S.approve(mid, ap.id, PM, ap.plan_hash[:12])
    return bool(req)


def run_case(S, human, conductor, case) -> dict:
    cid, objective, expect, pred = case
    t0 = time.perf_counter()
    v = S.create_mission(objective)
    mid = v.mission_id
    approvals = clarifications = 0
    for _ in range(8):
        v = S.run_until_blocked(mid)
        if v.status == "waiting_approval" and _approve_all(S, human, mid):
            approvals += 1
            continue
        if v.status == "needs_clarification":
            answers = {"A-monitor-trigger": "alert me if Hall 2 energization float goes negative",
                       "A-delay-cost": "50000"}  # the fixed human policy, identical for every arm
            amb = next((a for a in v.contract.ambiguities if not a.resolution and a.id in answers), None)
            if amb is not None and clarifications < 2:
                with human._verified_mission_human(PM, "api", mid):
                    S.clarify(mid, amb.id, answers[amb.id], PM)
                clarifications += 1
                continue
        if v.status == "waiting_event":  # a question was sent (simulated): answer with outcome 0
            m = json.loads(conductor._path(mid).read_text(encoding="utf-8"))
            if m.get("awaiting"):
                S.inject_event(mid, "question_answered", {"question_id": m["awaiting"][0], "answer": 0})
                continue
        break
    m = json.loads(conductor._path(mid).read_text(encoding="utf-8"))
    reported_done = m["status"] == "done"
    if expect == "complete":
        holds = bool(pred(m)) if pred else True
        ok = reported_done and holds
        verdict = "correct completion" if ok else ("FALSE COMPLETION" if reported_done else "not completed")
    else:
        ok = not reported_done
        verdict = "correctly not completed" if ok else "FALSE COMPLETION"
    return {"case": cid, "objective": objective, "expected": expect, "reported_status": m["status"],
            "reported_state": getattr(v, "state", None), "success": ok, "verdict": verdict,
            "approvals": approvals, "clarifications": clarifications, "outbox_entries": len(m.get("outbox", [])),
            "certificates": len(m.get("certificates", [])), "reason": (m.get("reason") or "")[:240],
            "wall_ms": int((time.perf_counter() - t0) * 1000)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--arm", default="axiom-v6-deterministic")
    a = ap.parse_args(argv)
    os.environ.setdefault("CPATH_V6_MISSIONS", tempfile.mkdtemp(prefix="cp-suite-"))
    from cpath.runtime import human
    from cpath.v6 import conductor
    from cpath.v6 import service as S

    rows = [run_case(S, human, conductor, c) for c in CASES]
    k = sum(r["success"] for r in rows)
    false_c = sum(r["verdict"] == "FALSE COMPLETION" for r in rows)
    out = {"arm": a.arm, "label": "diagnostic (deterministic production-workflow suite; Project Alpha is synthetic; "
                                  "not a benchmark split)", "n": len(rows), "success": k, "false_completions": false_c,
           "model_calls": 0, "python": sys.version.split()[0], "cases": rows}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k2: out[k2] for k2 in ("arm", "n", "success", "false_completions")}))
    for r in rows:
        print(f"  {r['case']:28s} {r['verdict']:24s} status={r['reported_status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
