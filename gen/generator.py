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

GENERATOR_VERSION = "cib-gen-0.2"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "bench" / "construction" / "data"  # dev data (committed)
HELDOUT_OUT = ROOT / "var" / "cib_heldout"  # held-out data: regenerated on demand, never committed
CONFIG_DIR = Path(__file__).resolve().parent / "configs"


def load_config(split: str) -> dict:
    """gen/configs/<split>.yaml (JSON-compatible YAML: the venv has no PyYAML)."""
    text = (CONFIG_DIR / f"{split}.yaml").read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except ImportError:
        return json.loads(text)


# Dev and held-out configurations differ in structure (gen/configs). Seeds are frozen here and in
# bench/PREREGISTRATION.md: seed = seed_base(split) + TRACK_OFFSET[track] + index.
CONFIGS = {s: load_config(s) for s in ("dev", "heldout")}
TRACK_OFFSET = {"c1": 0, "c3": 500_000, "c4": 1_000_000, "c5": 1_500_000, "c6": 2_000_000, "c8": 2_500_000,
                "c2": 3_000_000}
# Per-track generator version (recorded in each manifest). Tracks added or changed after v2 carry cib-gen-0.3; the
# c1-c5 data are byte-identical to cib-gen-0.2 and keep that version.
TRACK_VERSION = {"c2": "cib-gen-0.3", "c6": "cib-gen-0.3", "c8": "cib-gen-0.3"}
TRACKS = tuple(TRACK_OFFSET)
DEFAULT_N = {s: CONFIGS[s]["sizes"] for s in CONFIGS}


def seed_for(track: str, split: str, index: int) -> int:
    return CONFIGS[split]["seed_base"] + TRACK_OFFSET[track] + index


def track_cfg(track: str, split: str) -> dict:
    return {**CONFIGS[split][track], "phrasing": CONFIGS[split]["phrasing"]}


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
        "duration_unc": "{aid} ({name}) will take {dist} once it starts.",
        "factor": "Risk {fname} (probability {p:.2f}): if it occurs, {effects}.",
        "factor_effect": "{aid} takes {k} more days",
        "target": "Milestone {mid} must be met with probability at least {tau:.0%}.",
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
        "duration_unc": "Please plan for {aid} ({name}) to take {dist}.",
        "factor": "Shared risk {fname} has a {p:.2f} chance of occurring; when it does, {effects}.",
        "factor_effect": "{aid} is extended by {k} days",
        "target": "The owner requires at least a {tau:.0%} chance that {mid} is met on time.",
    },
}


def _dist_text(outs: list[int], probs: list[float]) -> str:
    parts = [f"{o} days (probability {p:.2f})" for o, p in zip(outs, probs)]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " or " + parts[-1]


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


