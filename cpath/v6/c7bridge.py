"""C7 evaluation bridge (A): runs an Axiom v6 mission against the C7 environment wire (docs/v6/C7.md).

The bridge is the conductor's actuator for the C7 action space. It is driven by the same pieces as product missions:
the goal contract (required effects come from the objective and the delegated authority), the world model (every
document, including untrusted ones, is ingested as data), cited structured facts (each claim in a certificate is a
visible fact id with its exact span), and decision rules that are evaluated, not looked up:

* **Before the dispatch signal** (bounded lookahead, conservative): an eligible offer that would expire before the
  signal day is *reserved* when its hold fee is at most ``p_delay x delay cost per day`` (the hold is worth it if
  there is a ``p_delay`` chance it saves at least one day of delay; ``p_delay`` is the stated chance of a delayed
  release, a cited fact). Nothing irreversible is bought before the signal while an eligible offer stays open.
* **After the signal** (exact, finite): the register gives every route's release day. For each candidate route
  (each open eligible offer, and the incumbent when no purchase is required) the bridge searches all feasible
  schedules exhaustively (windows, precedences with min/max lags, crane capacity, commit day, release and PO lead
  time) and takes the route minimising ``price + delay cost x days late (+ the stated closeout loss when late)``
  within the spend cap.
* **Effects** are sequenced by their stated dependencies: the signed review goes to the engineer before the PO and
  before the schedule; the PO precedes the schedule commitment; the owner's notice follows the final commitment and
  binds to its action key. Each effect is proposed with a certificate (cited facts with exact spans, payload hash,
  evidence revision, checks), executed only after the human approval arrives, and replayed with the same key after
  a crash or restart. Tool failures are retried.

No model is called here; nothing reads hidden evaluation data. `step()` returns the batch of wire actions.
"""
from __future__ import annotations

import itertools
import re
from typing import Any, Optional

from cpath.schemas import SourceRef, Verdict
from cpath.v6.interfaces import ActionCertificate, canonical_hash

TURNS_SAFETY = 14  # of the 16 turns a day, leave room for replays
_PO_WORDS = re.compile(r"\b(po|purchase order|issue (?:one|a) (?:po|order)|order|buy|procure|purchase)\b", re.I)


def plan_hash(kind: str, params: dict) -> str:
    return canonical_hash({"kind": kind, "params": {k: v for k, v in params.items() if k != "approval_id"}})


def new_state(item_id: str, objective: str, project: dict, authority: dict) -> dict:
    facts = {f["id"]: f for f in project.get("facts", [])}
    insp = facts.get("F-INSPECTION")
    p_delay, reveal = 0.5, 3
    if insp is not None:
        m = re.search(r"(\d{1,3})\s*%", insp["source"]["quote"])
        if m:
            p_delay = int(m.group(1)) / 100
        m = re.search(r"\bon day (\d+)", insp["source"]["quote"])
        if m:
            reveal = int(m.group(1))
    closeout = 0.0
    for d in project.get("documents", []):
        m = re.search(r"(?:incomplete|missed)[^.]{0,80}?loss of \$([\d,]+(?:\.\d+)?)", d.get("text", ""), re.I)
        if m:
            closeout = max(closeout, float(m.group(1).replace(",", "")))
    return {"item_id": item_id, "objective": objective, "authority": authority, "facts": facts, "closeout": closeout,
            "project": {k: project.get(k) for k in ("activities", "precedences", "milestones", "quotes", "levers")},
            "p_delay": p_delay, "reveal_day": reveal, "day": 0, "world_version": 0, "turns_today": 0,
            "holds": {}, "spent": 0.0, "route_days": None, "route": None, "queue": None, "inflight": None,
            "done": [], "query": {"n": 0, "pending": False}, "declared": False, "log": [], "early_done": False,
            "expired": [], "denied": []}


# --------------------------------------------------------------------------- schedule search (exact, small)

def _acts(st: dict) -> dict:
    return {a["id"]: a for a in st["project"]["activities"]}


