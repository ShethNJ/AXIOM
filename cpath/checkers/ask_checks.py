"""Independent checks of an `ask` (V2) result. Own arithmetic; reads ONLY the result dict and the project state.
It does not import cpath.engine (no solver, no sampler, no voi): it checks that the result is internally consistent
and consistent with the stated levers, prices, offers and budget.

Checks (each returns one Verdict, name "ask.<check>"):
- chosen_is_min     exactly one comparison row is chosen, it carries the decision's value, and no row is cheaper;
- saving            decision.saving_vs_act == act.value - decision.value;
- reserve_needed    every reserved lever's offer ends before the purchase after the answer/update could execute
                    (otherwise holding it is pointless) and the hold lasts until then;
- buy_now_open      every lever bought now is still on offer on the day the purchase executes;
- no_flip           every dont_chase no_flip question has value_if_free_and_instant == 0;
- dont_chase        every dont_chase question (other than unsupported) has net value <= 0, every other has > 0;
- budget            spend now (question + levers now + holds) and, per answer, the levers bought after it fit the
                    remaining budget.
Used by cpath.analyzers.ask (attached to Envelope.checks), like the risk analyzer uses cpath.checkers.risk_checks.
"""
from __future__ import annotations

from typing import Optional

from cpath.schemas import ProjectState, Verdict

TOL = 0.011  # results are rounded to cents


def _price(lv, day: int) -> float:
    c = float(lv.cost_usd)
    for from_day, cost in sorted(lv.cost_schedule or []):
        if from_day <= day:
            c = float(cost)
    return c


def _lever(state: ProjectState, lid: str):
    return next((lv for lv in state.levers if lv.id == lid), None)


def _answer_day(result: dict) -> Optional[int]:
    d = result.get("decision") or {}
    if d.get("until_day") is not None:
        return int(d["until_day"])
    qid = d.get("question_id")
    row = next((r for r in result.get("ask") or [] if r.get("question_id") == qid), None)
    return int(row["answer_day"]) if row and row.get("answer_day") is not None else None


def check_chosen_is_min(state: ProjectState, result: dict) -> Verdict:
    name = "ask.chosen_is_min"
    rows = [c for c in result.get("comparison") or [] if c.get("value") is not None]
    chosen = [c for c in rows if c.get("chosen")]
    d = result.get("decision") or {}
    if len(chosen) != 1:
        return Verdict(check=name, passed=False, detail=f"{len(chosen)} comparison rows marked chosen (need 1)")
    c = chosen[0]
    lo = min(float(r["value"]) for r in rows)
    ok = abs(float(c["value"]) - float(d.get("value"))) <= TOL and float(c["value"]) <= lo + TOL
    return Verdict(check=name, passed=ok,
                   detail=f"chosen '{c['option']}' ${float(c['value']):,.2f}; cheapest row ${lo:,.2f}; "
                          f"decision ${float(d.get('value')):,.2f}")


def check_saving(state: ProjectState, result: dict) -> Verdict:
    name = "ask.saving"
    d, act = result.get("decision") or {}, result.get("act") or {}
    want = float(act.get("value")) - float(d.get("value"))
    got = float(d.get("saving_vs_act"))
    ok = abs(want - got) <= TOL
    return Verdict(check=name, passed=ok, detail=f"saving ${got:,.2f} vs act - decision = ${want:,.2f}")


def check_reserve_needed(state: ProjectState, result: dict) -> Verdict:
    name = "ask.reserve_needed"
    d = result.get("decision") or {}
    res = d.get("reserve") or []
    if not res:
        return Verdict(check=name, passed=True, detail="no reservation recommended")
    lat = int(result.get("approval_latency_days") or 0)
    t = int(result.get("today", state.today))
    ans = _answer_day(result)
    if ans is None:
        return Verdict(check=name, passed=False, detail="reservation recommended but no answer/update day stated")
    buy_day, hold_from = ans + lat, t + lat
    problems = []
    for lid in res:
        lv = _lever(state, lid)
        if lv is None or lv.reservation is None:
            problems.append(f"{lid}: no reservation offered")
            continue
        if lv.valid_until_day is None or lv.valid_until_day >= buy_day:
            problems.append(f"{lid}: offer still open on day {buy_day} (valid until {lv.valid_until_day}): hold is pointless")
        if hold_from > (lv.valid_until_day if lv.valid_until_day is not None else hold_from):
            problems.append(f"{lid}: offer already closed when the hold would execute (day {hold_from})")
        if hold_from + lv.reservation.hold_days < buy_day:
            problems.append(f"{lid}: hold ends day {hold_from + lv.reservation.hold_days} before purchase day {buy_day}")
    return Verdict(check=name, passed=not problems,
                   detail="; ".join(problems) or f"{', '.join(res)}: offer ends before day {buy_day} and the hold covers it")


