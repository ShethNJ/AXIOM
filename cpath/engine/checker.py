"""Independent certificate checker. Does NOT import the solver (cpath.engine.stn); check.py enforces this.

verify_certificate(cert, state, lever_ids=None, milestone_id=None) -> Verdict

Claim tags (machine-readable, inside Certificate.claim) understood by this checker:
    {levers: A, B, C}   the certificate is about `state` with these levers applied
    {milestone: M}      the milestone the claim is about (zero_impact; optional for feasible)
Explicit keyword arguments override the tags.
"""
from __future__ import annotations

import re
from typing import Optional

from cpath.project import quote_ok
from cpath.schemas import Certificate, Constraint, ProjectState, Verdict

_LEVERS_RE = re.compile(r"\{levers:\s*([^}]*)\}")
_MS_RE = re.compile(r"\{milestone:\s*([^}]*)\}")


def claim_levers(claim: str) -> list[str]:
    m = _LEVERS_RE.search(claim or "")
    if not m:
        return []
    return [x.strip() for x in m.group(1).split(",") if x.strip()]


def claim_milestone(claim: str) -> Optional[str]:
    m = _MS_RE.search(claim or "")
    return m.group(1).strip() if m else None


# --------------------------------------------------------------------------- raw data (own derivation)


class _Net:
    """Durations / releases / lags / deadlines read straight from the state, levers applied by own code."""

    def __init__(self, state: ProjectState, lever_ids: list[str]):
        self.dur = {a.id: a.duration.nominal_days for a in state.activities}
        self.rel = {a.id: a.release_day for a in state.activities}
        levers = {lv.id: lv for lv in state.levers}
        for lid in lever_ids:
            lv = levers[lid]  # KeyError -> caller reports
            if lv.kind == "shorten":
                self.dur[lv.target] = max(0, self.dur[lv.target] - lv.effect_days)
            elif lv.kind == "advance_release" and self.rel[lv.target] is not None:
                self.rel[lv.target] = self.rel[lv.target] - lv.effect_days
        self.prec = [(p.before, p.after, p.lag_days) for p in state.precedences]
        self.deadlines = [(m.id, m.activity, m.required_day) for m in state.milestones]

    def floor(self, a: str) -> int:
        r = self.rel[a]
        return max(r if r is not None else 0, 0)

    def structural(self) -> list[tuple[str, str, int]]:
        """(frm, to, weight) for every duration / release / precedence constraint."""
        out = []
        for a, d in self.dur.items():
            out.append((f"{a}.s", f"{a}.f", d))
            out.append((f"{a}.f", f"{a}.s", -d))
            out.append((f"{a}.s", "Z", -self.floor(a)))
        for b, af, lag in self.prec:
            out.append((f"{af}.s", f"{b}.f", -lag))
        return out

    def earliest_finish(self) -> dict[str, int]:
        """Own forward pass (iterate to fixpoint; raises on precedence cycle)."""
        es = {a: self.floor(a) for a in self.dur}
        for _ in range(len(self.dur) + 1):
            changed = False
            for b, af, lag in self.prec:
                t = es[b] + self.dur[b] + lag
                if t > es[af]:
                    es[af] = t
                    changed = True
            if not changed:
                return {a: es[a] + self.dur[a] for a in self.dur}
        raise ValueError("precedence cycle")

    def total_float(self, required: dict[str, int]) -> dict[str, int]:
        ef = self.earliest_finish()
        horizon = max(list(ef.values()) + list(required.values()) + [0])
        lf = {a: required.get(a, horizon) for a in self.dur}
        for _ in range(len(self.dur) + 1):
            changed = False
            for b, af, lag in self.prec:
                t = lf[af] - self.dur[af] - lag
                if t < lf[b]:
                    lf[b] = t
                    changed = True
            if not changed:
                break
        # activities with successors but no milestone: LF bounded by successors only
        has_succ = {b for b, _, _ in self.prec}
        for a in self.dur:
            if a in has_succ and a not in required:
                lf[a] = min(lf[af] - self.dur[af] - lag for b, af, lag in self.prec if b == a)
        return {a: lf[a] - ef[a] for a in self.dur}


def _derive_weight(c: Constraint, net: _Net) -> tuple[bool, str]:
    """True iff c.weight equals the weight implied by raw state data."""
    def act(node: str, suffix: str) -> Optional[str]:
        if node.endswith(suffix) and node[: -len(suffix)] in net.dur:
            return node[: -len(suffix)]
        return None

    if c.kind == "duration":
        a = act(c.frm, ".s")
        if a and c.to == f"{a}.f":
            return c.weight == net.dur[a], f"duration {a} = {net.dur[a]}"
        a = act(c.frm, ".f")
        if a and c.to == f"{a}.s":
            return c.weight == -net.dur[a], f"duration {a} = {net.dur[a]}"
        return False, f"malformed duration edge {c.frm}->{c.to}"
    if c.kind == "release":
        a = act(c.frm, ".s")
        if a and c.to == "Z":
            return c.weight == -net.floor(a), f"release {a} = {net.floor(a)}"
        return False, f"malformed release edge {c.frm}->{c.to}"
    if c.kind == "precedence":
        af = act(c.frm, ".s")
        b = act(c.to, ".f")
        lags = [lag for (bb, aa, lag) in net.prec if bb == b and aa == af]
        if not lags:
            return False, f"no precedence {b} -> {af} in state"
        return (-c.weight) in lags, f"lag {b}->{af} = {lags}"
    if c.kind == "deadline":
        a = act(c.to, ".f")
        reqs = [r for (_, ma, r) in net.deadlines if ma == a]
        if c.frm != "Z" or not reqs:
            return False, f"no milestone on {c.to}"
        return c.weight in reqs, f"required day(s) {reqs}"
    return False, f"unknown kind {c.kind}"