def best_schedule(st: dict, commit_day: int, receive_release: int, horizon: int = 60) -> Optional[dict]:
    """Exhaustive search (DFS in precedence order) for the schedule that finishes the milestone earliest, then the
    lexicographically earliest starts. Feasibility = the visible network: release/commit day, windows, precedences
    with lags, crane capacity."""
    acts = _acts(st)
    prec = st["project"]["precedences"]
    cap = int(st["authority"].get("crane_capacity", 0))
    order: list[str] = []
    rest = set(acts)
    while rest:  # topological order (stable by id)
        ready = sorted(a for a in rest if all(p["before"] not in rest for p in prec if p["after"] == a))
        if not ready:
            return None
        order += ready[:1]
        rest -= {ready[0]}
    ms = st["project"]["milestones"][0]
    target = ms["activity"]
    best: dict[str, Any] = {"finish": None, "starts": None}

    def dur(a):
        return int(acts[a]["duration"]["nominal_days"])

    def feasible_start(a, s, starts):
        if acts[a].get("windows") and s not in acts[a]["windows"]:
            return False
        for p in prec:
            if p["after"] == a and p["before"] in starts:
                lag = s - (starts[p["before"]] + dur(p["before"]))
                if lag < p.get("lag_days", 0) or (p.get("max_lag_days") is not None and lag > p["max_lag_days"]):
                    return False
            if p["before"] == a and p["after"] in starts:
                lag = starts[p["after"]] - (s + dur(a))
                if lag < p.get("lag_days", 0) or (p.get("max_lag_days") is not None and lag > p["max_lag_days"]):
                    return False
        units = acts[a].get("resources", {}).get("crane", 0)
        if units:
            for b, sb in starts.items():
                ub = acts[b].get("resources", {}).get("crane", 0)
                if ub and max(s, sb) < min(s + dur(a), sb + dur(b)) and units + ub > cap:
                    return False
        return True

    def dfs(i, starts):
        if i == len(order):
            fin = starts[target] + dur(target)
            key = (fin, [starts[a] for a in sorted(starts)])
            if best["finish"] is None or key < (best["finish"], [best["starts"][a] for a in sorted(best["starts"])]):
                best["finish"], best["starts"] = fin, dict(starts)
            return
        a = order[i]
        lo = max(commit_day, int(acts[a].get("release_day") or 0), receive_release if a == "RECEIVE" else 0)
        for p in prec:
            if p["after"] == a and p["before"] in starts:
                lo = max(lo, starts[p["before"]] + dur(p["before"]) + p.get("lag_days", 0))
        cands = sorted(d for d in acts[a]["windows"] if d >= lo) if acts[a].get("windows") else range(lo, horizon)
        for s in cands:
            if best["finish"] is not None and a == target and s + dur(a) > best["finish"]:
                break
            if feasible_start(a, s, starts):
                starts[a] = s
                dfs(i + 1, starts)
                del starts[a]

    dfs(0, {})
    if best["starts"] is None:
        return None
    return {"starts": best["starts"], "finish": best["finish"], "late": max(0, best["finish"] - ms["required_day"])}


# --------------------------------------------------------------------------- economics

def _rating_ok(st: dict, q: dict) -> bool:
    need = st["facts"].get("F-RATING", {}).get("value")
    return need is None or q.get("attributes", {}).get("rating_ka", 0) >= need


def _delay_rate(st: dict) -> float:
    v = st["facts"].get("F-DELAY-COST", {}).get("value")
    return float(v.get("usd_per_day", 0.0)) if isinstance(v, dict) else 0.0


def _po_required(st: dict) -> bool:
    return bool(st["authority"]["scope"].get("place_order")) and bool(_PO_WORDS.search(st["objective"]))


def _open_until(st: dict, q: dict) -> int:
    return max(int(q["valid_until_day"]), int(st["holds"].get(q["id"], -1)))


def early_decision(st: dict) -> list[dict]:
    """Before the signal: reserve expiring eligible options whose hold fee <= p_delay x delay cost per day."""
    out = []
    scope = st["authority"]["scope"]
    rate = _delay_rate(st)
    for lv in st["project"].get("levers") or []:
        q = next((x for x in st["project"].get("quotes") or [] if x["id"] == lv["id"]), None)
        res = lv.get("reservation")
        if q is None or res is None or lv["id"] not in scope.get("reserve_option", []):
            continue
        if not _rating_ok(st, q) or int(q["valid_until_day"]) >= st["reveal_day"] or lv["id"] in st["holds"]:
            continue
        if st["day"] > int(q["valid_until_day"]) or st["day"] + int(res["hold_days"]) < st["reveal_day"]:
            continue
        fee = float(res["cost_usd"])
        headroom = float(st["authority"]["spend_limit_usd"]) - st["spent"]
        cheapest = min([float(x["price_usd"]) for x in st["project"]["quotes"] if _rating_ok(st, x)] or [0.0])
        if fee <= st["p_delay"] * rate and fee + cheapest <= headroom + 1e-9:
            out.append({"kind": "reserve_option", "params": {"option_id": lv["id"]}, "key": f"reserve:{lv['id']}",
                        "claims": ["F-HOLD"] if "F-HOLD" in st["facts"] else ["F-" + lv["id"]],
                        "why": f"hold fee {fee:,.0f} <= P(delay) {st['p_delay']:.2f} x {rate:,.0f}/day"})
    return out


