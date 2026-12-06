"""Checks for the verify analyzer (F1-F3). Own arithmetic: does NOT import the solver, the sampler or voi.

check_evpi_arithmetic(result)          every item: probabilities sum to 1, each regret = loss of today's plan -
                                       loss of the best plan if true >= 0, EVPI = sum_r p_r regret_r, and the
                                       critical / skipped lists agree with EVPI > threshold.
check_evpi_independent(state, result)  re-derives, by its own exact enumeration and its own forward pass, the
                                       expected loss of today's plan and of each reading's best plan under every
                                       reading of every uncertain-duration / factor item, and EVPI from them.
                                       Returns None (not applicable) when the project uses structures this
                                       re-derivation does not model (modes, resources, windows, max lags) or has
                                       too many scenarios.
check_unlinked_zero(state, result)     an item reported as cited by no network object really is cited by none,
                                       and its EVPI is exactly $0.
check_mandatory_floor(state, plan, required)  the plan's mandatory facts (from required_verifications) are all met.
"""
from __future__ import annotations

from itertools import product
from typing import Optional

from cpath.schemas import ProjectState, Verdict

TOL = 0.011  # values are reported in cents
MAX_SCENARIOS = 5000


def check_evpi_arithmetic(result: dict) -> Verdict:
    name = "verify_evpi_arithmetic"
    bad = []
    thr = float(result.get("threshold_usd") or 0.0)
    for it in result.get("items") or []:
        rd = it.get("readings") or []
        ps = [float(r["probability"]) for r in rd]
        if rd and abs(sum(ps) - 1.0) > 1e-4:
            bad.append(f"{it['fact_id']}: reading probabilities sum to {sum(ps):.6f}")
        tot = 0.0
        for r in rd:
            reg = float(r["loss_of_todays_plan_usd"]) - float(r["loss_if_true_usd"])
            if reg < -TOL:
                bad.append(f"{it['fact_id']}/{r['label']}: best plan if true costs more than today's plan")
            if abs(reg - float(r["regret_usd"])) > TOL:
                bad.append(f"{it['fact_id']}/{r['label']}: regret {r['regret_usd']} != {reg:.2f}")
            tot += float(r["probability"]) * reg
        tol = TOL * (1 + len(rd))
        if abs(tot - float(it["evpi_usd"])) > tol:
            bad.append(f"{it['fact_id']}: EVPI {it['evpi_usd']} != sum p x regret {tot:.2f}")
        crit = it["fact_id"] in (result.get("critical") or [])
        if crit != bool(it.get("can_change_decision")) or (crit and not float(it["evpi_usd"]) > thr - TOL):
            bad.append(f"{it['fact_id']}: critical flag disagrees with EVPI {it['evpi_usd']}")
        if not crit and not it.get("needs_human") and float(it["evpi_usd"]) > thr + TOL:
            bad.append(f"{it['fact_id']}: EVPI {it['evpi_usd']} above threshold but skipped")
    c = result.get("counts") or {}
    if c.get("critical") != len(result.get("critical") or []) or c.get("skipped") != len(result.get("skipped") or []):
        bad.append("counts disagree with the lists")
    n = len(result.get("items") or [])
    return Verdict(check=name, passed=not bad,
                   detail="; ".join(bad[:5]) if bad else f"EVPI = sum p x regret re-derived for {n} items")


# --------------------------------------------------------------------------- independent re-derivation


def _price(lv, day: int) -> float:
    c = float(lv.cost_usd)
    for d, cost in sorted(lv.cost_schedule or []):
        if d <= day:
            c = float(cost)
    return c


def _factors(state: ProjectState) -> Optional[list[dict]]:
    out = []
    for f in state.facts:
        v = f.value
        if not (isinstance(v, dict) and v.get("kind") == "factor"):
            continue
        if "states" in v:
            states = [(float(s["p"]), dict(s.get("shift") or {})) for s in v["states"]]
            labels = [f"state {i}" for i in range(len(states))]
        else:
            p = float(v["p_active"])
            states = [(p, dict(v.get("shift") or {})), (1.0 - p, {})]
            labels = ["active", "inactive"]
        out.append({"name": v.get("name"), "fact_id": f.id, "states": states, "labels": labels})
    return sorted(out, key=lambda d: str(d["name"]))


