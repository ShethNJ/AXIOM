"""Checker for SpecCompliance. Own comparison code (does not import the compliance specialist or any solver).

Passes iff the result names a chosen quotation of the primitive's package, every requirement of the primitive
holds on that quotation's attributes as stored in the project, every mandatory spec_requirement fact of the
project for that package is among the primitive's requirements (a job cannot silently drop one), and every
source the quotation cites is an exact quote of its document.
"""
from __future__ import annotations

from cpath.project import quote_ok
from cpath.registry import register_checker
from cpath.schemas import ProjectState, Verdict


def _get(d, key):
    return d.get(key) if isinstance(d, dict) else getattr(d, key, None)


def _key(name) -> str:
    return str(name).replace(" ", "").lower()


def _f(x):
    if isinstance(x, bool):
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _holds(have, op, want) -> bool:
    def eq(a, b):
        fa, fb = _f(a), _f(b)
        return abs(fa - fb) < 1e-9 if fa is not None and fb is not None else str(a).strip().lower() == str(b).strip().lower()
    if op == "==":
        return eq(have, want)
    if op in ("<=", ">="):
        h, w = _f(have), _f(want)
        return h is not None and w is not None and (h <= w if op == "<=" else h >= w)
    if op == "in":
        return isinstance(want, (list, tuple)) and any(eq(have, w) for w in want)
    return False


def check_spec_compliance(primitive, state: ProjectState, plan: dict) -> Verdict:
    name = "spec_compliance"
    pkg = _get(primitive, "package")
    reqs = [r if isinstance(r, dict) else r.model_dump() for r in (_get(primitive, "requirements") or [])]
    qid = plan.get("chosen_quote_id") if isinstance(plan, dict) else None
    if qid is None:
        return Verdict(check=name, passed=False, detail="no quotation chosen: nothing to check")
    q = next((x for x in state.quotes if x.id == qid), None)
    if q is None:
        return Verdict(check=name, passed=False, detail=f"unknown quotation {qid}")
    if not (_key(q.package).endswith(_key(pkg)) or _key(pkg).endswith(_key(q.package))):
        return Verdict(check=name, passed=False, detail=f"{qid} is for {q.package}, not {pkg}")
    stated = {(r["attribute"], r["op"], repr(r["value"])) for r in reqs}
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "spec_requirement" and _key(v.get("package", "")) == _key(q.package) \
                and v.get("mandatory", True) and (v["attribute"], v["op"], repr(v["value"])) not in stated:
            return Verdict(check=name, passed=False,
                           detail=f"mandatory project requirement {v['attribute']} {v['op']} {v['value']!r} "
                                  f"({f.id}) is missing from the job")
    if not reqs:
        return Verdict(check=name, passed=False, detail=f"no requirements stated for {pkg}")
    fails = []
    for r in reqs:
        if r["attribute"] not in q.attributes:
            if r.get("mandatory", True):
                fails.append(f"{r['attribute']} not stated by {qid}")
            continue
        if not _holds(q.attributes[r["attribute"]], r["op"], r["value"]) and r.get("mandatory", True):
            fails.append(f"{r['attribute']} = {q.attributes[r['attribute']]!r} fails {r['op']} {r['value']!r}")
    for fid in q.fact_ids:
        f = next((x for x in state.facts if x.id == fid), None)
        if f is None or not quote_ok(state, f.source):
            fails.append(f"source of {fid} is not an exact quote")
    if fails:
        return Verdict(check=name, passed=False, detail=f"{qid}: " + "; ".join(fails))
    return Verdict(check=name, passed=True,
                   detail=f"{qid} meets all {sum(1 for r in reqs if r.get('mandatory', True))} mandatory requirements "
                          f"of {pkg} (sources re-checked)")


register_checker("spec_compliance", check_spec_compliance)
