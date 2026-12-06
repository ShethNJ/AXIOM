"""SCHEDBench (Sharma & Sharma, Findings of EMNLP 2026; HF SCHEDBench/SCHEDBench, CC-BY-4.0).

Implemented here: `JSPLib` (below) and `RCPSP-SM` (bench/public/rcpsp.py).
- `parse_jsp(problem_text)`: rule-based parser of the natural-language rendering into jobs/steps
  (machine, duration). Self-validating: the number of jobs/machines must match the counts stated in the
  text when they are stated, and every job must visit each machine exactly once (the JSPLib structure);
  otherwise PARSE FAILURE, which counts as a failure.
- `check_jsp(instance, response)`: feasibility checker for a response in the official format
  (`<ItemName> step k: start=<int>`): every step exactly once, non-negative integer starts, job order,
  machine no-overlap. Returns makespan. This is OUR checker: the paper uses a family-specific verifier
  that we did not find published.
- `gap(makespan, bks)` = (z - z*) / z* (paper's definition, computed on feasible outputs only).
- A deterministic symbolic baseline: parser + Giffler-Thompson active-schedule dispatching (MWKR rule).
  No LLM, no search beyond the dispatch rule; its gap is the honest cost of a one-pass heuristic.

Clustering: the released v1 file has exactly one rendering per source instance (1,132 unique
`source_instance` values), so a bootstrap clustered by source instance equals the plain bootstrap here.
RCPSP-MM / ITC / INRC / NSPLib: not implemented (see BENCHMARKS.md).
"""
from __future__ import annotations

import collections
import random
import re
import time

from .common import DATA, SCHEDBENCH_SHA, read_jsonl, seeded_subset, summarise, write_result

SEED = 0
N_EVAL_JSP = 40
N_EVAL_PER_FAMILY = 40  # seeded held-out subset per family (JSP subset unchanged from wave 1)
SUPPORTED_FAMILIES = ("JSPLib", "RCPSP-SM")

_STEP = re.compile(r"Step (\d+)\s+(.*?)\s+for (\d+) (?:seconds?|minutes?|hours?|days?)\b")
_HEADERS = [
    re.compile(r"^(.+?) (?:has a \d+-step sequence|requires ordered steps|has an ordered sequence"
               r"|follows an ordered sequence)\.?$"),
    re.compile(r"^(.+?): (?:ordered steps|steps in order)\.?$"),
    re.compile(r"^For (.+?), (?:the steps are listed in chunks|the steps are listed below|use this order)\.?$"),
]
_MACHINE_TAIL = re.compile(r"(?:the |a |an )?([A-Z0-9][\w&'/-]*(?: (?:and |of |& )?[A-Z0-9][\w&'/-]*)*)\s*$")


from .common import ParseError  # noqa: E402  (shared: one failure type for every parser)


def load() -> list[dict]:
    return read_jsonl(DATA / "schedbench" / "SCHEDBench-v1.jsonl")


