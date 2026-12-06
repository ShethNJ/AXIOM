"""CIB C8: decision-critical verification under a fixed budget (hypothesis H4). Self-contained: must NOT import cpath.

An item is a small synthetic project whose schedule depends on AMBIGUOUS facts (a delivery date that can be read
two or three ways, an engineering status that may or may not add rework, a contract date). Each fact has stated
reading probabilities (visible), and on misspecified items a different hidden TRUE distribution. Each fact can be
verified by a menu of options (visible, `options.json`):

  check        free deterministic check (cost 0, no delay): answers "consistent with the recorded reading" for
               certain when the recorded reading is true, and with probability h otherwise (partially informative)
  model        second-model re-read: accuracy 0.90, USD 0.01, no delay (the platform's published synthetic
               constants for a model re-read; the same for every fact)
  human        project engineer confirms against the source: accuracy 0.95-0.99, USD 60-250, 0-2 days
  stakeholder  ask the sender / engineer of record / counsel: accuracy 0.80-0.95, USD 15-80, 1-3 days

A selection S (a set of option ids) must cost <= the budget and contain a human-level option (human or
stakeholder) on every fact flagged mandatory_verification (engineering / legal), whatever its value.

Decision semantics (documented in question.txt; the gold implements exactly these):
  * Today is day 0. A recovery option (lever) ordered on day t executes on day t + 1 (approval latency 1 day); a
    lever with valid_until_day 1 can only be ordered today. Lever prices are constant. A lever's effect does not
    depend on the day it is bought.
  * All verification answers of S arrive on day D = max delay of S. If D > 0, the decision maker may commit now to
    levers that would no longer be orderable on day D (those with valid_until_day < D + 1), then, once every
    answer is in, buy any further compatible levers still orderable. If D = 0 the whole decision is made today.
  * Loss = verification spend + lever spend + usd_per_day x max(0, finish(M1) - required_day(M1)), where finish
    and required day depend on the TRUE readings of the facts.
  * Facts are independent; each option's answer depends only on its own fact's true reading (matrix R[r, y]).
  * The decision after the answers is Bayes-optimal under the STATED probabilities (the decision maker cannot know
    the hidden truth); expectations for scoring are taken under the TRUE probabilities. On items without
    misspecification the two coincide.

Gold (brute force, shares no code with cpath): enumerate every subset of (fact, option) pairs within the budget that
meets the mandatory floor; for each, enumerate every joint reading profile and every joint answer (answers that
give proportional likelihood vectors are merged: they lead to the same posterior and decision), every admissible
commit-now set and every compatible lever set; schedules come from gen.generator's path enumeration. The gold
selection minimises the expected loss under the stated model (ties: lower cost, fewer options, then ids). Zero-cost
zero-delay options are weakly dominant (Blackwell) and are always included in candidate gold selections; every
other subset is evaluated. A system's selection is scored by the same evaluator (`C8Model.evaluate`).
"""
from __future__ import annotations

import math
import random
from datetime import date, timedelta
from itertools import combinations, product

import numpy as np

from gen import generator as G

TRACK = "c8"
LATENCY = 1
MODEL_OPTION = {"level": "model", "by": "second model (re-read)", "cost_usd": 0.01, "delay_days": 0,
                "accuracy": 0.90}
TIE_USD = 0.01  # selection match tolerance (stated-model expected loss)
STRATA = ["irrelevant-uncertainty", "decisive-low-uncertainty", "budget-binding", "nothing-worth-verifying",
          "mandatory-binds", "misspecified-probabilities"]
STRATUM_TAG = {"irrelevant-uncertainty": "high-uncertainty-irrelevant-fact",
               "decisive-low-uncertainty": "low-uncertainty-decisive-fact",
               "budget-binding": "budget-binding", "nothing-worth-verifying": "nothing-worth-verifying",
               "mandatory-binds": "mandatory-binds", "misspecified-probabilities": "misspecified-probabilities"}
