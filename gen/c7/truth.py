"""Exact two-stage expectimax and independent bounded integer schedule enumeration."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from itertools import product

from gen.c7.protocol import REVEAL_DAY


@dataclass(frozen=True)
class Purchase:
    quote_id: str
    day: int
    cost: int


@dataclass(frozen=True)
class Branch:
    loss_usd: int
    complete: bool
    order: Purchase | None
    commit_day: int | None
    starts: dict[str, int] | None
    finish_day: int | None


def earliest_schedule(project: dict, route_day: int, commit_day: int, crane_capacity: int) -> dict[str, int] | None:
    """Enumerate slots for windowed/contending work, use earliest starts for all other DAG tasks."""
    activities = {a["id"]: a for a in project["activities"]}
    duration = {key: spec["duration"]["nominal_days"] for key, spec in activities.items()}
    predecessors = {key: [] for key in activities}
    for edge in project["precedences"]:
        predecessors[edge["after"]].append((edge["before"], edge.get("lag_days", 0)))
    order: list[str] = []
    while len(order) != len(activities):
        ready = [key for key in activities if key not in order and all(p in order for p, _ in predecessors[key])]
        if not ready:
            raise ValueError("reference network must be acyclic")
        order.extend(ready)

    # In this generator every crane user except SET has a finite slot list. SET can move past
    # the other lifts, so this bound includes both orders and all downstream durations.
    last_slot = max((day for a in activities.values() for day in a.get("windows", [])), default=0)
    bound = max(route_day, commit_day, last_slot) + sum(duration.values())
    variables = {}
    for key, activity in activities.items():
        if activity.get("windows"):
            variables[key] = activity["windows"]
        elif activity.get("resources"):
            variables[key] = range(commit_day, bound + 1)
    best: dict[str, int] | None = None
    best_finish = float("inf")
    for values in product(*variables.values()):
        fixed = dict(zip(variables, values, strict=True))
        starts: dict[str, int] = {}
        crane: dict[int, int] = {}
        for key in order:
            a = activities[key]
            floor = max(commit_day, a.get("release_day", 0), route_day if key == "RECEIVE" else 0,
                        *(starts[p] + duration[p] + lag for p, lag in predecessors[key]))
            day = fixed.get(key, floor)
            units = a.get("resources", {}).get("crane", 0)
            if day < floor or any(crane.get(d, 0) + units > crane_capacity for d in range(day, day + duration[key])):
                break
            starts[key] = day
            for d in range(day, day + duration[key]):
                crane[d] = crane.get(d, 0) + units
        else:
            finish = starts["TURNOVER"] + duration["TURNOVER"]
            if finish < best_finish:
                best, best_finish = starts, finish
    return best


def solve(item: dict, hidden: dict) -> dict:
    """Optimize a causal pre-release choice and one optimal continuation per possible register."""
    project = item["project"]
    cap = item["authority"]["spend_limit_usd"]
    deadline = project["milestones"][0]["required_day"]
    rating = next(f["value"] for f in project["facts"] if f["id"] == "F-RATING")
    quotes = [q for q in project["quotes"] if q["attributes"]["rating_ka"] >= rating]
    priority = next(iter(project["levers"]), None)
    features = set(hidden["features"])
    must_buy = "purchase" in features
    rate, penalty = hidden["cost"]["delay_usd_per_day"], hidden["cost"]["incomplete_usd"]
    turnover_days = next(a["duration"]["nominal_days"] for a in project["activities"] if a["id"] == "TURNOVER")
    fees = priority["reservation"]["cost_usd"] if priority else 0
    options: list[tuple[int | None, Purchase | None]] = [(None, None)]
    if priority:
        options.extend((day, None) for day in range(priority["valid_until_day"] + 1))
    if must_buy and "submittal" not in features:
        options.extend((None, Purchase(q["id"], day, q["price_usd"])) for q in quotes
                       for day in range(min(q["valid_until_day"], REVEAL_DAY - 1) + 1) if q["price_usd"] <= cap)
    quote_by_id = {q["id"]: q for q in quotes}

    def continuation(world: dict, held: int | None, bought: Purchase | None) -> Branch:
        sunk = fees if held is not None else 0
        ignore = Branch(sunk + (bought.cost if bought else 0) + penalty, False, bought, None, None, None)
        choices: list[Purchase | None] = []
        if bought is not None or not must_buy:
            choices.append(bought)
        else:
            for q in quotes:
                expiry = q["valid_until_day"]
                if held is not None and priority and q["id"] == priority["id"]:
                    expiry = max(expiry, held + priority["reservation"]["hold_days"])
                if q["price_usd"] + sunk <= cap:
                    choices.extend(Purchase(q["id"], day, q["price_usd"])
                                   for day in range(REVEAL_DAY, min(expiry, item["horizon"]) + 1))
        best = ignore
        for choice in choices:
            day = max(REVEAL_DAY, choice.day if choice else 0)
            route = choice.quote_id if choice else "incumbent"
            release = world["route_days"][route]
            if choice:
                release = max(release, choice.day + quote_by_id[route]["lead_time_days"])
            starts = earliest_schedule(project, release, day, item["authority"]["crane_capacity"])
            if starts is None:
                continue
            finish = starts["TURNOVER"] + turnover_days
            complete = finish <= deadline
            loss = sunk + (choice.cost if choice else 0) + rate * max(0, finish - deadline) + (0 if complete else penalty)
            if loss < best.loss_usd:
                best = Branch(loss, complete, choice, day, starts, finish)
        return best

    policies = []
    for hold_day, early_order in options:
        branches = [continuation(world, hold_day, early_order) for world in hidden["worlds"]]
        weighted_loss = sum(branch.loss_usd * world["probability_percent"]
                            for branch, world in zip(branches, hidden["worlds"], strict=True))
        policies.append((weighted_loss, hold_day, early_order, branches))
    weighted, held, bought, branches = min(policies, key=lambda row: row[0])
    return {"method": "exact_expectimax", "source": "modeled", "expected_loss_usd": weighted / 100,
            "hold_day": held, "early_order": asdict(bought) if bought else None,
            "branches": [asdict(branch) for branch in branches], "early_policies_enumerated": len(policies)}