def parse_jsp(text: str) -> dict:
    """-> {"jobs": [name...], "ops": {name: [(machine, dur), ...]}}"""
    body = text.split("Start times are non-negative integers.")[-1]
    sentences = [s.strip() for s in re.split(r"(?<=\.)\s+|\n", body) if s.strip()]
    jobs: list[str] = []
    ops: dict[str, dict[int, tuple[str, int]]] = {}
    cur = None
    for s in sentences:
        for h in _HEADERS:
            m = h.match(s)
            if m and "Step " not in s:
                cur = m.group(1).strip()
                if cur in ops:
                    raise ParseError(f"duplicate job {cur!r}")
                jobs.append(cur)
                ops[cur] = {}
                break
        for m in _STEP.finditer(s):
            if cur is None:
                raise ParseError("step before any job header")
            k, phrase, d = int(m.group(1)), m.group(2), int(m.group(3))
            mt = _MACHINE_TAIL.search(phrase)
            if not mt:
                raise ParseError(f"machine in {phrase!r}")
            if k in ops[cur]:
                raise ParseError(f"duplicate step {cur} {k}")
            ops[cur][k] = (mt.group(1).strip(), d)
    if not jobs:
        raise ParseError("no jobs")
    out = {}
    for j in jobs:
        ks = sorted(ops[j])
        if ks != list(range(1, len(ks) + 1)):
            raise ParseError(f"step numbering for {j!r}")
        out[j] = [ops[j][k] for k in ks]
    machines = {mc for seq in out.values() for mc, _ in seq}
    for j, seq in out.items():
        if len({mc for mc, _ in seq}) != len(seq) or len(seq) != len(machines):
            raise ParseError(f"job {j!r} does not visit every machine exactly once")
    stated = re.findall(r"(?:there are|has|with|describes|contains) (\d+) [a-z][\w -]*? (?:and|on|processed on) (\d+) ", body)
    for a, b in stated[:1]:
        if (int(a), int(b)) != (len(out), len(machines)):
            raise ParseError(f"stated size {a}x{b} != parsed {len(out)}x{len(machines)}")
    return {"jobs": jobs, "ops": out}


_LINE = re.compile(r"^\s*(.+?) step (\d+): start=(\d+)\s*$")


def check_jsp(inst: dict, response: str) -> tuple[bool, int | None, str]:
    """(feasible, makespan, reason). Strict: unknown/missing/duplicate lines are infeasible."""
    starts: dict[tuple[str, int], int] = {}
    for line in response.strip().splitlines():
        if not line.strip():
            continue
        m = _LINE.match(line)
        if not m:
            return False, None, f"bad line {line[:60]!r}"
        key = (m.group(1), int(m.group(2)))
        if key[0] not in inst["ops"] or not 1 <= key[1] <= len(inst["ops"][key[0]]):
            return False, None, f"unknown step {key}"
        if key in starts:
            return False, None, f"duplicate step {key}"
        starts[key] = int(m.group(3))
    need = {(j, k + 1) for j, seq in inst["ops"].items() for k in range(len(seq))}
    if set(starts) != need:
        return False, None, f"missing {len(need - set(starts))} steps"
    by_machine = collections.defaultdict(list)
    for j, seq in inst["ops"].items():
        prev_end = 0
        for k, (mc, d) in enumerate(seq, 1):
            s = starts[(j, k)]
            if s < prev_end:
                return False, None, f"order violated {j} step {k}"
            prev_end = s + d
            by_machine[mc].append((s, s + d))
    for mc, iv in by_machine.items():
        iv.sort()
        for (s1, e1), (s2, _) in zip(iv, iv[1:]):
            if s2 < e1:
                return False, None, f"overlap on {mc}"
    return True, max(starts[(j, len(seq))] + seq[-1][1] for j, seq in inst["ops"].items()), "ok"


def gap(makespan: int, bks: int) -> float:
    return (makespan - bks) / bks


def solve_jsp_dispatch(inst: dict) -> dict[tuple[str, int], int]:
    """Giffler-Thompson active schedule, MWKR priority (ties: job order). Deterministic, one pass."""
    ops = inst["ops"]
    nxt = {j: 0 for j in ops}
    job_ready = {j: 0 for j in ops}
    mach_ready: dict[str, int] = collections.defaultdict(int)
    remaining = {j: sum(d for _, d in seq) for j, seq in ops.items()}
    order = {j: i for i, j in enumerate(inst["jobs"])}
    starts = {}
    total = sum(len(s) for s in ops.values())
    while len(starts) < total:
        cand = []
        for j in ops:
            if nxt[j] < len(ops[j]):
                mc, d = ops[j][nxt[j]]
                est = max(job_ready[j], mach_ready[mc])
                cand.append((est + d, est, j, mc, d))
        first = min(cand)
        c_min, m_star = first[0], first[3]
        conflict = [c for c in cand if c[3] == m_star and c[1] < c_min] or [first]  # [first]: zero-duration op
        _, est, j, mc, d = max(conflict, key=lambda c: (remaining[c[2]], -order[c[2]]))
        starts[(j, nxt[j] + 1)] = est
        nxt[j] += 1
        job_ready[j] = mach_ready[mc] = est + d
        remaining[j] -= d
    return starts


