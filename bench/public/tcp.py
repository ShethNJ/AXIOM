"""TCP (Ding et al., EMNLP 2025; HF Beanbagdzf/TCP): adapter, answer scoring, gold-structure diagnostic.

Two things live here, and they must not be confused:

1. `score_answer` - the answer evaluation. The paper's metric is accuracy (exact match of the final
   completion time: an hour for short problems, a date for long ones). The paper ships no scoring script
   and defines no normalisation, so we normalise only the surface form (we extract a
   `YYYY-MM-DD[ HH:MM]` stamp and compare it with the gold stamp). This is what an LLM run would be scored by.

2. `solve_structure` - the "solver-on-gold-structure" DIAGNOSTIC. It reads the dataset's structured
   fields (tasks, durations, dependencies, agent constraints, unavailable days), which a real system would
   have to extract from the dialogue, and computes the earliest completion by exhaustive search.
   It is NOT an end-to-end model score: it measures (a) whether the structured fields are sufficient to
   reproduce the gold answer and (b) whether our solver's reading of the constraint semantics matches the
   generator's. Mismatches are kept and reported.

Semantics (the paper does not define them formally; the variant is chosen on the DEV split only):
- every task is done by exactly one of the two agents; tasks of one agent do not overlap;
- a successor starts no earlier than all its predecessors end;
- short problems: hourly slots from project start (00:00 GMT); an agent works only inside its daily
  working hours (GMT) and not during lunch; long problems: daily slots from the project start date,
  minus the agent's unavailable day (1-based day number from project start);
- `break_between` b: at least b free slots between any two tasks of that agent;
- `max_consecutive` m / `break_after` r: a run of consecutive busy slots is at most m long, and after a
  run of exactly m the next busy slot is at least r slots later;
- `contiguous=True`: a task occupies consecutive slots; `contiguous=False`: a task may be split around
  unavailable slots (it takes the next d available slots, starting at its start slot).
"""
from __future__ import annotations

import datetime as dt
import itertools
import re
import time
from typing import Any

from .common import DATA, read_jsonl, seeded_subset, summarise, write_result

SEED = 0
N_PER_KIND = 50  # KICKOFF_v5 section 8: 100 seeded items (50 short, 50 long)


# ----------------------------------------------------------------------------- loading
def load(kind: str) -> list[dict]:
    rows = read_jsonl(DATA / "tcp" / f"TCP_{kind}.jsonl")
    for r in rows:
        r["kind"] = kind
        r["uid"] = f"{kind}-{r['index']}"
    return rows


def split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """(eval, dev): eval = seeded 50 per kind (held out), dev = the rest."""
    ev_ids = set(seeded_subset([r["index"] for r in rows], N_PER_KIND, SEED))
    return [r for r in rows if r["index"] in ev_ids], [r for r in rows if r["index"] not in ev_ids]


# ----------------------------------------------------------------------------- answer scoring
_STAMP = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?")


def parse_stamp(text: str) -> tuple | None:
    """Last `YYYY-MM-DD[ HH:MM]` stamp in the text (final answers come last), or None."""
    ms = list(_STAMP.finditer(text or ""))
    if not ms:
        return None
    y, mo, d, h, mi = ms[-1].groups()
    return (int(y), int(mo), int(d)) + ((int(h), int(mi)) if h is not None else ())


def score_answer(response: str, gold: str, kind: str) -> bool:
    """Exact match on the completion time (short: date+hour:minute; long: date). Unparseable = wrong."""
    p, g = parse_stamp(response), parse_stamp(gold)
    if p is None or g is None:
        return False
    if kind == "long":
        return p[:3] == g[:3]
    return len(p) == 5 and p == g


# ----------------------------------------------------------------------------- gold-structure solver
def _available_fn(r: dict, agent: str, kind: str):
    if kind == "short":
        c = r["agent_constraints_gmt"][agent]
        ws, we = c["working_hours"]
        ls, le = c.get("lunch_break") or (0, 0)

        def avail(t: int) -> bool:
            in_work = (t - ws) % 24 < (we - ws)
            in_lunch = le > ls and (t - ls) % 24 < (le - ls)
            return in_work and not in_lunch
        return avail
    u = (r.get("agent_unavailable_dates") or {}).get(agent)
    bad = {int(u) - 1} if u is not None else set()
    if agent in r.get("_weekdays_only", ()):
        d0 = dt.date.fromisoformat(r["project_start_date"])
        return lambda t: t not in bad and (d0 + dt.timedelta(days=t)).weekday() < 5
    return lambda t: t not in bad


