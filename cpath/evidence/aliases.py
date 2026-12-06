"""Subjects and their aliases (PLAN §4.C C1/C6).

A claim's subject is `"<ENTITY>.<event>"`, e.g. `SWGR.delivery`, `SUB-SWGR-SD.review`, `ENERGIZE.energization`.
- An *entity* is a tracked thing: an equipment package, a submittal, or a custom entry (fixtures).
- An *event* is what happens to it: fabrication, test, ship, delivery, install, review, energization,
  submittal, booking, order, or "" when the text does not say.

`AliasTable.from_state(state)` derives entities from a ProjectState (packages, submittals, milestones,
vendors); fixtures pass explicit tables (`AliasTable.from_dict`). The same table drives the C6 check
"the quote mentions the subject".
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional

from cpath.schemas import ProjectState

# event -> regex (searched case-insensitively). Order matters only for documentation; the extractor picks the
# event keyword nearest to the value.
EVENT_PATTERNS: list[tuple[str, str]] = [
    ("energization", r"energi[sz]\w*|commission\w*"),
    ("test", r"\bFAT\b|factory acceptance test\w*|re-?test\w*|\btest(?:s|ed|ing)?\b|witness\w*"),
    ("fabrication", r"fabricat\w*|manufactur\w*|\bbuilt\b|\bbuild\b|production|winding"),
    ("review", r"\breview\w*|turnaround"),
    ("install", r"\binstall\w*|set and terminate|\bterminat\w*|\berect\w*"),
    ("ship", r"\bship(?:s|ped|ping|ment|ments)?\b|dispatch\w*|freight|transit|\bhaul\w*|leaves? the factory|"
             r"\bex[- ]?works\b|\bEXW\b|\bFOB\b|\bFCA\b|ready for collection|ready to ship"),
    ("delivery", r"deliver\w*|arriv\w*|\bETA\b|on site|\bDDP\b|\bDAP\b|\breceiv\w*"),
    ("booking", r"\bbook(?:ing|ed)?\b|\bslot\b|\bdeposit\b|\breserv\w*"),
    ("order", r"\bPO\b|purchase order|\border(?:ed)?\b"),
    ("submittal", r"submittal\w*|shop drawings?|resubmit\w*"),
]
EVENT_RES = [(e, re.compile(p, re.I)) for e, p in EVENT_PATTERNS]

# activity id token -> event
TOKEN_EVENT = {"FAB": "fabrication", "FAT": "test", "TEST": "test", "SHIP": "ship", "DELIV": "delivery",
               "INST": "install", "INT": "install", "SET": "install", "REV": "review", "ENERGIZE": "energization"}
# event -> activity id tokens that realise it (delivery is the finish of the shipping activity)
EVENT_TOKENS = {"fabrication": ("FAB",), "test": ("FAT", "TEST"), "ship": ("SHIP",), "delivery": ("SHIP", "DELIV"),
                "install": ("INST", "INT", "SET"), "review": ("REV",), "energization": ("ENERGIZE",)}
GENERIC_TOKENS = {"SUB", "REV", "FAB", "INST", "SHIP", "FAT", "INT", "SD", "CS", "SET", "TEST", "DELIV"}
_STOP = {"the", "and", "for", "with", "hall", "data", "product", "list", "points"}


@dataclass
class Entity:
    key: str
    aliases: list[str]
    kind: str = "custom"  # package | submittal | custom
    activities: dict[str, str] = field(default_factory=dict)  # event -> activity id
    parent: str = ""  # submittal -> package entity key
    weight: int = 2  # alias specificity: 3 = submittal title, 2 = package / custom, 1 = vendor name / generic

    def activity_for(self, event: str) -> Optional[str]:
        return self.activities.get(event) or (self.activities.get("ship") if event == "delivery" else None)


@dataclass
class AliasMention:
    start: int
    end: int
    text: str
    keys: list[str]  # candidate entity keys (one alias can name a package and a submittal, e.g. "Busway")
    weights: dict[str, int] = field(default_factory=dict)  # key -> alias specificity


def alias_regex(alias: str) -> re.Pattern:
    """Whitespace-tolerant, plural-tolerant, word-bounded: "480V switchgear" matches "480 V switchgear"."""
    toks = re.findall(r"\d+(?:\.\d+)?|[A-Za-z]+|[^\sA-Za-z\d]", alias)
    parts = []
    for i, t in enumerate(toks):
        parts.append(re.escape(t))
        if i + 1 < len(toks):
            nxt = toks[i + 1]
            glue_tight = (t[-1].isdigit() and nxt[0].isalpha()) or not t[-1].isalnum() or not nxt[0].isalnum()
            parts.append(r"\s*" if glue_tight else r"[\s-]+")
    body = "".join(parts)
    if toks and toks[-1].isalpha():
        body += r"(?:s|es)?"
    return re.compile(r"(?<![\w-])" + body + r"(?![\w-])", re.I)


class AliasTable:
    def __init__(self, entities: Iterable[Entity] = (), activity_index: Optional[dict[str, tuple[str, str]]] = None):
        self.entities: dict[str, Entity] = {}
        self.activity_index: dict[str, tuple[str, str]] = dict(activity_index or {})
        self._patterns: list[tuple[re.Pattern, str, str, int]] = []  # (regex, alias, key, weight)
        for e in entities:
            self.add(e)

    # ------------------------------------------------------------------ building
    def add(self, e: Entity) -> None:
        if e.key in self.entities:
            old = self.entities[e.key]
            old.aliases = list(dict.fromkeys(old.aliases + e.aliases))
            old.activities = {**e.activities, **old.activities}
            if old.kind == "custom" and e.kind != "custom":
                old.kind = e.kind
            old.parent = old.parent or e.parent
        else:
            self.entities[e.key] = Entity(e.key, list(e.aliases), e.kind, dict(e.activities), e.parent, e.weight)
        for a in e.aliases:
            if a and len(a.strip()) >= 2:
                self._patterns.append((alias_regex(a), a, e.key, e.weight))
        for ev, act in e.activities.items():
            self.activity_index.setdefault(act, (e.key, ev))
        self._patterns.sort(key=lambda p: (-len(p[1]), p[1], p[2]))

    @classmethod
    def from_dict(cls, d: dict) -> "AliasTable":
        """{"entities": [{"key": "CHLR", "aliases": ["chiller"], "activities": {"delivery": "CHLR-SHIP"}}, ...]}"""
        return cls(Entity(key=x["key"], aliases=list(x.get("aliases", [])), kind=x.get("kind", "custom"),
                          activities=dict(x.get("activities", {})), parent=x.get("parent", ""),
                          weight=int(x.get("weight", 2)))
                   for x in d.get("entities", []))

    @classmethod
    def from_state(cls, state: ProjectState) -> "AliasTable":
        by_pkg: dict[str, list[str]] = {}
        for a in state.activities:
            by_pkg.setdefault(a.package or a.id, []).append(a.id)
        pkg_key: dict[str, str] = {}
        entities: list[Entity] = []
        for pkg, acts in by_pkg.items():
            key = _package_key(acts)
            pkg_key[pkg] = key
            aliases = [pkg]
            words = [w for w in re.findall(r"[A-Za-z]+", pkg) if w.lower() not in _STOP]
            if len(words) > 1 and len(words[-1]) >= 5:
                aliases.append(words[-1])  # head noun: "480V switchgear" -> "switchgear"
            activities: dict[str, str] = {}
            ambiguous: set[str] = set()
            for aid in acts:
                for tok in reversed(aid.split("-")):
                    ev = TOKEN_EVENT.get(tok)
                    if ev:
                        if ev in activities:
                            ambiguous.add(ev)  # e.g. two review activities in one package: name the submittal
                        else:
                            activities[ev] = aid
                        break
            for ev in ambiguous:
                activities.pop(ev, None)
            entities.append(Entity(key=key, aliases=aliases, kind="package", activities=activities))
        for m in state.milestones:
            act = next((a for a in state.activities if a.id == m.activity), None)
            if act is None:
                continue
            key = pkg_key.get(act.package or act.id)
            short = _strip_event_words(m.name)
            entities.append(Entity(key=key, aliases=[m.name], kind="package"))
            if short and short != m.name:
                entities.append(Entity(key=key, aliases=[short], kind="package", weight=0))
        derived: dict[str, list[str]] = {}
        for s in state.submittals:
            for short in _short_titles(s.title, s.package):
                derived.setdefault(short.lower(), []).append(s.id)
        for s in state.submittals:
            parent = pkg_key.get(s.package, "")
            gates = s.gates_activity if s.gates_activity.endswith("REV") else ""
            entities.append(Entity(key=s.id, aliases=[s.title, s.id], kind="submittal",
                                   activities={"review": gates} if gates else {}, parent=parent, weight=3))
            shorts = [x for x in _short_titles(s.title, s.package) if derived.get(x.lower()) == [s.id]]
            if shorts:
                entities.append(Entity(key=s.id, aliases=shorts, kind="submittal", parent=parent, weight=2))
            if parent:
                vendor_aliases = [s.vendor]
                first = s.vendor.split()[0] if s.vendor else ""
                if len(first) >= 5 and first[0].isupper():
                    vendor_aliases.append(first)
                entities.append(Entity(key=parent, aliases=vendor_aliases, kind="package", weight=1))
        table = cls()
        for e in entities:
            table.add(e)
        for a in state.activities:  # every activity id is addressable (schedule tables)
            key = pkg_key.get(a.package or a.id)
            ev = next((TOKEN_EVENT[t] for t in reversed(a.id.split("-")) if t in TOKEN_EVENT), "")
            if a.id.startswith("SUB-") and ev == "review":
                sub = next((s.id for s in state.submittals if s.gates_activity == a.id), None)
                key = sub or key
            table.activity_index[a.id] = (key, ev)
        return table

    def merged(self, other: "AliasTable") -> "AliasTable":
        t = AliasTable()
        t.entities = {}
        for src in (self, other):
            for rx, alias, key, w in src._patterns:
                t._patterns.append((rx, alias, key, w))
            for k, e in src.entities.items():
                if k in t.entities:
                    old = t.entities[k]
                    old.aliases = list(dict.fromkeys(old.aliases + e.aliases))
                    old.activities = {**e.activities, **old.activities}
                else:
                    t.entities[k] = Entity(e.key, list(e.aliases), e.kind, dict(e.activities), e.parent, e.weight)
        t._patterns.sort(key=lambda p: (-len(p[1]), p[1], p[2]))
        t.activity_index = {**self.activity_index, **other.activity_index}
        return t

    # ------------------------------------------------------------------ lookup
    def mentions(self, text: str, start: int = 0, end: Optional[int] = None) -> list[AliasMention]:
        """Non-overlapping alias mentions in text[start:end], longest alias first. Spans are absolute."""
        end = len(text) if end is None else end
        taken: list[AliasMention] = []
        for rx, _alias, key, w in self._patterns:
            for m in rx.finditer(text, start, end):
                s, e = m.start(), m.end()
                hit = next((t for t in taken if not (e <= t.start or s >= t.end)), None)
                if hit is None:
                    taken.append(AliasMention(s, e, m.group(0), [key], {key: w}))
                elif (hit.start, hit.end) == (s, e):
                    if key not in hit.keys:
                        hit.keys.append(key)
                    hit.weights[key] = max(hit.weights.get(key, 0), w)
        return sorted(taken, key=lambda t: t.start)

    def mentions_entity(self, text: str, key: str) -> bool:
        ent = self.entities.get(key)
        if ent is None:
            return False
        keys = {key, ent.parent} if ent.parent else {key}
        keys |= {k for k, e in self.entities.items() if e.parent == key}
        return any(set(m.keys) & keys for m in self.mentions(text))

    def choose(self, keys: list[str], event: str) -> str:
        """One alias naming several entities: submittal entities win for review / submittal events."""
        if len(keys) == 1:
            return keys[0]
        subs = [k for k in keys if self.entities.get(k) and self.entities[k].kind == "submittal"]
        pkgs = [k for k in keys if k not in subs]
        if event in ("review", "submittal") and subs:
            return sorted(subs)[0]
        return sorted(pkgs or subs)[0]

    def activity_for(self, subject: str) -> Optional[str]:
        if "." not in subject:
            return None
        key, event = subject.rsplit(".", 1)
        ent = self.entities.get(key)
        return ent.activity_for(event) if ent else None


def _package_key(activity_ids: list[str]) -> str:
    c: Counter = Counter()
    first: dict[str, int] = {}
    for i, aid in enumerate(activity_ids):
        for t in aid.split("-"):
            if t in GENERIC_TOKENS or t.isdigit():
                continue
            c[t] += 1
            first.setdefault(t, i * 10 + len(first))
    if not c:
        return activity_ids[0]
    return sorted(c, key=lambda t: (-c[t], first[t]))[0]


def _short_titles(title: str, package: str) -> list[str]:
    """Shorter names a submittal is called by in prose: the title without its package name
    ("480 V switchgear shop drawings" -> "shop drawings") or without its first word
    ("Breaker coordination study" -> "coordination study"). Only multi-word remainders are kept."""
    out = []
    rx = alias_regex(package) if package else None
    if rx:
        rest = rx.sub(" ", title).strip(" -,")
        rest = re.sub(r"\s+", " ", rest)
        if rest != title and len(rest.split()) >= 2:
            out.append(rest)
    words = title.split()
    if len(words) >= 3 and words[0].isalpha():
        out.append(" ".join(words[1:]))
    return list(dict.fromkeys(out))


def _strip_event_words(name: str) -> str:
    out = name
    for _e, rx in EVENT_RES:
        out = rx.sub("", out)
    out = re.sub(r"\s+", " ", re.sub(r"\band\b", " ", out)).strip(" -,")
    return out if len(out) >= 3 else ""


def events_in(text: str, start: int = 0, end: Optional[int] = None) -> list[tuple[int, int, str]]:
    """(start, end, event) for every event keyword in text[start:end] (absolute spans)."""
    end = len(text) if end is None else end
    out = []
    for ev, rx in EVENT_RES:
        for m in rx.finditer(text, start, end):
            out.append((m.start(), m.end(), ev))
    return sorted(out)