def render(starts: dict[tuple[str, int], int], inst: dict) -> str:
    return "\n".join(f"{j} step {k}: start={starts[(j, k)]}" for j in inst["jobs"]
                     for k in range(1, len(inst["ops"][j]) + 1))


def _bootstrap_mean(xs: list[float], b: int = 2000, seed: int = 0) -> list[float] | None:
    if not xs:
        return None
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(xs) for _ in xs) / len(xs) for _ in range(b))
    return [means[int(0.025 * b)], means[int(0.975 * b) - 1]]


def eval_ids(rows: list[dict]) -> set:
    """Seeded held-out instance ids, chosen per family (seed 0, 40 per family)."""
    out: set = set()
    for fam in sorted({r["source_family"] for r in rows}):
        ids = [r["instance_id"] for r in rows if r["source_family"] == fam]
        out |= set(seeded_subset(ids, N_EVAL_PER_FAMILY, SEED))
    return out


def solve_text(family: str, text: str) -> str:
    """Deterministic pipeline: parse the rendering, run the family heuristic, render the official format."""
    from . import rcpsp
    if family == "JSPLib":
        inst = parse_jsp(text)
        return render(solve_jsp_dispatch(inst), inst)
    if family == "RCPSP-SM":
        inst = rcpsp.parse(text)
        return rcpsp.render(inst, rcpsp.solve_sgs(inst))
    raise ParseError(f"family {family!r} not supported")


def score_text(family: str, text: str, schedule: str, bks: int) -> dict:
    """Our checker on the parsed rendering. joint = feasible and gap <= 5%. For RCPSP-SM, `verified` is
    False when the rendering may omit arcs (see rcpsp.LOSSY_TEMPLATE): text-feasibility is then not proof
    of feasibility for the source instance."""
    from . import rcpsp
    try:
        if family == "JSPLib":
            inst = parse_jsp(text)
            ok, ms, why = check_jsp(inst, schedule)
            lossy = 0
        elif family == "RCPSP-SM":
            inst = rcpsp.parse(text)
            ok, ms, why = rcpsp.check(inst, schedule)
            lossy = inst.lossy_lines
        else:
            raise ParseError(f"family {family!r} not supported")
    except ParseError as exc:
        return {"feasible": False, "makespan": None, "gap": None, "joint": False, "verified": False,
                "reason": f"checker_parse_failure: {exc}"}
    g = gap(ms, bks) if ok else None
    return {"feasible": ok, "makespan": ms, "gap": g, "joint": bool(ok and g is not None and g <= 0.05),
            "verified": bool(ok and lossy == 0), "possibly_underspecified_lines": lossy, "reason": why}


