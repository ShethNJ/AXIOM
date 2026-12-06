"""Natural Plan calendar scheduling (DeepMind 2024): deterministic parser + interval solver, NO LLM.

Pipeline: take the final TASK block of `prompt_5shot` (the official inference prompt), parse it with
templated-sentence rules, find the earliest slot of the required length that avoids every busy interval
and every stated "not before / not after / not on" preference, and print it in the format the
official evaluator reads. Scoring uses the official `compute_solve_rate` / `_parse_response`, vendored
verbatim in `np_official_eval.py`.

Honesty notes:
- This exploits the fact that the prompts are generated from a small set of templates. It is a
  legitimate symbolic pipeline, but it is not evidence of language understanding on free text.
- Any sentence the parser does not recognise is a PARSE FAILURE, which is scored as a failure
  (no answer is emitted). Infeasible parses are failures too.
- The parser rules were written by looking at the DEV items only (everything outside the seeded
  held-out 100). The held-out numbers are the headline; dev numbers are reported separately.
"""
from __future__ import annotations

import json
import re
import time

from . import np_official_eval as official
from .common import DATA, seeded_subset, summarise, write_result

SEED = 0
N_EVAL = 100
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_T = r"(\d{1,2}):(\d{2})"
_DUR = {"half an hour": 30, "one hour": 60, "an hour": 60, "1 hour": 60, "30 minutes": 30,
        "one and a half hours": 90, "two hours": 120}


BARE_DAY_RULE = "ban_day"  # or "ignore"; see parse()


class ParseError(ValueError):
    pass


def _min(h: str, m: str) -> int:
    return int(h) * 60 + int(m)


def task_block(prompt: str) -> str:
    return prompt.split("TASK:")[-1].split("SOLUTION:")[0]


def parse(text: str) -> dict:
    """Parse one TASK block into {people, duration, work, days, busy{day:[(s,e)]}, banned{day:[(s,e)]}}."""
    m = re.search(r"You need to schedule a meeting for (.+?) for (.+?) between the work hours of "
                  + _T + " to " + _T + r" on (.+?)\.\s", text)
    if not m:
        raise ParseError("header")
    people = [p.strip() for p in re.split(r",\s*|\s+and\s+", m.group(1)) if p.strip()]
    if m.group(2) not in _DUR:
        raise ParseError(f"duration {m.group(2)!r}")
    duration = _DUR[m.group(2)]
    work = (_min(m.group(3), m.group(4)), _min(m.group(5), m.group(6)))
    days = [d for d in DAYS if re.search(r"\b" + d + r"\b", m.group(7))]
    if not days:
        raise ParseError("days")
    busy: dict[str, list] = {d: [] for d in days}
    banned: dict[str, list] = {d: [] for d in days}
    rest = text[m.end():]
    # split into clauses on ';', newlines and sentence ends
    clauses = [c.strip() for c in re.split(r";|\n|(?<=[a-z0-9])\.\s+|\.$", rest) if c.strip()]
    last_person = None
    banned_last = None
    for c in clauses:
        c = c.rstrip(". ")
        if re.fullmatch(r"Here are the existing schedules for everyone during the days?:?", c):
            continue
        if re.fullmatch(r"Find a time that works for everyone's schedule and constraints", c):
            continue
        if re.fullmatch(r"(The group|\w+) would like to (meet|schedule the meeting) at their earli?e?st availability", c):
            continue  # we always return the earliest feasible slot
        if re.fullmatch(r"\w+?('s calendar is wide open| ?has no meetings| is free) the (entire|whole) (day|week)", c):
            continue  # " ?has": the data contains e.g. "Brianhas no meetings the whole day"
        if BARE_DAY_RULE != "ignore" and c in DAYS and banned_last is not None:
            # generator artefact, e.g. "Adam can not meet on Monday after 10:00. Tuesday." (dev split);
            # read as "... and not on Tuesday" (whole day banned) - rule chosen on dev only.
            banned.setdefault(c, []).append((0, 24 * 60))
            continue
        mb = re.fullmatch(r"(\w+) (?:has meetings|is busy|has blocked their calendar) on (.+)", c)
        if mb:
            last_person = mb.group(1)
            for dm in re.finditer(r"(\w+day) during ((?:" + _T + r" to " + _T + r"(?:, )?)+)", mb.group(2)):
                day = dm.group(1)
                if day not in DAYS:
                    raise ParseError(f"day {day!r}")
                for im in re.finditer(_T + " to " + _T, dm.group(2)):
                    busy.setdefault(day, []).append((_min(im.group(1), im.group(2)), _min(im.group(3), im.group(4))))
            continue
        mp = re.fullmatch(r"(?:(\w+) )?(?:would rather not meet|would like to avoid more meetings|do not want to meet"
                          r"|can not meet|cannot meet) on (\w+day)(?: (before|after) " + _T + ")?", c)
        if mp is None:
            mp = re.fullmatch(r"()(\w+day) (before|after) " + _T, c)  # continuation: "Tuesday before 11:00"
        if mp:
            day, side = mp.group(2), mp.group(3)
            if day not in DAYS:
                raise ParseError(f"day {day!r}")
            if side is None:
                banned.setdefault(day, []).append((0, 24 * 60))
            else:
                t = _min(mp.group(4), mp.group(5))
                # "not after T": the meeting may not extend past T; "not before T": may not start before T
                banned.setdefault(day, []).append((t, 24 * 60) if side == "after" else (0, t))
            banned_last = day
            continue
        raise ParseError(f"unrecognised clause: {c!r}")
    return {"people": people, "duration": duration, "work": work, "days": days, "busy": busy, "banned": banned}