def check_buy_now_open(state: ProjectState, result: dict) -> Verdict:
    name = "ask.buy_now_open"
    d = result.get("decision") or {}
    day = int(result.get("today", state.today)) + int(result.get("approval_latency_days") or 0)
    bad = [lid for lid in d.get("lever_ids_now") or []
           if _lever(state, lid) is None or (_lever(state, lid).valid_until_day is not None
                                            and _lever(state, lid).valid_until_day < day)]
    return Verdict(check=name, passed=not bad,
                   detail=(f"not on offer on day {day}: {bad}" if bad else f"levers bought now are open on day {day}"))


def check_no_flip(state: ProjectState, result: dict) -> Verdict:
    name = "ask.no_flip"
    rows = {r["question_id"]: r for r in result.get("ask") or []}
    bad = []
    for dc in result.get("dont_chase") or []:
        if dc.get("reason") != "no_flip":
            continue
        v = (rows.get(dc["question_id"]) or {}).get("value_if_free_and_instant")
        if v is None or abs(float(v)) > TOL:
            bad.append(f"{dc['question_id']} (value if free and instant {v})")
    return Verdict(check=name, passed=not bad, detail="; ".join(bad) or "every no_flip question is worth $0 even free")


def check_dont_chase(state: ProjectState, result: dict) -> Verdict:
    name = "ask.dont_chase"
    listed = {d["question_id"] for d in result.get("dont_chase") or [] if d.get("reason") != "unsupported"}
    bad = []
    for r in result.get("ask") or []:
        net = float(r.get("net_value") or 0.0)
        if r["question_id"] in listed and net > TOL:
            bad.append(f"{r['question_id']} listed but net ${net:,.2f} > 0")
        if r["question_id"] not in listed and net <= 0:
            bad.append(f"{r['question_id']} not listed but net ${net:,.2f} <= 0")
    return Verdict(check=name, passed=not bad, detail="; ".join(bad) or f"{len(listed)} listed, all with net <= 0")


def check_budget(state: ProjectState, result: dict) -> Verdict:
    name = "ask.budget"
    left = result.get("remaining_budget_usd")
    if left is None:
        return Verdict(check=name, passed=True, detail="no budget")
    left = float(left)
    d = result.get("decision") or {}
    lat = int(result.get("approval_latency_days") or 0)
    t = int(result.get("today", state.today))
    qrow = next((r for r in result.get("ask") or [] if r.get("question_id") == d.get("question_id")), None)
    now = float(qrow["cost_usd"]) if qrow else 0.0
    now += sum(_price(_lever(state, x), t + lat) for x in d.get("lever_ids_now") or [])
    now += sum(float(_lever(state, x).reservation.cost_usd) for x in d.get("reserve") or [])
    problems = [] if now <= left + TOL else [f"spend now ${now:,.2f} > remaining ${left:,.2f}"]
    ans = _answer_day(result)
    branches = (qrow or {}).get("then") if qrow else ((result.get("wait") or {}).get("best") or {}).get("then")
    if d.get("rule", "one-step") == "one-step" and ans is not None:
        for b in branches or []:
            later = sum(_price(_lever(state, x), ans + lat) for x in b.get("then_buy") or [])
            if now + later > left + TOL:
                problems.append(f"after '{b.get('answer')}': ${now + later:,.2f} > remaining ${left:,.2f}")
    return Verdict(check=name, passed=not problems,
                   detail="; ".join(problems) or f"spend now ${now:,.2f} and every branch fit ${left:,.2f}")


ASK_CHECKS = [check_chosen_is_min, check_saving, check_reserve_needed, check_buy_now_open, check_no_flip,
              check_dont_chase, check_budget]


def run_ask_checks(state: ProjectState, result: dict) -> list[Verdict]:
    out = []
    for fn in ASK_CHECKS:
        try:
            out.append(fn(state, result))
        except Exception as e:  # noqa: BLE001 - a check that cannot run fails closed
            out.append(Verdict(check=f"ask.{fn.__name__.removeprefix('check_')}", passed=False,
                               detail=f"check could not run: {e!r}"))
    return out