DAY0 = "2027-01-04"
STATUS_LABELS = ["approved", "approved as noted (rework)", "revise and resubmit"]
QUESTION = (
    "Decision-critical verification (structured input: project.json and options.json). Some facts in the project "
    "are ambiguous: each has stated readings with probabilities (Fact.alternatives). options.json lists the "
    "verification options for each fact (cost in USD, delay in days, answer matrix R[reading][answer]), the "
    "verification budget, and the facts flagged mandatory_verification. Choose the set of verification options to "
    "buy now. Rules: total option cost <= budget; every mandatory fact gets at least one human-level option "
    "(human or stakeholder), whatever its value. After the answers arrive (day D = the longest delay chosen), the "
    "recovery options (levers) are chosen to minimise expected loss = lever spend + delay cost per day x days late "
    "at milestone M1; a lever ordered on day t executes on day t+1, and a lever valid until day 1 can only be "
    "ordered today (it may be committed today, before the answers, if D > 0). Minimise expected verification "
    "spend + lever spend + delay cost.\n"
    'Answer with JSON only: {"selection": ["F-AMB1/human", ...]}\n')


# --------------------------------------------------------------------------- instance generation


def _iso(day: int) -> str:
    return (date.fromisoformat(DAY0) + timedelta(days=day)).isoformat()


def _split_probs(rng: random.Random, k: int, p0: float) -> list[float]:
    rest = [rng.random() + 0.2 for _ in range(k - 1)]
    ps = [round(p0, 3)] + [round((1 - p0) * r / sum(rest), 3) for r in rest]
    ps[-1] = round(1 - sum(ps[:-1]), 3)
    return ps


def _sym(k: int, acc: float) -> list[list[float]]:
    off = (1.0 - acc) / (k - 1)
    rows = [[off] * k for _ in range(k)]
    for a in range(k):
        rows[a][a] = 1.0 - off * (k - 1)  # exact row sums
    return rows


def _add_sentence(doc: dict, sentence: str) -> dict:
    start = len(doc["text"])
    doc["text"] += sentence + "\n"
    return {"doc_id": doc["doc_id"], "start": start, "end": start + len(sentence), "quote": sentence}


def _knobs(stratum: str, cfg: dict) -> dict:
    k = {"p0": cfg["p0"], "rate": cfg["rate_usd_per_day"], "req_offset": cfg["req_offset"],
         "budget_factor": cfg["budget_factor"], "p_mandatory_status": cfg["p_mandatory_status"],
         "p_mandatory_contract": cfg["p_mandatory_contract"], "p_contract": cfg["p_contract"], "misspecified": False}
    if stratum == "irrelevant-uncertainty":
        k["p0"] = [0.45, 0.6]
    elif stratum == "decisive-low-uncertainty":
        k["p0"] = [0.85, 0.95]
        k["rate"] = [cfg["rate_usd_per_day"][1] / 2, cfg["rate_usd_per_day"][1] * 2]
    elif stratum == "budget-binding":
        k["budget_factor"] = [0.0, 0.35]
    elif stratum == "nothing-worth-verifying":
        k["rate"] = [cfg["rate_usd_per_day"][0] / 3, cfg["rate_usd_per_day"][0]]
        k["req_offset"] = [cfg["req_offset"][1] + 2, cfg["req_offset"][1] + 10]
    elif stratum == "mandatory-binds":
        k["p_mandatory_status"], k["p_mandatory_contract"], k["p_contract"] = 1.0, 1.0, 0.6
        k["budget_factor"] = [0.2, 0.9]
    elif stratum == "misspecified-probabilities":
        k["misspecified"] = True
    return k


def _nominal_schedule(item_id: str, net: dict) -> tuple[dict, set]:
    """Early start of every activity and the activities on a binding chain into the milestone (brute force)."""
    skel = G.render(item_id, net, 10**6, [], "A")
    _, chains = G.brute_finish(skel)
    acts = [{"id": a["id"], "d": a["d"], "release": a["release"]} for a in net["acts"]]
    lag = {(b, a): k for b, a, k in net["precs"]}
    dur = {a["id"]: a["d"] for a in acts}
    rel = {a["id"]: a["release"] for a in acts}
    es = {a["id"]: max(G.path_finish(p, dur, rel, lag) for p in G.all_paths(acts, net["precs"], a["id"])) - a["d"]
          for a in acts}
    return es, {x for c in chains for x in c}


