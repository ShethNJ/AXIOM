"""Truth maintenance (PLAN §4.C C3–C5).

`TruthStore` holds a *set* of claims (and per-document metadata) and derives the state from the set, so the
result never depends on arrival order: adding the same documents in any order yields the same `TruthState`
(tested with Hypothesis).

Per key (subject, attribute, role), over maintained claims (assertions about schedule attributes, tracked subject):
1. Retired claims are removed first (never current):
   - a newer version of the same doc_id retires the older version's claims;
   - Document.supersedes retires every claim of the superseded document;
   - a correction from the same sender ("correction:", "should read", ...) retires that sender's claims on the same
     subject and attribute with effective day <= the correction's; "please disregard my previous ..." retires the
     sender's claims in the previous message of the same thread.
2. The current claim is the most authoritative (authority.rank), then the latest *effective* (effective day, not
   arrival order). Among those, compatible values corroborate; incompatible values are a Conflict (no silent pick).
3. Older claims of rank <= current are `stale`; newer but less authoritative claims are `outranked`.
Roles are separate keys, so a forecast never overwrites a commitment. Views per (subject, attribute):
   best_estimate = actual > forecast > committed (a forecast older than a newer commitment is stale for this
   purpose); contractual = committed; required = required; exposure_days = best_estimate - contractual (dates).
Incoterm shifts (destination -> origin terms from the same sender) mark that sender's earlier delivery dates
stale: the date now refers to the factory gate, not the site.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable, Optional

from cpath.evidence.extract import Claim
from cpath.schemas import Reading


@dataclass
class CorrectionInfo:
    start: int
    end: int
    text: str
    disregard_only: bool
    entities: list[str] = field(default_factory=list)


@dataclass
class DocMeta:
    doc_id: str
    version: int
    sender: str
    thread: str
    effective_day: int
    supersedes: Optional[str] = None
    corrections: list[CorrectionInfo] = field(default_factory=list)


@dataclass
class Conflict:
    id: str
    subject: str
    attribute: str
    role: str
    claim_ids: list[str]
    values: list
    rank: int
    effective_day: int
    readings: list[Reading]
    reason: str

    def to_dict(self) -> dict:
        return {"id": self.id, "subject": self.subject, "attribute": self.attribute, "role": self.role,
                "claim_ids": self.claim_ids, "values": self.values, "rank": self.rank,
                "effective_day": self.effective_day, "readings": [r.model_dump() for r in self.readings],
                "reason": self.reason}


@dataclass
class KeyState:
    subject: str
    attribute: str
    role: str
    current: Optional[str] = None
    corroborating: list[str] = field(default_factory=list)
    stale: dict[str, str] = field(default_factory=dict)
    outranked: dict[str, str] = field(default_factory=dict)
    retired: dict[str, str] = field(default_factory=dict)
    conflict: Optional[Conflict] = None
    weak_authority: bool = False

    def to_dict(self) -> dict:
        return {"subject": self.subject, "attribute": self.attribute, "role": self.role, "current": self.current,
                "corroborating": sorted(self.corroborating), "stale": dict(sorted(self.stale.items())),
                "outranked": dict(sorted(self.outranked.items())), "retired": dict(sorted(self.retired.items())),
                "conflict": self.conflict.to_dict() if self.conflict else None, "weak_authority": self.weak_authority}


@dataclass
class View:
    subject: str
    attribute: str
    best_estimate: Optional[str] = None
    best_basis: str = "none"  # actual | forecast | committed | conflict:<id> | none
    contractual: Optional[str] = None
    required: Optional[str] = None
    exposure_days: Optional[int] = None  # best_estimate day - contractual day (dates only; positive = later)
    stale_vs_commitment: list[str] = field(default_factory=list)
    fallback: Optional[str] = None  # when the preferred role is in conflict: the next role's current claim
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {k: (sorted(v) if isinstance(v, list) and k != "notes" else v) for k, v in self.__dict__.items()}


@dataclass
class TruthState:
    claims: dict[str, Claim]
    keys: dict[tuple[str, str, str], KeyState]
    views: dict[tuple[str, str], View]
    conflicts: list[Conflict]
    retired: dict[str, str]
    stale: dict[str, str]
    ambiguous: list[str]
    terms_shifts: list[dict]

    def value(self, claim_id: Optional[str]):
        return self.claims[claim_id].fact.value if claim_id else None

    def current(self, subject: str, attribute: str, role: str) -> Optional[Claim]:
        ks = self.keys.get((subject, attribute, role))
        return self.claims[ks.current] if ks and ks.current else None

    def view(self, subject: str, attribute: str) -> Optional[View]:
        return self.views.get((subject, attribute))

    def to_dict(self) -> dict:
        return {
            "keys": [self.keys[k].to_dict() for k in sorted(self.keys)],
            "views": [self.views[k].to_dict() for k in sorted(self.views)],
            "conflicts": [c.to_dict() for c in self.conflicts],
            "retired": dict(sorted(self.retired.items())),
            "stale": dict(sorted(self.stale.items())),
            "ambiguous": sorted(self.ambiguous),
            "terms_shifts": self.terms_shifts,
        }

    def canonical(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, default=str)


# --------------------------------------------------------------------------- value compatibility


def value_set(c: Claim) -> set:
    """Every value the claim may mean (primary + readings), in a comparable form."""
    vals = [c.fact.value] + [a.value for a in c.fact.alternatives]
    out = set()
    for v in vals:
        out.add(_canon(v))
    return out


def _canon(v) -> str:
    if isinstance(v, dict):
        k = v.get("kind")
        if k == "date":
            return f"date:{v['date']}"
        if k == "date_range":
            return f"range:{v['start']}:{v['end']}"
        if k == "duration":
            return f"days:{v['days']}"
        if k == "duration_range":
            return f"drange:{v['min_days']}:{v['max_days']}"
        if k == "status":
            return f"status:{v['status']}"
        if k == "incoterm":
            return f"incoterm:{v['term']}"
        if k == "po":
            return f"po:{v['number']}"
        return json.dumps({x: y for x, y in v.items() if x != "qualifier"}, sort_keys=True)
    return json.dumps(v, sort_keys=True, default=str)


def compatible(a: Claim, b: Claim) -> bool:
    sa, sb = value_set(a), value_set(b)
    if sa & sb:
        return True
    # a single date inside a stated range is compatible with it
    for x in sa:
        for y in sb:
            if _inside(x, y) or _inside(y, x):
                return True
    return False


def _inside(x: str, y: str) -> bool:
    if x.startswith("date:") and y.startswith("range:"):
        d = x[5:]
        _, s, e = y.split(":")
        return s <= d <= e
    if x.startswith("days:") and y.startswith("drange:"):
        n = int(x[5:])
        _, lo, hi = y.split(":")
        return int(lo) <= n <= int(hi)
    return False


def _day(v) -> Optional[int]:
    if isinstance(v, dict):
        if v.get("kind") == "date":
            return v.get("day")
        if v.get("kind") == "date_range":
            return v.get("end_day")
    return None


# --------------------------------------------------------------------------- store


class TruthStore:
    def __init__(self, claims: Iterable[Claim] = (), metas: Iterable[DocMeta] = ()):
        self._claims: dict[str, Claim] = {}
        self._metas: dict[tuple[str, int], DocMeta] = {}
        self.add(claims, metas)

    def add(self, claims: Iterable[Claim] = (), metas: Iterable[DocMeta] = ()) -> None:
        for c in claims:
            self._claims[c.id] = c
        for m in metas:
            self._metas[(m.doc_id, m.version)] = m

    @property
    def claims(self) -> list[Claim]:
        return [self._claims[k] for k in sorted(self._claims)]

    # ------------------------------------------------------------------ derivation
    def state(self) -> TruthState:
        claims = {k: self._claims[k] for k in sorted(self._claims)}
        retired = self._retirements(claims)
        keys: dict[tuple[str, str, str], KeyState] = {}
        conflicts: list[Conflict] = []
        stale_all: dict[str, str] = {}
        by_key: dict[tuple[str, str, str], list[Claim]] = {}
        for c in claims.values():
            if c.maintained:
                by_key.setdefault(c.key, []).append(c)
        for key in sorted(by_key):
            ks = KeyState(*key)
            live = []
            for c in by_key[key]:
                if c.id in retired:
                    ks.retired[c.id] = retired[c.id]
                else:
                    live.append(c)
            if live:
                self._decide(ks, live, conflicts)
            stale_all.update(ks.stale)
            keys[key] = ks
        terms = self._terms_shifts(keys, claims, stale_all)
        views = self._views(keys, claims, stale_all)
        ambiguous = sorted(c.id for c in claims.values()
                           if len(c.fact.alternatives) > 1 and c.id not in retired)
        return TruthState(claims=claims, keys=keys, views=views, conflicts=conflicts, retired=retired,
                          stale=stale_all, ambiguous=ambiguous, terms_shifts=terms)

    @staticmethod
    def _order(c: Claim) -> tuple:
        return (c.effective_day, c.fact.doc_version, c.doc_id, c.value_span, c.id)

    def _decide(self, ks: KeyState, live: list[Claim], conflicts: list[Conflict]) -> None:
        top_rank = max(c.rank for c in live)
        ks.weak_authority = top_rank == 0
        entitled = [c for c in live if c.rank == top_rank]
        last_day = max(c.effective_day for c in entitled)
        front = sorted((c for c in entitled if c.effective_day == last_day), key=self._order)
        groups: list[list[Claim]] = []
        for c in front:
            for g in groups:
                if all(compatible(c, x) for x in g):
                    g.append(c)
                    break
            else:
                groups.append([c])
        if len(groups) > 1:
            ids = [c.id for c in front]
            values = [c.fact.value for c in front]
            n = len(groups)
            readings = [Reading(value=g[0].fact.value, probability=round(1 / n, 6),
                                note="equal prior over equally authoritative sources (assumption): "
                                     + ", ".join(f"{x.sender} in {x.doc_id}" for x in g))
                        for g in groups]
            conf = Conflict(id=f"CONFLICT:{ks.subject}:{ks.attribute}:{ks.role}", subject=ks.subject,
                            attribute=ks.attribute, role=ks.role, claim_ids=ids, values=values, rank=top_rank,
                            effective_day=last_day, readings=readings,
                            reason=f"{n} incompatible values from equally authoritative sources (rank {top_rank}) "
                                   f"on day {last_day}")
            ks.conflict = conf
            conflicts.append(conf)
            current = None
        else:
            g = groups[0]
            # prefer an unambiguous statement, then the latest version, then a deterministic order
            current = sorted(g, key=lambda c: (len(c.fact.alternatives) > 1, -c.fact.doc_version,
                                               self._order(c)))[0]
            ks.current = current.id
            ks.corroborating = [c.id for c in g if c.id != current.id]
        cur_desc = (f"{current.id} (rank {top_rank}, day {last_day})" if current
                    else f"conflicting claims on day {last_day} (rank {top_rank})")
        front_ids = {c.id for c in front}
        for c in live:
            if c.id in front_ids:
                continue
            if c.effective_day < last_day or (c.effective_day == last_day and c.rank < top_rank):
                ks.stale[c.id] = f"older than {cur_desc}" if c.effective_day < last_day else \
                    f"less authoritative than {cur_desc}"
            else:
                ks.outranked[c.id] = f"newer (day {c.effective_day}) but rank {c.rank} < {top_rank}: " \
                                     f"not entitled to override {cur_desc}"

    # ------------------------------------------------------------------ retirements
    def _retirements(self, claims: dict[str, Claim]) -> dict[str, str]:
        out: dict[str, str] = {}
        metas = self._metas
        latest_version: dict[str, int] = {}
        for (doc_id, ver) in metas:
            latest_version[doc_id] = max(latest_version.get(doc_id, 0), ver)
        for c in claims.values():
            latest_version[c.doc_id] = max(latest_version.get(c.doc_id, 0), c.fact.doc_version)
        superseded = {}
        for m in sorted(metas.values(), key=lambda m: (m.doc_id, m.version)):
            if m.supersedes:
                superseded[m.supersedes] = m.doc_id
        for c in claims.values():
            if c.fact.doc_version < latest_version.get(c.doc_id, 0):
                out[c.id] = f"{c.doc_id} v{c.fact.doc_version} replaced by v{latest_version[c.doc_id]}"
            elif c.doc_id in superseded:
                out[c.id] = f"{c.doc_id} superseded by {superseded[c.doc_id]}"
        by_doc: dict[str, list[Claim]] = {}
        for c in claims.values():
            by_doc.setdefault(c.doc_id, []).append(c)
        for m in sorted(metas.values(), key=lambda m: (m.doc_id, m.version)):
            if not m.corrections or m.version < latest_version.get(m.doc_id, 0):
                continue
            own = [c for c in by_doc.get(m.doc_id, []) if c.fact.doc_version == m.version]
            restated = {(c.entity, c.fact.attribute) for c in own if c.maintained}
            line_entities = {e for ci in m.corrections for e in ci.entities}
            for c in claims.values():
                if c.doc_id == m.doc_id or c.sender != m.sender or c.id in out:
                    continue
                if c.effective_day > m.effective_day:
                    continue
                if (c.entity, c.fact.attribute) in restated:
                    out[c.id] = f"corrected by {m.doc_id} (same sender, same subject and attribute)"
            if any(ci.disregard_only for ci in m.corrections):
                prev = [x for x in metas.values() if x.sender == m.sender and x.thread == m.thread
                        and x.doc_id != m.doc_id and x.effective_day <= m.effective_day]
                if prev:
                    last = max(x.effective_day for x in prev)
                    prev_ids = {x.doc_id for x in prev if x.effective_day == last}
                    for c in claims.values():
                        if c.doc_id in prev_ids and c.id not in out and \
                                (not line_entities or c.entity in line_entities):
                            out[c.id] = f"retracted by {m.doc_id} ('please disregard' from the same sender)"
        return out

    # ------------------------------------------------------------------ incoterm shifts
    def _terms_shifts(self, keys, claims, stale_all) -> list[dict]:
        out = []
        for key, ks in sorted(keys.items()):
            subject, attribute, _role = key
            if attribute != "incoterm" or not ks.current:
                continue
            cur = claims[ks.current]
            if cur.fact.value.get("group") != "origin":
                continue
            earlier = [claims[i] for i in ks.stale if claims[i].fact.value.get("group") == "destination"]
            if not earlier:
                continue
            entity = cur.entity
            moved = []
            for (s2, a2, r2), k2 in sorted(keys.items()):
                if s2 != f"{entity}.delivery" or a2 != "date":
                    continue
                for cid in [k2.current] + k2.corroborating:
                    if not cid:
                        continue
                    c = claims[cid]
                    if c.sender == cur.sender and c.effective_day < cur.effective_day:
                        reason = (f"terms changed to {cur.fact.value['term']} in {cur.doc_id} (day "
                                  f"{cur.effective_day}): the date no longer means delivery on site")
                        k2.stale[cid] = reason
                        stale_all[cid] = reason
                        if k2.current == cid:
                            k2.current = None
                        else:
                            k2.corroborating.remove(cid)
                        moved.append(cid)
            ship_dates = [c for c in claims.values() if c.entity == entity and c.event == "ship"
                          and c.fact.attribute == "date" and c.doc_id == cur.doc_id and c.maintained]
            transit = [c for c in claims.values() if c.entity == entity and c.event in ("ship", "delivery")
                       and c.fact.attribute == "duration_days" and c.doc_id == cur.doc_id]
            derived = None
            if len(ship_dates) == 1 and len(transit) == 1 and _day(ship_dates[0].fact.value) is not None:
                derived = {"day": _day(ship_dates[0].fact.value) + transit[0].fact.value["days"],
                           "from": [ship_dates[0].id, transit[0].id],
                           "note": "derived: origin date + stated transit (computed, not stated)"}
            out.append({"entity": entity, "from": [claims[i].fact.value["term"] for i in sorted(ks.stale)],
                        "to": cur.fact.value["term"], "claim": cur.id, "doc_id": cur.doc_id,
                        "effective_day": cur.effective_day, "delivery_dates_made_stale": sorted(moved),
                        "derived_delivery": derived})
        return out

    # ------------------------------------------------------------------ views
    def _views(self, keys, claims, stale_all) -> dict[tuple[str, str], View]:
        views: dict[tuple[str, str], View] = {}
        for (subject, attribute, _role) in sorted(keys):
            if (subject, attribute) in views:
                continue
            v = View(subject, attribute)
            ks = {r: keys.get((subject, attribute, r)) for r in ("actual", "forecast", "committed", "required")}
            cur = {r: (k.current if k else None) for r, k in ks.items()}
            v.contractual = cur["committed"]
            v.required = cur["required"]
            forecast = cur["forecast"]
            if forecast and cur["committed"] and \
                    claims[forecast].effective_day < claims[cur["committed"]].effective_day:
                reason = (f"forecast from day {claims[forecast].effective_day} is older than the commitment "
                          f"{cur['committed']} (day {claims[cur['committed']].effective_day})")
                v.stale_vs_commitment.append(forecast)
                stale_all[forecast] = reason
                v.notes.append(reason)
                forecast = None
            chosen, basis = None, "none"
            for role, cid in (("actual", cur["actual"]), ("forecast", forecast), ("committed", cur["committed"])):
                k = ks[role]
                if k and k.conflict and not cid:
                    if role == "forecast" and cur["committed"] and k.conflict.effective_day < \
                            claims[cur["committed"]].effective_day:
                        continue  # an old conflict among forecasts is stale against a newer commitment
                    basis = f"conflict:{k.conflict.id}"
                    v.fallback = next((c for r2, c in (("forecast", forecast), ("committed", cur["committed"]))
                                       if c and r2 != role and r2 != "actual"), None)
                    break
                if cid:
                    chosen, basis = cid, role
                    break
            v.best_estimate, v.best_basis = chosen, basis
            if chosen and v.contractual:
                a, b = _day(claims[chosen].fact.value), _day(claims[v.contractual].fact.value)
                if a is not None and b is not None:
                    v.exposure_days = a - b
            views[(subject, attribute)] = v
        return views


def metas_from(docs, extractions, aliases=None) -> list[DocMeta]:
    """DocMeta for each (document, extraction) pair; correction lines get the entities they mention."""
    from cpath.evidence import authority as auth
    from cpath.evidence import threads

    out = []
    for d, ex in zip(docs, extractions):
        infos = []
        for corr in ex.corrections:
            ents = []
            if aliases is not None:
                for m in aliases.mentions(d.text, corr.start, corr.end):
                    ents.extend(m.keys)
            infos.append(CorrectionInfo(corr.start, corr.end, corr.text, corr.disregard_only, sorted(set(ents))))
        out.append(DocMeta(doc_id=d.doc_id, version=d.version, sender=auth.sender_address(d.sender),
                           thread=threads.thread_key(d),
                           effective_day=d.effective_day if d.effective_day is not None else d.sent_day,
                           supersedes=d.supersedes, corrections=infos))
    return out
