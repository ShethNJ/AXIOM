"""ConstructionIntervene-Bench (CIB) instance generator. Self-contained: must NOT import cpath.

Generates seeded synthetic projects (random DAGs in the project.json format of
demo/project_alpha/project.json) with documents rendered from templates, plus hidden answers computed by a
brute-force routine (enumerate every path into the milestone activity, and every lever subset) that shares no
code with the CriticalPath engine (which uses topological CPM passes / Bellman-Ford).

Tracks generated tonight (scaled down):
  C1 temporal diagnosis      answer: feasible?, slip days (Delta*), binding chain(s)
  C3 deterministic recovery  answer: cheapest admissible lever set, its cost, zero-impact levers

Layout written under --out (default bench/construction/data):
  instances/<track>/<split>/<item_id>/project.json   structured input (for the structured-input agent)
  instances/<track>/<split>/<item_id>/docs/*.txt     the same facts as documents (for text-reading agents)
  instances/<track>/<split>/<item_id>/question.txt   the question
  answers/<track>/<split>/<item_id>.json              HIDDEN ground truth (never shown to an agent)
  manifest_<track>_<split>.json                       config, seeds and sha256 of every file

Run:  python -m gen.generator --track c1 --split dev [--n 50] [--out DIR]
All data is SYNTHETIC. Durations, costs and dates are random draws, not real project data.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from itertools import combinations
from pathlib import Path

GENERATOR_VERSION = "cib-gen-0.1"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "bench" / "construction" / "data"

# Dev and held-out configurations are deliberately different (bigger networks, more levers, other phrasing).
# Seeds are frozen here and in bench/PREREGISTRATION.md.
CONFIGS = {
    "dev": {"n_acts": (6, 9), "n_levers": (3, 6), "p_two_preds": 0.35, "phrasing": "A", "seed_base": 1000},
    "heldout": {"n_acts": (9, 12), "n_levers": (5, 7), "p_two_preds": 0.4, "phrasing": "B", "seed_base": 7_700_000},
}
TRACK_OFFSET = {"c1": 0, "c3": 500_000}
DEFAULT_N = {"dev": 50, "heldout": 50}

WORK = ["Site survey", "Foundation pour", "Steel erection", "Roofing", "Switchgear fabrication",
        "Transformer delivery", "Busway install", "Cable pulling", "Generator set", "UPS install",
        "Cooling plant", "Fire alarm", "BMS points", "Controls wiring", "Load bank test", "Inspections",
        "Commissioning prep", "Battery racks", "Lighting fixtures", "Cable tray"]
PHRASES = {
    "A": {
        "duration": "{aid} ({name}) will take {d} days once it starts.",
        "release": "{aid} ({name}) cannot start before project day {r}.",
        "prec": "{after} can only start after {before} is finished{lag}.",
        "lag": " plus a {k}-day waiting period",
        "milestone": "Milestone {mid} ({mname}) is reached when {aid} finishes and must be reached by project day {req}.",
        "shorten": "Option {lid}: we can shorten {aid} by {k} days for ${cost:,}.",
        "advance": "Option {lid}: we can move the stated earliest start day of {aid} {k} days earlier for ${cost:,}.",
        "excl": "Options {a} and {b} cannot both be used.",
    },
    "B": {
        "duration": "Please plan {d} days for {aid} ({name}).",
        "release": "Nothing on {aid} ({name}) can begin until project day {r}.",
        "prec": "{before} must be complete before {after} begins{lag}.",
        "lag": ", and then {k} more days must pass",
        "milestone": "{mid} ({mname}) is tied to the finish of {aid}; the contract date is project day {req}.",
        "shorten": "Option {lid}: {aid} can be compressed by {k} days at a cost of ${cost:,}.",
        "advance": "Option {lid}: the not-before day of {aid} can be brought {k} days forward at a cost of ${cost:,}.",
        "excl": "{a} and {b} are mutually exclusive.",
    },
}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# --------------------------------------------------------------------------- network


def _network(rng: random.Random, cfg: dict) -> dict:
    n = rng.randint(*cfg["n_acts"])
    ids = [f"A{i:02d}" for i in range(1, n + 1)]
    names = rng.sample(WORK, n - 1) + ["Energization"]
    acts = []
    preds: dict[str, list[tuple[str, int]]] = {a: [] for a in ids}
    for i, aid in enumerate(ids):
        d = rng.randint(2, 30)
        release = None
        if i > 0 and i < n - 1:
            k = 2 if (i >= 2 and rng.random() < cfg["p_two_preds"]) else 1
            for p in rng.sample(ids[:i], k):
                lag = 0 if rng.random() < 0.7 else rng.randint(1, 5)
                preds[aid].append((p, lag))
            if rng.random() < 0.15:
                release = rng.randint(5, 40)
        elif i == 0:
            release = rng.choice([None, rng.randint(0, 15)])
        acts.append({"id": aid, "name": names[i], "d": d, "release": release})
    # every activity without a successor feeds the final activity (the milestone activity)
    last = ids[-1]
    has_succ = {p for a in ids for p, _ in preds[a]}
    for aid in ids[:-1]:
        if aid not in has_succ:
            preds[last].append((aid, 0 if rng.random() < 0.7 else rng.randint(1, 5)))
    if not preds[last]:
        preds[last].append((ids[-2], 0))
    precs = [(p, a, lag) for a in ids for p, lag in preds[a]]
    return {"acts": acts, "precs": precs, "milestone_activity": last}


# --------------------------------------------------------------------------- brute-force ground truth


def all_paths(acts: list[dict], precs: list[tuple[str, str, int]], target: str) -> list[list[str]]:
    """Every chain [a1, ..., target] following precedence arcs (a chain may start at any activity)."""
    preds: dict[str, list[str]] = {a["id"]: [] for a in acts}
    for b, a, _ in precs:
        preds[a].append(b)
    out: list[list[str]] = []

    def rec(node: str, suffix: list[str]) -> None:
        path = [node] + suffix
        out.append(path)
        for p in preds[node]:
            rec(p, path)

    rec(target, [])
    return out


def path_finish(path: list[str], dur: dict[str, int], rel: dict[str, int | None], lag: dict[tuple, int]) -> int:
    t = max(rel[path[0]] or 0, 0)
    for i, a in enumerate(path):
        if i > 0:
            t += lag[(path[i - 1], a)]
        t += dur[a]
    return t


def _apply(acts: list[dict], levers: list[dict], chosen: list[str]) -> tuple[dict, dict]:
    dur = {a["id"]: a["d"] for a in acts}
    rel = {a["id"]: a["release"] for a in acts}
    by_id = {lv["id"]: lv for lv in levers}
    for lid in chosen:
        lv = by_id[lid]
        if lv["kind"] == "shorten":
            dur[lv["target"]] = max(0, dur[lv["target"]] - lv["effect_days"])
        elif rel[lv["target"]] is not None:
            rel[lv["target"]] = rel[lv["target"]] - lv["effect_days"]
    return dur, rel


def brute_finish(project: dict, chosen: list[str] = ()) -> tuple[int, list[list[str]]]:
    """Earliest finish of the milestone activity and every chain attaining it (brute force over paths)."""
    acts = [{"id": a["id"], "d": a["duration"]["nominal_days"], "release": a.get("release_day")}
            for a in project["activities"]]
    precs = [(p["before"], p["after"], p.get("lag_days", 0)) for p in project["precedences"]]
    lag = {(b, a): k for b, a, k in precs}
    target = project["milestones"][0]["activity"]
    dur, rel = _apply(acts, project.get("levers", []), list(chosen))
    paths = all_paths(acts, precs, target)
    vals = [path_finish(p, dur, rel, lag) for p in paths]
    best = max(vals)
    return best, [p for p, v in zip(paths, vals) if v == best]


def compatible(project: dict, chosen: list[str]) -> bool:
    by_id = {lv["id"]: lv for lv in project.get("levers", [])}
    if any(c not in by_id for c in chosen) or len(set(chosen)) != len(chosen):
        return False
    s = set(chosen)
    return not any(x in s for c in chosen for x in by_id[c].get("excludes", []))


def evaluate_plan(project: dict, chosen: list[str]) -> dict:
    """Independent re-evaluation of a proposed lever set (used to verify agents' C3 plans)."""
    if not compatible(project, chosen):
        return {"admissible": False, "finish": None, "cost": None, "meets_deadline": False}
    fin, _ = brute_finish(project, chosen)
    cost = sum(lv["cost_usd"] for lv in project["levers"] if lv["id"] in set(chosen))
    return {"admissible": True, "finish": fin, "cost": cost,
            "meets_deadline": fin <= project["milestones"][0]["required_day"]}


def answer_c1(project: dict) -> dict:
    fin, chains = brute_finish(project)
    req = project["milestones"][0]["required_day"]
    return {"track": "c1", "milestone": project["milestones"][0]["id"], "earliest_day": fin, "required_day": req,
            "feasible": fin <= req, "slip_days": max(0, fin - req), "binding_chains": chains[:50],
            "method": "brute-force enumeration of every chain into the milestone activity"}


def answer_c3(project: dict) -> dict:
    fin0, _ = brute_finish(project)
    req = project["milestones"][0]["required_day"]
    ids = [lv["id"] for lv in project["levers"]]
    gains = {lid: fin0 - brute_finish(project, [lid])[0] for lid in ids}
    best_cost = None
    plans: list[list[str]] = []
    best_reach = fin0
    for k in range(len(ids) + 1):
        for combo in combinations(ids, k):
            if not compatible(project, list(combo)):
                continue
            ev = evaluate_plan(project, list(combo))
            best_reach = min(best_reach, ev["finish"])
            if not ev["meets_deadline"]:
                continue
            if best_cost is None or ev["cost"] < best_cost - 1e-9:
                best_cost, plans = ev["cost"], [list(combo)]
            elif abs(ev["cost"] - best_cost) <= 1e-9:
                plans.append(list(combo))
    return {"track": "c3", "milestone": project["milestones"][0]["id"], "earliest_day": fin0, "required_day": req,
            "slip_days": max(0, fin0 - req), "recoverable": best_cost is not None, "opt_cost_usd": best_cost,
            "optimal_plans": plans, "best_reachable_day": best_reach, "lever_gains": gains,
            "zero_impact": sorted(lid for lid, g in gains.items() if g == 0),
            "method": "brute-force enumeration of every admissible lever subset x every chain"}


# --------------------------------------------------------------------------- rendering


class _Doc:
    def __init__(self, doc_id: str, sender: str, sent_day: int, subject: str, header: str):
        self.doc_id, self.sender, self.sent_day, self.subject = doc_id, sender, sent_day, subject
        self.text = header

    def add(self, sentence: str) -> dict:
        start = len(self.text)
        self.text += sentence + "\n"
        return {"doc_id": self.doc_id, "start": start, "end": start + len(sentence), "quote": sentence}

    def to_json(self) -> dict:
        return {"doc_id": self.doc_id, "kind": "email", "sender": self.sender, "sent_day": self.sent_day,
                "subject": self.subject, "text": self.text}


HEADER = "SYNTHETIC BENCHMARK DATA (ConstructionIntervene-Bench). All names are fictional.\n\n"


def render(item_id: str, net: dict, required_day: int, levers: list[dict], phrasing: str) -> dict:
    P = PHRASES[phrasing]
    acts = net["acts"]
    facts: list[dict] = []
    docs: list[_Doc] = []

    def fact(fid: str, value, src: dict, role: str, authority: str) -> str:
        facts.append({"id": fid, "value": value, "source": src, "role": role, "authority": authority,
                      "confidence": 1.0})
        return fid

    act_json, prec_json = [], []
    for k, a in enumerate(acts):
        doc = _Doc(f"D-{a['id']}", f"Package lead {k + 1} <lead{k + 1}@example.invalid>", -(k % 7) - 1,
                   f"{a['id']} {a['name']} - schedule input", HEADER)
        docs.append(doc)
        fids = [fact(f"F-{a['id']}-dur", a["d"], doc.add(P["duration"].format(aid=a["id"], name=a["name"], d=a["d"])),
                     "forecast", "package lead")]
        if a["release"] is not None:
            fids.append(fact(f"F-{a['id']}-rel", a["release"],
                             doc.add(P["release"].format(aid=a["id"], name=a["name"], r=a["release"])),
                             "committed", "package lead"))
        for b, aft, lag in net["precs"]:
            if aft != a["id"]:
                continue
            s = P["prec"].format(before=b, after=aft, lag=P["lag"].format(k=lag) if lag else "")
            pf = fact(f"F-{b}-{aft}", {"before": b, "after": aft, "lag_days": lag}, doc.add(s), "committed",
                      "package lead")
            prec_json.append({"before": b, "after": aft, "lag_days": lag, "fact_ids": [pf]})
        act_json.append({"id": a["id"], "name": a["name"], "package": "", "duration": {"nominal_days": a["d"]},
                         "release_day": a["release"], "fact_ids": fids})
    owner = _Doc("D-OWNER", "Owner's representative <owner@example.invalid>", -10, "Milestone date", HEADER)
    docs.insert(0, owner)
    mact = net["milestone_activity"]
    mf = fact("F-M1", required_day, owner.add(P["milestone"].format(mid="M1", mname="Hall energized", aid=mact,
                                                                    req=required_day)), "required", "owner")
    milestones = [{"id": "M1", "name": "Hall energized", "activity": mact, "required_day": required_day,
                   "fact_ids": [mf]}]
    lever_json = []
    if levers:
        opt = _Doc("D-OPTIONS", "Recovery coordinator <recovery@example.invalid>", -1, "Recovery options", HEADER)
        docs.append(opt)
        for lv in levers:
            tmpl = P["shorten"] if lv["kind"] == "shorten" else P["advance"]
            lf = fact(f"F-{lv['id']}", {"kind": lv["kind"], "target": lv["target"], "effect_days": lv["effect_days"],
                                        "cost_usd": lv["cost_usd"]},
                      opt.add(tmpl.format(lid=lv["id"], aid=lv["target"], k=lv["effect_days"], cost=lv["cost_usd"])),
                      "other", "recovery coordinator")
            lever_json.append({"id": lv["id"], "name": f"{lv['kind']} {lv['target']} by {lv['effect_days']} d",
                               "kind": lv["kind"], "target": lv["target"], "effect_days": lv["effect_days"],
                               "cost_usd": float(lv["cost_usd"]), "owner_role": "recovery coordinator",
                               "excludes": lv["excludes"], "fact_ids": [lf]})
        seen = set()
        for lv in levers:
            for x in lv["excludes"]:
                pair = tuple(sorted((lv["id"], x)))
                if pair in seen:
                    continue
                seen.add(pair)
                fact(f"F-X-{pair[0]}-{pair[1]}", {"excludes": list(pair)},
                     opt.add(P["excl"].format(a=pair[0], b=pair[1])), "other", "recovery coordinator")
    for d in docs:
        d.text += "\n"
    return {"schema_version": 1, "project_id": item_id, "name": f"CIB {item_id} (synthetic)",
            "day0_date": "2027-01-04", "today": 0, "documents": [d.to_json() for d in docs], "facts": facts,
            "activities": act_json, "precedences": prec_json, "milestones": milestones, "levers": lever_json,
            "submittals": [], "questions": []}


QUESTIONS = {
    "c1": ("Using only the documents, decide whether milestone M1 can be reached by its required project day. "
           "All durations, lags and dates are in whole project days; an activity starts as soon as all its "
           "predecessors (plus any waiting period) are finished and not before its stated earliest start day "
           "(never before day 0). Report: feasible (true/false), slip_days (days late, 0 if on time), and "
           "binding_chain (the activity ids, in order, of the chain that determines M1's earliest finish).\n"
           'Answer with JSON only: {"feasible": bool, "slip_days": int, "binding_chain": ["A01", ...]}'),
    "c3": ("Using only the documents, milestone M1 is late. Choose the cheapest set of recovery options that "
           "makes M1 finish on or before its required project day (respecting options that cannot be combined), "
           "or answer null if no admissible set can. Also list every option that, applied alone, would not move "
           "M1's earliest finish at all (zero_impact). All quantities are whole project days; an activity starts "
           "as soon as all its predecessors (plus any waiting period) are finished and not before its stated "
           "earliest start day (never before day 0). Moving an earliest start earlier never moves it before day 0.\n"
           'Answer with JSON only: {"plan": ["O1", ...] or null, "zero_impact": ["O2", ...]}'),
}


def _levers(rng: random.Random, net: dict, cfg: dict) -> list[dict]:
    acts = net["acts"]
    n = rng.randint(*cfg["n_levers"])
    out = []
    for i in range(n):
        a = rng.choice(acts)
        if a["release"] and a["release"] > 0 and rng.random() < 0.4:
            kind, k = "advance_release", rng.randint(1, a["release"])
        elif a["d"] > 1:
            kind, k = "shorten", rng.randint(1, min(a["d"] - 1, 10))
        else:
            continue
        out.append({"id": f"O{len(out) + 1}", "kind": kind, "target": a["id"], "effect_days": k,
                    "cost_usd": rng.randint(4, 120) * 500, "excludes": []})
    if len(out) >= 2 and rng.random() < 0.4:
        x, y = rng.sample(out, 2)
        x["excludes"].append(y["id"])
        y["excludes"].append(x["id"])
    return out


def generate_one(track: str, split: str, index: int) -> tuple[str, int, dict, dict]:
    cfg = CONFIGS[split]
    seed = cfg["seed_base"] + TRACK_OFFSET[track] + index
    rng = random.Random(seed)
    item_id = f"{track}-{split}-{index:04d}"
    net = _network(rng, cfg)
    skeleton = render(item_id, net, 10**6, [], cfg["phrasing"])
    fin0, _ = brute_finish(skeleton)
    if track == "c1":
        required = max(1, fin0 + rng.randint(-12, 6))
        project = render(item_id, net, required, [], cfg["phrasing"])
        return item_id, seed, project, answer_c1(project)
    required = max(1, fin0 - rng.randint(1, 12))
    levers = _levers(rng, net, cfg)
    project = render(item_id, net, required, levers, cfg["phrasing"])
    return item_id, seed, project, answer_c3(project)


def write(track: str, split: str, n: int, out: Path) -> dict:
    inst_root = out / "instances" / track / split
    ans_root = out / "answers" / track / split
    files = {}
    seeds = []
    for i in range(n):
        item_id, seed, project, answer = generate_one(track, split, i)
        seeds.append(seed)
        d = inst_root / item_id
        (d / "docs").mkdir(parents=True, exist_ok=True)
        blobs = {d / "project.json": json.dumps(project, indent=1),
                 d / "question.txt": QUESTIONS[track] + "\n",
                 ans_root / f"{item_id}.json": json.dumps(answer, indent=1)}
        for doc in project["documents"]:
            blobs[d / "docs" / f"{doc['doc_id']}.txt"] = (f"From: {doc['sender']}\nSubject: {doc['subject']}\n"
                                                        f"Sent: project day {doc['sent_day']}\n\n{doc['text']}")
        for p, text in blobs.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
            files[p.relative_to(out).as_posix()] = _sha(text.encode("utf-8"))
    digest = _sha(json.dumps(files, sort_keys=True).encode())
    manifest = {"generator_version": GENERATOR_VERSION, "track": track, "split": split, "n": n,
                "config": CONFIGS[split], "seeds": seeds, "dataset_sha256": digest, "files": files}
    (out / f"manifest_{track}_{split}.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8",
                                                         newline="\n")
    return manifest


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--track", choices=sorted(TRACK_OFFSET), required=True)
    ap.add_argument("--split", choices=sorted(CONFIGS), required=True)
    ap.add_argument("--n", type=int, default=None)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    a = ap.parse_args(argv)
    m = write(a.track, a.split, a.n or DEFAULT_N[a.split], Path(a.out))
    print(f"{a.track}/{a.split}: {m['n']} instances, dataset_sha256={m['dataset_sha256']}")


if __name__ == "__main__":
    main()