def _instance(rng: random.Random, cfg: dict, item_id: str, knobs: dict) -> tuple[dict, dict, dict]:
    """(project, options, truth). project/options are visible; truth is hidden."""
    net = G._network(rng, {"n_acts": cfg["n_acts"], "p_two_preds": cfg["p_two_preds"]})
    acts = net["acts"]
    by_id = {a["id"]: a for a in acts}
    n_f = min(rng.randint(*cfg["n_facts"]), len(acts))
    contract = rng.random() < knobs["p_contract"]
    es, critical = _nominal_schedule(item_id, net)
    pool = list(acts)
    targets = []
    for _ in range(n_f - (1 if contract else 0)):  # facts sit mostly (not only) on the nominal critical chains
        w = [3.0 if a["id"] in critical else 1.0 for a in pool]
        a = rng.choices(pool, w)[0]
        pool.remove(a)
        targets.append(a)
    specs = []
    for a in targets:
        kind = "date" if rng.random() < 0.5 else "status"
        k = 3 if rng.random() < cfg["p_three_readings"] else 2
        if kind == "date":
            if a["release"] is None or a["release"] < es[a["id"]] - 3:
                a["release"] = max(1, es[a["id"]] + rng.randint(-2, 1))  # a delivery date that can bind
            r0 = a["release"]
            alts = set()
            while len(alts) < k - 1:
                d = rng.randint(3, 14) if (r0 < 4 or rng.random() < 0.7) else -rng.randint(2, r0)
                if r0 + d != r0 and r0 + d >= 0:
                    alts.add(r0 + d)
            vals = [r0] + sorted(alts)
            specs.append({"kind": "date", "activity": a["id"], "field": "release_day", "values": vals})
        else:
            d0 = a["d"]
            d1 = d0 + rng.randint(2, 8)
            vals = [d0, d1] + ([d1 + rng.randint(3, 10)] if k == 3 else [])
            specs.append({"kind": "status", "activity": a["id"], "field": "duration_days", "values": vals})
    # required day: the nominal finish (recorded readings) plus an offset
    skel = G.render(item_id, net, 10**6, [], "A")
    fin0, _ = G.brute_finish(skel)
    req = max(8, fin0 + rng.randint(*knobs["req_offset"]))
    if contract:
        k = 3 if rng.random() < cfg["p_three_readings"] else 2
        alts = set()
        while len(alts) < k - 1:
            d = rng.choice([1, -1]) * rng.randint(3, 10)
            if req + d >= 8 and d != 0:
                alts.add(req + d)
        specs.insert(0, {"kind": "contract", "activity": None, "field": "required_day",
                         "values": [req] + sorted(alts)})
    rate = float(round(math.exp(rng.uniform(math.log(knobs["rate"][0]), math.log(knobs["rate"][1]))) / 10) * 10)
    # levers (constant prices; some only orderable today)
    levers = []
    for j in range(rng.randint(*cfg["n_levers"])):
        if j == 0 and rng.random() < 0.6:
            a = by_id[net["milestone_activity"]]
        else:
            a = rng.choices(acts, [3.0 if x["id"] in critical else 1.0 for x in acts])[0]
        if a["release"] and a["release"] > 0 and rng.random() < 0.4:
            kind, eff = "advance_release", rng.randint(1, min(a["release"], 8))
        elif a["d"] > 1:
            kind, eff = "shorten", rng.randint(1, min(a["d"] - 1, 8))
        else:
            continue
        cost = max(50.0, round(rate * eff * rng.uniform(0.3, 1.5) / 50) * 50.0)
        levers.append({"id": f"O{len(levers) + 1}", "kind": kind, "target": a["id"], "effect_days": eff,
                       "cost_usd": cost, "excludes": [], "_perishable": rng.random() < cfg["p_perishable"]})
    if len(levers) >= 2 and rng.random() < cfg["p_exclusion"]:
        x, y = rng.sample(levers, 2)
        x["excludes"].append(y["id"])
        y["excludes"].append(x["id"])
    project = G.render(item_id, net, req, [{k: v for k, v in lv.items() if not k.startswith("_")} for lv in levers],
                       "A")
    docs = {d["doc_id"]: d for d in project["documents"]}
    owner = docs["D-OWNER"]
    project["facts"].append({"id": "F-DELAY", "value": {"kind": "delay_cost", "milestone": "M1", "usd_per_day": rate},
                             "source": _add_sentence(owner, f"Delay to milestone M1 costs ${rate:,.0f} per day late."),
                             "role": "required", "authority": "owner", "confidence": 1.0})
    if levers:
        opt = docs["D-OPTIONS"]
        for lv, lj in zip(levers, project["levers"]):
            if lv["_perishable"]:
                lj["valid_until_day"] = 1
                fid = f"F-{lv['id']}"
                src = _add_sentence(opt, f"Option {lv['id']} must be ordered today; it cannot be ordered after "
                                         f"project day 0 (it would execute on day 1).")
                project["facts"].append({"id": f"{fid}-valid", "value": {"lever": lv["id"], "valid_until_day": 1},
                                         "source": src, "role": "other", "authority": "recovery coordinator",
                                         "confidence": 1.0})
    # ambiguous facts
    amb = {"doc_id": "D-AMBIG", "kind": "email", "sender": "Document control <control@example.invalid>",
           "sent_day": 0, "subject": "Items that can be read more than one way", "text": G.HEADER}
    project["documents"].append(amb)
    p_lo, p_hi = knobs["p0"]
    facts_out, truth, options = [], {}, []
    for j, sp in enumerate(specs):
        fid = f"F-AMB{j + 1}"
        k = len(sp["values"])
        ps = _split_probs(rng, k, rng.uniform(p_lo, p_hi))
        if sp["kind"] == "date":
            a = by_id[sp["activity"]]
            vals = [{"release_day": v, "date": _iso(v)} for v in sp["values"]]
            labels = [_iso(v) for v in sp["values"]]
            sent = (f"{sp['activity']} ({a['name']}) delivery is written as an ambiguous date; it reads as "
                    + " or ".join(f"{_iso(v)} (project day {v})" for v in sp["values"]) + ".")
            mand = False
            subject, attribute = f"{sp['activity']}.delivery", "date"
        elif sp["kind"] == "status":
            a = by_id[sp["activity"]]
            vals = [{"status": STATUS_LABELS[i], "duration_days": v} for i, v in enumerate(sp["values"])]
            labels = STATUS_LABELS[:k]
            sent = (f"The engineering review status gating {sp['activity']} ({a['name']}) is unclear: "
                    + "; ".join(f"{STATUS_LABELS[i]} means {v} days" for i, v in enumerate(sp["values"])) + ".")
            mand = rng.random() < knobs["p_mandatory_status"]
            subject, attribute = f"{sp['activity']}.status", "status"
        else:
            vals = [{"milestone": "M1", "required_day": v, "date": _iso(v)} for v in sp["values"]]
            labels = [f"project day {v}" for v in sp["values"]]
            sent = ("The contract completion date for M1 is quoted inconsistently: "
                    + " or ".join(f"project day {v}" for v in sp["values"]) + ".")
            mand = rng.random() < knobs["p_mandatory_contract"]
            subject, attribute = "M1.required", "date"
        src = _add_sentence(amb, sent)
        fact = {"id": fid, "value": vals[0], "source": src, "role": "forecast" if sp["kind"] != "contract" else
                "required", "authority": "document control", "confidence": round(ps[0], 3),
                "alternatives": [{"value": v, "probability": p, "note": lab} for v, p, lab in zip(vals, ps, labels)],
                "subject": subject, "attribute": attribute, "mandatory_verification": mand}
        project["facts"].append(fact)
        if sp["kind"] == "contract":
            project["milestones"][0]["fact_ids"].append(fid)
        else:
            next(x for x in project["activities"] if x["id"] == sp["activity"])["fact_ids"].append(fid)
        # verification options
        opts = []
        if sp["kind"] == "date" and rng.random() < cfg["p_check_date"]:
            h = [round(rng.uniform(0.1, 0.5), 2) for _ in range(k - 1)]
            opts.append({"method": "check", "level": "check", "by": "calendar / weekday consistency check",
                         "cost_usd": 0.0, "delay_days": 0,
                         "R": [[1.0, 0.0]] + [[x, round(1.0 - x, 2)] for x in h]})
        opts.append({"method": "model", "level": "model", "by": MODEL_OPTION["by"],
                     "cost_usd": MODEL_OPTION["cost_usd"], "delay_days": 0, "R": _sym(k, MODEL_OPTION["accuracy"])})
        opts.append({"method": "human", "level": "human", "by": "project engineer",
                     "cost_usd": float(5 * rng.randint(12, 50)), "delay_days": rng.choice(cfg["human_delays"]),
                     "R": _sym(k, round(rng.uniform(0.95, 0.99), 3))})
        if rng.random() < cfg["p_stakeholder"]:
            who = {"date": "supplier", "status": "engineer of record", "contract": "owner's counsel"}[sp["kind"]]
            opts.append({"method": "stakeholder", "level": "stakeholder", "by": who,
                         "cost_usd": float(5 * rng.randint(3, 16)), "delay_days": rng.randint(*cfg["stakeholder_delays"]),
                         "R": _sym(k, round(rng.uniform(0.80, 0.95), 3))})
        for o in opts:
            o["option_id"] = f"{fid}/{o['method']}"
            o["fact_id"] = fid
            if o["method"] != "model":  # the model re-read is the platform's built-in option, not a project question
                o["question_id"] = f"Q-{fid}-{o['method']}"
                project["questions"].append({"id": o["question_id"], "latent": fid, "cost_usd": o["cost_usd"],
                                             "delay_days": o["delay_days"], "owner_role": o["by"],
                                             "reliability": o["R"]})
            options.append(o)
        facts_out.append({"fact_id": fid, "kind": sp["kind"], "target": sp["activity"] or "M1",
                          "field": sp["field"], "values": sp["values"], "labels": labels, "stated": ps,
                          "mandatory": mand})
        truth[fid] = ps
    amb["text"] += "\n"
    # budget: the mandatory floor (cheapest human-level option per mandatory fact) + a fraction of the human costs
    floor = sum(min(o["cost_usd"] for o in options if o["fact_id"] == f["fact_id"]
                    and o["level"] in ("human", "stakeholder")) for f in facts_out if f["mandatory"])
    hum = [o["cost_usd"] for o in options if o["level"] == "human"]
    budget = float(5 * round((floor + rng.uniform(*knobs["budget_factor"]) * sum(hum) / max(1, len(hum))
                              * max(1, len(facts_out) / 2)) / 5))
    budget = max(budget, floor)
    mis = None
    if knobs["misspecified"]:
        mis = rng.choice(cfg["misspecification"])
        for f in rng.sample(facts_out, rng.randint(1, len(facts_out))):
            ps = f["stated"]
            k = len(ps)
            if mis == "overconfident":
                p0 = ps[0] * rng.uniform(0.35, 0.7)
            elif mis == "underconfident":
                p0 = ps[0] + (1 - ps[0]) * rng.uniform(0.4, 0.8)
            else:
                p0 = rng.uniform(0.1, 0.9)
            truth[f["fact_id"]] = _split_probs(rng, k, p0)
    options_doc = {"track": "c8", "budget_usd": budget, "approval_latency_days": LATENCY, "today": 0,
                   "milestone": "M1", "delay_cost_usd_per_day": rate,
                   "levers_valid_today_only": [lv["id"] for lv in levers if lv["_perishable"]],
                   "mandatory_facts": [f["fact_id"] for f in facts_out if f["mandatory"]],
                   "facts": [{"fact_id": f["fact_id"], "kind": f["kind"], "target": f["target"],
                              "field": f["field"], "readings": [{"label": lab, "value": v, "probability": p}
                                                                 for lab, v, p in zip(f["labels"], f["values"],
                                                                                      f["stated"])],
                              "mandatory": f["mandatory"]} for f in facts_out],
                   "options": [{k: o[k] for k in ("option_id", "fact_id", "method", "level", "by", "cost_usd",
                                                  "delay_days", "R")} | ({"question_id": o["question_id"]}
                                                                         if "question_id" in o else {})
                               for o in options],
                   "note": "SYNTHETIC. R[r][y] = probability of answer y when reading r is true; readings are in "
                           "the order of the fact's alternatives. The model option is the platform's built-in "
                           "second-model re-read (accuracy 0.90, USD 0.01, no delay)."}
    return project, options_doc, {"true_probabilities": truth, "misspecification": mis}