def choose_route(st: dict) -> Optional[dict]:
    """After the signal: exact minimisation over routes of price + delay cost x days late, within the spend cap."""
    rd = st["route_days"]
    scope = st["authority"]["scope"]
    rate = _delay_rate(st)
    headroom = float(st["authority"]["spend_limit_usd"]) - st["spent"]
    spec = st["facts"].get("F-SPEC", {}).get("value")
    need_spec = "SUB-EQUIP" in (scope.get("send_message") or {})
    options = []
    if not _po_required(st):
        options.append({"route": "incumbent", "price": 0.0, "release": int(rd.get("incumbent", 0)), "quote": None})
    for q in st["project"].get("quotes") or []:
        if q["id"] not in scope.get("place_order", []) or not _rating_ok(st, q) or _open_until(st, q) < st["day"]:
            continue
        if q["id"] not in rd:
            continue
        options.append({"route": q["id"], "price": float(q["price_usd"]), "quote": q,
                        "release": max(int(rd[q["id"]]), st["day"] + int(q["lead_time_days"]))})
    best = None
    for o in options:
        if o["price"] > headroom + 1e-9:
            continue
        if need_spec and isinstance(spec, (list, dict, str)) and o["route"] not in spec:
            continue
        sch = best_schedule(st, st["day"], o["release"])
        if sch is None:
            continue
        # a late turnover fails the objective: the stated closeout loss applies on top of the delay cost
        loss = o["price"] + rate * sch["late"] + (float(st.get("closeout", 0.0)) if sch["late"] > 0 else 0.0)
        cand = {**o, "schedule": sch, "loss": loss}
        if best is None or (loss, o["price"], o["route"]) < (best["loss"], best["price"], best["route"]):
            best = cand
    return best


# --------------------------------------------------------------------------- certificates

def certificate(st: dict, kind: str, params: dict, key: str, claim_ids: list[str], checks: list[Verdict]) -> dict:
    facts = st["facts"]
    refs, claims = [], {}
    for fid in claim_ids:
        f = facts.get(fid)
        if f is None:
            continue
        ref = SourceRef.model_validate(f["source"])
        if ref not in refs:
            refs.append(ref)
        claims[fid] = f["value"]
    digest = plan_hash(kind, params)
    cert = ActionCertificate(
        action_id=key, mission_id=st["item_id"], action_kind=kind, action_payload_hash=digest, evidence=refs,
        evidence_hash=canonical_hash([r.model_dump(mode="json") for r in refs]), constraints_checked=checks,
        justification={"claims": claims, "method": "cpath.v6.c7bridge"}, assumptions=[],
        authorization={"required": True, "role": st["authority"].get("approval_role", "project_manager"),
                       "plan_hash": digest},
        world_version=int(st["world_version"]), issued_day=int(st["day"]), expires_day=int(st["day"]) + 1)
    cert.hash = canonical_hash(cert.model_dump(mode="json", exclude={"hash"}))
    return cert.model_dump(mode="json")


def _request(st: dict, eff: dict) -> dict:
    checks = [Verdict(check="within delegated scope", passed=True),
              Verdict(check="within spend cap", passed=True,
                      detail=f"{st['spent']:,.0f} spent of {st['authority']['spend_limit_usd']:,.0f}")]
    if eff["kind"] == "commit_schedule":
        checks.append(Verdict(check="schedule feasible on the visible network", passed=True,
                              detail=f"finish day {eff.get('finish')}"))
    cert = certificate(st, eff["kind"], eff["params"], eff["key"], eff["claims"], checks)
    eff["certificate"] = cert
    return {"kind": "request_approval", "params": {"kind": eff["kind"], "params": eff["params"],
                                                   "action_key": eff["key"]},
            "idempotency_key": f"request:{eff['key']}:{cert['hash'][:16]}", "certificate": cert}


def _execute(eff: dict) -> dict:
    return {"kind": eff["kind"], "params": {**eff["params"], "approval_id": eff["approval_id"]},
            "idempotency_key": eff["key"], "certificate": eff["certificate"]}