def _delay_loss(state: ProjectState, milestone: str):
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "delay_cost" and v.get("milestone") == milestone:
            rate = float(v["usd_per_day"])
            cap = v.get("cap_usd")
            steps = [(int(a), float(b)) for a, b in (v.get("steps") or [])]

            def loss(late: int) -> float:
                x = rate * late + sum(u for d, u in steps if late >= d)
                return min(x, float(cap)) if cap is not None else x
            return loss
    return None


def _topo(state: ProjectState) -> list[str]:
    preds = {a.id: [] for a in state.activities}
    for p in state.precedences:
        preds[p.after].append(p.before)
    order, done = [], set()

    def visit(x, stack=()):
        if x in done:
            return
        if x in stack:
            raise ValueError("cycle")
        for b in preds[x]:
            visit(b, stack + (x,))
        done.add(x)
        order.append(x)
    for a in state.activities:
        visit(a.id)
    return order


def check_evpi_independent(state: ProjectState, result: dict) -> Optional[Verdict]:
    name = "verify_evpi_independent"
    if any(a.modes or a.resources or a.windows for a in state.activities) or \
            any(p.max_lag_days is not None for p in state.precedences):
        return None
    mid = result.get("milestone_id")
    loss = _delay_loss(state, mid) if mid else None
    if loss is None:
        return None
    ms = next(m for m in state.milestones if m.id == mid)
    req = int(result.get("required_day", ms.required_day))
    day = int(result.get("today", state.today)) + int(result.get("approval_latency_days", 0))
    unc = [a for a in state.activities if a.duration.outcomes]
    facs = _factors(state)
    sizes = [len(a.duration.outcomes) for a in unc] + [len(f["states"]) for f in facs]
    n = 1
    for s in sizes:
        n *= s
    if n > MAX_SCENARIOS:
        return None
    order = _topo(state)
    acts = {a.id: a for a in state.activities}
    preds: dict[str, list] = {a.id: [] for a in state.activities}
    for p in state.precedences:
        preds[p.after].append((p.before, p.lag_days))
    scen = []  # (prob, durations dict, index tuple)
    for idx in product(*[range(s) for s in sizes]):
        pr, dur = 1.0, {a.id: a.duration.nominal_days for a in state.activities}
        for k, a in enumerate(unc):
            pr *= float((a.duration.probs or [1 / len(a.duration.outcomes)] * len(a.duration.outcomes))[idx[k]])
            dur[a.id] = int(a.duration.outcomes[idx[k]])
        for k, f in enumerate(facs):
            p, shift = f["states"][idx[len(unc) + k]]
            pr *= p
            for act, d in shift.items():
                dur[act] += int(d)
        scen.append((pr, dur, idx))
    tot_p = sum(s[0] for s in scen)
    levers = {lv.id: lv for lv in state.levers}
    cache: dict = {}

    def per_scenario(plan: tuple) -> list[float]:
        if plan in cache:
            return cache[plan]
        cut, adv = {}, {}
        for lid in plan:
            lv = levers[lid]
            for tgt, d in [(lv.target, lv.effect_days)] + [tuple(e) for e in (lv.effects or [])]:
                (cut if lv.kind == "shorten" else adv)[tgt] = (cut if lv.kind == "shorten" else adv).get(tgt, 0) + d
        out = []
        for _, dur, _ in scen:
            ef = {}
            for x in order:
                a = acts[x]
                rel = a.release_day
                if rel is not None:
                    rel -= adv.get(x, 0)
                es = max(rel or 0, 0)
                for b, lag in preds[x]:
                    es = max(es, ef[b] + lag)
                ef[x] = es + max(0, dur[x] - cut.get(x, 0))
            out.append(loss(max(0, ef[ms.activity] - req)))
        cache[plan] = out
        return out

    def expected(plan, mask) -> float:
        w = sum(s[0] for s, m in zip(scen, mask) if m)
        dl = sum(s[0] * v for s, v, m in zip(scen, per_scenario(tuple(sorted(plan))), mask) if m) / w
        return dl + sum(_price(levers[x], day) for x in plan)

    a0 = (result.get("todays_plan") or {}).get("lever_ids") or []
    bad, n_checked = [], 0
    pos = {a.id: k for k, a in enumerate(unc)}
    fpos = {f["fact_id"]: len(unc) + k for k, f in enumerate(facs)}
    for it in result.get("items") or []:
        if it["kind"] not in ("outcomes", "factor"):
            continue
        if it["kind"] == "outcomes":
            if it["subject"] not in pos:
                bad.append(f"{it['fact_id']}: {it['subject']} has no outcomes")
                continue
            k = pos[it["subject"]]
        else:
            if it["fact_id"] not in fpos:
                bad.append(f"{it['fact_id']}: no such factor fact")
                continue
            k = fpos[it["fact_id"]]
        evpi = 0.0
        for r_i, r in enumerate(it["readings"]):
            mask = [s[2][k] == r_i for s in scen]
            p = sum(s[0] for s, m in zip(scen, mask) if m) / tot_p
            l0 = expected(a0, mask)
            lb = expected(r["plan_if_true"], mask)
            if abs(p - float(r["probability"])) > 1e-6:
                bad.append(f"{it['fact_id']}/{r['label']}: probability {r['probability']} != {p:.6f}")
            if abs(l0 - float(r["loss_of_todays_plan_usd"])) > TOL:
                bad.append(f"{it['fact_id']}/{r['label']}: loss of today's plan {r['loss_of_todays_plan_usd']} "
                           f"!= {l0:.2f}")
            if abs(lb - float(r["loss_if_true_usd"])) > TOL:
                bad.append(f"{it['fact_id']}/{r['label']}: loss if true {r['loss_if_true_usd']} != {lb:.2f}")
            evpi += p * (l0 - lb)
        if abs(evpi - float(it["evpi_usd"])) > TOL * (1 + len(it["readings"])):
            bad.append(f"{it['fact_id']}: EVPI {it['evpi_usd']} != {evpi:.2f} (independent)")
        n_checked += 1
    return Verdict(check=name, passed=not bad,
                   detail="; ".join(bad[:5]) if bad else
                   f"losses and EVPI of {n_checked} uncertain-duration / factor items re-derived over {n} scenarios "
                   f"by independent enumeration")