_WEEKDAY = re.compile(r"\b(only|restricted to|just|exclusively)\b[^.]{0,40}\bweekdays?\b|\bweekdays? only\b|"
                      r"\bno weekends?\b|\bnot (work|available)[^.]{0,30}\bweekends?\b", re.I)


def weekdays_only_from_dialogue(r: dict) -> list[str]:
    """Agents who state a weekdays-only rule in their own lines (regex on the dialogue text).

    This field is NOT in the dataset's structured annotation; using it makes the diagnostic
    "gold structure + one regex-extracted field"."""
    out = []
    for a in r["agents"]:
        lines = [l for l in r["dialogue"] if l.startswith(a + ":")]
        if any(_WEEKDAY.search(l) for l in lines):
            out.append(a)
    return out


def _occupy(avail, s: int, d: int, contiguous: bool, horizon: int) -> list[int] | None:
    if not avail(s):
        return None
    if contiguous:
        slots = list(range(s, s + d))
        return slots if all(avail(t) for t in slots) else None
    slots, t = [], s
    while len(slots) < d and t < horizon:
        if avail(t):
            slots.append(t)
        t += 1
    return slots if len(slots) == d else None


def _agent_ok(c: dict, tasks: list[list[int]]) -> bool:
    busy = sorted(t for slots in tasks for t in slots)
    if len(busy) != len(set(busy)):
        return False
    b = c.get("break_between")
    if b:
        spans = sorted((min(s), max(s) + 1) for s in tasks)
        for (_, e1), (s2, _) in zip(spans, spans[1:]):
            if s2 - e1 < b:
                return False
    m, rest = c.get("max_consecutive"), c.get("break_after")
    if m:
        runs, start = [], None
        for i, t in enumerate(busy):
            if start is None:
                start = t
            if i + 1 == len(busy) or busy[i + 1] != t + 1:
                runs.append((start, t + 1))
                start = None
        for i, (s, e) in enumerate(runs):
            if e - s > m:
                return False
            if e - s == m and rest and i + 1 < len(runs) and runs[i + 1][0] - e < rest:
                return False
    return True


def solve_structure(r: dict, contiguous: bool = True, horizon: int | None = None) -> int | None:
    """Earliest makespan (slots from project start) by exhaustive search over assignment and start slots."""
    kind = r["kind"]
    horizon = horizon or (96 if kind == "short" else 40)
    tasks = list(r["tasks"])
    dur = {t: int(r["tasks"][t]) for t in tasks}
    preds = {t: list(r["dependency_graph"].get(t, [])) for t in tasks}
    order: list[str] = []
    while len(order) < len(tasks):  # topological order
        for t in tasks:
            if t not in order and all(p in order for p in preds[t]):
                order.append(t)
    agents = list(r["agents"])
    cons = r["agent_constraints_gmt"] if kind == "short" else r["agent_constraints"]
    avail = {a: _available_fn(r, a, kind) for a in agents}
    best = [horizon + 1]

    def dfs(i: int, end: dict, per_agent: dict) -> None:
        if i == len(order):
            best[0] = min(best[0], max(end.values()))
            return
        t = order[i]
        est = max([end[p] for p in preds[t]], default=0)
        for a in agents:
            for s in range(est, best[0]):
                slots = _occupy(avail[a], s, dur[t], contiguous, horizon)
                if slots is None:
                    continue
                e = slots[-1] + 1
                if e >= best[0]:
                    break  # later starts only end later
                cur = per_agent[a] + [slots]
                if not _agent_ok(cons[a], cur):
                    continue
                end[t] = e
                per_agent[a] = cur
                dfs(i + 1, end, per_agent)
                per_agent[a] = cur[:-1]
                del end[t]

    dfs(0, {}, {a: [] for a in agents})
    return best[0] if best[0] <= horizon else None


def structure_answer(r: dict, contiguous: bool = True, weekday_regex: bool = False) -> str | None:
    if weekday_regex and r["kind"] == "long":
        r = dict(r, _weekdays_only=weekdays_only_from_dialogue(r))
    ms = solve_structure(r, contiguous)
    if ms is None:
        return None
    if r["kind"] == "short":
        t0 = dt.datetime.strptime(r["project_start_datetime_gmt"], "%Y-%m-%d %H:%M")
        return (t0 + dt.timedelta(hours=ms)).strftime("%Y-%m-%d %H:%M GMT")
    d0 = dt.date.fromisoformat(r["project_start_date"])
    return (d0 + dt.timedelta(days=ms - 1)).isoformat()


