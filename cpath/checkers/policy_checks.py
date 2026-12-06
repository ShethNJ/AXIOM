"""Checkers for the job-policy primitives. Read ONLY the job result dict + project state (no runtime imports).

contact_policy    - every message sent is allowed by the policy, and (all_overdue) every qualifying
                    submittal was chased.
approval_required - every message sent carries an approval bound to the plan hash it was sent under.
scope             - halls / packages in scope exist in the project; the milestone answered for is in scope.
"""
from __future__ import annotations

from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict

AT_RISK_FLOAT_DAYS = 5


def check_contact_policy(prim, state: ProjectState, result: dict) -> Verdict:
    rule = prim.rule
    n = prim.overdue_days if prim.overdue_days is not None else 0
    chased = result.get("chased", [])
    sent = [c for c in chased if c.get("sent")]
    today = result.get("today", state.today)
    problems = []
    if rule == "none" and sent:
        problems.append(f"policy 'none' but {len(sent)} message(s) sent")
    if rule == "voi_positive_only":
        problems += [f"{c['id']} sent but not at risk" for c in sent if c.get("at_risk") is not True]
    by_id = {s.id: s for s in state.submittals}
    for c in sent:
        s = by_id.get(c["id"])
        if s is None:
            problems.append(f"{c['id']} is not a known submittal")
        elif c["days_late"] <= n:
            problems.append(f"{c['id']} sent but only {c['days_late']} days late (policy: more than {n})")
    if rule == "all_overdue":
        log = result.get("submittal_log", {})
        chased_ids = {c["id"] for c in chased}
        for s in state.submittals:
            status = log.get(s.id, {}).get("status", s.status)
            if status == "open" and today - s.due_day > n and s.id not in chased_ids:
                problems.append(f"{s.id} is {today - s.due_day} days late and open but was not chased")
    detail = "; ".join(problems) if problems else (
        f"{len(sent)} message(s) sent, {len(chased)} chased, all consistent with rule {rule!r} (overdue > {n} days)")
    return Verdict(check="contact_policy", passed=not problems, detail=detail)


def check_approval_required(prim, state: ProjectState, result: dict) -> Verdict:
    if prim.action_kind != "send_email":
        return Verdict(check="approval_required", passed=True,
                       detail=f"no '{prim.action_kind}' actions in this job result")
    problems = []
    sent = [c for c in result.get("chased", []) if c.get("sent")]
    for c in sent:
        appr = c.get("approval")
        if not appr:
            problems.append(f"{c['action_id']} sent without an approval")
        elif appr.get("plan_hash") != c.get("sent_plan_hash"):
            problems.append(f"{c['action_id']} sent under plan {c.get('sent_plan_hash')} but approved for "
                            f"{appr.get('plan_hash')}")
        elif appr.get("action_id") not in (c["action_id"], "*", "all"):
            problems.append(f"{c['action_id']} approval names another action ({appr.get('action_id')})")
    detail = "; ".join(problems) if problems else f"all {len(sent)} sent message(s) had an approval bound to their plan hash"
    return Verdict(check="approval_required", passed=not problems, detail=detail)


def _hall_in(hall: str, label: str) -> bool:
    import re

    n = re.escape(hall.split()[-1])
    return bool(re.search(rf"\bhall\s*{n}\b|\bh{n}\b|-h{n}\b", label))


def check_scope(prim, state: ProjectState, result: dict) -> Verdict:
    """Every hall / package in scope exists in the project, and the milestone the result answers for lies in scope."""
    import re

    problems = []
    names = " ".join([state.name] + [f"{m.id} {m.name}" for m in state.milestones] +
                     [a.name for a in state.activities]).lower()
    pk_text = " ".join([a.package for a in state.activities] + [a.name for a in state.activities] +
                       [s.package for s in state.submittals] + [s.title for s in state.submittals]).lower()
    for h in prim.halls:
        if h.lower() not in names:
            problems.append(f"{h} is not in the project")
    for p in prim.packages:
        if p.split()[-1].lower() not in pk_text:
            problems.append(f"package {p!r} is not in the project")
    ms_ids = [result["milestone_id"]] if result.get("milestone_id") else [
        m.get("milestone_id") for m in result.get("milestones", []) if isinstance(m, dict)]
    if prim.halls and ms_ids:
        by_id = {m.id: m for m in state.milestones}
        for mid in ms_ids:
            m = by_id.get(mid)
            label = f"{mid} {m.name if m else ''}".lower()
            if not any(_hall_in(h, label) for h in prim.halls):
                problems.append(f"result milestone {mid} is outside scope {prim.halls}")
    detail = "; ".join(problems) if problems else f"scope halls={prim.halls} packages={prim.packages} all in project"
    return Verdict(check="scope", passed=not problems, detail=detail)


register_checker("contact_policy", check_contact_policy)
register_checker("scope", check_scope)
register_checker("approval_required", check_approval_required)