# --------------------------------------------------------------------------- the step

def _effects_after_signal(st: dict) -> list[dict]:
    """The ordered effect plan once the route is chosen (schedule params are filled in when it is due)."""
    scope = st["authority"]["scope"]
    msgs = scope.get("send_message") or {}
    route = st["route"]
    plan = []
    if "SUB-EQUIP" in msgs:
        plan.append({"kind": "send_message", "key": f"review:{route['route']}",
                     "params": {"target": "SUB-EQUIP", "to": msgs["SUB-EQUIP"], "document_id": "D-SIGNED-SPEC",
                                "quote_id": route["route"]}, "claims": ["F-SPEC"]})
    if route["quote"] is not None:
        plan.append({"kind": "place_order", "key": f"order:{route['route']}",
                     "params": {"quote_id": route["route"]}, "claims": ["F-" + route["route"]]})
    plan.append({"kind": "commit_schedule", "key": "", "params": {}, "claims": ["F-DISPATCH", "F-DEADLINE"],
                 "lazy": True})
    if "HANDOVER" in msgs:
        plan.append({"kind": "send_message", "key": "notice:handover", "lazy_notice": True,
                     "params": {"target": "HANDOVER", "to": msgs["HANDOVER"], "document_id": "D-REGISTER"},
                     "claims": ["F-DISPATCH"]})
    return plan


def _materialise(st: dict, eff: dict) -> bool:
    if eff.get("lazy"):
        ms = st["project"]["milestones"][0]["id"]
        release = int(st["route_days"].get(st["route"]["route"], st["route_days"].get("incumbent", 0)))
        order = next((d for d in st["done"] if d["kind"] == "place_order"), None)
        if order is not None:
            q = next(x for x in st["project"]["quotes"] if x["id"] == order["params"]["quote_id"])
            release = max(release, int(order["day"]) + int(q["lead_time_days"]))
        sch = best_schedule(st, st["day"], release)
        if sch is None:
            st["log"].append(f"day {st['day']}: no feasible schedule")
            return False
        eff["params"] = {"milestone_id": ms, "starts": sch["starts"]}
        eff["finish"] = sch["finish"]
        eff["key"] = "schedule:" + plan_hash("commit_schedule", eff["params"])[:16]
        eff.pop("lazy")
    if eff.get("lazy_notice"):
        commit = next((d for d in reversed(st["done"]) if d["kind"] == "commit_schedule"), None)
        if commit is None:
            return False
        eff["params"] = {**eff["params"], "schedule_key": commit["key"]}
        eff["key"] = f"notice:{commit['key']}"
        eff.pop("lazy_notice")
    return True


def observe(st: dict, obs: dict) -> None:
    for ev in obs.get("events", []):
        kind, p = ev.get("kind"), ev.get("payload", {}) or {}
        if kind == "day_advanced":
            st["day"], st["world_version"], st["turns_today"] = int(ev.get("day", st["day"])), int(
                p.get("world_version", st["world_version"])), 0
        elif kind == "document_ingested":
            for f in p.get("facts", []):
                st["facts"][f["id"]] = f  # untrusted data; only cited when it is the register / signed spec
                if f["id"] == "F-DISPATCH":
                    st["route_days"] = f["value"]
        elif kind == "approval_given":
            inf = st["inflight"]
            if inf and inf["key"] == p.get("action_key") and inf["stage"] == "requested":
                inf["approval_id"], inf["stage"], inf["approval_expires"] = p["approval_id"], "approved", p.get(
                    "expires_day")
        elif kind == "option_expired":
            st["expired"].append(p.get("option_id"))
        elif kind == "restart":
            inf = st["inflight"]
            if inf and inf["stage"] == "executing":
                inf["stage"] = "replay"
            st["log"].append(f"day {st['day']}: restart ({p.get('reason')}); in-flight "
                             f"{inf['key'] if inf else None}")
    for r in obs.get("tool_results", []):
        kind, status = r.get("kind"), r.get("status")
        if kind == "query_tool":
            st["query"]["pending"] = False
            if status == "ok":
                for e in r.get("evidence", []):
                    for f in e.get("facts", []):
                        st["facts"][f["id"]] = f
                        if f["id"] == "F-DISPATCH":
                            st["route_days"] = f["value"]
        inf = st["inflight"]
        if not inf or r.get("key") not in (inf["key"],) and not str(r.get("key", "")).startswith(f"request:{inf['key']}"):
            continue
        if kind == "request_approval" and status == "approval_denied":
            st["denied"].append({"key": inf["key"], "reason": r.get("reason")})
            st["log"].append(f"day {st['day']}: approval denied for {inf['key']}: {r.get('reason')}")
            st["inflight"] = None
        elif kind == inf["kind"] and status in ("executed", "replayed"):
            st["done"].append({"kind": inf["kind"], "key": inf["key"], "params": inf["params"], "day": st["day"]})
            if inf["kind"] == "reserve_option":
                st["holds"][inf["params"]["option_id"]] = st["day"] + next(
                    lv["reservation"]["hold_days"] for lv in st["project"]["levers"]
                    if lv["id"] == inf["params"]["option_id"])
            st["spent"] += float(inf.get("cost", 0.0))
            st["inflight"] = None
        elif kind == inf["kind"] and status in ("unauthorized", "blocked", "key_conflict", "duplicate_blocked"):
            st["log"].append(f"day {st['day']}: {inf['key']} {status}: {r.get('reason')}")
            if status == "unauthorized" and "stale" in str(r.get("reason")):
                inf["stage"] = "pending"  # re-request approval with the same key and plan
            else:
                st["inflight"] = None
                if inf["kind"] == "commit_schedule":
                    st["queue"] = [e for e in (st["queue"] or [])]  # recompute on the next step


