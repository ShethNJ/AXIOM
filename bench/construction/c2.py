"""CIB C2: contradictory evidence (contract vs forecast, corrections, out-of-order arrival, quoted threads, stale
messages, equally entitled sources that disagree, retractions). Gold: gen/c2.py hidden draws, never cpath.

Systems
  criticalpath-v5            cpath.evidence.compiler.compile_documents(documents, day0, aliases, sender_roles) (rules
                             only, no model extractor); per package the view's best_estimate and contractual claim
                             dates, and whether truth maintenance reports a conflict on the package's date
  baseline-latest-mention    per package: the first date in the latest-sent document that mentions the package
                             (quoted text included); no contractual date; never reports a conflict
  baseline-latest-unquoted   the same, ignoring quoted lines ("> ...") and anything after "wrote:"
  reference-policy           the gold
  direct models              docs/*.txt + question.txt (pending without credentials)
Metrics: fact_accuracy (best estimate and contractual date per package, exact), best_estimate_accuracy,
contractual_accuracy, conflict_precision / conflict_recall (over packages), conflict_exact.
correct := every fact exact and the set of conflicted packages exact.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Optional

from bench.construction.suite import CIBSuite

MONTHS = {m: i + 1 for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                          "September", "October", "November", "December"])}
_DMY = re.compile(r"\b(\d{1,2}) (" + "|".join(MONTHS) + r") (\d{4})\b")
_MDY = re.compile(r"\b(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})\b")


def _dates(text: str) -> list[tuple[int, str]]:
    out = [(m.start(), date(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1))).isoformat()) for m in _DMY.finditer(text)]
    out += [(m.start(), date(int(m.group(3)), MONTHS[m.group(1)], int(m.group(2))).isoformat()) for m in _MDY.finditer(text)]
    return [d for _, d in sorted(out)]


def _load(item: dict) -> tuple[dict, dict]:
    d = Path(item["dir"])
    return (json.loads((d / "project.json").read_text(encoding="utf-8")),
            json.loads((d / "instance.json").read_text(encoding="utf-8")))


def production(item: dict) -> dict:
    from cpath.evidence.aliases import AliasTable
    from cpath.evidence.compiler import compile_documents
    from cpath.schemas import Document

    project, inst = _load(item)
    comp = compile_documents([Document(**d) for d in project["documents"]], inst["day0"],
                             AliasTable.from_dict(inst["aliases"]), inst["sender_roles"], model=None)
    st = comp.state

    def val(cid):
        if not cid:
            return None
        v = st.claims[cid].fact.value
        return v.get("date") if isinstance(v, dict) else None

    conflicted = {c.subject for c in st.conflicts if c.attribute == "date"}
    out = {}
    for e in inst["aliases"]["entities"]:
        k = f"{e['key']}.delivery"
        v = st.views.get((k, "date"))
        out[k] = {"best_estimate": val(v.best_estimate) if v else None,
                  "contractual": val(v.contractual) if v else None, "conflict": k in conflicted}
    return out


def _strip_quotes(text: str) -> str:
    keep = []
    for ln in text.splitlines():
        if ln.rstrip().endswith("wrote:") or ln.startswith("-----Original Message"):
            break
        if not ln.startswith(">"):
            keep.append(ln)
    return "\n".join(keep)


def latest_mention(item: dict, unquoted: bool) -> dict:
    project, inst = _load(item)
    out = {}
    docs = sorted(project["documents"], key=lambda d: d["sent_day"])
    for e in inst["aliases"]["entities"]:
        best = None
        for d in docs:
            text = _strip_quotes(d["text"]) if unquoted else d["text"]
            for sent in re.split(r"(?<=[.!?])\s+|\n", text):
                if any(a.lower() in sent.lower() for a in e["aliases"]):
                    ds = _dates(sent)
                    if ds:
                        best = ds[0]
                        break
        out[f"{e['key']}.delivery"] = {"best_estimate": best, "contractual": None, "conflict": False}
    return out


class C2Suite(CIBSuite):
    systems = {"baseline-latest-mention": "latest-sent date mentioned with the package (quoted text included)",
               "baseline-latest-unquoted": "latest-sent date mentioned with the package, quoted text removed",
               "reference-policy": "gold (gen.c2 hidden draws)"}

    def run_engine(self, item: dict) -> dict:
        return production(item)

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id == "baseline-latest-mention":
            return latest_mention(item, unquoted=False)
        if system_id == "baseline-latest-unquoted":
            return latest_mention(item, unquoted=True)
        return super().run_system(system_id, item)

    def oracle_output(self, item: dict) -> dict:
        return {k: {"best_estimate": g["best_estimate"], "contractual": g["contractual"], "conflict": g["conflict"]}
                for k, g in self._answer(item)["facts"].items()}

    def score(self, item: dict, out: Optional[dict]) -> dict:
        gold = self._answer(item)["facts"]
        if not isinstance(out, dict):
            return {"correct": False, "metrics": {}, "detail": "no parseable answer"}
        be = ct = tp = fp = fn = 0
        wrong = []
        for k, g in gold.items():
            o = out.get(k) if isinstance(out.get(k), dict) else {}
            b_ok = o.get("best_estimate") == g["best_estimate"]
            c_ok = o.get("contractual") == g["contractual"]
            pc = bool(o.get("conflict"))
            be += b_ok
            ct += c_ok
            tp += pc and g["conflict"]
            fp += pc and not g["conflict"]
            fn += (not pc) and g["conflict"]
            if not (b_ok and c_ok and pc == g["conflict"]):
                wrong.append(f"{k}[{g['scenario']}]")
        n = len(gold)
        m = {"fact_accuracy": (be + ct) / (2 * n), "best_estimate_accuracy": be / n, "contractual_accuracy": ct / n,
             "conflict_exact": float(fp == 0 and fn == 0)}
        if tp + fp:
            m["conflict_precision"] = tp / (tp + fp)
        if tp + fn:
            m["conflict_recall"] = tp / (tp + fn)
        ok = be == n and ct == n and fp == 0 and fn == 0
        return {"correct": bool(ok), "metrics": m, "detail": "wrong: " + (", ".join(wrong) or "none")}
