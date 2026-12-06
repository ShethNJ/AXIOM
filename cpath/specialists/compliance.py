"""Compliance specialist: equipment attributes (quotes / spec sheets) vs SpecRequirement, with sources.

evaluate(attributes, requirements) -> list of per-requirement results. Semantics (fail closed):
    "==" numbers compare as floats, strings case-insensitively after trimming; "<=" / ">=" numeric only;
    "in" the requirement value is a list. A missing attribute or a non-numeric value under a numeric op is
    "unknown", which fails a mandatory requirement (it cannot be confirmed) and is reported, never assumed.
Analyzer "compliance": every quote of the job's package against the job's SpecCompliance requirements (or the
project's spec_requirement facts), citing the spec fact and the vendor's quoted value for each failure.
"""
from __future__ import annotations

from typing import Any, Optional

from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Envelope, JobProgram, ProjectState, Quote, Scope, SpecCompliance, SpecRequirement
from cpath.specialists.common import logged, needs_human, norm_package, prims, spec_requirements


def _num(x: Any) -> Optional[float]:
    if isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(str(x).strip())
    except ValueError:
        return None


def _eq(a: Any, b: Any) -> bool:
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        return abs(na - nb) < 1e-9
    return str(a).strip().lower() == str(b).strip().lower()


def check_one(attributes: dict, req: dict) -> tuple[str, str]:
    """-> (status "pass" | "fail" | "unknown", detail)."""
    attr, op, want = req["attribute"], req["op"], req["value"]
    if attr not in attributes:
        return "unknown", f"{attr} not stated"
    have = attributes[attr]
    if op == "==":
        ok = _eq(have, want)
    elif op in ("<=", ">="):
        h, w = _num(have), _num(want)
        if h is None or w is None:
            return "unknown", f"{attr} = {have!r} is not a number"
        ok = h <= w if op == "<=" else h >= w
    elif op == "in":
        if not isinstance(want, (list, tuple)):
            return "unknown", f"'in' needs a list, got {want!r}"
        ok = any(_eq(have, w) for w in want)
    else:
        return "unknown", f"operator {op!r} not supported"
    return ("pass" if ok else "fail"), f"{attr} = {have!r} {'meets' if ok else 'fails'} {op} {want!r}"


def requirements_for(state: ProjectState, job: Optional[JobProgram], package: str) -> list[tuple[dict, Optional[str]]]:
    """Job SpecCompliance requirements for the package (each matched to a spec fact when one states it), else the
    project's spec_requirement facts. -> [(requirement dict, spec fact id or None)]."""
    facts = spec_requirements(state, package)
    job_reqs = [r for p in prims(job, SpecCompliance) if norm_package(p.package) == norm_package(package)
                for r in p.requirements]
    if not job_reqs:
        return facts
    out = []
    for r in job_reqs:
        d = r.model_dump() if isinstance(r, SpecRequirement) else dict(r)
        fid = next((f for (fr, f) in facts if fr["attribute"] == d["attribute"] and fr["op"] == d["op"]
                    and fr["value"] == d["value"]), None)
        out.append((d, fid))
    return out


def attribute_fact(state: ProjectState, quote: Quote, attribute: str) -> Optional[str]:
    for fid in quote.fact_ids:
        f = next((x for x in state.facts if x.id == fid), None)
        if f is not None and f.attribute == attribute:
            return fid
    return None


def evaluate_quote(state: ProjectState, quote: Quote, reqs: list[tuple[dict, Optional[str]]]) -> dict:
    rows = []
    for req, fid in reqs:
        status, detail = check_one(quote.attributes, req)
        rows.append({"requirement": req, "status": status, "detail": detail, "spec_fact": fid,
                     "quote_fact": attribute_fact(state, quote, req["attribute"]),
                     "mandatory": bool(req.get("mandatory", True))})
    failed = [r for r in rows if r["mandatory"] and r["status"] != "pass"]
    return {"quote_id": quote.id, "vendor": quote.vendor, "compliant": not failed, "requirements": rows,
            "failed": [f"{r['requirement']['attribute']}: {r['detail']}" for r in failed],
            "deviations": [r["detail"] for r in rows if not r["mandatory"] and r["status"] != "pass"]}


def job_package(state: ProjectState, job: Optional[JobProgram]) -> Optional[str]:
    """Package named by the job (SpecCompliance, Scope.packages, or a <PREFIX>-ORDER deadline), resolved to a
    project package name; None if absent or ambiguous."""
    from cpath.schemas import Deadline

    names = {a.package for a in state.activities if a.package} | {q.package for q in state.quotes}
    cands = [p.package for p in prims(job, SpecCompliance)] + [x for p in prims(job, Scope) for x in p.packages]
    for d in prims(job, Deadline):
        if d.milestone.endswith("-ORDER"):
            pre = d.milestone[: -len("-ORDER")]
            cands += [a.package for a in state.activities if a.id.startswith(pre + "-") and a.package]
    hits = set()
    for c in cands:
        key = norm_package(c)
        for n in names:
            if norm_package(n) == key or norm_package(n).endswith(key) or key.endswith(norm_package(n)):
                hits.add(n)
    return hits.pop() if len(hits) == 1 else None


class ComplianceSpecialist:
    name = "compliance"
    description = ("Check every quotation / spec sheet of a package against the specification requirements "
                   "(SpecCompliance or the project's spec facts). Lists each failed requirement with its source. "
                   "Synthetic data in this repository.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        return logged(self.name, lambda: self._run(state, job), state, job)

    def _run(self, state: ProjectState, job: Optional[JobProgram]) -> Envelope:
        pkg = job_package(state, job)
        if pkg is None:
            return needs_human(self.name, "which package? name exactly one package (e.g. '480 V switchgear')")
        reqs = requirements_for(state, job, pkg)
        if not reqs:
            return needs_human(self.name, f"no specification requirements for {pkg} in the job or the project",
                               {"package": pkg})
        quotes = [q for q in state.quotes if norm_package(q.package) == norm_package(pkg)]
        if not quotes:
            return needs_human(self.name, f"no quotations for {pkg} in the project", {"package": pkg})
        rows = [evaluate_quote(state, q, reqs) for q in quotes]
        srcs = {}
        for fid in {r["spec_fact"] for x in rows for r in x["requirements"]} | \
                {r["quote_fact"] for x in rows for r in x["requirements"]}:
            f = next((x for x in state.facts if x.id == fid), None)
            if f is not None:
                srcs[(f.source.doc_id, f.source.start, f.source.end)] = f.source
        return Envelope(run_id=new_run_id(), analyzer=self.name, sources=list(srcs.values()),
                        result={"package": pkg, "requirements": [r for r, _ in reqs], "quotes": rows,
                                "compliant": [x["quote_id"] for x in rows if x["compliant"]],
                                "label": "synthetic"},
                        assumptions=["attributes as quoted by each vendor (synthetic quotations)"])


register_analyzer(ComplianceSpecialist())