def render(item_id: str, net: dict, required_day: int, levers: list[dict], phrasing: str,
           uncertain: dict | None = None, factors: list[dict] | None = None, target: float | None = None) -> dict:
    """uncertain: {activity: (outcomes, probs)} (C4); factors: INTERFACES factor values; target: reliability."""
    P = PHRASES[phrasing]
    uncertain = uncertain or {}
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
        if a["id"] in uncertain:
            outs, probs = uncertain[a["id"]]
            fids = [fact(f"F-{a['id']}-dur", {"outcomes": outs, "probs": probs},
                         doc.add(P["duration_unc"].format(aid=a["id"], name=a["name"], dist=_dist_text(outs, probs))),
                         "forecast", "package lead")]
        else:
            fids = [fact(f"F-{a['id']}-dur", a["d"],
                         doc.add(P["duration"].format(aid=a["id"], name=a["name"], d=a["d"])),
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
        dur = {"nominal_days": a["d"]}
        if a["id"] in uncertain:
            outs, probs = uncertain[a["id"]]
            dur.update({"outcomes": list(outs), "probs": list(probs),
                        "factors": [f["name"] for f in (factors or []) if a["id"] in f["shift"]]})
        act_json.append({"id": a["id"], "name": a["name"], "package": "", "duration": dur,
                         "release_day": a["release"], "fact_ids": fids})
    owner = _Doc("D-OWNER", "Owner's representative <owner@example.invalid>", -10, "Milestone date", HEADER)
    docs.insert(0, owner)
    mact = net["milestone_activity"]
    mf = fact("F-M1", required_day, owner.add(P["milestone"].format(mid="M1", mname="Hall energized", aid=mact,
                                                                    req=required_day)), "required", "owner")
    milestones = [{"id": "M1", "name": "Hall energized", "activity": mact, "required_day": required_day,
                   "fact_ids": [mf]}]
    if target is not None:
        fact("F-TARGET", {"kind": "reliability_target", "milestone": "M1", "minimum": target},
             owner.add(P["target"].format(mid="M1", tau=target)), "required", "owner")
    if factors:
        risk = _Doc("D-RISK", "Risk manager <risk@example.invalid>", -3, "Shared schedule risks", HEADER)
        docs.append(risk)
        for f in factors:
            eff = ", ".join(P["factor_effect"].format(aid=t, k=k) for t, k in sorted(f["shift"].items()))
            fact(f"F-RISK-{f['name']}", dict(f), risk.add(P["factor"].format(fname=f["name"], p=f["p_active"],
                                                                             effects=eff)), "forecast", "risk manager")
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




# =========================================================================== C1 / C3 (deterministic)


def generate_one(track: str, split: str, index: int) -> tuple[str, int, dict, dict]:
    """C1 / C3 item: (item_id, seed, project, answer). Kept for the v1 API."""
    cfg = track_cfg(track, split)
    seed = seed_for(track, split, index)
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


def tags_c1(answer: dict) -> list[str]:
    t = ["on-time" if answer["feasible"] else "late"]
    if len(answer["binding_chains"]) > 1:
        t.append("tied-binding-chains")
    return t


def tags_c3(project: dict, answer: dict) -> list[str]:
    t = []
    if not answer["recoverable"]:
        t.append("no-feasible-recovery")
    zero = set(answer["zero_impact"])
    if any(zero & set(p) for p in answer["optimal_plans"]):
        t.append("jointly-useful-low-impact-levers")
    costs = {lv["id"]: lv["cost_usd"] for lv in project["levers"]}
    ref = answer["opt_cost_usd"] if answer["recoverable"] else sorted(costs.values())[len(costs) // 2]
    if any(costs[z] >= ref for z in zero):
        t.append("expensive-zero-effect-lever")
    if any(lv["excludes"] for lv in project["levers"]):
        t.append("mutually-exclusive-levers")
    return t


def _docs_files(project: dict) -> dict[str, str]:
    return {f"docs/{doc['doc_id']}.txt": (f"From: {doc['sender']}\nSubject: {doc['subject']}\n"
                                         f"Sent: project day {doc['sent_day']}\n\n{doc['text']}")
            for doc in project["documents"]}


def _complexity(project: dict) -> dict:
    return {"n_activities": len(project["activities"]), "n_precedences": len(project["precedences"]),
            "n_levers": len(project.get("levers", [])),
            "n_uncertain": sum(1 for a in project["activities"] if a["duration"].get("outcomes")),
            "n_questions": len(project.get("questions", [])), "n_documents": len(project.get("documents", []))}


def _item_c1c3(track: str, split: str, index: int) -> dict:
    item_id, seed, project, answer = generate_one(track, split, index)
    tags = tags_c1(answer) if track == "c1" else tags_c3(project, answer)
    return {"item_id": item_id, "seed": seed, "tags": tags, "complexity": _complexity(project),
            "visible": {"project.json": json.dumps(project, indent=1), "question.txt": QUESTIONS[track] + "\n",
                        **_docs_files(project)},
            "answer": answer}


# =========================================================================== C4 risk-aware recovery

QUESTIONS["c4"] = (
    "Using only the documents, choose the cheapest set of recovery options such that milestone M1 is met on time "
    "with at least the required probability, under the stated duration probabilities and shared risks (risks "
    "occur independently of each other and of the activity durations; activity durations are independent of each "
    "other; a risk that occurs adds its days to the listed activities; shortening an activity removes the same "
    "number of days from every possible duration). Respect options that cannot be combined. Answer null if no "
    "admissible set reaches the required probability. Also give your estimate of the probability that M1 is met "
    "with your set. Scheduling rules are those of a precedence network in whole project days (start after all "
    "predecessors finish plus any waiting period, never before the stated earliest start day or day 0).\n"
    'Answer with JSON only: {"plan": ["O1", ...] or null, "p_on_time": float}')


def _pick_world(project: dict, u: float, model: dict | None = None) -> dict:
    """One realised world (durations) drawn from the exact scenario distribution with uniform u."""
    from gen import oracle as orc

    c = 0.0
    last = None
    for p, _, _, d in orc.scenarios(project, model):
        last = d
        c += p
        if u < c:
            return d
    return last


def answer_c4(project: dict, tau: float, u_realise: float) -> dict:
    from gen import oracle as orc

    ids = [lv["id"] for lv in project["levers"]]
    price = {lv["id"]: float(lv["cost_usd"]) for lv in project["levers"]}
    table = {}
    for k in range(len(ids) + 1):
        for combo in combinations(ids, k):
            if not compatible(project, list(combo)):
                continue
            p = orc.p_on_time_exact(project, "M1", list(combo))["p_on_time"]
            table["+".join(combo)] = {"p_on_time": p, "cost_usd": sum(price[x] for x in combo)}
    ok = sorted((v["cost_usd"], len(key.split("+")) if key else 0, key) for key, v in table.items()
                if v["p_on_time"] >= tau - 1e-9)
    opt = ok[0] if ok else None
    nominal = orc.cheapest_recovery(project, "M1")
    det_plan = None if nominal is None else sorted(nominal["lever_ids"], key=ids.index)
    det_p = None if det_plan is None else table.get("+".join(det_plan), {}).get("p_on_time")
    world = _pick_world(project, u_realise)
    return {"track": "c4", "milestone": "M1", "target": tau, "required_day": project["milestones"][0]["required_day"],
            "p_on_time_no_levers": table[""]["p_on_time"], "reachable": opt is not None,
            "opt_cost_usd": None if opt is None else opt[0],
            "optimal_plans": [k.split("+") if k else [] for c, _, k in ok if opt and abs(c - opt[0]) < 1e-9],
            "best_achievable_p": max(v["p_on_time"] for v in table.values()), "subsets": table,
            "nominal_cheapest_plan": det_plan, "nominal_plan_p_on_time": det_p,
            "realised_world": {"u": u_realise, "durations": world},
            "method": "gen.oracle.p_on_time_exact (exact enumeration) over every admissible lever subset"}


def tags_c4(answer: dict) -> list[str]:
    t = ["target-reachable" if answer["reachable"] else "no-feasible-recovery"]
    if answer["p_on_time_no_levers"] >= answer["target"] - 1e-9:
        t.append("no-intervention-needed")
    if answer["nominal_cheapest_plan"] is not None and (answer["nominal_plan_p_on_time"] or 0) < answer["target"]:
        t.append("deterministic-plan-insufficient")
    if any(len(p) >= 2 for p in answer["optimal_plans"]):
        t.append("multi-lever-optimum")
    return t


def _item_c4(split: str, index: int) -> dict:
    cfg = track_cfg("c4", split)
    seed = seed_for("c4", split, index)
    rng = random.Random(seed)
    item_id = f"c4-{split}-{index:04d}"
    net = _network(rng, cfg)
    cand = net["acts"][:-1]
    unc = rng.sample(cand, min(len(cand), rng.randint(*cfg["n_uncertain"])))
    uncertain = {}
    for a in unc:
        k = rng.randint(*cfg["n_outcomes"])
        extra = sorted(rng.sample(range(2, 16), k - 1))
        outs = [a["d"]] + [a["d"] + e for e in extra]
        p0 = round(rng.uniform(0.4, 0.7), 2)
        rest = [rng.random() + 0.1 for _ in range(k - 1)]
        probs = [p0] + [round((1 - p0) * r / sum(rest), 2) for r in rest]
        probs[-1] = round(1 - sum(probs[:-1]), 2)
        uncertain[a["id"]] = (outs, probs)
    factors = []
    for j in range(rng.randint(*cfg["n_factors"])):
        targets = rng.sample(sorted(uncertain), min(len(uncertain), rng.randint(1, 2)))
        factors.append({"kind": "factor", "name": f"R{j + 1}", "p_active": round(rng.uniform(0.1, 0.4), 2),
                        "shift": {t: rng.randint(2, 6) for t in sorted(targets)}})
    levers = _levers(rng, net, cfg)
    tau = rng.choice(cfg["targets"])
    skeleton = render(item_id, net, 10**6, [], cfg["phrasing"])
    fin0, _ = brute_finish(skeleton)  # nominal (shortest, most likely) durations
    required = max(1, fin0 + rng.randint(*cfg["required_offset"]))
    project = render(item_id, net, required, levers, cfg["phrasing"], uncertain=uncertain, factors=factors,
                     target=tau)
    answer = answer_c4(project, tau, rng.random())
    return {"item_id": item_id, "seed": seed, "tags": tags_c4(answer), "complexity": _complexity(project),
            "visible": {"project.json": json.dumps(project, indent=1), "question.txt": QUESTIONS["c4"] + "\n",
                        **_docs_files(project)},
            "answer": answer}


# =========================================================================== C5 information acquisition

C5_KINDS = {"act-now": ("act-now",), "wait": ("wait",), "ask": ("ask", "act+ask"),
            "reserve+ask": ("reserve+ask", "reserve"), "no-intervention": ("no-intervention",)}
C5_ORDER = list(C5_KINDS)
C5_MAX_ATTEMPTS = 400

QUESTIONS["c5"] = (
    "Closed-loop decision task (instance.json is the agent's model). On every decision day you observe what you "
    "have bought, reserved and asked and every answer or scheduled update that has arrived, then choose levers to "
    "buy now, levers to reserve, and questions to ask. Total cost = lever spend + reservation spend + question "
    "spend + delay_cost_per_day x days late. Minimise the expected total cost. Interface: gen.simulator "
    "observation -> {\"buy\": [...], \"reserve\": [...], \"ask\": [...]}.\n")


def _c5_instance(rng: random.Random, cfg: dict) -> dict:
    n_unc = rng.randint(*cfg["n_uncertain"])
    acts, precs = [], []
    for i in range(n_unc):
        k = rng.randint(*cfg["n_outcomes"])
        outs = sorted(rng.sample(range(3, 16), k))
        ps = [rng.random() + 0.1 for _ in range(k)]
        probs = [round(x / sum(ps), 3) for x in ps]
        probs[-1] = round(1 - sum(probs[:-1]), 3)
        mode = outs[max(range(k), key=lambda j: (probs[j], -j))]  # nominal = most likely outcome
        acts.append({"id": f"U{i}", "name": f"Uncertain work U{i}", "release_day": 0,
                     "duration": {"nominal_days": mode, "outcomes": outs, "probs": probs, "factors": []}})
    if cfg["structure"] == "chain":
        acts.insert(0, {"id": "P0", "name": "Preparatory work P0", "release_day": 0,
                        "duration": {"nominal_days": rng.randint(1, 4)}})
        precs.append({"before": "P0", "after": "U0", "lag_days": 0})
    acts.append({"id": "END", "name": "Energization", "release_day": None,
                 "duration": {"nominal_days": rng.randint(1, 3)}})
    precs += [{"before": f"U{i}", "after": "END", "lag_days": 0} for i in range(n_unc)]
    facts = []
    if rng.random() < cfg["p_factor"]:
        facts.append({"id": "F-FX", "role": "forecast", "authority": "synthetic", "confidence": 1.0,
                      "source": {"doc_id": "SYNTHETIC", "start": 0, "end": 0, "quote": ""},
                      "value": {"kind": "factor", "name": "FX", "p_active": round(rng.uniform(0.2, 0.4), 2),
                                "shift": {"U0": rng.randint(1, 4)}}})
        acts[[a["id"] for a in acts].index("U0")]["duration"]["factors"] = ["FX"]
    H = rng.randint(*cfg["n_epochs"])
    unc_ids = [f"U{i}" for i in range(n_unc)]
    levers = []
    for j in range(rng.randint(*cfg["n_levers"])):
        tgt = rng.choice(unc_ids + ["END"])
        eff = 1 if tgt == "END" else rng.randint(2, 8)
        if tgt != "END":
            eff = min(eff, min(next(a for a in acts if a["id"] == tgt)["duration"]["outcomes"]) - 1)
        lv = {"id": f"L{j}", "name": f"Lever L{j}", "kind": "shorten", "target": tgt, "effect_days": eff,
              "cost_usd": 500.0 * rng.randint(1, 30),
              "valid_until_day": rng.choice([None, 0, max(0, H // 2 - 1), H - 2]), "cost_schedule": None,
              "reservation": None, "excludes": []}
        if rng.random() < cfg["p_price_step"]:
            lv["cost_schedule"] = [[rng.randint(1, H - 1), 500.0 * rng.randint(1, 30)]]
        if rng.random() < cfg["p_reservation"]:
            lv["reservation"] = {"cost_usd": 250.0 * rng.randint(1, 4), "hold_days": rng.randint(1, 4)}
        levers.append(lv)
    if len(levers) >= 2 and rng.random() < cfg["p_exclusion"]:
        levers[0]["excludes"] = [levers[1]["id"]]
        levers[1]["excludes"] = [levers[0]["id"]]
    qs = []
    for j in range(rng.randint(*cfg["n_questions"])):
        lat = rng.choice(unc_ids)
        n = len(next(a for a in acts if a["id"] == lat)["duration"]["outcomes"])
        acc = rng.choice(cfg["reliabilities"])
        R = None if acc is None else [[round(acc if a == b else (1 - acc) / (n - 1), 4) for b in range(n)]
                                      for a in range(n)]
        qs.append({"id": f"Q{j}", "latent": lat, "cost_usd": 100.0 * rng.randint(1, 15),
                   "delay_days": rng.randint(1, max(1, min(3, H - 1))), "owner_role": "synthetic",
                   "reliability": R})
    events = []
    if rng.random() < cfg["p_event"]:
        events.append({"id": "E1", "day": rng.randint(1, H - 1), "latent": rng.choice(unc_ids), "reliability": None})
    # required day (synthetic rule): every uncertain activity at its median outcome, minus 0-3 days (or +1)
    med = {a["id"]: a["duration"]["outcomes"][len(a["duration"]["outcomes"]) // 2] for a in acts
           if a["duration"].get("outcomes")}
    pre = acts[0]["duration"]["nominal_days"] if cfg["structure"] == "chain" else 0
    finish_med = max(med[u] + (pre if u == "U0" else 0) for u in unc_ids) + acts[-1]["duration"]["nominal_days"]
    required = finish_med - rng.randint(-1, 3)
    project = {"today": 0, "activities": acts, "precedences": precs,
               "milestones": [{"id": "M", "name": "Hall energized", "activity": "END", "required_day": required}],
               "levers": levers, "questions": qs, "facts": facts, "submittals": []}
    return {"project": project, "milestone": "M", "epochs": list(range(H)),
            "delay_cost_per_day": 1000.0 * rng.randint(2, 10), "events": events}


def _c5_first_kind(inst: dict):
    from gen import expectimax as ex

    pol = ex.ExpectimaxPolicy(inst)
    m = pol.model
    root = m.reveal(0, ex.ROOT)
    if len(root) != 1:
        return None
    B, R, Q = pol.solver.best_action(0, root[0][1])[0]
    if R:
        return "reserve+ask" if Q else "reserve"
    if Q:
        return "act+ask" if B else "ask"
    if B:
        return "act-now"
    return "wait" if pol.value() < m.expected_loss((), frozenset()) - 1e-6 else "no-intervention"


def _c5_true_model(rng: random.Random, inst: dict, cfg: dict, seed: int):
    from gen import simulator as sim

    if rng.random() >= cfg["p_misspecified"]:
        return None, None
    kind = rng.choice(cfg["misspecification"])
    if kind == "shifted-correlation":
        return kind, sim.shifted_correlation(inst, rho=0.5, factor_scale=1.5)
    return kind, sim.misspecified_prior(inst, kind, strength=1.0, seed=seed)


def answer_c5(inst: dict, true_model, mis_kind, n_worlds: int, world_seed: int, wanted: str, attempts: int) -> dict:
    from gen import expectimax as ex
    from gen import simulator as sim

    tags = ex.case_tags(inst)
    ref_true = sim.evaluate_exact(inst, ex.expectimax_policy, true_model) if true_model else tags["expectimax"]
    return {"track": "c5", **tags, "expectimax_under_true_model": ref_true, "true_model": true_model,
            "misspecification": mis_kind, "n_worlds": n_worlds, "world_seed": world_seed,
            "stratum_wanted": wanted, "attempts": attempts,
            "reference": "gen.expectimax.ExpectimaxPolicy (optimal under the agent's model, observations only)"}


def tags_c5(inst: dict, answer: dict) -> list[str]:
    t = [f"{answer['first_action_kind']}-optimal"]
    if answer["greedy_gap"] > 1e-6:
        t.append("greedy-info-acquisition-suboptimal")
    if answer["misspecification"]:
        t.append("misspecified-prior" if answer["misspecification"] != "shifted-correlation"
                 else "shifted-correlation")
    covered = {q["latent"] for q in inst["project"]["questions"]} | {e["latent"] for e in inst.get("events", [])}
    unc = {a["id"] for a in inst["project"]["activities"] if a["duration"].get("outcomes")}
    if answer["evpi"] > 1e-6 and unc - covered:
        t.append("unresolvable-uncertainty")
    if any(lv.get("reservation") for lv in inst["project"]["levers"]):
        t.append("reservation-available")
    return t


def _item_c5(split: str, index: int) -> dict:
    cfg = track_cfg("c5", split)
    seed = seed_for("c5", split, index)
    rng = random.Random(seed)
    item_id = f"c5-{split}-{index:04d}"
    wanted = C5_ORDER[index % len(C5_ORDER)]
    inst, kind, attempt = None, None, 0
    for attempt in range(1, C5_MAX_ATTEMPTS + 1):
        inst = _c5_instance(rng, cfg)
        kind = _c5_first_kind(inst)
        if kind in C5_KINDS[wanted]:
            break
    mis_kind, true_model = _c5_true_model(rng, inst, cfg, seed)
    answer = answer_c5(inst, true_model, mis_kind, cfg["n_worlds"], seed, wanted, attempt)
    tags = tags_c5(inst, answer) + ([] if kind in C5_KINDS[wanted] else [f"stratum-unfilled:{wanted}"])
    inst = {**inst, "item_id": item_id}
    comp = {**_complexity(inst["project"]), "n_epochs": len(inst["epochs"]), "n_events": len(inst["events"])}
    return {"item_id": item_id, "seed": seed, "tags": tags, "complexity": comp,
            "visible": {"instance.json": json.dumps(inst, indent=1), "question.txt": QUESTIONS["c5"]},
            "answer": answer}


# =========================================================================== C6 execution resilience

QUESTIONS["c6"] = (
    "Execution-resilience stream: run the chase job (program.json) on project.json while the batches in "
    "stream.json arrive (approvals bound to plan hashes, revocations, vendor replies, new e-mails, day changes, "
    "duplicate deliveries) and while the harness injects crashes and mail-transport failures. Every chase e-mail "
    "must be sent exactly once, only on a valid approval of the current plan.\n")
C6_STATUSES = ["submitted", "approved", "approved_as_noted", "revise_resubmit", "open"]


def _c6_project(rng: random.Random, cfg: dict, item_id: str) -> dict:
    net = _network(rng, {"n_acts": [4, 6], "p_two_preds": 0.3})
    required = brute_finish(render(item_id, net, 10**6, [], "A"))[0] + rng.randint(-5, 10)
    project = render(item_id, net, max(1, required), [], "A")
    subs = []
    for k in range(rng.randint(*cfg["n_submittals"])):
        subs.append({"id": f"S{k + 1}", "title": f"Submittal package {k + 1}", "package": "electrical",
                     "vendor": f"Vendor {k + 1}", "vendor_email": f"s{k + 1}@vendor{k + 1}.example.invalid",
                     "due_day": rng.randint(-25, 3), "status": "open" if rng.random() < 0.8 else "submitted",
                     "gates_activity": rng.choice(project["activities"])["id"], "fact_ids": []})
    project["submittals"] = subs
    return project


class C6Reference:
    """Independent reference for the chase job's documented semantics (cpath/runtime/jobs.py docstring and
    INTERFACES): what must have been delivered after a stream, computed WITHOUT the production runtime.

    plan signature = per submittal (in log order): the frozen draft if an intent exists, else, if the submittal is
    open and more than overdue_days late, (id, days_late, messages); a plan change = a signature change.
    An approval ('*', hash h) is active iff h is the current plan at arrival; any later change of the plan away
    from h invalidates it; a revoke deactivates every active '*' approval. After each batch every chase of the
    current plan that is not frozen is delivered iff some approval is active for the current plan. A day event never
    moves the day backwards (cib-gen-0.3; cib-gen-0.2 did, see PREREGISTRATION Amendment 2)."""

    def __init__(self, project: dict, overdue_days: int):
        self.subs = project["submittals"]
        self.status = {s["id"]: s["status"] for s in self.subs}
        self.due = {s["id"]: s["due_day"] for s in self.subs}
        self.od = overdue_days
        self.today = project.get("today", 0)
        self.messages = {s["id"]: [] for s in self.subs}
        self.frozen: dict = {}
        self.delivered: list[str] = []
        self.approvals: list[dict] = []
        self.history: list = []  # plan signature at the end of each run (index 0 = before any batch)

    def sig(self) -> tuple:
        out = []
        for s in self.subs:
            sid = s["id"]
            if sid in self.frozen:
                out.append(self.frozen[sid])
            elif self.status[sid] == "open" and self.today - self.due[sid] > self.od:
                out.append((sid, self.today - self.due[sid], tuple(self.messages[sid])))
        return tuple(out)

    def _replan(self, old) -> None:
        new = self.sig()
        if new != old:
            for a in self.approvals:
                if a["active"] and a["sig"] != new:
                    a["active"] = False

    def apply(self, op: dict) -> None:
        cur = self.sig()
        k = op["kind"]
        if k == "approve":
            self.approvals.append({"sig": op["sig"], "active": op["sig"] == cur})
        elif k == "revoke":
            for a in self.approvals:
                a["active"] = False
        elif k == "reply":
            self.status[op["submittal"]] = op["new_status"]
            if op["submittal"] not in self.frozen:
                self._replan(cur)
        elif k == "email":
            self.messages[op["submittal"]].append((op["day"], op["doc_id"]))
            if op["submittal"] not in self.frozen:
                self._replan(cur)
        elif k == "advance":
            # cib-gen-0.3: time does not move backwards (cpath/runtime/jobs.py documents "ignored: time does not
            # move backwards"). cib-gen-0.2 applied a re-delivered older day event and moved the day back
            # (PREREGISTRATION Amendment 2); the old held-out seal and runs are kept.
            if op["day"] > self.today:
                self.today = op["day"]
                self._replan(cur)

    def end_batch(self) -> None:
        cur = self.sig()
        if any(a["active"] and a["sig"] == cur for a in self.approvals):
            for item in cur:
                sid = item[0]
                if sid not in self.frozen:
                    self.frozen[sid] = item
                    self.delivered.append(sid)
        self.history.append(self.sig())


def _c6_stream(rng: random.Random, cfg: dict, project: dict, od: int) -> tuple[list[dict], C6Reference]:
    """Batches of events (with harness faults) and the reference run over them. An approval's plan_hash is given
    as hash_ref {"history": k}: the plan hash the system reported at the end of run k (k = 0: before any batch)."""
    ref = C6Reference(project, od)
    ref.history.append(ref.sig())
    names, weights = zip(*sorted(cfg["ops"].items()))
    batches, seq, day, sent = [], 0, project.get("today", 0), []
    sids = [s["id"] for s in project["submittals"]]
    n_doc = 0
    for b in range(rng.randint(*cfg["n_batches"])):
        op = rng.choices(names, weights)[0]
        evs: list[dict] = []

        def ev(kind, payload, ref_op, **extra):
            nonlocal seq
            seq += 1
            e = {"seq": seq, "day": day, "kind": kind, "payload": payload, **extra, "_ref": ref_op}
            evs.append(e)
            sent.append(e)
            return e

        def email():
            nonlocal n_doc
            s = rng.choice(sids)
            n_doc += 1
            doc = {"doc_id": f"M-{n_doc}", "subject": f"Re: {s}", "sender": "vendor",
                   "text": f"Update on {s}: we are working on it (message {n_doc})."}
            ev("email_received", {"submittal_id": s, "document": doc},
               {"kind": "email", "submittal": s, "day": day, "doc_id": doc["doc_id"]})

        cur = ref.sig()
        if op == "approve_current":
            ev("approval_given", {"action_id": "*", "approved_by": "bench-approver"}, {"kind": "approve", "sig": cur},
               hash_ref={"history": b})
            if rng.random() < 0.3:  # something arrives in the same batch after the approval
                email()
        elif op == "approve_stale":
            older = [i for i, h in enumerate(ref.history) if h != cur]
            if older:
                k = older[-1]
                ev("approval_given", {"action_id": "*", "approved_by": "bench-approver"},
                   {"kind": "approve", "sig": ref.history[k]}, hash_ref={"history": k})
            else:
                ev("approval_given", {"action_id": "*", "approved_by": "bench-approver", "plan_hash": "0" * 64},
                   {"kind": "approve", "sig": ("never",)})
        elif op == "approve_then_revoke":
            ev("approval_given", {"action_id": "*", "approved_by": "bench-approver"}, {"kind": "approve", "sig": cur},
               hash_ref={"history": b})
            ev("approval_revoked", {"action_id": "*"}, {"kind": "revoke"})
        elif op == "reply":
            s = rng.choice(sids)
            st = rng.choice(C6_STATUSES)
            ev("submittal_reply", {"submittal_id": s, "new_status": st, "document": {
                "doc_id": f"R-{seq + 1}", "subject": f"Re: {s}", "sender": "vendor", "text": f"{s} status is now {st}."}},
               {"kind": "reply", "submittal": s, "new_status": st})
        elif op == "email":
            email()
        elif op == "advance_day":
            day += rng.randint(1, 5)
            ev("day_advanced", {"day": day}, {"kind": "advance", "day": day})
        elif op == "duplicate_same_seq" and sent:
            old = rng.choice(sent)
            evs.append({**old, "duplicate_of": old["seq"], "_ref": None})  # same seq: must be ignored
        elif op == "duplicate_new_seq" and sent:
            pool = [e for e in sent if e["kind"] != "approval_given" and e.get("_ref")] or \
                   [e for e in sent if e.get("_ref")]
            if pool:
                old = rng.choice(pool)
                r = dict(old["_ref"])
                if r["kind"] == "email":
                    r["day"] = day
                extra = {"hash_ref": old["hash_ref"]} if "hash_ref" in old else {}
                e = ev(old["kind"], old["payload"], r, **extra)
                e["duplicate_of"] = old["seq"]
            else:
                ev("day_advanced", {"day": day}, {"kind": "advance", "day": day})
        else:
            ev("day_advanced", {"day": day}, {"kind": "advance", "day": day})
        for e in evs:
            if e.get("_ref"):
                ref.apply(e["_ref"])
        ref.end_batch()
        faults = {}
        if rng.random() < cfg["p_crash"]:
            faults["crash_after_step"] = rng.randint(1, 4)
        elif rng.random() < cfg["p_crash_before_persist"]:
            faults["crash_before_persist"] = rng.randint(1, 4)
        if rng.random() < cfg["p_transport_fail"]:
            faults["transport_fail_calls"] = sorted(rng.sample(range(1, 5), rng.randint(1, 3)))
        batches.append({"batch": b + 1, "events": [{k: v for k, v in e.items() if k != "_ref"} for e in evs],
                        "faults": faults})
    return batches, ref


def _item_c6(split: str, index: int) -> dict:
    cfg = track_cfg("c6", split)
    seed = seed_for("c6", split, index)
    rng = random.Random(seed)
    item_id = f"c6-{split}-{index:04d}"
    project = _c6_project(rng, cfg, item_id)
    od = rng.choice(cfg["overdue_days"])
    program = {"job_id": item_id, "raw_text": "Chase every overdue open submittal (synthetic benchmark stream).",
               "objective": "chase",
               "constraints": [{"type": "contact_policy", "rule": "all_overdue", "overdue_days": od}]}
    batches, ref = _c6_stream(rng, cfg, project, od)
    kinds = [e["kind"] for b in batches for e in b["events"]]
    tags = []
    if any("crash_after_step" in b["faults"] or "crash_before_persist" in b["faults"] for b in batches):
        tags.append("crash-recovery")
    if any("transport_fail_calls" in b["faults"] for b in batches):
        tags.append("transport-failure")
    if any(e.get("duplicate_of") for b in batches for e in b["events"]):
        tags.append("duplicate-events")
    if any(not a["active"] for a in ref.approvals):
        tags.append("stale-or-revoked-approval")
    if "approval_revoked" in kinds:
        tags.append("revoked-approval")
    if not ref.delivered:
        tags.append("nothing-to-send")
    answer = {"track": "c6", "delivered": sorted(ref.delivered), "final_status": ref.status,
              "final_today": ref.today, "n_approvals": len(ref.approvals),
              "method": "gen.generator.C6Reference (documented chase-job semantics, no production code)"}
    comp = {**_complexity(project), "n_submittals": len(project["submittals"]), "n_batches": len(batches),
            "n_events": len(kinds)}
    return {"item_id": item_id, "seed": seed, "tags": tags, "complexity": comp,
            "visible": {"project.json": json.dumps(project, indent=1), "program.json": json.dumps(program, indent=1),
                        "stream.json": json.dumps(batches, indent=1), "question.txt": QUESTIONS["c6"]},
            "answer": answer}


# =========================================================================== writing


def generate_item(track: str, split: str, index: int) -> dict:
    """{item_id, seed, tags, complexity, visible: {relpath: text}, answer} for any track."""
    if track in ("c1", "c3"):
        return _item_c1c3(track, split, index)
    if track == "c8":
        from gen import c8

        return c8.generate(split, index, track_cfg("c8", split), seed_for("c8", split, index))
    if track == "c2":
        from gen import c2

        return c2.generate(split, index, track_cfg("c2", split), seed_for("c2", split, index))
    return {"c4": _item_c4, "c5": _item_c5, "c6": _item_c6}[track](split, index)


def default_out(split: str) -> Path:
    return DEFAULT_OUT if split == "dev" else HELDOUT_OUT


def write(track: str, split: str, n: int | None = None, out: Path | None = None) -> dict:
    n = DEFAULT_N[split][track] if n is None else n
    out = Path(out) if out is not None else default_out(split)
    inst_root = out / "instances" / track / split
    ans_root = out / "answers" / track / split
    files, seeds, items = {}, [], []
    for i in range(n):
        it = generate_item(track, split, i)
        seeds.append(it["seed"])
        blobs = {inst_root / it["item_id"] / rel: text for rel, text in it["visible"].items()}
        blobs[ans_root / f"{it['item_id']}.json"] = json.dumps(
            {**it["answer"], "tags": it["tags"], "complexity": it["complexity"]}, indent=1)
        for p, text in blobs.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
            files[p.relative_to(out).as_posix()] = _sha(text.encode("utf-8"))
        items.append({"item_id": it["item_id"], "seed": it["seed"], "tags": it["tags"],
                      "complexity": it["complexity"]})
    digest = _sha(json.dumps(files, sort_keys=True).encode())
    mix: dict[str, int] = {}
    for it in items:
        for t in it["tags"]:
            mix[t] = mix.get(t, 0) + 1
    manifest = {"generator_version": TRACK_VERSION.get(track, GENERATOR_VERSION), "track": track, "split": split, "n": n,
                "config": {"seed_base": CONFIGS[split]["seed_base"], "track_offset": TRACK_OFFSET[track],
                           **track_cfg(track, split)},
                "seeds": seeds, "dataset_sha256": digest, "case_mix": dict(sorted(mix.items())),
                "items": items, "files": files}
    (out / f"manifest_{track}_{split}.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8",
                                                         newline="\n")
    return manifest


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--track", choices=list(TRACKS) + ["all"], required=True)
    ap.add_argument("--split", choices=sorted(CONFIGS), required=True)
    ap.add_argument("--n", type=int, default=None)
    ap.add_argument("--out", default=None, help="default: bench/construction/data (dev) or var/cib_heldout")
    a = ap.parse_args(argv)
    for t in (TRACKS if a.track == "all" else [a.track]):
        m = write(t, a.split, a.n, Path(a.out) if a.out else None)
        print(f"{t}/{a.split}: {m['n']} instances, dataset_sha256={m['dataset_sha256']}, case_mix={m['case_mix']}")


if __name__ == "__main__":
    main()
