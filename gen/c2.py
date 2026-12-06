"""CIB C2: contradictory evidence. Self-contained: must NOT import cpath.

An item is a set of synthetic e-mails about the delivery dates of 3-6 equipment packages. The generator first draws
a HIDDEN truth per package (the current delivery forecast, the contractual commitment, and whether two equally
entitled sources contradict each other), then writes documents that contain that truth together with noise. Each
package follows one scenario:

  update               the vendor sends 2-3 forecasts; the latest-sent one is current
  correction           the vendor states a date, then corrects it ("Correction: ... not <old>")
  commit-then-forecast a PO acknowledgement commits a date; a later vendor forecast moves it
                       (best estimate = the forecast, contractual = the commitment)
  forecast-then-commit a forecast, then a later PO acknowledgement (the forecast is stale: best = contractual = it)
  quoted               the vendor's latest forecast, then a later GC e-mail that QUOTES an older vendor message with
                       an older date (quoted text is not a new claim)
  conflict             the vendor and the carrier give different site dates on the same day (equally entitled
                       sources; nothing resolves it: the gold is "conflict", no best estimate)
  disregard            the vendor states a date, then asks to disregard it (no current forecast)

Documents are listed in a seeded random order (out-of-order arrival); sent days carry the real order.
Gold per package (hidden): best_estimate (ISO date or null), basis (forecast | committed | conflict | none),
contractual (ISO date or null), conflict (bool). It comes from the generator's draws, never from cpath.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

TRACK = "c2"
DAY0 = date(2027, 1, 4)
HEADER = "SYNTHETIC BENCHMARK DATA (ConstructionIntervene-Bench). All names are fictional.\n\n"
EQUIPMENT = [("CHLR", "chillers", ["chiller", "chillers"]), ("AHU", "AHUs", ["AHU", "AHUs", "air handling units"]),
             ("SWBD", "main switchboard", ["switchboard", "main switchboard"]),
             ("XFMR", "transformers", ["transformer", "transformers"]),
             ("GEN", "generators", ["generator", "generators"]), ("UPS", "UPS modules", ["UPS modules", "UPS"]),
             ("PUMP", "pump skids", ["pump skid", "pump skids"]), ("CT", "cooling towers", ["cooling tower",
                                                                                          "cooling towers"]),
             ("ATS", "transfer switches", ["transfer switch", "transfer switches"]),
             ("FAP", "fire alarm panels", ["fire alarm panel", "fire alarm panels"])]
VENDORS = ["Arcfield", "Brightmoor", "Coldwater", "Dunmore", "Eastvale", "Fernhill", "Glenrock", "Harlow", "Ironbay",
           "Juniper"]
SCENARIOS = ["update", "correction", "commit-then-forecast", "forecast-then-commit", "quoted", "conflict", "disregard"]
GC = ("Site Team <site@harbor-gc.example> (general contractor site team)", "harbor-gc.example", "general contractor")
CARRIER = ("Dispatch <dispatch@fastlane-freight.example> (Dispatch, Fastlane Freight, carrier)",
           "fastlane-freight.example", "carrier")
QUESTION = ("Contradictory evidence (C2). From the documents (docs/*.txt, or documents in project.json) determine, for "
            "every equipment package in aliases.json, the current best estimate of its on-site delivery date, the "
            "contractual (committed) delivery date if any, and whether the sources contradict each other without "
            "resolution. Answer JSON: {\"<KEY>.delivery\": {\"best_estimate\": \"YYYY-MM-DD\" or null, "
            "\"contractual\": \"YYYY-MM-DD\" or null, \"conflict\": bool}, ...}\n")

PHRASES = {
    "A": {
        "forecast": "Current estimate: the {name} arrive on site on {d}.",
        "forecast2": "Update: the {name} are now expected on site on {d}.",
        "commit_head": "Order acknowledgement.",
        "commit": "We confirm delivery of the {name} on site on {d}.",
        "correction": "Correction: the {name} will arrive on site on {d}, not {old}.",
        "disregard": "Please disregard my previous email about the {name} delivery date; I will send a confirmed "
                     "date next week.",
        "carrier": "Our ETA for the {name} on site is {d}.",
        "gc_reply": "Thanks, we are planning around this. Please keep us posted.",
        "date": lambda x: f"{x.day} {x.strftime('%B')} {x.year}",
    },
    "B": {
        "forecast": "Our latest forecast has the {name} delivered to site on {d}.",
        "forecast2": "Revised forecast: the {name} should now reach the site on {d}.",
        "commit_head": "PO acknowledgement.",
        "commit": "We confirm delivery of the {name} on site on {d} as per the purchase order.",
        "correction": "Correction: the {name} will be delivered on site on {d}, not {old}.",
        "disregard": "Please disregard my previous email about the {name} delivery date; a confirmed date will "
                     "follow.",
        "carrier": "Our ETA for the {name} on site is {d}.",
        "gc_reply": "Noted, we will reflect this in the look-ahead schedule.",
        "date": lambda x: f"{x.strftime('%B')} {x.day}, {x.year}",
    },
}


def _iso(x: date) -> str:
    return x.isoformat()


class _Docs:
    def __init__(self):
        self.docs: list[dict] = []

    def add(self, sender: str, day: int, subject: str, body: str, quoted: str | None = None) -> None:
        text = HEADER + body + "\n"
        spans = []
        if quoted is not None:
            head = f"\nOn {(DAY0 + timedelta(days=quoted[0])).strftime('%d %b %Y')}, {quoted[1]} wrote:\n"
            text += head
            start = len(text)
            text += "\n".join("> " + ln for ln in quoted[2].splitlines()) + "\n"
            spans.append([start, len(text)])
        self.docs.append({"doc_id": "", "kind": "email", "sender": sender, "sent_day": day, "subject": subject,
                          "text": text, "quoted_spans": []})


def generate(split: str, index: int, cfg: dict, seed: int) -> dict:
    import json

    rng = random.Random(seed)
    P = PHRASES[cfg["phrasing"]]
    fmt = P["date"]
    item_id = f"c2-{split}-{index:04d}"
    n = rng.randint(*cfg["n_subjects"])
    eq = rng.sample(EQUIPMENT, n)
    vendors = rng.sample(VENDORS, n)
    # stratified scenarios: the item's first package cycles through every scenario; the rest are random
    scen = [SCENARIOS[index % len(SCENARIOS)]] + [rng.choice(SCENARIOS) for _ in range(n - 1)]
    D = _Docs()
    gold, entities, roles = {}, [], {GC[1]: GC[2], CARRIER[1]: CARRIER[2]}
    for (key, name, aliases), vend, sc in zip(eq, vendors, scen):
        dom = f"{vend.lower()}-{key.lower()}.example"
        roles[dom] = "vendor"
        sender = f"Sales Desk <sales@{dom}> (Sales, {vend} {name.title()})"
        entities.append({"key": key, "aliases": aliases, "activities": {"delivery": f"{key}-DEL"}})
        base = DAY0 + timedelta(days=rng.randint(45, 120))

        def other(x: date, lo: int = 2, hi: int = 21) -> date:
            return x + timedelta(days=rng.choice([1, -1]) * rng.randint(lo, hi))

        t = sorted(rng.sample(range(-20, 0), 3))
        g = {"best_estimate": None, "basis": "none", "contractual": None, "conflict": False, "scenario": sc}
        subj = f"{name.title()} delivery"
        if sc == "update":
            dates = [base, other(base)] + ([other(base)] if rng.random() < 0.5 else [])
            for i, d in enumerate(dates):
                D.add(sender, t[i], subj, P["forecast" if i == 0 else "forecast2"].format(name=name, d=fmt(d)))
            g.update(best_estimate=_iso(dates[-1]), basis="forecast")
        elif sc == "correction":
            new = other(base, 1, 10)
            D.add(sender, t[0], subj, P["forecast"].format(name=name, d=fmt(base)))
            D.add(sender, t[1], "Correction: " + subj, P["correction"].format(name=name, d=fmt(new), old=fmt(base)))
            g.update(best_estimate=_iso(new), basis="forecast")
        elif sc == "commit-then-forecast":
            f = other(base)
            D.add(sender, t[0], P["commit_head"], P["commit_head"] + "\n\n" + P["commit"].format(name=name, d=fmt(base)))
            D.add(sender, t[2], subj, P["forecast2"].format(name=name, d=fmt(f)))
            g.update(best_estimate=_iso(f), basis="forecast", contractual=_iso(base))
        elif sc == "forecast-then-commit":
            f = other(base)
            D.add(sender, t[0], subj, P["forecast"].format(name=name, d=fmt(f)))
            D.add(sender, t[2], P["commit_head"], P["commit_head"] + "\n\n" + P["commit"].format(name=name, d=fmt(base)))
            g.update(best_estimate=_iso(base), basis="committed", contractual=_iso(base))
        elif sc == "quoted":
            old = other(base)
            first = P["forecast"].format(name=name, d=fmt(old))
            D.add(sender, t[0], subj, first)
            D.add(sender, t[1], subj, P["forecast2"].format(name=name, d=fmt(base)))
            D.add(GC[0], t[2], "Re: " + subj, P["gc_reply"], quoted=(t[0], sender.split(" (")[0], first))
            g.update(best_estimate=_iso(base), basis="forecast")
        elif sc == "conflict":
            w = other(base)
            D.add(sender, t[1], subj, P["forecast"].format(name=name, d=fmt(base)))
            D.add(CARRIER[0], t[1], f"ETA {name}", P["carrier"].format(name=name, d=fmt(w)))
            g.update(basis="conflict", conflict=True)
        elif sc == "disregard":
            D.add(sender, t[0], subj, P["forecast"].format(name=name, d=fmt(base)))
            D.add(sender, t[1], subj, P["disregard"].format(name=name))
        gold[f"{key}.delivery"] = g
    order = list(range(len(D.docs)))
    rng.shuffle(order)  # out-of-order arrival
    docs = [D.docs[i] for i in order]
    for j, d in enumerate(docs):
        d["doc_id"] = f"M{j + 1:02d}"
    instance = {"day0": DAY0.isoformat(), "aliases": {"entities": entities}, "sender_roles": roles}
    project = {"schema_version": 1, "project_id": item_id, "name": f"CIB {item_id} (synthetic)",
               "day0_date": DAY0.isoformat(), "today": 0, "documents": docs, "facts": [], "activities": [],
               "precedences": [], "milestones": [], "levers": [], "submittals": [], "questions": []}
    files = {f"docs/{d['doc_id']}.txt": (f"From: {d['sender']}\nSubject: {d['subject']}\n"
                                        f"Sent: project day {d['sent_day']}\n\n{d['text']}") for d in docs}
    tags = sorted({f"scenario:{g['scenario']}" for g in gold.values()})
    answer = {"track": "c2", "facts": {k: {x: v for x, v in g.items()} for k, g in gold.items()},
              "method": "gen.c2 hidden draws (the generator wrote the documents from these values)"}
    return {"item_id": item_id, "seed": seed, "tags": tags,
            "complexity": {"n_documents": len(docs), "n_packages": n},
            "visible": {"project.json": json.dumps(project, indent=1), "instance.json": json.dumps(instance, indent=1),
                        "question.txt": QUESTION, **files},
            "answer": answer}