# --------------------------------------------------------------------------- the decision model (gold evaluator)


class C8Model:
    """Exact expected loss of any verification selection (see module docstring for the semantics)."""

    def __init__(self, project: dict, options: dict, true_probabilities: dict | None = None):
        self.project, self.options = project, options
        self.facts = options["facts"]
        self.fids = [f["fact_id"] for f in self.facts]
        self.k = [len(f["readings"]) for f in self.facts]
        self.budget = float(options["budget_usd"])
        self.mandatory = set(options["mandatory_facts"])
        self.opts = {o["option_id"]: o for o in options["options"]}
        self.rate = float(options["delay_cost_usd_per_day"])
        stated = [np.array([r["probability"] for r in f["readings"]], dtype=float) for f in self.facts]
        stated = [p / p.sum() for p in stated]
        tp = true_probabilities or {}
        true = [np.array(tp.get(f["fact_id"], stated[i]), dtype=float) for i, f in enumerate(self.facts)]
        true = [p / p.sum() for p in true]
        self.profiles = list(product(*[range(k) for k in self.k]))
        self.p = np.array([math.prod(stated[i][r] for i, r in enumerate(pr)) for pr in self.profiles])
        self.q = np.array([math.prod(true[i][r] for i, r in enumerate(pr)) for pr in self.profiles])
        # lever sets (compatible only) and the loss matrix L[profile, A]
        self.levers = project.get("levers", [])
        ids = [lv["id"] for lv in self.levers]
        self.sets = [c for n in range(len(ids) + 1) for c in combinations(ids, n) if G.compatible(project, list(c))]
        self.perishable = {lv["id"] for lv in self.levers if lv.get("valid_until_day") is not None}
        price = {lv["id"]: float(lv["cost_usd"]) for lv in self.levers}
        self.set_cost = np.array([sum(price[x] for x in c) for c in self.sets])
        acts = [{"id": a["id"], "d": a["duration"]["nominal_days"], "release": a.get("release_day")}
                for a in project["activities"]]
        precs = [(p["before"], p["after"], p.get("lag_days", 0)) for p in project["precedences"]]
        self.lag = {(b, a): k for b, a, k in precs}
        self.paths = G.all_paths(acts, precs, project["milestones"][0]["activity"])
        self.L = np.empty((len(self.profiles), len(self.sets)))
        req0 = project["milestones"][0]["required_day"]
        for pi, pr in enumerate(self.profiles):
            acts2 = [dict(a) for a in acts]
            amap = {a["id"]: a for a in acts2}
            req = req0
            for fi, r in enumerate(pr):
                f = self.facts[fi]
                v = f["readings"][r]["value"]
                if f["field"] == "required_day":
                    req = int(v)
                elif f["field"] == "release_day":
                    amap[f["target"]]["release"] = int(v)
                else:
                    amap[f["target"]]["d"] = int(v)
            for si, c in enumerate(self.sets):
                dur, rel = G._apply(acts2, self.levers, list(c))
                fin = max(G.path_finish(p, dur, rel, self.lag) for p in self.paths)
                self.L[pi, si] = self.set_cost[si] + self.rate * max(0, fin - req)
        shape = (len(self.sets), *self.k)
        self._Tp = (self.L * self.p[:, None]).T.reshape(shape)
        self._Tq = (self.L * self.q[:, None]).T.reshape(shape)
        self._groups: dict = {}
        self._values: dict = {}

    # ---------------------------------------------------------------- answers
    def _fact_groups(self, fi: int, oids: tuple) -> np.ndarray:
        """Distinct likelihood directions (summed) of the joint answers of `oids` on fact fi: (g, k)."""
        key = (fi, oids)
        if key not in self._groups:
            k = self.k[fi]
            if not oids:
                self._groups[key] = np.ones((1, k))
            else:
                mats = [np.array(self.opts[o]["R"], dtype=float) for o in oids]
                acc: dict = {}
                for y in product(*[range(M.shape[1]) for M in mats]):
                    lam = np.prod([M[:, y[j]] for j, M in enumerate(mats)], axis=0)
                    s = lam.sum()
                    if s <= 1e-15:
                        continue
                    d = tuple(np.round(lam / s, 12))
                    acc[d] = acc.get(d, 0.0) + lam
                self._groups[key] = np.array(list(acc.values()))
        return self._groups[key]

    def _contract(self, T: np.ndarray, groups: list) -> np.ndarray:
        """T (nA, k_1, ..., k_F) contracted with each fact's answer groups -> (Y, nA)."""
        for g in groups:
            T = np.tensordot(T, g, axes=([1], [1]))  # consumes k_f, appends g_f
        return T.reshape(T.shape[0], -1).T

    def _split(self, sel) -> tuple[list, float, int]:
        by_fact: dict = {}
        cost, delay = 0.0, 0
        for o in sorted(set(sel)):
            op = self.opts[o]
            fi = self.fids.index(op["fact_id"])
            by_fact.setdefault(fi, []).append(o)
            cost += float(op["cost_usd"])
            delay = max(delay, int(op["delay_days"]))
        groups = [self._fact_groups(fi, tuple(by_fact.get(fi, ()))) for fi in range(len(self.facts))]
        return groups, cost, delay

    def _choices(self, delay: int) -> list[tuple[tuple, np.ndarray]]:
        """[(commit-now set A0, admissible lever-set columns)] for answers arriving on day `delay`."""
        key = ("choices", delay)
        if key not in self._groups:
            perish = sorted(lv["id"] for lv in self.levers
                            if delay > 0 and lv.get("valid_until_day") is not None
                            and lv["valid_until_day"] < LATENCY + delay)
            out = []
            for n in range(len(perish) + 1):
                for A0 in combinations(perish, n):
                    cols = np.array([i for i, c in enumerate(self.sets) if set(c) & set(perish) == set(A0)], dtype=int)
                    if len(cols):
                        out.append((A0, cols))
            self._groups[key] = out
        return self._groups[key]

    # ---------------------------------------------------------------- values
    def value(self, sel, groups: list | None = None, delay: int | None = None, cost: float | None = None) -> dict:
        """{"v_stated", "v_true", "commit_now", "cost", "delay"}: expected loss of selection `sel` (option ids)."""
        if groups is None:
            groups, cost, delay = self._split(sel)
        Mp = self._contract(self._Tp, groups)  # (Y, nA): sum_profile P(y, profile) L[profile, A], stated model
        Mq = self._contract(self._Tq, groups)  # the same under the true model
        best = None
        for A0, cols in self._choices(delay):
            sub = Mp[:, cols]
            v = float(sub.min(axis=1).sum())
            if best is None or v < best[0] - 1e-9:
                best = (v, A0, cols[sub.argmin(axis=1)])
        v, A0, pick = best
        vt = float(Mq[np.arange(len(pick)), pick].sum())
        return {"v_stated": cost + v, "v_true": cost + vt, "commit_now": list(A0), "cost": cost, "delay": delay}

    def evpi(self, fis) -> float:
        """Value (stated model) of knowing the true readings of facts `fis` for free, today."""
        none = [np.ones((1, k)) for k in self.k]
        perfect = [np.eye(k) if fi in fis else np.ones((1, k)) for fi, k in enumerate(self.k)]
        return self.value((), none, 0, 0.0)["v_stated"] - self.value((), perfect, 0, 0.0)["v_stated"]

    def feasible(self, sel) -> dict:
        cost = float(sum(self.opts[o]["cost_usd"] for o in set(sel)))
        covered = {self.opts[o]["fact_id"] for o in sel if self.opts[o]["level"] in ("human", "stakeholder")}
        missing = sorted(self.mandatory - covered)
        return {"within_budget": cost <= self.budget + 1e-9, "mandatory_missing": missing, "cost": cost}

    def evaluate(self, sel) -> dict:
        sel = sorted(set(sel))
        unknown = [o for o in sel if o not in self.opts]
        if unknown:
            raise KeyError(f"unknown options {unknown}")
        return {**self.value(sel), **self.feasible(sel)}

    # ---------------------------------------------------------------- gold
    def enumerate_selections(self, budget: float | None, mandatory: bool = True, include_free: bool = True):
        """Every selection within `budget` (None = no limit) meeting the floor; zero-cost zero-delay options are
        always included (weakly dominant)."""
        free = sorted(o for o, op in self.opts.items() if op["cost_usd"] == 0 and op["delay_days"] == 0)
        rest = sorted(o for o in self.opts if o not in free)
        out = []
        for n in range(len(rest) + 1):
            for c in combinations(rest, n):
                cost = sum(self.opts[o]["cost_usd"] for o in c)
                if budget is not None and cost > budget + 1e-9:
                    continue
                sel = tuple(sorted((free if include_free else []) + list(c)))
                if mandatory and self.feasible(sel)["mandatory_missing"]:
                    continue
                out.append(sel)
        return out

    def cached_value(self, sel) -> dict:
        key = tuple(sorted(set(sel)))
        if key not in self._values:
            self._values[key] = self.value(key)
        return self._values[key]

    def best(self, sels) -> tuple[tuple, dict, list]:
        vals = [(self.cached_value(s), s) for s in sels]
        key = lambda vs: (round(vs[0]["v_stated"], 9), vs[0]["cost"], len(vs[1]), vs[1])  # noqa: E731
        vals.sort(key=key)
        v0 = vals[0][0]["v_stated"]
        tied = [s for v, s in vals if v["v_stated"] <= v0 + TIE_USD]
        return vals[0][1], vals[0][0], tied


