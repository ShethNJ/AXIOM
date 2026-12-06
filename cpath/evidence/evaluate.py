"""Extraction evaluation (PLAN §4.C C7), separate from solver accuracy: used on fixtures, on Project Alpha's
hand-authored facts and on the CIB C2 track (gold facts from the generator).

Alignment: a predicted fact and a gold fact align when they cite the same document, their spans overlap, and
their attribute and subject agree wherever both are set.
- A gold fact WITH an attribute is atomic: one-to-one matching (greedy: value agreement first, then overlap).
- A gold fact WITHOUT an attribute (hand-authored composite facts such as a lever = effect days + cost) absorbs
  every aligned prediction; it is recalled if at least one aligns.
precision = matched predictions / predictions considered (all, or with `restrict_to_gold_spans` only those that
overlap some gold span: predictions elsewhere are counted as `unannotated`, not as errors);
recall = recalled gold / gold; f1; role_accuracy and value_accuracy over aligned pairs (value: the predicted
primary value shares an atom with the gold value; `value_accuracy_any_reading` also accepts an alternative).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Iterable, Optional

from cpath.schemas import Fact

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STATUSES = {"open", "submitted", "approved", "approved_as_noted", "revise_resubmit", "rejected"}


def value_atoms(value: Any, day0: Optional[dt.date] = None, key: str = "") -> set[tuple]:
    out: set[tuple] = set()
    if isinstance(value, dict):
        k = value.get("kind")
        if k == "date":
            return {("date", value["date"])}
        if k == "date_range":
            return {("date", value["start"]), ("date", value["end"])}
        if k == "duration":
            return {("number", float(value["days"]))}
        if k == "duration_range":
            return {("number", float(value["min_days"])), ("number", float(value["max_days"]))}
        if k == "money":
            return {("number", float(value["amount"]))}
        if k == "status":
            return {("status", value["status"])}
        if k == "incoterm":
            return {("term", value["term"])}
        if k == "po":
            return {("po", value["number"])}
        if k == "probability":
            return {("number", float(value["p"]))}
        for kk, vv in value.items():
            out |= value_atoms(vv, day0, kk)
        return out
    if isinstance(value, (list, tuple)):
        for vv in value:
            out |= value_atoms(vv, day0, key)
        return out
    if isinstance(value, bool):
        return out
    if isinstance(value, (int, float)):
        out.add(("number", float(value)))
        if day0 is not None and isinstance(value, int) and (key.endswith("_day") or key == "day"):
            out.add(("date", (day0 + dt.timedelta(days=value)).isoformat()))
        return out
    if isinstance(value, str):
        if _ISO.match(value):
            out.add(("date", value))
        elif value in _STATUSES:
            out.add(("status", value))
    return out


def _overlap(a: Fact, b: Fact) -> int:
    if a.source.doc_id != b.source.doc_id:
        return 0
    return max(0, min(a.source.end, b.source.end) - max(a.source.start, b.source.start))


def _aligned(p: Fact, g: Fact) -> bool:
    if _overlap(p, g) <= 0:
        return False
    if p.attribute and g.attribute and p.attribute != g.attribute:
        return False
    if p.subject and g.subject and p.subject != g.subject:
        return False
    return True


def evaluate(predicted_facts: Iterable[Fact], gold_facts: Iterable[Fact], *, day0: Optional[dt.date | str] = None,
             restrict_to_gold_spans: bool = False) -> dict:
    if isinstance(day0, str):
        day0 = dt.date.fromisoformat(day0)
    preds = list(predicted_facts)
    gold = list(gold_facts)
    gatoms = {g.id: value_atoms(g.value, day0) for g in gold}

    def agree(p: Fact, g: Fact, any_reading: bool = False) -> bool:
        pa = value_atoms(p.value, day0)
        if any_reading:
            for r in p.alternatives:
                pa |= value_atoms(r.value, day0)
        return bool(pa & gatoms[g.id])

    considered = [p for p in preds if not restrict_to_gold_spans or any(_overlap(p, g) > 0 for g in gold)]
    unannotated = len(preds) - len(considered)
    pairs: list[tuple[Fact, Fact]] = []
    matched_pred: set[str] = set()
    recalled: set[str] = set()
    atomic = [g for g in gold if g.attribute]
    composite = [g for g in gold if not g.attribute]
    cands = []
    for p in considered:
        for g in atomic:
            if _aligned(p, g):
                cands.append((-int(agree(p, g)), -_overlap(p, g), p.id, g.id, p, g))
    cands.sort(key=lambda x: x[:4])
    for *_k, p, g in cands:
        if p.id in matched_pred or g.id in recalled:
            continue
        matched_pred.add(p.id)
        recalled.add(g.id)
        pairs.append((p, g))
    for p in considered:
        if p.id in matched_pred:
            continue
        al = [g for g in composite if _aligned(p, g)]
        if al:
            g = sorted(al, key=lambda g: (-int(agree(p, g)), -_overlap(p, g), g.id))[0]
            matched_pred.add(p.id)
            recalled.add(g.id)
            pairs.append((p, g))
    n_p, n_g = len(considered), len(gold)
    precision = len(matched_pred) / n_p if n_p else 0.0
    recall = len(recalled) / n_g if n_g else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    role_acc = sum(p.role == g.role for p, g in pairs) / len(pairs) if pairs else 0.0
    val_acc = sum(agree(p, g) for p, g in pairs) / len(pairs) if pairs else 0.0
    val_any = sum(agree(p, g, True) for p, g in pairs) / len(pairs) if pairs else 0.0
    valued = [g for g in gold if gatoms[g.id]]
    return {
        "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4),
        "role_accuracy": round(role_acc, 4), "value_accuracy": round(val_acc, 4),
        "value_accuracy_any_reading": round(val_any, 4),
        "n_predicted": len(preds), "n_considered": n_p, "n_unannotated": unannotated, "n_gold": n_g,
        "n_gold_with_values": len(valued),
        "recall_gold_with_values": round(len([g for g in valued if g.id in recalled]) / len(valued), 4)
        if valued else 0.0,
        "n_matched_pairs": len(pairs),
        "unmatched_gold": sorted(g.id for g in gold if g.id not in recalled),
        "unmatched_predicted": sorted(p.id for p in considered if p.id not in matched_pred),
        "pairs": [{"predicted": p.id, "gold": g.id, "role_ok": p.role == g.role, "value_ok": agree(p, g)}
                  for p, g in sorted(pairs, key=lambda x: (x[1].id, x[0].id))],
    }
