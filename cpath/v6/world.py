"""Evidence-linked world model (B): Documents -> Claims -> Beliefs -> Constraints -> Decisions -> Approvals -> Actions.

Built on the existing evidence pipeline (`cpath.evidence`): rule extraction with exact spans, authority ranks,
supersession, stale / retracted claims and kept conflicts. This module adds the graph above it, a persistent log of
mission decisions / approvals / actions, incremental invalidation, and the bridge back to a `ProjectState` for the
deterministic engines.

Semantics (see V6_ARCHITECTURE.md, section B):

* **Claims** keep exact span, speaker, authority, date kind (required / committed / forecast / actual), conditions,
  alternative readings and a meaning check (`cpath.v6.claims.semantic_verdict`). External text is untrusted data.
* **Beliefs**: one per (subject, attribute, role) from truth maintenance (`B:<subject>:<attribute>:<role>`) and one
  "best estimate" per (subject, attribute) (`...:best`). A conflict is a belief with several support values and
  the disagreeing claims in `conflicts`; it is never resolved silently.
* **Constraints** are derived from the project structure and from beliefs. Evidence changes a constraint only when
  the belief **differs from the belief at mission start** (the baseline): the hand-authored project already encodes
  the documents it shipped with, so a fresh world reproduces the input `ProjectState` exactly (regression guarantee),
  and every later document moves the schedule through an auditable belief change.
  - duration belief -> activity duration (point = most probable value; with a conflict or a range, the
    conservative upper value);
  - date belief on a finish-type event (ship, delivery, fabrication, test) -> the activity cannot finish before
    that day (release lower bound = day - duration); on another event -> the activity cannot start before it.
    Dates only ever *delay* (lower bounds): an earlier forecast does not pull work ahead of its predecessors;
  - required-date belief on a milestone's subject -> the milestone's deadline.
* **Decisions** record the fingerprints of the beliefs / constraints they rest on. Incremental update computes the
  beliefs and constraints whose fingerprint changed, then invalidates exactly the decisions depending on them and,
  transitively, their approvals and not-yet-delivered actions. `verify_against_full()` rebuilds everything from the
  document set and checks: same beliefs, same constraints, and decision validity == "every dependency fingerprint
  still matches" (invalidation is sticky: a later revert does not silently revive an invalidated approval).
* **Incremental extraction**: claim extraction depends on the document and on its sender's other messages (the
  date-locale prior); on ingest only the new document and the documents of senders whose context changed are
  re-extracted; truth maintenance is then re-run over all claims (it is cheap and order-independent).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Optional

from pydantic import BaseModel

from cpath.evidence.aliases import AliasTable
from cpath.evidence.extract import DocExtraction, ExtractContext, extract
from cpath.evidence.truth import TruthState, TruthStore, metas_from
from cpath.schemas import Document, ProjectState
from cpath.v6.claims import claim_node, scalar
from cpath.v6.interfaces import (ActionNode, ApprovalNode, BeliefNode, ClaimNode, ConstraintNode, DecisionNode,
                                 NodeKind, WorldDelta, canonical_hash)

MAX_DOC_CHARS = 200_000
_DOC_ID = re.compile(r"^[A-Za-z0-9._:\-]{1,80}$")
FINISH_EVENTS = {"ship", "delivery", "fabrication", "test"}


class DocumentNode(BaseModel):
    id: str  # "D:<doc_id>:v<version>"
    doc_id: str
    version: int
    kind: str
    sender: str
    sent_day: int
    subject: str = ""
    ingested_day: Optional[int] = None  # None = shipped with the project
    trust: str = "untrusted"


@dataclass
class _Derived:
    truth: TruthState
    claims: dict[str, ClaimNode]
    beliefs: dict[str, BeliefNode]
    constraints: dict[str, ConstraintNode]


def belief_point(b: BeliefNode) -> Optional[float]:
    """Most probable value; with a conflict or several readings tied, the conservative (largest) scalar."""
    vals = [(scalar(v, b.attribute), p) for v, p in zip(b.support, b.probs)]
    vals = [(x, p) for x, p in vals if x is not None]
    if not vals:
        return None
    if b.conflicts:
        return max(x for x, _ in vals)
    best = max(p for _, p in vals)
    return max(x for x, p in vals if abs(p - best) < 1e-12)


def _fp(node: BaseModel) -> str:
    if isinstance(node, BeliefNode):
        return canonical_hash({"support": node.support, "probs": [round(p, 9) for p in node.probs],
                               "method": node.method, "conflict": bool(node.conflicts)})
    if isinstance(node, ConstraintNode):
        return canonical_hash({"kind": node.kind, "params": node.params, "hard": node.hard})
    return canonical_hash(node)


def validate_document(doc: Any, day: int) -> Document:
    """Documents are untrusted input: schema-checked, size-bounded, id-checked, never dated in the future."""
    d = doc if isinstance(doc, Document) else Document.model_validate(doc)
    if not _DOC_ID.match(d.doc_id):
        raise ValueError(f"invalid doc_id {d.doc_id!r}")
    if len(d.text) > MAX_DOC_CHARS:
        raise ValueError(f"document {d.doc_id} exceeds {MAX_DOC_CHARS} characters")
    if d.sent_day > day:
        raise ValueError(f"document {d.doc_id} is dated day {d.sent_day}, after the current day {day}")
    for s, e in d.quoted_spans:
        if not 0 <= s <= e <= len(d.text):
            raise ValueError(f"document {d.doc_id} has an out-of-range quoted span")
    return d


class World:
    """Implements `cpath.v6.interfaces.WorldModel`."""

    def __init__(self, base: ProjectState, extra_docs: Iterable[Document] = (), day: Optional[int] = None):
        self.base = base.model_copy(deep=True)
        self.aliases = AliasTable.from_state(self.base)
        self.version = 0
        self.day = int(day if day is not None else (base.today or 0))
        self.ingested: dict[tuple[str, int], int] = {}  # (doc_id, version) -> ingest day
        self._docs: dict[tuple[str, int], Document] = {(d.doc_id, d.version): d for d in self.base.documents}
        self._ex: dict[tuple[str, int], DocExtraction] = {}
        self._ctx: Optional[ExtractContext] = None
        self.decisions: dict[str, DecisionNode] = {}
        self.dep_fp: dict[str, dict[str, str]] = {}
        self.approvals: dict[str, ApprovalNode] = {}
        self.actions: dict[str, ActionNode] = {}
        self.history: list[WorldDelta] = []
        self.stats = {"extractions": 0}
        self._baseline: dict[str, BeliefNode] = {}
        self._d = self._derive(changed_senders=None)
        self._baseline = dict(self._d.beliefs)
        self._d.constraints = self._constraints(self._d.beliefs)  # constraints are relative to the baseline
        for d in extra_docs:  # replay (used by recompute_full and by persistence)
            self._add_doc(d, None)
        if self.ingested:
            self._d = self._derive(changed_senders=None)

    # ------------------------------------------------------------------ derivation
    def _add_doc(self, d: Document, day: Optional[int]) -> None:
        self._docs[(d.doc_id, d.version)] = d
        self.ingested[(d.doc_id, d.version)] = int(day if day is not None else d.sent_day)

    def _derive(self, changed_senders: Optional[set[str]]) -> _Derived:
        docs = [self._docs[k] for k in sorted(self._docs)]
        ctx = ExtractContext.build(docs, self.base.day0_date, self.aliases)
        from cpath.evidence import authority as auth

        for k in sorted(self._docs):
            d = self._docs[k]
            sender = auth.sender_address(d.sender)
            if changed_senders is None or k not in self._ex or sender in changed_senders:
                self._ex[k] = extract(d, ctx)
                self.stats["extractions"] += 1
        self._ctx = ctx
        exs = [self._ex[k] for k in sorted(self._docs)]
        store = TruthStore()
        store.add([c for ex in exs for c in ex.claims], metas_from(docs, exs, self.aliases))
        truth = store.state()
        claims = {c.fact.id: claim_node(c, truth) for ex in exs for c in ex.claims}
        beliefs = self._beliefs(truth, claims)
        constraints = self._constraints(beliefs)
        return _Derived(truth=truth, claims=claims, beliefs=beliefs, constraints=constraints)

    @staticmethod
    def _support(claim: ClaimNode) -> tuple[list, list[float]]:
        if claim.readings:
            return [r["value"] for r in claim.readings], [float(r["p"]) for r in claim.readings]
        return [claim.value], [1.0]

    def _beliefs(self, truth: TruthState, claims: dict[str, ClaimNode]) -> dict[str, BeliefNode]:
        out: dict[str, BeliefNode] = {}
        for (subj, attr, role), ks in sorted(truth.keys.items()):
            if subj.startswith("UNTRACKED:"):
                continue
            bid = f"B:{subj}:{attr}:{role}"
            if ks.conflict is not None:
                cf = ks.conflict
                if cf.readings:
                    support, probs = [r.value for r in cf.readings], [float(r.probability) for r in cf.readings]
                else:
                    support, probs = list(cf.values), [1.0 / len(cf.values)] * len(cf.values)
                out[bid] = BeliefNode(id=bid, subject=subj, attribute=attr, support=support, probs=probs,
                                      supported_by=[], conflicts=list(cf.claim_ids), method=f"{role}:conflict")
            elif ks.current is not None and ks.current in claims:
                support, probs = self._support(claims[ks.current])
                out[bid] = BeliefNode(id=bid, subject=subj, attribute=attr, support=support, probs=probs,
                                      supported_by=[ks.current] + list(ks.corroborating),
                                      method=f"{role}:latest_authoritative" + (":weak" if ks.weak_authority else ""))
        for (subj, attr), v in sorted(truth.views.items()):
            if subj.startswith("UNTRACKED:"):
                continue
            bid = f"B:{subj}:{attr}:best"
            if v.best_basis.startswith("conflict"):
                roles = [r for (s, a, r), ks in truth.keys.items() if s == subj and a == attr and ks.conflict
                         and ks.conflict.id == v.best_basis.split(":", 1)[1]]
                src = out.get(f"B:{subj}:{attr}:{roles[0]}") if roles else None
                if src is not None:
                    out[bid] = src.model_copy(update={"id": bid, "method": "best:conflict"})
            elif v.best_estimate and v.best_estimate in claims:
                support, probs = self._support(claims[v.best_estimate])
                out[bid] = BeliefNode(id=bid, subject=subj, attribute=attr, support=support, probs=probs,
                                      supported_by=[v.best_estimate], method=f"best:{v.best_basis}")
        return out

    def activity_for_subject(self, subject: str) -> Optional[str]:
        if "." not in subject:
            return None
        key, event = subject.rsplit(".", 1)
        ent = self.aliases.entities.get(key)
        return ent.activity_for(event) if ent is not None else None

    def changed_vs_baseline(self, b: BeliefNode) -> bool:
        base = self._baseline.get(b.id)
        return base is None or _fp(base) != _fp(b)

    def _constraints(self, beliefs: dict[str, BeliefNode]) -> dict[str, ConstraintNode]:
        s = self.base
        out: dict[str, ConstraintNode] = {}
        acts = {a.id: a for a in s.activities}
        by_act: dict[str, dict[str, list[BeliefNode]]] = {}
        for b in beliefs.values():
            if not b.id.endswith(":best"):
                continue
            act = self.activity_for_subject(b.subject)
            if act in acts:
                by_act.setdefault(act, {}).setdefault(b.attribute, []).append(b)
        for a in s.activities:
            dur_b = by_act.get(a.id, {}).get("duration_days", [])
            days, basis, src = a.duration.nominal_days, "project", []
            for b in dur_b:
                src.append(b.id)
                pt = belief_point(b)
                if pt is not None and self.changed_vs_baseline(b):
                    days, basis = int(round(pt)), f"evidence:{b.id}"
            out[f"K:dur:{a.id}"] = ConstraintNode(id=f"K:dur:{a.id}", kind="duration",
                                                  params={"activity": a.id, "days": int(days), "basis": basis},
                                                  derived_from=src)
            date_b = by_act.get(a.id, {}).get("date", [])
            if date_b or a.release_day is not None:
                rel, basis, src = a.release_day, "project", []
                for b in date_b:
                    src.append(b.id)
                    pt = belief_point(b)
                    if pt is None or not self.changed_vs_baseline(b):
                        continue
                    event = b.subject.rsplit(".", 1)[1]
                    bound = int(round(pt)) - (int(days) if event in FINISH_EVENTS else 0)
                    if rel is None or bound > rel:
                        rel, basis = bound, f"evidence:{b.id}"
                out[f"K:rel:{a.id}"] = ConstraintNode(id=f"K:rel:{a.id}", kind="release",
                                                      params={"activity": a.id, "release_day": rel, "basis": basis},
                                                      derived_from=src)
        for p in s.precedences:
            cid = f"K:prec:{p.before}>{p.after}"
            out[cid] = ConstraintNode(id=cid, kind="precedence", params=p.model_dump(mode="json"))
        for m in s.milestones:
            day, basis, src = m.required_day, "project", []
            act = acts.get(m.activity)
            ms_subj = self.aliases.activity_index.get(m.activity)
            if act is not None and ms_subj:
                bid = f"B:{ms_subj[0]}.{ms_subj[1]}:date:required"
                b = beliefs.get(bid)
                if b is not None:
                    src.append(bid)
                    pt = belief_point(b)
                    if pt is not None and self.changed_vs_baseline(b):
                        day, basis = int(round(pt)), f"evidence:{bid}"
            out[f"K:dl:{m.id}"] = ConstraintNode(id=f"K:dl:{m.id}", kind="deadline",
                                                 params={"milestone": m.id, "day": day, "basis": basis},
                                                 derived_from=src)
        for lv in s.levers:
            cid = f"K:lever:{lv.id}"
            out[cid] = ConstraintNode(id=cid, kind="option_window", hard=True,
                                      params={"lever": lv.id, "valid_until_day": lv.valid_until_day,
                                              "cost_usd": lv.cost_usd, "effect_days": lv.effect_days})
        return out

    # ------------------------------------------------------------------ WorldModel protocol
    def ingest(self, doc: Any, day: int) -> WorldDelta:
        d = validate_document(doc, day)
        key = (d.doc_id, d.version)
        if key in self._docs:
            if self._docs[key].text != d.text or self._docs[key].sender != d.sender:
                raise ValueError(f"document {d.doc_id} v{d.version} already exists with different content; "
                                 "send a new version")
            return WorldDelta(version=self.version, reason=f"duplicate document {d.doc_id} v{d.version} ignored")
        before_ctx = dict(self._ctx.own_conventions) if self._ctx else {}
        old = self._d
        self._add_doc(d, day)
        self.day = max(self.day, int(day))
        new_ctx = ExtractContext.build([self._docs[k] for k in sorted(self._docs)], self.base.day0_date, self.aliases)
        changed_senders = {s for s in set(before_ctx) | set(new_ctx.own_conventions)
                           if before_ctx.get(s) != new_ctx.own_conventions.get(s)}
        self._d = self._derive(changed_senders)
        return self._apply_delta(old, self._d, reason=f"ingested {d.doc_id} v{d.version} on day {day}",
                                 added_docs=[f"D:{d.doc_id}:v{d.version}"])

    def _apply_delta(self, old: _Derived, new: _Derived, reason: str, added_docs: list[str]) -> WorldDelta:
        added = list(added_docs) + sorted(set(new.claims) - set(old.claims))
        changed: list[str] = []
        for kind_old, kind_new in ((old.beliefs, new.beliefs), (old.constraints, new.constraints)):
            for nid in sorted(set(kind_old) | set(kind_new)):
                if nid not in kind_old:
                    added.append(nid)
                elif nid not in kind_new or _fp(kind_old[nid]) != _fp(kind_new[nid]):
                    changed.append(nid)
        self.version += 1
        invalidated, preserved = self._invalidate(set(changed) | set(added), cause=reason)
        delta = WorldDelta(version=self.version, added=added, changed=changed, invalidated=invalidated,
                           preserved=preserved, reason=reason)
        self.history.append(delta)
        return delta

    def _invalidate(self, touched: set[str], cause: str) -> tuple[list[str], list[str]]:
        invalidated, preserved = [], []
        for did, dec in sorted(self.decisions.items()):
            if dec.status not in ("proposed", "valid"):
                continue
            hit = sorted(set(self.dep_fp.get(did, {})) & touched)
            mismatched = [n for n in hit if self._current_fp(n) != self.dep_fp[did][n]]
            if mismatched:
                dec.status = "invalidated"
                dec.invalidated_by = mismatched[0]
                invalidated.append(did)
                for aid, ap in sorted(self.approvals.items()):
                    if ap.decision_id == did and ap.status in ("requested", "granted"):
                        ap.status = "invalidated"
                        invalidated.append(aid)
                for xid, ac in sorted(self.actions.items()):
                    if ac.decision_id == did and ac.status == "intent":
                        invalidated.append(xid)
            else:
                preserved.append(did)
        return invalidated, preserved

    def _current_fp(self, node_id: str) -> Optional[str]:
        n = self._d.beliefs.get(node_id) or self._d.constraints.get(node_id)
        return _fp(n) if n is not None else None

    def nodes(self, kind: NodeKind) -> list[BaseModel]:
        if kind == "document":
            return [DocumentNode(id=f"D:{d.doc_id}:v{d.version}", doc_id=d.doc_id, version=d.version, kind=d.kind,
                                 sender=d.sender, sent_day=d.sent_day, subject=d.subject,
                                 ingested_day=self.ingested.get(k)) for k, d in sorted(self._docs.items())]
        if kind == "claim":
            return list(self._d.claims.values())
        if kind == "belief":
            return list(self._d.beliefs.values())
        if kind == "constraint":
            return list(self._d.constraints.values())
        if kind == "decision":
            return list(self.decisions.values())
        if kind == "approval":
            return list(self.approvals.values())
        if kind == "action":
            return list(self.actions.values())
        raise ValueError(f"unknown node kind {kind!r}")

    def edges(self) -> list[tuple[str, str, str]]:
        e: list[tuple[str, str, str]] = []
        for c in self._d.claims.values():
            ver = next((k[1] for k in self._docs if k[0] == c.doc_id and f":v{k[1]}:" in c.id), 1)
            e.append((f"D:{c.doc_id}:v{ver}", c.id, "states"))
        for b in self._d.beliefs.values():
            e += [(cid, b.id, "supports") for cid in b.supported_by]
            e += [(cid, b.id, "conflicts") for cid in b.conflicts]
        for k in self._d.constraints.values():
            e += [(bid, k.id, "derives") for bid in k.derived_from]
        for d in self.decisions.values():
            e += [(n, d.id, "justifies") for n in d.depends_on]
        e += [(a.decision_id, a.id, "authorizes") for a in self.approvals.values()]
        e += [(a.decision_id, a.id, "executes") for a in self.actions.values()]
        return e

    def dependents(self, node_id: str) -> list[str]:
        return sorted({b for a, b, _ in self.edges() if a == node_id})

    def closure(self, node_id: str) -> list[str]:
        out: set[str] = set()
        adj: dict[str, set[str]] = {}
        for a, b, _ in self.edges():
            adj.setdefault(a, set()).add(b)
        stack = [node_id]
        while stack:
            for nxt in adj.get(stack.pop(), ()):
                if nxt not in out:
                    out.add(nxt)
                    stack.append(nxt)
        return sorted(out)

    def to_project_state(self) -> ProjectState:
        s = self.base.model_copy(deep=True)
        k = self._d.constraints
        for a in s.activities:
            dur = k.get(f"K:dur:{a.id}")
            if dur is not None and dur.params["basis"] != "project":
                delta = int(dur.params["days"]) - a.duration.nominal_days
                a.duration.nominal_days = int(dur.params["days"])
                if a.duration.outcomes:
                    a.duration.outcomes = [max(0, int(o) + delta) for o in a.duration.outcomes]
            rel = k.get(f"K:rel:{a.id}")
            if rel is not None and rel.params["basis"] != "project":
                a.release_day = int(rel.params["release_day"])
        for m in s.milestones:
            dl = k.get(f"K:dl:{m.id}")
            if dl is not None and dl.params["basis"] != "project":
                m.required_day = int(dl.params["day"])
        base_keys = {(d.doc_id, d.version) for d in s.documents}
        s.documents = list(s.documents) + [self._docs[key] for key in sorted(self.ingested) if key not in base_keys]
        s.today = max(int(s.today or 0), self.day)
        return s

    def recompute_full(self) -> "World":
        w = World(self.base, extra_docs=[self._docs[k] for k in sorted(self.ingested, key=lambda k: self.ingested[k])],
                  day=self.day)
        for k, day in self.ingested.items():
            w.ingested[k] = day
        w.version = self.version
        for did, dec in self.decisions.items():
            fresh = dec.model_copy(deep=True)
            if dec.status == "invalidated":
                fresh.status = "invalidated"  # sticky by design: recorded in the mission log
            elif dec.status in ("proposed", "valid"):
                fresh.status = "valid" if all(w._current_fp(n) == fp for n, fp in self.dep_fp[did].items()) \
                    else "invalidated"
            w.decisions[did] = fresh
            w.dep_fp[did] = dict(self.dep_fp[did])
        w.approvals = {k: v.model_copy(deep=True) for k, v in self.approvals.items()}
        w.actions = {k: v.model_copy(deep=True) for k, v in self.actions.items()}
        return w

    # ------------------------------------------------------------------ verification
    def fingerprint(self) -> dict:
        return {"beliefs": {k: _fp(v) for k, v in sorted(self._d.beliefs.items())},
                "constraints": {k: _fp(v) for k, v in sorted(self._d.constraints.items())},
                "claims": sorted(self._d.claims),
                "decisions": {k: v.status for k, v in sorted(self.decisions.items())}}

    def verify_against_full(self) -> list[str]:
        """[] when the incremental state equals a from-scratch rebuild; otherwise the differences."""
        a, b = self.fingerprint(), self.recompute_full().fingerprint()
        diffs = []
        for part in ("claims", "beliefs", "constraints", "decisions"):
            if a[part] != b[part]:
                if isinstance(a[part], dict):
                    keys = sorted(k for k in set(a[part]) | set(b[part]) if a[part].get(k) != b[part].get(k))
                else:
                    keys = sorted(set(a[part]) ^ set(b[part]))
                diffs.append(f"{part}: {keys[:10]}")
        return diffs

    # ------------------------------------------------------------------ mission log (decisions, approvals, actions)
    def add_decision(self, decision_id: str, action_kind: str, params: dict, depends_on: Iterable[str],
                     plan_version: int = 0) -> DecisionNode:
        deps = sorted(set(depends_on))
        missing = [n for n in deps if self._current_fp(n) is None]
        if missing:
            raise KeyError(f"decision depends on unknown belief / constraint ids: {missing}")
        dec = DecisionNode(id=decision_id, action_kind=action_kind, params=params, depends_on=deps,
                           plan_version=plan_version, status="valid")
        self.decisions[decision_id] = dec
        self.dep_fp[decision_id] = {n: self._current_fp(n) for n in deps}  # type: ignore[misc]
        return dec

    def evidence_hash(self, decision_id: str) -> str:
        return canonical_hash(self.dep_fp.get(decision_id, {}))

    def decision_valid(self, decision_id: str) -> bool:
        dec = self.decisions.get(decision_id)
        if dec is None or dec.status not in ("proposed", "valid"):
            return False
        return all(self._current_fp(n) == fp for n, fp in self.dep_fp[decision_id].items())

    def request_approval(self, approval_id: str, decision_id: str, plan_hash: str, day: int,
                         expires_day: Optional[int] = None) -> ApprovalNode:
        if not self.decision_valid(decision_id):
            raise ValueError(f"decision {decision_id} is not valid")
        ap = ApprovalNode(id=approval_id, decision_id=decision_id, plan_hash=plan_hash,
                          evidence_hash=self.evidence_hash(decision_id), day=day, expires_day=expires_day)
        self.approvals[approval_id] = ap
        return ap

    def approval_usable(self, approval_id: str, day: int) -> tuple[bool, str]:
        ap = self.approvals.get(approval_id)
        if ap is None:
            return False, "unknown approval"
        if ap.status != "granted":
            return False, f"approval is {ap.status}"
        if ap.expires_day is not None and day > ap.expires_day:
            ap.status = "expired"
            return False, "approval expired"
        if not self.decision_valid(ap.decision_id):
            return False, "the decision's evidence changed since approval"
        if ap.evidence_hash != self.evidence_hash(ap.decision_id):
            return False, "evidence hash mismatch"
        return True, "ok"

    def add_action(self, action_id: str, decision_id: str, kind: str, idempotency_key: str) -> ActionNode:
        ac = ActionNode(id=action_id, decision_id=decision_id, kind=kind, idempotency_key=idempotency_key)
        self.actions[action_id] = ac
        return ac

    # ------------------------------------------------------------------ views + persistence
    @property
    def truth(self) -> TruthState:
        return self._d.truth

    def belief(self, subject: str, attribute: str, role: str = "best") -> Optional[BeliefNode]:
        return self._d.beliefs.get(f"B:{subject}:{attribute}:{role}")

    def graph(self) -> dict:
        nodes = []
        for kind in ("document", "claim", "belief", "constraint", "decision", "approval", "action"):
            for n in self.nodes(kind):  # type: ignore[arg-type]
                label = getattr(n, "id")
                if isinstance(n, ClaimNode):
                    label = f"{n.subject} {n.attribute}"
                elif isinstance(n, BeliefNode):
                    label = f"{n.subject} {n.attribute} ({n.method})"
                elif isinstance(n, DocumentNode):
                    label = n.subject or n.doc_id
                nodes.append({"id": n.id, "kind": kind, "label": label, "data": n.model_dump(mode="json")})
        ids = {n["id"] for n in nodes}
        edges = [{"from": a, "to": b, "kind": k} for a, b, k in self.edges() if a in ids and b in ids]
        return {"version": self.version, "nodes": nodes, "edges": edges}

    def to_dict(self) -> dict:
        return {"version": self.version, "day": self.day,
                "ingested": [{"doc": self._docs[k].model_dump(mode="json"), "day": d}
                             for k, d in sorted(self.ingested.items(), key=lambda kv: (kv[1], kv[0]))],
                "decisions": {k: v.model_dump(mode="json") for k, v in self.decisions.items()},
                "dep_fp": self.dep_fp,
                "approvals": {k: v.model_dump(mode="json") for k, v in self.approvals.items()},
                "actions": {k: v.model_dump(mode="json") for k, v in self.actions.items()},
                "history": [h.model_dump(mode="json") for h in self.history]}

    @classmethod
    def from_dict(cls, data: dict, base: ProjectState) -> "World":
        docs = [Document.model_validate(r["doc"]) for r in data.get("ingested", [])]
        w = cls(base, extra_docs=docs, day=data.get("day"))
        for r in data.get("ingested", []):
            w.ingested[(r["doc"]["doc_id"], int(r["doc"].get("version", 1)))] = int(r["day"])
        w.version = int(data.get("version", 0))
        w.decisions = {k: DecisionNode.model_validate(v) for k, v in data.get("decisions", {}).items()}
        w.dep_fp = {k: dict(v) for k, v in data.get("dep_fp", {}).items()}
        w.approvals = {k: ApprovalNode.model_validate(v) for k, v in data.get("approvals", {}).items()}
        w.actions = {k: ActionNode.model_validate(v) for k, v in data.get("actions", {}).items()}
        w.history = [WorldDelta.model_validate(h) for h in data.get("history", [])]
        return w