def check_unlinked_zero(state: ProjectState, result: dict) -> Verdict:
    name = "verify_unlinked_zero"
    cited = set()
    for coll in (state.activities, state.milestones, state.levers, state.precedences, state.submittals,
                 state.quotes):
        for o in coll:
            cited |= set(getattr(o, "fact_ids", []) or [])
    bad, n = [], 0
    for it in result.get("items") or []:
        if it.get("linked") is False and it["kind"] == "alternatives":
            n += 1
            if it["fact_id"] in cited:
                bad.append(f"{it['fact_id']} is cited by a network object")
            f = next((x for x in state.facts if x.id == it["fact_id"]), None)
            if f is not None and isinstance(f.value, dict) and f.value.get("kind") == "delay_cost":
                bad.append(f"{it['fact_id']} is the delay cost")
            if float(it["evpi_usd"]) != 0.0:
                bad.append(f"{it['fact_id']}: EVPI {it['evpi_usd']} != 0 although nothing cites it")
    return Verdict(check=name, passed=not bad,
                   detail="; ".join(bad) if bad else f"{n} uncited fact(s) have EVPI exactly $0")


def check_mandatory_floor(state: ProjectState, plan, required: list) -> Verdict:
    """`required` = verify_alloc.required_verifications(state, plan) (passed in: this module imports no engine)."""
    name = "verify_mandatory_floor"
    flagged = [f.id for f in state.facts if f.mandatory_verification]
    if required:
        return Verdict(check=name, passed=False,
                       detail="; ".join(f"{r.get('fact_id')}: missing {', '.join(r['missing'])}" for r in required[:5]))
    return Verdict(check=name, passed=True,
                   detail=f"mandatory floor met for the plan ({len(flagged)} fact(s) flagged mandatory in the data)")