# ----------------------------------------------------------------------------- runner
def _diag_records(rows: list[dict], contiguous: bool, weekday_regex: bool = False) -> list[dict]:
    out = []
    for r in rows:
        t = time.perf_counter()
        ans = structure_answer(r, contiguous, weekday_regex)
        out.append({
            "uid": r["uid"], "kind": r["kind"], "gold": r["answer"], "pred": ans,
            "gold_slots": r.get("min_hours", r.get("min_days")),
            "correct": ans is not None and score_answer(ans, r["answer"], r["kind"]),
            "latency_s": round(time.perf_counter() - t, 4),
        })
    return out


def run() -> dict:
    rows = {k: load(k) for k in ("short", "long")}
    ev, dev = {}, {}
    for k, rs in rows.items():
        ev[k], dev[k] = split(rs)
    # 1. choose the semantics variant on DEV only
    dev_scores = {}
    for contiguous in (True, False):
        recs = _diag_records(dev["short"] + dev["long"], contiguous)
        dev_scores[contiguous] = {k: summarise([x for x in recs if x["kind"] == k]) for k in ("short", "long")}
    chosen = max((True, False), key=lambda c: sum(dev_scores[c][k]["k"] for k in ("short", "long")))
    # 2. run the chosen variant once on the held-out seeded subset, and on everything for reference
    eval_recs = _diag_records(ev["short"] + ev["long"], chosen)
    all_recs = _diag_records(rows["short"] + rows["long"], chosen)
    # 3. same, plus ONE field extracted from the dialogue by regex (weekdays-only), which the
    #    structured annotation of long problems lacks. Regex written on DEV items only.
    eval_wd = _diag_records(ev["short"] + ev["long"], chosen, weekday_regex=True)
    all_wd = _diag_records(rows["short"] + rows["long"], chosen, weekday_regex=True)
    dev_wd = _diag_records(dev["long"], chosen, weekday_regex=True)
    payload = {
        "benchmark": "TCP (Beanbagdzf/TCP)",
        "revision": __import__("bench.public.common", fromlist=["TCP_SHA"]).TCP_SHA,
        "what": "DIAGNOSTIC: exhaustive solver on the dataset's GOLD structured fields. NOT an end-to-end "
                "model score (no dialogue extraction, no LLM).",
        "semantics_variant": {"contiguous_tasks": chosen},
        "variant_selected_on": "dev split (all items not in the seeded eval subset)",
        "dev_scores_by_variant": {str(k): v for k, v in dev_scores.items()},
        "eval_subset": {"seed": SEED, "n_per_kind": N_PER_KIND},
        "eval": {k: summarise([x for x in eval_recs if x["kind"] == k]) for k in ("short", "long")}
                | {"overall": summarise(eval_recs)},
        "all_600_reference": {k: summarise([x for x in all_recs if x["kind"] == k]) for k in ("short", "long")}
                             | {"overall": summarise(all_recs)},
        "plus_weekday_regex": {
            "what": "gold structure + weekdays-only flag regex-extracted from the dialogue (long problems only)",
            "dev_long": summarise(dev_wd),
            "eval": {k: summarise([x for x in eval_wd if x["kind"] == k]) for k in ("short", "long")}
                    | {"overall": summarise(eval_wd)},
            "all_600_reference": {k: summarise([x for x in all_wd if x["kind"] == k]) for k in ("short", "long")}
                                 | {"overall": summarise(all_wd)},
            "records_eval": eval_wd,
        },
        "inference_cost_usd": 0.0,
        "records_eval": eval_recs,
        "records_all": all_recs,
    }
    write_result("tcp_gold_structure_diagnostic.json", payload)
    return payload


if __name__ == "__main__":
    import json
    p = run()
    keys = ("semantics_variant", "dev_scores_by_variant", "eval", "all_600_reference")
    print(json.dumps({k: p[k] for k in keys}, indent=1))
    print(json.dumps({k: v for k, v in p["plus_weekday_regex"].items() if k != "records_eval"}, indent=1))
