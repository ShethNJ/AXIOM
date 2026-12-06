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

        anchored = r.get("_wrap", "anchored") == "anchored"

        def avail(t: int) -> bool:
            # GMT windows can wrap past midnight and are stored mod 24 (e.g. [23, 7], [16, 0]).
            # "modular": available whenever the hour falls in the window, including hour 0..we of day 0.
            # "anchored": each shift starts at ws on a project day, so the tail of a shift that began
            # before the project start (day -1) is not usable. Variant chosen on DEV (see run()).
            if anchored and t < ws:
                return False
            in_work = (t - ws) % 24 < ((we - ws) % 24 or 24)
            in_lunch = (le - ls) % 24 > 0 and (t - ls) % 24 < (le - ls) % 24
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


def structure_answer(r: dict, contiguous: bool = True, weekday_regex: bool = False,
                     wrap: str = "anchored") -> str | None:
    r = dict(r, _wrap=wrap)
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
def _diag_records(rows: list[dict], contiguous: bool, weekday_regex: bool = False,
                  wrap: str = "anchored") -> list[dict]:
    out = []
    for r in rows:
        t = time.perf_counter()
        ans = structure_answer(r, contiguous, weekday_regex, wrap)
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
    variants = [(c, w) for c in (True, False) for w in ("anchored", "modular")]
    for c, w in variants:
        recs = _diag_records(dev["short"] + dev["long"], c, wrap=w)
        dev_scores[(c, w)] = {k: summarise([x for x in recs if x["kind"] == k]) for k in ("short", "long")}
    chosen, wrap = max(variants, key=lambda v: sum(dev_scores[v][k]["k"] for k in ("short", "long")))
    # 2. run the chosen variant once on the held-out seeded subset, and on everything for reference
    eval_recs = _diag_records(ev["short"] + ev["long"], chosen, wrap=wrap)
    all_recs = _diag_records(rows["short"] + rows["long"], chosen, wrap=wrap)
    # 3. same, plus ONE field extracted from the dialogue by regex (weekdays-only), which the
    #    structured annotation of long problems lacks. Regex written on DEV items only.
    eval_wd = _diag_records(ev["short"] + ev["long"], chosen, weekday_regex=True, wrap=wrap)
    all_wd = _diag_records(rows["short"] + rows["long"], chosen, weekday_regex=True, wrap=wrap)
    dev_wd = _diag_records(dev["long"], chosen, weekday_regex=True, wrap=wrap)
    payload = {
        "benchmark": "TCP (Beanbagdzf/TCP)",
        "revision": __import__("bench.public.common", fromlist=["TCP_SHA"]).TCP_SHA,
        "what": "DIAGNOSTIC: exhaustive solver on the dataset's GOLD structured fields. NOT an end-to-end "
                "model score (no dialogue extraction, no LLM).",
        "semantics_variant": {"contiguous_tasks": chosen, "wrapped_shift_windows": wrap},
        "solver_fix_note": ("wave 2 fixed a bug: GMT windows that wrap midnight (e.g. [23, 7], [16, 0]) were "
                            "treated as never available; both wrap readings are now candidates chosen on dev"),
        "variant_selected_on": "dev split (all items not in the seeded eval subset)",
        "dev_scores_by_variant": {f"contiguous={k[0]},wrap={k[1]}": v for k, v in dev_scores.items()},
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


# ----------------------------------------------------------------------------- extraction-accuracy scorer
EXTRACTION_SCHEMA = {
    "description": ("What a model should extract from a TCP dialogue (JSON). Times are LOCAL hours as stated in "
                    "the dialogue plus the agent's UTC offset; long problems use only the day-level fields."),
    "tasks": {"<task name>": "<duration: hours (short) or days (long)>"},
    "dependencies": [["<predecessor task>", "<successor task>"]],
    "agents": {"<agent name>": {
        "working_hours": "[start_hour, end_hour] local (short only)",
        "lunch_break": "[start_hour, end_hour] local (short only)",
        "tz_offset": "hours from GMT, e.g. 2 for EET (short only)",
        "max_consecutive": "int or null", "break_after": "int or null", "break_between": "int or null",
        "unavailable_day": "1-based day number from project start, or null (long only)",
        "weekdays_only": "true/false (long only; NOT in the gold annotation, scored separately)"}},
}

_AGENT_FIELDS = {"short": ("working_hours", "lunch_break", "tz_offset", "max_consecutive", "break_after",
                           "break_between"),
                 "long": ("max_consecutive", "break_after", "break_between", "unavailable_day")}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def _match_names(pred: list[str], gold: list[str]) -> dict[str, str]:
    """Greedy one-to-one match of predicted to gold names: exact normalised first, then token Jaccard >= 0.5."""
    out: dict[str, str] = {}
    left = list(gold)
    for p in pred:
        for g in left:
            if _norm(p) == _norm(g):
                out[p] = g
                left.remove(g)
                break
    for p in pred:
        if p in out:
            continue
        tp = set(_norm(p).split())
        best, score = None, 0.5
        for g in left:
            tg = set(_norm(g).split())
            j = len(tp & tg) / len(tp | tg) if tp | tg else 0.0
            if j >= score:
                best, score = g, j
        if best is not None:
            out[p] = best
            left.remove(best)
    return out


def gold_extraction(r: dict) -> dict:
    """The dataset's gold structure in EXTRACTION_SCHEMA form (no weekdays_only: not annotated)."""
    agents = {}
    for a in r["agents"]:
        c = r["agent_constraints"][a]
        e = {k: c.get(k) for k in ("max_consecutive", "break_after", "break_between")}
        if r["kind"] == "short":
            e.update(working_hours=list(c["working_hours"]), lunch_break=list(c["lunch_break"]),
                     tz_offset=c["tz_offset"])
        else:
            e["unavailable_day"] = (r.get("agent_unavailable_dates") or {}).get(a)
        agents[a] = e
    return {"tasks": dict(r["tasks"]), "dependencies": [list(d) for d in r["dependencies"]], "agents": agents}


def score_extraction(pred: dict | None, r: dict) -> dict:
    """Field-level extraction accuracy of a model's structure against the gold fields of item r.

    Returns task-name recall, duration accuracy, dependency F1, per-agent-field accuracy, `exact`
    (everything right), and `answer_from_extraction_correct` (our solver run on the EXTRACTED structure,
    scored with score_answer). A missing or malformed extraction scores 0 everywhere."""
    gold = gold_extraction(r)
    zero = {"task_recall": 0.0, "duration_acc": 0.0, "dependency_f1": 0.0, "agent_field_acc": 0.0,
            "exact": False, "answer_from_extraction_correct": False, "detail": "no/invalid extraction"}
    if not isinstance(pred, dict) or not isinstance(pred.get("tasks"), dict) or not isinstance(pred.get("agents"), dict):
        return zero
    tmap = _match_names(list(pred["tasks"]), list(gold["tasks"]))
    task_recall = len(set(tmap.values())) / len(gold["tasks"])
    dur_ok = sum(1 for p, g in tmap.items() if _int(pred["tasks"][p]) == gold["tasks"][g])
    duration_acc = dur_ok / len(gold["tasks"])
    pdeps = set()
    for d in pred.get("dependencies") or []:
        if isinstance(d, (list, tuple)) and len(d) == 2 and d[0] in tmap and d[1] in tmap:
            pdeps.add((tmap[d[0]], tmap[d[1]]))
    gdeps = {tuple(d) for d in gold["dependencies"]}
    tp = len(pdeps & gdeps)
    dep_f1 = 1.0 if not pdeps and not gdeps else (2 * tp / (len(pdeps) + len(gdeps)) if tp else 0.0)
    amap = _match_names(list(pred["agents"]), list(gold["agents"]))
    fields = _AGENT_FIELDS[r["kind"]]
    total = len(gold["agents"]) * len(fields)
    ok = 0
    wrong: list[str] = []
    for p, g in amap.items():
        pa = pred["agents"][p] if isinstance(pred["agents"][p], dict) else {}
        for f in fields:
            if _canon(pa.get(f)) == _canon(gold["agents"][g].get(f)):
                ok += 1
            else:
                wrong.append(f"{g}.{f}")
    agent_acc = ok / total
    exact = task_recall == 1 and duration_acc == 1 and dep_f1 == 1 and agent_acc == 1
    ans_ok = False
    try:
        row = _row_from_extraction(pred, r, tmap, amap)
        ans = structure_answer(row, weekday_regex=False)
        ans_ok = ans is not None and score_answer(ans, r["answer"], r["kind"])
    except (KeyError, TypeError, ValueError):
        pass
    return {"task_recall": task_recall, "duration_acc": duration_acc, "dependency_f1": dep_f1,
            "agent_field_acc": agent_acc, "exact": exact, "answer_from_extraction_correct": ans_ok,
            "detail": "wrong: " + ", ".join(wrong[:8]) if wrong else "ok"}


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _canon(v):
    if isinstance(v, (list, tuple)):
        return [(_int(x) if _int(x) is not None else x) for x in v]
    if v in (None, "", 0) and v is not False:
        return None if v in (None, "") else 0
    return _int(v) if _int(v) is not None else v


def _row_from_extraction(pred: dict, r: dict, tmap: dict, amap: dict) -> dict:
    """Build a solver row from an extraction (names mapped to gold names so dependencies line up)."""
    row = {k: r[k] for k in ("kind", "uid", "answer") if k in r}
    row["agents"] = list(r["agents"])
    row["tasks"] = {tmap[p]: int(pred["tasks"][p]) for p in tmap}
    if set(row["tasks"]) != set(r["tasks"]):
        raise ValueError("tasks missing")
    deps = [(tmap[a], tmap[b]) for a, b in (pred.get("dependencies") or []) if a in tmap and b in tmap]
    row["dependency_graph"] = {t: [a for a, b in deps if b == t] for t in row["tasks"]}
    inv = {g: p for p, g in amap.items()}
    if set(inv) != set(r["agents"]):
        raise ValueError("agents missing")
    cons, unav = {}, {}
    for g in r["agents"]:
        pa = pred["agents"][inv[g]]
        c = {k: pa.get(k) for k in ("max_consecutive", "break_after", "break_between") if pa.get(k)}
        if r["kind"] == "short":
            off = int(pa["tz_offset"])
            c["working_hours"] = [(int(x) - off) % 24 for x in pa["working_hours"]]
            c["lunch_break"] = [(int(x) - off) % 24 for x in pa["lunch_break"]]
        cons[g] = c
        unav[g] = pa.get("unavailable_day")
    if r["kind"] == "short":
        row["agent_constraints_gmt"] = cons
        row["project_start_datetime_gmt"] = r["project_start_datetime_gmt"]
    else:
        row["agent_constraints"] = cons
        row["agent_unavailable_dates"] = unav
        row["project_start_date"] = r["project_start_date"]
        row["_weekdays_only"] = [inv_g for inv_g in r["agents"] if pred["agents"][inv[inv_g]].get("weekdays_only")]
    return row