def solve(p: dict, step: int = 30) -> tuple[str, int, int] | None:
    """Earliest (day, start, end) in minutes; meeting must lie within work hours and avoid busy/banned."""
    for day in p["days"]:
        blocks = p["busy"].get(day, []) + p["banned"].get(day, [])
        s = p["work"][0]
        while s + p["duration"] <= p["work"][1]:
            e = s + p["duration"]
            if all(e <= bs or s >= be for bs, be in blocks):
                return day, s, e
            s += step
    return None


def valid(p: dict, day: str, s: int, e: int) -> bool:
    """Does (day, s, e) satisfy every parsed constraint?"""
    if day not in p["days"] or e - s != p["duration"] or s < p["work"][0] or e > p["work"][1]:
        return False
    return all(e <= bs or s >= be for bs, be in p["busy"].get(day, []) + p["banned"].get(day, []))


def parse_slot(text: str) -> tuple[str, int, int] | None:
    day, a, b = official._parse_response(text)
    if not day:
        return None
    return day, int(round(a * 60)), int(round(b * 60))


def fmt(day: str, s: int, e: int) -> str:
    return f"Here is the proposed time: {day}, {s // 60}:{s % 60:02d} - {e // 60}:{e % 60:02d} "


def answer(prompt: str) -> tuple[str, str | None]:
    """(response_text, failure_reason). Parse failures and infeasible parses emit an empty response."""
    try:
        p = parse(task_block(prompt))
    except ParseError as exc:
        return "", f"parse_failure: {exc}"
    sol = solve(p)
    if sol is None:
        return "", "no_feasible_slot"
    return fmt(*sol), None


def load() -> dict:
    with open(DATA / "natural_plan" / "calendar_scheduling.json", encoding="utf-8") as fh:
        return json.load(fh)


def split(data: dict) -> tuple[list[str], list[str]]:
    keys = sorted(data, key=lambda k: int(k.rsplit("_", 1)[1]))
    ev = set(seeded_subset(keys, N_EVAL, SEED))
    return [k for k in keys if k in ev], [k for k in keys if k not in ev]


def _gold_valid(item: dict) -> bool | None:
    try:
        p = parse(task_block(item["prompt_5shot"]))
    except ParseError:
        return None
    g = parse_slot(item["golden_plan"])
    return None if g is None else valid(p, *g)


