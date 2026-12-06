"""SCHEDBench RCPSP single-mode (family `RCPSP-SM`): text parser, feasibility checker, serial SGS heuristic.

Parser strategy (fail closed; every rule was written on the DEV split only):
1. The body after the generic rules is split into lines; the first paragraph is the instance intro
   (it states "<n> total activities").
2. Precedence lines are matched by phrase templates (pred/succ lists). List sides are split on commas;
   an ambiguous two-item "A and B" is split only if both parts are defined activities.
3. Activity names = everything named in precedence lines; each name must be the subject of exactly one
   definition line (a line with a duration), matched case-insensitively.
4. Durations: "<n> time unit(s)" or "duration <n>"; demands: "<n> <people|crew members|staff members>
   (of|from) <Resource>"; capacities: a line with one resource name and one integer.
5. Validation: #names == stated total; every line classified; each resource has one capacity; graph
   acyclic; one start and one finish milestone (from the definition wording, else the unique zero-duration
   source / sink); activities with no stated predecessor follow the start milestone (implicit arcs).
6. The generator grammar (SCHEDBench_Datagen structs.json, MIT) was read to confirm the templates.
Any violation raises ParseError, which the benchmark counts as a failure.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


from .common import ParseError  # noqa: E402  (shared: one failure type for every parser)


@dataclass
class RCPSP:
    names: list[str]                       # canonical names (as written in the definition line), in definition order
    dur: dict[str, int]
    demand: dict[str, dict[str, int]]
    cap: dict[str, int]
    preds: dict[str, set[str]] = field(default_factory=dict)
    start: str = ""
    finish: str = ""
    lossy_lines: int = 0


_UNIT = r"(?:people|persons?|crew members?|staff members?|workers?|units?)"
_RES_END = r"(?=,| and \d| and has| and requires| and is| while| during| over| for the| for its| whenever| throughout| in every| per |;|\.|$)"
_DEMAND = re.compile(r"(\d+) " + _UNIT + r" (?:of|from) (.+?)" + _RES_END)

# Precedence templates: (regex, which group is predecessor list, which is successor list)
_SP = r"(?:Each of |Each activity in |Every activity in |Any activity in |Each activity named in |Every activity named in |Any activity named in |None of |No activity in |Starting any activity in |Starting |The start of every activity in |The start of each activity in |The start of )?"
_ANY = r"(?:any of |any activity in |every activity in |each of |each activity in )?"
_PREC = [
    (rf"^{_SP}(?P<s>.+?) (?:may|can) start only after (?P<p>.+?) (?:is complete|has finished|has been completed)$", ),
    (rf"^{_SP}(?P<s>.+?) (?:is|are) allowed to start only once (?P<p>.+?) has finished$", ),
    (rf"^{_SP}(?P<s>.+?) must wait until (?P<p>.+?) has finished before starting$", ),
    (rf"^{_SP}(?P<s>.+?) requires? prior completion of (?P<p>.+?)$", ),
    (rf"^(?P<p>.+?) must reach completion before {_ANY}(?P<s>.+?) (?:may|can) begin$", ),
    (rf"^(?:Prior completion|Completion) of (?P<p>.+?) is (?:necessary|required) before {_ANY}(?P<s>.+?) (?:starts|start|can begin|can start|begins|begin)$", ),
    (rf"^{_SP}(?P<s>.+?) may not begin until after (?P<p>.+?) has been completed$", ),
    (rf"^{_SP}(?P<s>.+?) cannot start until (?P<p>.+?) has finished$", ),
    (rf"^(?P<p>.+?) has to be complete before {_ANY}(?P<s>.+?) (?:is|are) permitted to start$", ),
    (rf"^{_SP}(?P<s>.+?) is contingent on the completion of (?P<p>.+?)$", ),
    (rf"^Before {_ANY}(?P<s>.+?) can start, (?P<p>.+?) must have (?:finished|been completed)$", ),
    (rf"^{_SP}(?P<s>.+?) can(?:not)? begin prior to the completion of (?P<p>.+?)$", ),
    (rf"^(?P<p>.+?) is required before {_ANY}(?P<s>.+?) can (?:begin|start)$", ),
    (rf"^(?P<p>.+?) must be completed before {_ANY}(?P<s>.+?) (?:starts|start|can start|begins)$", ),
    (rf"^(?P<p>.+?) has to finish before {_ANY}(?P<s>.+?) (?:begins|can begin|can start|starts)$", ),
    (rf"^{_SP}(?P<s>.+?) may begin only after (?P<p>.+?) has been completed$", ),
    (rf"^{_SP}(?P<s>.+?) may start until (?P<p>.+?) has finished$", ),
    (rf"^(?P<p>.+?) must finish before {_ANY}(?P<s>.+?) can (?:start|begin)$", ),
]
_PREC = [re.compile(t[0]) for t in _PREC]
# Index of "{predecessor} must finish before {successor_lower} can start." In the generator
# (SCHEDBench_Datagen @ df2c215, rcpsp/singlemode/translate.py) this template is also used for
# predecessors with SEVERAL successors and then renders only the first one, so the text can omit arcs
# of the source instance. Instances containing it are flagged "possibly under-specified".
LOSSY_TEMPLATE = 17


def _split_list(side: str) -> list[list[str]]:
    """Return candidate splits: unambiguous comma lists -> one split; 'A and B' -> [[A and B], [A, B]]."""
    side = side.strip()
    if "," in side:
        parts = [p.strip() for p in re.split(r",\s*(?:and\s+|or\s+)?", side) if p.strip()]
        return [parts]
    if " and " in side:
        out = [[side]]
        bits = side.split(" and ")
        for i in range(1, len(bits)):
            out.append([" and ".join(bits[:i]).strip(), " and ".join(bits[i:]).strip()])
        return out
    return [[side]]


def _has_duration(line: str) -> bool:
    return bool(re.search(r"\btime units?\b|\bduration\b", line))


def _duration(line: str) -> int:
    m = re.findall(r"(\d+) time units?\b", line) or re.findall(r"\bduration (?:of |is )?(\d+)\b", line)
    if len(set(m)) != 1:
        raise ParseError(f"duration in {line[:80]!r}")
    return int(m[0])


def _word_re(name: str) -> re.Pattern:
    return re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", re.I)


def parse(text: str) -> RCPSP:
    body = text.split("Start times are non-negative integers.")[-1].strip()
    paras = body.split("\n\n")
    intro, rest = paras[0], "\n".join(paras[1:])
    m = re.search(r"(\d+) total activities", intro)
    if not m:
        raise ParseError("stated total not found")
    total = int(m.group(1))
    lines = [ln.strip().rstrip(".").strip() for ln in rest.split("\n") if ln.strip()]

    prec_raw: list[tuple[list[list[str]], list[list[str]]]] = []
    lossy = 0
    defs: list[str] = []
    masked: list[str] = []
    others: list[str] = []
    for ln in lines:
        if _has_duration(ln):
            defs.append(ln)
            # resource names inside demand phrases must not be mistaken for activity names
            masked.append(_DEMAND.sub(lambda m: " " * len(m.group(0)), ln))
            continue
        for i, rx in enumerate(_PREC):
            mm = rx.match(ln)
            if mm:
                if i == LOSSY_TEMPLATE:
                    lossy += 1
                prec_raw.append((_split_list(mm.group("p")), _split_list(mm.group("s"))))
                break
        else:
            others.append(ln)

    def defined(name: str) -> bool:
        return sum(1 for d in masked if _word_re(name).search(d)) >= 1

    names_ci: dict[str, str] = {}
    edges_ci: list[tuple[str, str]] = []
    for psplits, ssplits in prec_raw:
        sides = []
        for splits in (psplits, ssplits):
            ok = [s for s in splits if all(defined(x) for x in s)]
            if len(ok) != 1:
                if len(ok) > 1:  # prefer the single-name reading only if the long name is itself defined
                    ok = [ok[0]]
                else:
                    raise ParseError(f"cannot resolve list {splits[0]!r}")
            sides.append(ok[0])
        for p in sides[0]:
            for s in sides[1]:
                edges_ci.append((p.lower(), s.lower()))
        for x in sides[0] + sides[1]:
            names_ci.setdefault(x.lower(), x)

    # assign each definition line to exactly one name (longest match wins; shorter names inside it ignored)
    dur: dict[str, int] = {}
    demand: dict[str, dict[str, int]] = {}
    canon: dict[str, str] = {}
    order: list[str] = []
    start_ci, finish_ci = [], []
    for d, dm_ in zip(defs, masked):
        hits = [(mm.start(), mm.end(), k) for k in names_ci for mm in _word_re(k).finditer(dm_)]
        hits = [h for h in hits if not any(o[0] <= h[0] and h[1] <= o[1] and (o[1] - o[0]) > (h[1] - h[0]) for o in hits)]
        keys = {h[2] for h in hits}
        if len(keys) != 1:
            raise ParseError(f"definition names {sorted(keys)} in {d[:80]!r}")
        k = keys.pop()
        if k in dur:
            raise ParseError(f"activity defined twice: {k!r}")
        h = min(hits)
        canon[k] = d[h[0]:h[1]]
        order.append(k)
        if re.search(r"\b(?:start|starting) milestone\b", d, re.I):
            start_ci.append(k)
        if re.search(r"\b(?:finish|ending|end|final) milestone\b", d, re.I):
            finish_ci.append(k)
        dur[k] = _duration(d)
        dm: dict[str, int] = {}
        for q, res in _DEMAND.findall(d):
            res = res.strip()
            dm[res] = dm.get(res, 0) + int(q)
        demand[k] = dm
    missing = set(names_ci) - set(dur)
    if missing:
        raise ParseError(f"names without a definition: {sorted(missing)[:3]}")
    if len(dur) != total:
        raise ParseError(f"parsed {len(dur)} activities, stated {total}")

    resources = {r for dm in demand.values() for r in dm}
    cap: dict[str, int] = {}
    for ln in others:
        rs = [r for r in resources if _word_re(r).search(ln)]
        nums = re.findall(r"\b\d+\b", ln)
        if len(rs) == 1 and len(nums) == 1:
            if rs[0] in cap:
                raise ParseError(f"two capacities for {rs[0]!r}")
            cap[rs[0]] = int(nums[0])
        elif len(rs) > 1 and len(nums) == 1:
            # e.g. "Steel and Framing Crew" also matches a shorter resource name: keep the longest
            r = max(rs, key=len)
            if any(o != r and o.lower() not in r.lower() for o in rs):
                raise ParseError(f"capacity line mentions several resources: {ln[:80]!r}")
            cap[r] = int(nums[0])
        else:
            raise ParseError(f"unclassified line: {ln[:90]!r}")
    if set(cap) != resources:
        raise ParseError(f"capacities {sorted(cap)} vs resources {sorted(resources)}")

    names = [canon[k] for k in order]
    to_c = {k: canon[k] for k in order}
    preds = {n: set() for n in names}
    for p, s in edges_ci:
        preds[to_c[s]].add(to_c[p])
    inst = RCPSP(names=names, dur={to_c[k]: v for k, v in dur.items()},
                 demand={to_c[k]: v for k, v in demand.items()}, cap=cap, preds=preds, lossy_lines=lossy)
    topo(inst)  # raises on cycle
    succs = {n: set() for n in names}
    for s, ps in preds.items():
        for p in ps:
            succs[p].add(s)
    # milestones are identified by their definition lines; activities with no stated predecessor follow
    # the start milestone and activities with no stated successor precede the finish milestone (implicit)
    # One generator template ("{activity} has duration {n} and requires ... while active") does not say
    # "milestone"; then the milestone is the unique zero-duration activity with no predecessor (start) /
    # no successor (finish). Real activities have positive durations in PSPLIB.
    if not start_ci:
        start_ci = [k for k in order if dur[k] == 0 and not preds[to_c[k]]]
    if not finish_ci:
        finish_ci = [k for k in order if dur[k] == 0 and not succs[to_c[k]]]
    if len(start_ci) != 1 or len(finish_ci) != 1:
        raise ParseError(f"milestone definitions: {len(start_ci)} start, {len(finish_ci)} finish")
    inst.start, inst.finish = to_c[start_ci[0]], to_c[finish_ci[0]]
    if preds[inst.start] or succs[inst.finish]:
        raise ParseError("start milestone has a predecessor or finish milestone has a successor")
    for n in names:
        if n != inst.start and not preds[n]:
            preds[n].add(inst.start)
        if n != inst.finish and not succs[n]:
            preds[inst.finish].add(n)
    if inst.dur[inst.start] != 0 or inst.dur[inst.finish] != 0:
        raise ParseError("milestone with non-zero duration")
    for n in names:
        for r, q in inst.demand[n].items():
            if q > cap[r]:
                raise ParseError(f"demand {q} of {r} exceeds capacity {cap[r]}")
    return inst


def topo(inst: RCPSP) -> list[str]:
    indeg = {n: len(inst.preds[n]) for n in inst.names}
    succs = {n: [] for n in inst.names}
    for s, ps in inst.preds.items():
        for p in ps:
            succs[p].append(s)
    out, ready = [], [n for n in inst.names if indeg[n] == 0]
    while ready:
        n = ready.pop(0)
        out.append(n)
        for s in succs[n]:
            indeg[s] -= 1
            if indeg[s] == 0:
                ready.append(s)
    if len(out) != len(inst.names):
        raise ParseError("precedence cycle")
    return out


# ----------------------------------------------------------------------------- checker
_LINE = re.compile(r"^\s*(.+?):\s*(-?\d+)\s*$")


def check(inst: RCPSP, response: str) -> tuple[bool, int | None, str]:
    """Official SM format: '<ActivityName>: <integer>' per line. Strict exact names."""
    st: dict[str, int] = {}
    for line in response.strip().splitlines():
        if not line.strip():
            continue
        m = _LINE.match(line)
        if not m:
            return False, None, f"bad line {line[:60]!r}"
        n, v = m.group(1).strip(), int(m.group(2))
        if n not in inst.dur:
            return False, None, f"unknown activity {n[:40]!r}"
        if n in st:
            return False, None, f"duplicate {n[:40]!r}"
        if v < 0:
            return False, None, "negative start"
        st[n] = v
    if set(st) != set(inst.names):
        return False, None, f"missing {len(set(inst.names) - set(st))} activities"
    for s, ps in inst.preds.items():
        for p in ps:
            if st[s] < st[p] + inst.dur[p]:
                return False, None, f"precedence {p[:30]!r} -> {s[:30]!r}"
    if st[inst.start] != 0:
        return False, None, "start milestone not at 0"
    ms = max(st[n] + inst.dur[n] for n in inst.names)
    if st[inst.finish] != ms:
        return False, None, "finish milestone start != makespan"
    events = sorted({st[n] for n in inst.names})
    for t in events:
        for r, c in inst.cap.items():
            use = sum(inst.demand[n].get(r, 0) for n in inst.names if st[n] <= t < st[n] + inst.dur[n])
            if use > c:
                return False, None, f"resource {r[:30]!r} over capacity at t={t}"
    return True, ms, "ok"


# ----------------------------------------------------------------------------- serial SGS (LFT priority)
def solve_sgs(inst: RCPSP) -> dict[str, int]:
    order = topo(inst)
    succs = {n: [] for n in inst.names}
    for s, ps in inst.preds.items():
        for p in ps:
            succs[p].append(s)
    # latest finish times from the critical-path backward pass (resource-free)
    es = {}
    for n in order:
        es[n] = max((es[p] + inst.dur[p] for p in inst.preds[n]), default=0)
    horizon = max(es[n] + inst.dur[n] for n in inst.names)
    lf = {}
    for n in reversed(order):
        lf[n] = min((lf[s] - inst.dur[s] for s in succs[n]), default=horizon)
    idx = {n: i for i, n in enumerate(inst.names)}
    usage: dict[int, dict[str, int]] = {}
    start: dict[str, int] = {}
    done: set[str] = set()
    while len(start) < len(inst.names):
        elig = [n for n in inst.names if n not in start and inst.preds[n] <= done]
        n = min(elig, key=lambda x: (lf[x], idx[x]))
        t = max((start[p] + inst.dur[p] for p in inst.preds[n]), default=0)
        while True:
            if all(usage.get(u, {}).get(r, 0) + q <= inst.cap[r]
                   for u in range(t, t + inst.dur[n]) for r, q in inst.demand[n].items()):
                break
            t += 1
        start[n] = t
        for u in range(t, t + inst.dur[n]):
            slot = usage.setdefault(u, {})
            for r, q in inst.demand[n].items():
                slot[r] = slot.get(r, 0) + q
        done.add(n)
    ms = max(start[n] + inst.dur[n] for n in inst.names)
    start[inst.finish] = ms  # zero-duration sink at the makespan (official rule)
    return start


def render(inst: RCPSP, start: dict[str, int]) -> str:
    return "\n".join(f"{n}: {start[n]}" for n in inst.names)


def lower_bound(inst: RCPSP) -> int:
    """max(critical path, ceil(resource work / capacity)) - a valid lower bound if the parse is right."""
    es = {}
    for n in topo(inst):
        es[n] = max((es[p] + inst.dur[p] for p in inst.preds[n]), default=0)
    cp = max(es[n] + inst.dur[n] for n in inst.names)
    rb = max((-(-sum(inst.dur[n] * inst.demand[n].get(r, 0) for n in inst.names) // c) for r, c in inst.cap.items()
              if c > 0), default=0)
    return max(cp, rb)