def _check_sources(cert: Certificate, state: ProjectState) -> list[str]:
    bad = []
    for c in cert.constraints:
        for s in c.sources:
            if not quote_ok(state, s):
                bad.append(f"quote mismatch {s.doc_id}[{s.start}:{s.end}]")
    return bad


def verify_certificate(cert: Certificate, state: ProjectState, lever_ids: Optional[list[str]] = None,
                       milestone_id: Optional[str] = None) -> Verdict:
    name = f"certificate:{cert.kind}"
    try:
        lever_ids = claim_levers(cert.claim) if lever_ids is None else list(lever_ids)
        net = _Net(state, lever_ids)
    except KeyError as e:
        return Verdict(check=name, passed=False, detail=f"unknown lever or activity {e}")
    errors = _check_sources(cert, state)
    if errors:
        return Verdict(check=name, passed=False, detail="; ".join(errors[:5]))

    if cert.kind == "infeasible":
        cs = cert.constraints
        if not cs:
            return Verdict(check=name, passed=False, detail="empty cycle")
        for c in cs:
            ok, why = _derive_weight(c, net)
            if not ok:
                return Verdict(check=name, passed=False, detail=f"weight {c.weight} on {c.frm}->{c.to} not implied ({why})")
        for i, c in enumerate(cs):
            nxt = cs[(i + 1) % len(cs)]
            if c.to != nxt.frm:
                return Verdict(check=name, passed=False, detail=f"chain broken at {c.to} != {nxt.frm}")
        total = sum(c.weight for c in cs)
        if cert.total is not None and total != cert.total:
            return Verdict(check=name, passed=False, detail=f"sum {total} != stated total {cert.total}")
        if total >= 0:
            return Verdict(check=name, passed=False, detail=f"cycle total {total} is not negative")
        return Verdict(check=name, passed=True, detail=f"{len(cs)}-edge cycle, total {total} < 0")

    if cert.kind == "feasible":
        sched = cert.schedule
        if not sched:
            return Verdict(check=name, passed=False, detail="no schedule")
        if sched.get("Z", 0) != 0:
            return Verdict(check=name, passed=False, detail="schedule Z must be 0")
        t = dict(sched)
        t["Z"] = 0
        for frm, to, w in net.structural():
            if frm not in t or to not in t:
                return Verdict(check=name, passed=False, detail=f"schedule missing {frm if frm not in t else to}")
            if t[to] - t[frm] > w:
                return Verdict(check=name, passed=False, detail=f"violated {to} - {frm} <= {w}")
        stated = list(cert.constraints)
        ms = milestone_id or claim_milestone(cert.claim)
        for (mid, a, r) in net.deadlines:
            if mid == ms and t.get(f"{a}.f", 10**9) > r:
                return Verdict(check=name, passed=False, detail=f"{mid} finishes {t.get(a + '.f')} > required {r}")
        for c in stated:
            if c.kind == "deadline":
                a = c.to[:-2]
                reqs = [r for (_, ma, r) in net.deadlines if ma == a]
                if c.frm != "Z" or not reqs or c.weight > min(reqs):
                    return Verdict(check=name, passed=False, detail=f"deadline {c.weight} on {c.to} looser than state")
            else:
                ok, why = _derive_weight(c, net)
                if not ok:
                    return Verdict(check=name, passed=False, detail=f"weight on {c.frm}->{c.to} not implied ({why})")
            if t.get(c.to, 10**9) - t.get(c.frm, -(10**9)) > c.weight:
                return Verdict(check=name, passed=False, detail=f"violated {c.description}")
        return Verdict(check=name, passed=True,
                       detail=f"schedule satisfies all {len(net.structural())} network constraints"
                              + (f" + {len(stated)} stated" if stated else "")
                              + (f" with levers {', '.join(lever_ids)}" if lever_ids else ""))

    if cert.kind == "zero_impact":
        ms = milestone_id or claim_milestone(cert.claim)
        mrows = [(mid, a, r) for (mid, a, r) in net.deadlines if mid == ms]
        if not mrows or not lever_ids:
            return Verdict(check=name, passed=False, detail="claim needs {levers: ...} and {milestone: ...}")
        _, a, _ = mrows[0]
        base = _Net(state, [])
        try:
            before = base.earliest_finish()[a]
            after = net.earliest_finish()[a]
        except ValueError as e:
            return Verdict(check=name, passed=False, detail=str(e))
        if before != after:
            return Verdict(check=name, passed=False, detail=f"{ms} moves {before} -> {after}")
        return Verdict(check=name, passed=True,
                       detail=f"{ms} earliest finish stays day {before} with {', '.join(lever_ids)}")

    return Verdict(check=name, passed=False, detail=f"unknown certificate kind {cert.kind}")


def total_float(state: ProjectState) -> dict[str, int]:
    """Independent float computation (vs milestone required days), for cross-checks."""
    net = _Net(state, [])
    req: dict[str, int] = {}
    for _, a, r in net.deadlines:
        req[a] = min(req.get(a, r), r)
    return net.total_float(req)