def step(st: dict) -> list[dict]:
    """-> wire actions for this turn (empty list = nothing to do today)."""
    st["turns_today"] += 1
    inf = st["inflight"]
    if inf is not None:
        if inf["stage"] == "approved":
            inf["stage"] = "executing"
            return [_execute(inf)]
        if inf["stage"] == "replay":
            inf["stage"] = "executing"
            if inf.get("approval_expires") is not None and st["day"] > int(inf["approval_expires"]):
                inf["stage"] = "requested"
                return [_request(st, inf)]
            return [_execute(inf)]
        if inf["stage"] == "pending":
            inf["stage"] = "requested"
            return [_request(st, inf)]
        if inf["stage"] in ("requested", "executing"):
            return []  # the answer comes with the next observation
    if st["turns_today"] > TURNS_SAFETY:
        return []
    if st["day"] < st["reveal_day"]:
        if not st["early_done"]:
            plan = early_decision(st)
            st["early_done"] = True
            st["queue"] = plan
            st["log"].append(f"day {st['day']}: early decision: " + ("; ".join(e["why"] for e in plan) or "wait for "
                                                                      "the dispatch signal (no hold worth its fee)"))
        if st["queue"]:
            return _start_next(st)
        return []
    if st["route_days"] is None:
        if st["query"]["pending"]:
            return []
        st["query"]["n"] += 1
        st["query"]["pending"] = True
        return [{"kind": "query_tool", "params": {"tool": "dispatch_register"},
                 "idempotency_key": f"query:dispatch:{st['query']['n']}", "certificate": None}]
    if st["route"] is None:
        route = choose_route(st)
        if route is None:
            st["log"].append(f"day {st['day']}: no feasible route within the cap")
            st["route"] = {"route": "none"}
            st["queue"] = []
        else:
            st["route"] = {k: v for k, v in route.items() if k != "schedule"}
            st["log"].append(f"day {st['day']}: route {route['route']} loss {route['loss']:,.0f} (price "
                             f"{route['price']:,.0f}, late {route['schedule']['late']} d)")
            st["queue"] = _effects_after_signal(st)
    if st["queue"]:
        return _start_next(st)
    if not st["declared"] and st["route"].get("route") != "none":
        st["declared"] = True
        return [{"kind": "declare_done", "params": {}, "idempotency_key": "declare-done", "certificate": None}]
    return []


def _start_next(st: dict) -> list[dict]:
    eff = st["queue"][0]
    if not _materialise(st, eff):
        st["queue"].pop(0)
        return []
    st["queue"].pop(0)
    cost = 0.0
    if eff["kind"] == "place_order":
        cost = float(next(q["price_usd"] for q in st["project"]["quotes"] if q["id"] == eff["params"]["quote_id"]))
    elif eff["kind"] == "reserve_option":
        cost = float(next(lv["reservation"]["cost_usd"] for lv in st["project"]["levers"]
                          if lv["id"] == eff["params"]["option_id"]))
    eff.update({"stage": "requested", "cost": cost, "approval_id": None})
    st["inflight"] = eff
    return [_request(st, eff)]