def answer_c8(model: C8Model, truth: dict) -> dict:
    sels = model.enumerate_selections(model.budget, mandatory=True)
    gold, gv, tied = model.best(sels)
    nom_sels = model.enumerate_selections(model.budget, mandatory=False)
    _, nv, _ = model.best(nom_sels)
    nothing = model.value(())
    evpi = {fid: model.evpi({i}) for i, fid in enumerate(model.fids)}
    evpi_all = model.evpi(set(range(len(model.fids))))
    # budget binds: an option outside the gold selection that does not fit would lower the expected loss
    binds = []
    for o, op in model.opts.items():
        if o in gold or gv["cost"] + op["cost_usd"] <= model.budget + 1e-9:
            continue
        v = model.cached_value(gold + (o,))["v_stated"]
        if v < gv["v_stated"] - TIE_USD:
            binds.append({"option": o, "gain_usd": gv["v_stated"] - v})
    return {"track": "c8", "budget_usd": model.budget, "gold_selection": list(gold),
            "gold_v_stated": gv["v_stated"], "gold_v_true": gv["v_true"], "gold_cost": gv["cost"],
            "gold_commit_now": gv["commit_now"], "gold_delay_days": gv["delay"],
            "n_tied_optimal": len(tied), "tied_optimal_selections": [list(s) for s in tied[:50]],
            "nothing_v_stated": nothing["v_stated"], "nothing_v_true": nothing["v_true"],
            "no_floor_best_v_stated": nv["v_stated"], "evpi_usd": evpi, "evpi_all_usd": evpi_all,
            "unaffordable_valuable_options": binds, "n_candidate_selections": len(sels),
            "true_probabilities": truth["true_probabilities"], "misspecification": truth["misspecification"],
            "method": "gen.c8 brute force: every budget-feasible selection meeting the mandatory floor x every joint "
                      "reading profile x every joint answer x every commit-now set x every compatible lever set"}