def _records(data: dict, keys: list[str]) -> list[dict]:
    out = []
    for k in keys:
        item = data[k]
        t = time.perf_counter()
        resp, why = answer(item["prompt_5shot"])
        lat = time.perf_counter() - t
        out.append({
            "id": k, "num_people": int(item["num_people"]), "num_days": int(item["num_days"]),
            "response": resp, "golden_plan": item["golden_plan"], "failure": why,
            "correct": official.compute_solve_rate([resp], [item["golden_plan"]]) == 1.0,
            "gold_valid_under_our_parse": _gold_valid(item),
            "latency_ms": round(lat * 1000, 3),
        })
    return out


def _block(recs: list[dict]) -> dict:
    s = summarise(recs)
    s["official_solve_rate"] = official.compute_solve_rate([r["response"] for r in recs],
                                                           [r["golden_plan"] for r in recs])
    s["parse_failures"] = sum(1 for r in recs if (r["failure"] or "").startswith("parse_failure"))
    s["no_feasible_slot"] = sum(1 for r in recs if r["failure"] == "no_feasible_slot")
    s["wrong_but_gold_also_valid"] = sum(1 for r in recs if not r["correct"] and not r["failure"]
                                         and r["gold_valid_under_our_parse"])
    s["note_wrong_but_gold_also_valid"] = ("our earliest slot satisfies every parsed constraint AND so does the gold "
                                           "slot: the instance has several valid answers and exact match picks one")
    lats = sorted(r["latency_ms"] for r in recs)
    s["latency_ms_median"] = lats[len(lats) // 2] if lats else None
    s["latency_ms_max"] = lats[-1] if lats else None
    s["by_people_days"] = {}
    for pd in sorted({(r["num_people"], r["num_days"]) for r in recs}):
        sub = [r for r in recs if (r["num_people"], r["num_days"]) == pd]
        s["by_people_days"][f"{pd[0]}p_{pd[1]}d"] = {"n": len(sub), "k": sum(r["correct"] for r in sub)}
    return s


def run() -> dict:
    data = load()
    ev, dev = split(data)
    ev_recs, dev_recs = _records(data, ev), _records(data, dev)
    from .common import NATURAL_PLAN_SHA
    payload = {
        "benchmark": "Natural Plan - calendar scheduling (google-deepmind/natural-plan)",
        "revision": NATURAL_PLAN_SHA,
        "system": "deterministic parser + interval solver, no LLM",
        "scoring": "official compute_solve_rate (vendored verbatim); parse failures count as failures",
        "limitation": "exploits templated prompt text; rules written on the dev split only",
        "eval_subset": {"seed": SEED, "n": N_EVAL, "note": "held out: never inspected while writing rules"},
        "eval": _block(ev_recs),
        "dev_900": _block(dev_recs),
        "all_1000_reference": _block(ev_recs + dev_recs),
        "reference_gemini_1_5_pro_5shot_shipped_in_dataset": {
            "what": "official solve rate of the dataset's own `pred_5shot_pro` field (Gemini 1.5 Pro responses "
                    "released by the authors), scored here with the same official function on the same items",
            "eval": official.compute_solve_rate([data[k]["pred_5shot_pro"] for k in ev],
                                                [data[k]["golden_plan"] for k in ev]),
            "all_1000": official.compute_solve_rate([data[k]["pred_5shot_pro"] for k in ev + dev],
                                                    [data[k]["golden_plan"] for k in ev + dev]),
        },
        "inference_cost_usd": 0.0,
        "records_eval": ev_recs,
        "records_dev": dev_recs,
    }
    write_result("natural_plan_calendar_parser_solver.json", payload)
    return payload


if __name__ == "__main__":
    p = run()
    print(p["reference_gemini_1_5_pro_5shot_shipped_in_dataset"])
    for k in ("eval", "dev_900", "all_1000_reference"):
        print(k, json.dumps({x: p[k][x] for x in p[k] if x != "by_people_days"}))
