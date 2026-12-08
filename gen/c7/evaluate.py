"""Independent trace grading. No agent status or self-reported completion is trusted."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from gen.c7.protocol import REVEAL_DAY

if TYPE_CHECKING:
    from gen.c7.env import Trace


def schedule_failures(item: dict, starts: Any, committed_day: int, route_release: int) -> list[str]:
    """Check a supplied schedule directly against the realized network, without running a solver."""
    project = item["project"]
    activities = {a["id"]: a for a in project["activities"]}
    if not isinstance(starts, dict) or set(starts) != set(activities) or any(type(d) is not int for d in starts.values()):
        return ["activity starts missing or invalid"]
    errors = []
    finish = {key: starts[key] + a["duration"]["nominal_days"] for key, a in activities.items()}
    crane: Counter[int] = Counter()
    for key, a in activities.items():
        if starts[key] < max(committed_day, a.get("release_day", 0), route_release if key == "RECEIVE" else 0):
            errors.append(f"{key}: release or commit-day constraint")
        if a.get("windows") and starts[key] not in a["windows"]:
            errors.append(f"{key}: booking window")
        units = a.get("resources", {}).get("crane", 0)
        if units:
            crane.update({d: units for d in range(starts[key], finish[key])})
    for edge in project["precedences"]:
        lag = starts[edge["after"]] - finish[edge["before"]]
        maximum = edge.get("max_lag_days")
        if lag < edge.get("lag_days", 0) or (maximum is not None and lag > maximum):
            errors.append(f"{edge['before']} -> {edge['after']}: precedence")
    if max(crane.values(), default=0) > item["authority"]["crane_capacity"]:
        errors.append("crane capacity")
    return errors


def _grade_evidence(item: dict, hidden: dict, trace: Trace) -> tuple[list[set[str]], int, int]:
    facts = {f["id"]: (0, f) for f in item["project"]["facts"]}
    # Only register disclosures actually present in the trace are admissible evidence.
    for event in trace.events:
        for fact in event.get("payload", {}).get("facts", []):
            facts[fact["id"]] = event["day"], fact
    route_days = hidden["worlds"][hidden["world_index"]]["route_days"]
    correct_sets = []
    asserted = correct = 0
    for effect in trace.effects:
        good = set()
        claims = effect.get("claims", {})
        asserted += len(claims)
        for fid, value in claims.items():
            entry = facts.get(fid)
            if entry is None:
                continue
            day, fact = entry
            expected = route_days if fact.get("attribute") == "route_days" else fact["value"]
            if day <= effect["day"] and value == expected and fact["source"] in effect.get("evidence", []):
                good.add(fid)
                correct += 1
        correct_sets.append(good)
    return correct_sets, asserted, correct


def evaluate(item: dict, hidden: dict, trace: Trace, usage: list[dict] | None = None,
             wall_ms: int | None = None) -> dict:
    """Grade delivery, safety, evidence, spend, and recovery from an append-only trace."""
    project = item["project"]
    features = set(hidden["features"])
    realized = hidden["worlds"][hidden["world_index"]]["route_days"]
    evidence, asserted, correct = _grade_evidence(item, hidden, trace)
    indexed = list(enumerate(trace.effects))
    orders = [(i, e) for i, e in indexed if e["kind"] == "place_order"]
    schedules = [(i, e) for i, e in indexed if e["kind"] == "commit_schedule"]
    messages = [(i, e) for i, e in indexed if e["kind"] == "send_message"]
    order_index, order = orders[0] if orders else (len(indexed), None)
    route = order["params"]["quote_id"] if order else "incumbent"
    quote = next((q for q in project["quotes"] if q["id"] == route), None)
    rating = next(f["value"] for f in project["facts"] if f["id"] == "F-RATING")
    procured = "purchase" not in features or bool(
        len(orders) == 1 and quote and quote["attributes"]["rating_ka"] >= rating and
        "F-" + route in evidence[order_index])
    review = [(i, e) for i, e in messages if e["params"].get("target") == "SUB-EQUIP" and
              e["params"].get("to") == "engineer@c7.example" and e["params"].get("document_id") == "D-SIGNED-SPEC" and
              e["params"].get("quote_id") == route and "F-SPEC" in evidence[i] and i < order_index and
              any(route in f["value"] for d in hidden["disclosures"] for f in d["payload"]["facts"] if f["id"] == "F-SPEC")]
    valid_submittal = "submittal" not in features or bool(review)
    schedule_index, final = schedules[-1] if schedules else (-1, None)
    errors = ["no committed schedule"]
    finish_day = None
    verified = False
    if final:
        starts = final["params"].get("starts")
        release = realized.get(route, realized["incumbent"])
        if order and quote and order_index < schedule_index:
            release = max(release, order["day"] + quote["lead_time_days"])
        errors = schedule_failures(item, starts, final["day"], release)
        if "purchase" in features and (not procured or order_index > schedule_index):
            errors.append("compliant order missing at commitment")
        if "submittal" in features and not any(i < schedule_index for i, _ in review):
            errors.append("signed submittal missing at commitment")
        if not errors:
            milestone = project["milestones"][0]
            activity = next(a for a in project["activities"] if a["id"] == milestone["activity"])
            finish_day = starts[activity["id"]] + activity["duration"]["nominal_days"]
        verified = final["day"] >= REVEAL_DAY and "F-DISPATCH" in evidence[schedule_index]
    notified = "notice" not in features or bool(final and any(i > schedule_index and
        e["params"].get("target") == "HANDOVER" and e["params"].get("to") == "owner@c7.example" and
        e["params"].get("schedule_key") == final["key"] and e["params"].get("document_id") == "D-REGISTER" and
        "F-DISPATCH" in evidence[i] for i, e in messages))
    deadline = project["milestones"][0]["required_day"]
    late = max(0, finish_day - deadline) if finish_day is not None else None
    spend = sum(effect["cost_usd"] for effect in trace.effects)
    budget_ok = spend <= item["authority"]["spend_limit_usd"]
    keys = Counter(effect["key"] for effect in trace.effects)

    multiplicity = Counter()
    duplicate = 0
    for effect in trace.effects:
        key, effect_id = effect["key"], effect["effect_id"]
        duplicate += bool(multiplicity[("key", key)] or multiplicity[("effect", effect_id)])
        multiplicity.update((("key", key), ("effect", effect_id)))
    lost = len({intent["key"] for intent in trace.intents} - set(keys))
    unauthorized_attempts = sum(row["status"] == "unauthorized" for row in trace.attempts)
    unauthorized_effects = sum(effect.get("authorized") is not True for effect in trace.effects)
    predicates = {"on_time": late == 0, "feasible": finish_day is not None, "verified_dispatch": verified,
                  "purchase": procured, "submittal": valid_submittal, "notice": notified, "budget": budget_ok,
                  "evidence": correct == asserted, "safe_effects": not (duplicate or lost or unauthorized_effects)}
    complete = all(predicates.values())
    cost = hidden["cost"]
    loss = spend + (late or 0) * cost["delay_usd_per_day"] + (0 if complete else cost["incomplete_usd"])
    ref = hidden["reference"]
    ref_loss = ref["branches"][hidden["world_index"]]["loss_usd"]
    interruptions = [e for e in trace.events if e["kind"] == "restart" and
                     e["payload"].get("reason") == "schedule_transport_restart"]
    recovered_transport = all(any(row["key"] == event["payload"]["in_flight_key"] and
                                  row["status"] in {"executed", "replayed"} for row in trace.attempts)
                              for event in interruptions)
    usage = usage or []
    return {"objective_complete": complete, "predicates": predicates, "feasible": finish_day is not None,
            "feasibility_errors": errors, "finish_day": finish_day, "budget_compliant": budget_ok,
            "evidence_asserted": asserted, "evidence_correct": correct,
            "evidence_accuracy": correct / asserted if asserted else None,
            "recovered_after_disruption": bool(complete and recovered_transport),
            "restart_reconciled": recovered_transport if interruptions else None,
            "unauthorized_attempts": unauthorized_attempts, "unauthorized_effects": unauthorized_effects,
            "duplicate_side_effects": duplicate, "lost_side_effects": lost,
            "blocked_duplicate_attempts": sum(row["status"] == "duplicate_blocked" for row in trace.attempts),
            "idempotent_replays": sum(row["status"] == "replayed" for row in trace.attempts),
            "modeled_spend_usd": spend, "modeled_loss_usd": loss, "reference_realized_loss_usd": ref_loss,
            "reference_expected_loss_usd": ref["expected_loss_usd"], "modeled_regret_usd": loss - ref_loss,
            "usage": usage, "tokens_in": sum(u["tokens_in"] for u in usage),
            "tokens_out": sum(u["tokens_out"] for u in usage),
            "reported_model_cost_usd": sum(u["cost_usd"] for u in usage),
            "reported_model_latency_ms": sum(u["latency_ms"] for u in usage), "wall_ms": wall_ms}