def tags_c8(model: C8Model, ans: dict) -> list[str]:
    t = []
    for i, f in enumerate(model.facts):
        pmax = max(r["probability"] for r in f["readings"])
        e = ans["evpi_usd"][f["fact_id"]]
        if pmax <= 0.65 and e <= TIE_USD:
            t.append("high-uncertainty-irrelevant-fact")
        cheapest_h = min(o["cost_usd"] for o in model.opts.values()
                         if o["fact_id"] == f["fact_id"] and o["level"] in ("human", "stakeholder"))
        if pmax >= 0.85 and e > cheapest_h:
            t.append("low-uncertainty-decisive-fact")
    if ans["unaffordable_valuable_options"]:
        t.append("budget-binding")
    if ans["evpi_all_usd"] <= TIE_USD:
        t.append("nothing-worth-verifying")
    if model.mandatory:
        t.append("mandatory-present")
        if ans["gold_v_stated"] > ans["no_floor_best_v_stated"] + TIE_USD:
            t.append("mandatory-binds")
    if ans["misspecification"]:
        t.append("misspecified-probabilities")
    if model.perishable and any(o["delay_days"] > 0 for o in model.opts.values()):
        t.append("perishable-lever")
    if abs(ans["evpi_all_usd"] - sum(ans["evpi_usd"].values())) > 1.0:
        t.append("joint-information-interaction")
    return sorted(set(t))