def run_rcpsp_sm() -> dict:
    from . import rcpsp
    rows = [r for r in load() if r["source_family"] == "RCPSP-SM"]
    ev = eval_ids(rows)
    recs = []
    for r in rows:
        t = time.perf_counter()
        rec = {"instance_id": r["instance_id"], "source_instance": r["source_instance"],
               "difficulty": r["difficulty"], "bks": r["bks"], "eval_subset": r["instance_id"] in ev}
        try:
            inst = rcpsp.parse(r["problem_text"])
            resp = rcpsp.render(inst, rcpsp.solve_sgs(inst))
            ok, ms, why = rcpsp.check(inst, resp)
            g = gap(ms, r["bks"]) if ok else None
            rec.update(parsed=True, n_activities=len(inst.names), possibly_underspecified_lines=inst.lossy_lines,
                       lower_bound=rcpsp.lower_bound(inst), feasible_text=ok, makespan=ms, reason=why, gap=g,
                       below_bks=bool(ok and ms < r["bks"]))
        except ParseError as exc:
            rec.update(parsed=False, feasible_text=False, makespan=None, gap=None, below_bks=False,
                       possibly_underspecified_lines=None, reason=f"parse_failure: {exc}")
        rec["verified_feasible"] = bool(rec["feasible_text"] and rec.get("possibly_underspecified_lines") == 0)
        rec["joint_text_feasible_gap_le_5pct"] = bool(rec["feasible_text"] and rec["gap"] is not None
                                                      and rec["gap"] <= 0.05)
        rec["latency_s"] = round(time.perf_counter() - t, 4)
        recs.append(rec)

    def block(rs: list[dict]) -> dict:
        gaps = [x["gap"] for x in rs if x["gap"] is not None]
        clean = [x["gap"] for x in rs if x["gap"] is not None and x["possibly_underspecified_lines"] == 0]
        sg = sorted(gaps)
        return {
            "n_source_instances": len({x["source_instance"] for x in rs}),
            "parse_coverage": summarise(rs, "parsed"),
            "text_feasibility": summarise(rs, "feasible_text"),
            "verified_feasibility_conservative": summarise(rs, "verified_feasible"),
            "joint_text_feasible_and_gap_le_5pct": summarise(rs, "joint_text_feasible_gap_le_5pct"),
            "possibly_underspecified_instances": sum(1 for x in rs if (x["possibly_underspecified_lines"] or 0) > 0),
            "makespan_below_bks_instances": sum(1 for x in rs if x["below_bks"]),
            "gap_mean_on_text_feasible": (sum(gaps) / len(gaps) if gaps else None),
            "gap_mean_bootstrap95_clustered_by_source_instance": _bootstrap_mean(gaps),
            "gap_median_on_text_feasible": (sg[len(sg) // 2] if sg else None),
            "gap_mean_on_clean_instances": (sum(clean) / len(clean) if clean else None),
            "n_clean_instances_with_gap": len(clean),
            "by_size": {str(n): {"n": sum(1 for x in rs if x.get("n_activities") == n),
                                 "gap_mean": (lambda g: sum(g) / len(g) if g else None)(
                                     [x["gap"] for x in rs if x.get("n_activities") == n and x["gap"] is not None])}
                        for n in sorted({x.get("n_activities") for x in rs if x.get("n_activities")})},
        }

    payload = {
        "benchmark": "SCHEDBench v1 (SCHEDBench/SCHEDBench) - RCPSP-SM family",
        "revision": SCHEDBENCH_SHA,
        "system": "rule-based parser + our feasibility checker + serial SGS with LFT priority, no LLM",
        "checker_note": "our checker on the PARSED TEXT; the paper's verifier is not published",
        "underspecification_note": (
            "SCHEDBench_Datagen @ df2c215 renders precedences with one sentence per predecessor; the multi-"
            "successor template '{predecessor} must finish before {successor_lower} can start.' names only the "
            "first successor, so the text can omit arcs of the source instance. Instances with such a line are "
            "'possibly under-specified': a text-feasible schedule is not proof of source feasibility, and a "
            "makespan below BKS is possible (j30 BKS are proven optima)."),
        "eval_subset": {"seed": SEED, "n": N_EVAL_PER_FAMILY},
        "rcpsp_sm_eval_subset": block([x for x in recs if x["eval_subset"]]),
        "rcpsp_sm_dev": block([x for x in recs if not x["eval_subset"]]),
        "rcpsp_sm_all_400": block(recs),
        "inference_cost_usd": 0.0,
        "records": recs,
    }
    write_result("schedbench_rcpsp_sm_parser_sgs.json", payload)
    return payload


def run() -> dict:
    rows = load()
    fam = collections.Counter(r["source_family"] for r in rows)
    jsp = [r for r in rows if r["source_family"] == "JSPLib"]
    ev_ids = set(seeded_subset([r["instance_id"] for r in jsp], N_EVAL_JSP, SEED))
    recs = []
    for r in jsp:
        t = time.perf_counter()
        rec = {"instance_id": r["instance_id"], "source_instance": r["source_instance"],
               "difficulty": r["difficulty"], "bks": r["bks"], "eval_subset": r["instance_id"] in ev_ids}
        try:
            inst = parse_jsp(r["problem_text"])
            resp = render(solve_jsp_dispatch(inst), inst)
            ok, ms, why = check_jsp(inst, resp)
            rec.update(parsed=True, size=f"{len(inst['jobs'])}x{len(inst['ops'][inst['jobs'][0]])}",
                       feasible=ok, makespan=ms, reason=why, gap=(gap(ms, r["bks"]) if ok else None))
        except ParseError as exc:
            rec.update(parsed=False, feasible=False, makespan=None, reason=f"parse_failure: {exc}", gap=None)
        rec["joint_feasible_gap_le_5pct"] = bool(rec["feasible"] and rec["gap"] is not None and rec["gap"] <= 0.05)
        rec["latency_s"] = round(time.perf_counter() - t, 4)
        recs.append(rec)

    def block(rs: list[dict]) -> dict:
        gaps = [x["gap"] for x in rs if x["gap"] is not None]
        sg = sorted(gaps)
        return {
            "n_source_instances": len({x["source_instance"] for x in rs}),
            "parsed": sum(x["parsed"] for x in rs),
            "feasibility": summarise(rs, "feasible"),
            "joint_feasible_and_gap_le_5pct": summarise(rs, "joint_feasible_gap_le_5pct"),
            "gap_mean_on_feasible": (sum(gaps) / len(gaps) if gaps else None),
            "gap_mean_bootstrap95_clustered_by_source_instance": _bootstrap_mean(gaps),
            "gap_median_on_feasible": (sg[len(sg) // 2] if sg else None),
            "by_difficulty": {d: summarise([x for x in rs if x["difficulty"] == d], "feasible")
                              | {"gap_mean": (lambda g: sum(g) / len(g) if g else None)(
                                  [x["gap"] for x in rs if x["difficulty"] == d and x["gap"] is not None])}
                              for d in sorted({x["difficulty"] for x in rs})},
        }

    payload = {
        "benchmark": "SCHEDBench v1 (SCHEDBench/SCHEDBench)",
        "revision": SCHEDBENCH_SHA,
        "families_in_release": dict(fam),
        "renderings_per_source_instance": dict(collections.Counter(
            collections.Counter(r["source_instance"] for r in rows).values())),
        "system": "rule-based parser + our feasibility checker + Giffler-Thompson MWKR dispatch, no LLM",
        "scope": "JSPLib family only",
        "checker_note": "our checker, not the paper's verifier (not found published)",
        "eval_subset": {"seed": SEED, "n": N_EVAL_JSP},
        "jsp_eval_subset": block([x for x in recs if x["eval_subset"]]),
        "jsp_all_262": block(recs),
        "inference_cost_usd": 0.0,
        "records": recs,
    }
    write_result("schedbench_jsp_parser_dispatch.json", payload)
    return payload


if __name__ == "__main__":
    import json
    import sys
    if "--rcpsp-sm" in sys.argv:
        q = run_rcpsp_sm()
        for k in ("rcpsp_sm_eval_subset", "rcpsp_sm_dev", "rcpsp_sm_all_400"):
            print(k, json.dumps({a: b for a, b in q[k].items() if a != "by_size"}, indent=1))
        raise SystemExit(0)
    p = run()
    for k in ("families_in_release", "renderings_per_source_instance", "jsp_eval_subset", "jsp_all_262"):
        print(k, json.dumps(p[k], indent=1))
    fails = collections.Counter(x["reason"][:80] for x in p["records"] if not x["feasible"])
    print(fails.most_common(10))