def generate(split: str, index: int, cfg: dict, seed: int) -> dict:
    """{item_id, seed, tags, complexity, visible, answer}. Stratified: item i targets STRATA[i mod 6]; up to
    cfg['max_attempts'] derived seeds are tried and the first whose gold realises the stratum tag is kept (else the
    last attempt, tagged stratum-unfilled:<stratum>)."""
    import json

    item_id = f"c8-{split}-{index:04d}"
    stratum = STRATA[index % len(STRATA)]
    knobs = _knobs(stratum, cfg)
    last = None
    for attempt in range(cfg["max_attempts"]):
        rng = random.Random(seed * 1000 + attempt)
        project, options, truth = _instance(rng, cfg, item_id, knobs)
        model = C8Model(project, options, truth["true_probabilities"])
        ans = answer_c8(model, truth)
        tags = tags_c8(model, ans)
        last = (project, options, truth, ans, tags, attempt)
        if STRATUM_TAG[stratum] in tags:
            break
    project, options, truth, ans, tags, attempt = last
    if STRATUM_TAG[stratum] not in tags:
        tags = sorted(tags + [f"stratum-unfilled:{stratum}"])
    ans = {**ans, "stratum": stratum, "attempt": attempt}
    comp = {**G._complexity(project), "n_facts": len(options["facts"]), "n_options": len(options["options"]),
            "n_profiles": len(model.profiles), "budget_usd": options["budget_usd"]}
    return {"item_id": item_id, "seed": seed, "tags": tags, "complexity": comp,
            "visible": {"project.json": json.dumps(project, indent=1), "options.json": json.dumps(options, indent=1),
                        "question.txt": QUESTION, **G._docs_files(project)},
            "answer": ans}
