"""SCHEDBench v2 integrity tests (wOPT-C): sealed splits, the information boundary of the end-to-end row,
unchanged checkers, statistics, and the labelled structure-on-gold diagnostic.

Tests that need the downloaded release (bench/public/data/schedbench, git-ignored) skip when it is absent.
No test runs a solver on a held-out item.
"""
from __future__ import annotations

import ast
import collections
import hashlib
import inspect
import json
import textwrap
from collections.abc import Mapping

import pytest

from bench.public import rcpsp, schedbench as sb, schedbench_v2 as v2
from bench.public.common import DATA

HAVE_DATA = (DATA / "schedbench" / "SCHEDBench-v1.jsonl").exists()
needs_data = pytest.mark.skipif(not HAVE_DATA, reason="SCHEDBench release not downloaded (python -m bench.public.fetch)")


# ----------------------------------------------------------------------------- seal + manifest (committed files)
def test_seal_verifies_and_split_shapes():
    m = v2.load_manifest(verify=True)
    sp = m["splits"]
    assert m["seed"] == v2.SPLIT_SEED and m["revision"] == sb.SCHEDBENCH_SHA
    assert {k: len(x) for k, x in sp.items()} == {"diagnostic": 80, "heldout": 240, "dev": 342}
    ids = [i for x in sp.values() for i in x]
    assert len(ids) == len(set(ids)) == len(m["items"]) == 662  # disjoint, complete (262 JSPLib + 400 RCPSP-SM)
    held = collections.Counter(m["items"][i]["source_family"] for i in sp["heldout"])
    assert held == {"JSPLib": 120, "RCPSP-SM": 120}
    # group-level: no source instance in two splits
    where = collections.defaultdict(set)
    for s, xs in sp.items():
        for i in xs:
            where[m["items"][i]["source_instance"]].add(s)
    assert all(len(v) == 1 for v in where.values())
    # stratified: every family with available items is represented in held-out
    for fam, alloc in m["allocation"].items():
        for f, a in alloc.items():
            got = sum(1 for i in sp["heldout"] if m["items"][i]["family"] == f)
            assert got == a["heldout"] and (a["available"] == 0 or got >= 1)


def test_seal_detects_tampering(tmp_path, monkeypatch):
    man, seal = tmp_path / "splits_v2.json", tmp_path / "splits_v2.sha256"
    man.write_bytes(v2.MANIFEST.read_bytes())
    seal.write_bytes(v2.SEAL.read_bytes())
    monkeypatch.setattr(v2, "MANIFEST", man)
    monkeypatch.setattr(v2, "SEAL", seal)
    v2.load_manifest(verify=True)
    body = json.loads(man.read_bytes())
    body["splits"]["heldout"][0], body["splits"]["dev"][0] = body["splits"]["dev"][0], body["splits"]["heldout"][0]
    man.write_bytes(v2._canonical(body))
    with pytest.raises(RuntimeError, match="seal mismatch"):
        v2.load_manifest(verify=True)
    # a sealed manifest is never overwritten by a different draw
    with pytest.raises(RuntimeError, match="never re-drawn"):
        v2.write_manifest(dict(body, seed=1))


@needs_data
def test_rebuild_reproduces_the_sealed_manifest_byte_for_byte():
    assert v2._canonical(v2.build_splits()) == v2.MANIFEST.read_bytes()


@needs_data
def test_diagnostic_split_is_exactly_the_80_items_already_used():
    from bench import cli_models
    used = {it["item_id"] for it in cli_models.sched_items()}
    assert len(used) == 80 and set(v2.split_ids("diagnostic")) == used
    assert set(v2.split_ids("diagnostic")) == {f"schedbench-{i}" for i in sb.eval_ids(v2._rows())}
    recorded = {p.stem for p in (cli_models.OUT).glob("*/p2/*.json")}
    assert recorded <= used  # every SCHEDBench model record already on disk is a diagnostic item


@needs_data
def test_family_rule_covers_every_source_instance():
    fams = collections.defaultdict(collections.Counter)
    for r in v2._rows():
        fams[r["source_family"]][v2.instance_family(r["source_family"], r["source_instance"])] += 1
    assert set(fams["JSPLib"]) == {"abz", "dmu", "ft", "la", "orb", "swv", "ta", "tai", "yn"}
    assert dict(fams["RCPSP-SM"]) == {"j30": 100, "j60": 100, "j90": 100, "j120": 100}
    with pytest.raises(ValueError):
        v2.instance_family("JSPLib", "unknown07")


@needs_data
def test_family_detection_from_response_format_matches_metadata_on_every_item():
    for r in sb.load():
        d = v2.detect_family(r["prompt_text"])
        assert d == (r["source_family"] if r["source_family"] in ("JSPLib", "RCPSP-SM", "RCPSP-MM") else "unknown")


# ----------------------------------------------------------------------------- information boundary
class GuardedView(Mapping):
    """Exposes problem_text and prompt_text only. Any other key, and any enumeration of keys, raises."""

    def __init__(self, row: dict):
        self._row = row
        self.accessed: list[str] = []

    def __getitem__(self, k):
        self.accessed.append(k)
        if k not in v2.VISIBLE_KEYS:
            raise AssertionError(f"end-to-end path read forbidden field {k!r}")
        return self._row[k]

    def get(self, k, default=None):
        return self[k]

    def __iter__(self):
        raise AssertionError("end-to-end path enumerated the item's fields")

    def __len__(self):
        raise AssertionError("end-to-end path inspected the item's fields")

    def __contains__(self, k):
        raise AssertionError(f"end-to-end path probed for field {k!r}")


def _serial_solver(captured: list):
    """Stand-in for dispatch.solve: a serial SGS over the SchedProblem, checked by dispatch.check."""
    from cpath.engine.opt import dispatch
    from cpath.engine.opt.model import SchedSolution

    def solve(problem, budget_s=10.0, engine="auto", workers=8, seed=0, warm_start=True):
        captured.append(problem)
        preds = collections.defaultdict(list)
        for pr in problem.precedences:
            preds[pr.after].append(pr.before)
        caps = {r.id: r.capacity for r in problem.resources}
        dur = {t.id: t.modes[0].duration for t in problem.tasks}
        indeg = {t.id: len(preds[t.id]) for t in problem.tasks}
        succ = collections.defaultdict(list)
        for a, ps in preds.items():
            for p in ps:
                succ[p].append(a)
        ready = [t.id for t in problem.tasks if indeg[t.id] == 0]
        use: dict[int, dict[str, int]] = collections.defaultdict(lambda: collections.defaultdict(int))
        starts: dict[str, int] = {}
        tasks = {t.id: t for t in problem.tasks}
        while ready:
            tid = ready.pop(0)
            dem = tasks[tid].modes[0].demands
            s = max((starts[p] + dur[p] for p in preds[tid]), default=0)
            while any(use[u][r] + q > caps[r] for u in range(s, s + dur[tid]) for r, q in dem.items()):
                s += 1
            starts[tid] = s
            for u in range(s, s + dur[tid]):
                for r, q in dem.items():
                    use[u][r] += q
            for a in succ[tid]:
                indeg[a] -= 1
                if indeg[a] == 0:
                    ready.append(a)
        sol = SchedSolution(status="feasible", starts=starts, solver="test-serial-sgs", budget_s=budget_s,
                            workers=workers, seed=seed, engine_version="test")
        ok, detail, obj = dispatch.check(problem, sol)
        sol.checked, sol.check_detail, sol.objective = ok, detail, obj
        return sol

    return solve


def _small_diag_rows():
    rows = v2.rows_for("diagnostic")
    jsp = min((r for r in rows if r["source_family"] == "JSPLib"), key=lambda r: len(r["problem_text"]))
    sm = min((r for r in rows if r["source_family"] == "RCPSP-SM"), key=lambda r: len(r["problem_text"]))
    return [jsp, sm]


@needs_data
@pytest.mark.parametrize("which", [0, 1], ids=["JSPLib", "RCPSP-SM"])
def test_end_to_end_reads_only_the_text_and_its_schedule_passes_our_checker(which, monkeypatch):
    from cpath.engine.opt import dispatch
    row = _small_diag_rows()[which]
    captured: list = []
    monkeypatch.setattr(dispatch, "solve", _serial_solver(captured))
    view = GuardedView(row)
    out = v2.solve_e2e(view, budget_s=1.0, workers=1, seed=0)
    assert set(view.accessed) <= set(v2.VISIBLE_KEYS)
    assert out["status"] == "feasible" and out["checked"] and out["schedule"]
    (prob,) = captured
    assert prob.source == {"from": "problem_text"} and prob.horizon is None
    sc = v2.score(row, out["schedule"])
    assert sc["feasible"], sc["reason"]
    assert sc["makespan"] == out["objective"]  # our checker and the production check agree on the objective
    # invariance: changing every hidden field changes nothing in the end-to-end output
    hidden = dict(row, bks=1, source_instance="x", source_family="x", difficulty="x", instance_id=-1)
    captured.clear()
    assert v2.solve_e2e(GuardedView(hidden), budget_s=1.0, workers=1, seed=0) == out


@needs_data
def test_runner_hands_systems_only_the_visible_view(monkeypatch):
    seen = []

    def spy(name):
        def f(view, **kw):
            seen.append((name, dict(view)))
            return {"status": "unsupported", "proved_optimal": False, "schedule": None}
        return f

    monkeypatch.setattr(v2, "solve_e2e", spy("e2e"))
    monkeypatch.setattr(v2, "solve_legacy", spy("legacy"))
    row = _small_diag_rows()[0]
    v2.run_item(row, "e2e", 1.0)
    v2.run_item(row, "legacy")
    assert [n for n, _ in seen] == ["e2e", "legacy"]
    assert all(set(view) == set(v2.VISIBLE_KEYS) for _, view in seen)


def test_end_to_end_functions_do_not_name_forbidden_fields():
    """Static guard: the end-to-end and legacy entry points never mention a hidden field."""
    forbidden = {"bks", "source_instance", "source_family", "difficulty", "instance_id", "psplib"}
    for fn in (v2.solve_e2e, v2.solve_legacy, v2.jsp_problem, v2.rcpsp_problem, v2.detect_family):
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        names = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert not (names & forbidden), (fn.__name__, names & forbidden)
    assert set(inspect.signature(v2.solve_e2e).parameters) == {"view", "budget_s", "workers", "seed", "engine"}


@needs_data
def test_end_to_end_row_is_pending_until_a_solver_is_registered():
    from cpath.engine.opt import dispatch
    row = _small_diag_rows()[0]
    rec = v2.run_item(row, "e2e", 0.5, workers=1)
    assert rec["budget_s"] == 0.5 and rec["workers"] == 1 and rec["seed"] == 0
    if not dispatch.solvers():
        assert rec["status"] == "unsupported" and rec["pending"] and not rec["feasible"]
        m = v2.load_manifest()
        s = v2.summarise([rec], manifest=m)
        assert s["JSPLib"]["status"] == "pending"
    else:  # once wOPT-A/B land: a returned schedule must pass our checker
        assert not rec["pending"]
        assert rec["status"] not in ("optimal", "feasible") or rec["feasible"]


@needs_data
def test_legacy_row_is_the_unchanged_suite_code_path():
    from bench.public.suite_registry import SchedBenchSuite
    suite = SchedBenchSuite()
    items = {it["item_id"]: it for it in suite.items("heldout")}
    for row in _small_diag_rows():
        legacy = v2.solve_legacy(v2.visible(row))["schedule"]
        assert legacy == suite.run_engine(items[v2.item_id(row)])["schedule"]


@needs_data
def test_heldout_run_and_audit_refuse_without_authorisation(tmp_path):
    with pytest.raises(PermissionError):
        v2.run("heldout", out_dir=tmp_path)
    with pytest.raises(PermissionError):
        v2.audit_text_relaxation(splits=("heldout",))
    assert not any(tmp_path.iterdir())


# ----------------------------------------------------------------------------- checkers unchanged
# sha256 of the source of the evaluator functions at master 6e5e8d3 (CRLF-normalised). A change here must be a
# documented bug fix with its own test (protocol section 4); update the hash in the same commit.
EVALUATOR_SOURCE_SHA = {
    "rcpsp.check": "af9125fe5096799adac4e77ab5e8421474dbd17010839df3481777fd3d877885",
    "rcpsp.parse": "059d45a89047b4a7a9adb8450a27c7edf3e47d05b58e9de1edb3d361ba66ebe0",
    "schedbench.check_jsp": "4531857ed2d22c599024fd33f4ebf4ae3caa970de98a7ab94ef4145623c661df",
    "schedbench.gap": "d465bdddac3df19991103b75e0e93d9b9f600bf70a482508be9a6f6ea6c684e6",
    "schedbench.parse_jsp": "3c079e731b400a10d487fc81c6f4dcf1be265fca87e1b9598a94d9d788ae9475",
    "schedbench.score_text": "ea6a6701fa9a233f53823afc8c590981d59c2ca60a3f16ccd30a11fbd832e7c3",
}
EVALUATOR_CONSTANTS_SHA = "148a117f8530ac43f8ad4c5f341be84fd81bc86c67d0ba221d56c129f28c225f"


def _constants() -> str:
    """The module-level patterns the parsers and checkers use."""
    return json.dumps({
        "sb": [sb._STEP.pattern, [h.pattern for h in sb._HEADERS], sb._MACHINE_TAIL.pattern, sb._LINE.pattern],
        "rcpsp": [rcpsp._LINE.pattern, [x.pattern for x in rcpsp._PREC], rcpsp._DEMAND.pattern, rcpsp.LOSSY_TEMPLATE,
                  rcpsp._UNIT, rcpsp._RES_END],
    })


def _src_sha(qual: str) -> str:
    mod, name = qual.split(".")
    fn = getattr({"schedbench": sb, "rcpsp": rcpsp}[mod], name)
    return hashlib.sha256(inspect.getsource(fn).replace("\r\n", "\n").encode()).hexdigest()


@pytest.mark.parametrize("qual", sorted(EVALUATOR_SOURCE_SHA))
def test_evaluator_source_is_unchanged(qual):
    assert _src_sha(qual) == EVALUATOR_SOURCE_SHA[qual]


def test_evaluator_patterns_are_unchanged():
    assert hashlib.sha256(_constants().encode()).hexdigest() == EVALUATOR_CONSTANTS_SHA


# ----------------------------------------------------------------------------- statistics
def test_mcnemar_exact_known_values():
    assert v2.mcnemar_exact(0, 0) == 1.0
    assert v2.mcnemar_exact(3, 3) == 1.0
    assert abs(v2.mcnemar_exact(0, 6) - 2 / 64) < 1e-12
    assert abs(v2.mcnemar_exact(1, 9) - 2 * 11 / 1024) < 1e-12


def test_cluster_bootstrap_is_deterministic_and_brackets_the_mean():
    vals = {"a": [0.1, 0.2], "b": [0.3], "c": [0.05, 0.15, 0.25]}
    ci = v2.cluster_bootstrap_mean(vals)
    assert ci == v2.cluster_bootstrap_mean(vals)
    mean = sum(sum(v) for v in vals.values()) / 6
    assert ci[0] <= mean <= ci[1]
    assert v2.cluster_bootstrap_mean({}) is None


def test_summarise_pairs_against_legacy():
    m = {"items": {f"i{k}": {"generator_group": f"g{k % 3}", "source_family": "JSPLib", "source_instance": f"la{k:02d}",
                             "family": "la"} for k in range(6)}}
    def rec(i, joint, gap, fam="JSPLib"):
        return {"item_id": i, "source_family": fam, "family": "la", "parsed": True, "feasible": True,
                "verified": True, "joint": joint, "gap": gap, "proved_optimal": False, "below_bks": False}
    sysr = [rec(f"i{k}", True, 0.01) for k in range(6)]
    leg = [rec(f"i{k}", k < 2, 0.2) for k in range(6)]
    s = v2.summarise(sysr, leg, manifest=m, flags={"items": {}})["JSPLib"]
    assert s["joint"]["k"] == 6 and s["paired_vs_legacy"]["joint"] == {
        "system_only": 4, "legacy_only": 0, "mcnemar_exact_p": v2.mcnemar_exact(4, 0)}
    assert abs(s["paired_vs_legacy"]["gap_diff"]["mean"] + 0.19) < 1e-12


# ----------------------------------------------------------------------------- structure-on-gold diagnostic
SM_FIXTURE = """************************************************************************
file with basedata            : fixture.bas
************************************************************************
projects                      :  1
jobs (incl. supersource/sink ):  5
horizon                       :  12
RESOURCES
  - renewable                 :  1   R
  - nonrenewable              :  0   N
  - doubly constrained        :  0   D
************************************************************************
PRECEDENCE RELATIONS:
jobnr.    #modes  #successors   successors
   1        1          2           2   3
   2        1          1           4
   3        1          1           5
   4        1          1           5
   5        1          0
************************************************************************
REQUESTS/DURATIONS:
jobnr. mode duration  R 1
------------------------------------------------------------------------
  1      1     0       0
  2      1     3       2
  3      1     4       2
  4      1     2       1
  5      1     0       0
************************************************************************
RESOURCEAVAILABILITIES:
  R 1
    3
************************************************************************
"""


def test_psplib_sm_parser_reads_the_canonical_blocks():
    p = v2.parse_psplib_sm(SM_FIXTURE, "fixture.sm")
    assert [t.id for t in p.tasks] == ["1", "2", "3", "4", "5"]
    assert [(t.id, t.modes[0].duration, t.modes[0].demands) for t in p.tasks][1:4] == [
        ("2", 3, {"R1": 2}), ("3", 4, {"R1": 2}), ("4", 2, {"R1": 1})]
    assert {(pr.before, pr.after) for pr in p.precedences} == {("1", "2"), ("1", "3"), ("2", "4"), ("3", "5"),
                                                                ("4", "5")}
    assert [(r.id, r.capacity) for r in p.resources] == [("R1", 3)]
    assert p.tasks[0].deadline == 0


def test_structure_on_gold_is_labelled_and_never_end_to_end():
    jsp = v2.structure_on_gold({"source_family": "JSPLib", "source_instance": "ft06", "bks": 55})
    assert jsp["row"] == v2.GOLD_LABEL == "structure-on-gold (diagnostic, not end-to-end)"
    assert jsp["status"] == "not_applicable"
    if not (DATA / "psplib" / "j3010_1.sm").exists():
        sm = v2.structure_on_gold({"source_family": "RCPSP-SM", "source_instance": "j3010_1.sm", "bks": 1})
        assert sm["row"] == v2.GOLD_LABEL and sm["status"] == "not_available"


# ----------------------------------------------------------------------------- Amendment 1 (artifacts, exposure)
SPLIT_SEAL_AT_F55E20B = "4a9377aa60dd6d146ed1c78fe7311cc48ca6c8cf29692d74960dcf4f8d8058b9"
EXPOSED = [f"schedbench-{n}" for n in (2, 69, 70, 200, 295, 378, 386, 576, 606, 712)]


def test_split_seal_is_unchanged_by_the_amendment():
    assert v2.SEAL.read_text(encoding="ascii").split()[0] == SPLIT_SEAL_AT_F55E20B
    assert hashlib.sha256(v2.MANIFEST.read_bytes()).hexdigest() == SPLIT_SEAL_AT_F55E20B


def test_exposure_declaration_is_sealed_and_names_ten_heldout_jsplib_items():
    e = v2.load_exposure(verify=True)
    m = v2.load_manifest()
    assert sorted(e["exposed"], key=lambda x: int(x.split("-")[1])) == EXPOSED
    assert all(i in m["splits"]["heldout"] and m["items"][i]["source_family"] == "JSPLib" for i in EXPOSED)
    assert e["splits_manifest_sha256"] == SPLIT_SEAL_AT_F55E20B
    held_jsp = [i for i in m["splits"]["heldout"] if m["items"][i]["source_family"] == "JSPLib"]
    assert len([i for i in held_jsp if i not in e["exposed"]]) == 110
    assert "no per-instance tuning was done" in e["disclosure_relayed_verbatim"]


def test_lossy_flags_are_sealed_and_text_only():
    f = v2.load_lossy_flags(verify=True)
    m = v2.load_manifest()
    sm = [i for i, it in m["items"].items() if it["source_family"] == "RCPSP-SM"]
    assert set(f["items"]) == set(sm) and f["pattern"] == v2.LOSSY_SHAPE.pattern
    assert f["clean_ids"]["heldout"] == ["schedbench-52", "schedbench-285", "schedbench-847", "schedbench-864",
                                         "schedbench-936", "schedbench-1094"]
    assert sum(1 for n in f["items"].values() if n) == 381  # BENCHMARKS.md: 381/400 flagged
    assert v2.lossy_text_lines("A must finish before b can start.\nB cannot start until A has finished.") == 1


@needs_data
def test_lossy_text_detector_agrees_with_the_parser_flag_on_diagnostic_items():
    for r in v2.rows_for("diagnostic"):
        if r["source_family"] == "RCPSP-SM":
            assert v2.lossy_text_lines(r["problem_text"]) == rcpsp.parse(r["problem_text"]).lossy_lines


def test_bks_proven_optimal_only_for_j30():
    assert v2.bks_proven_optimal("RCPSP-SM", "j3010_1.sm")
    assert not v2.bks_proven_optimal("RCPSP-SM", "j6010_1.sm")
    assert not v2.bks_proven_optimal("JSPLib", "ft06")


def _rec(i, m, below=False, joint=True, gap=0.0):
    it = m["items"][i]
    return {"item_id": i, "source_family": it["source_family"], "family": it["family"], "parsed": True,
            "feasible": True, "verified": True, "joint": joint, "gap": (-0.05 if below else gap),
            "proved_optimal": True, "below_bks": below, "makespan": 1}


def test_summary_lists_artifacts_reports_rcpsp_two_ways_and_jsplib_primary_unexposed():
    m = v2.load_manifest()
    f = v2.load_lossy_flags()
    held = m["splits"]["heldout"]
    sm = [i for i in held if m["items"][i]["source_family"] == "RCPSP-SM"]
    jsp = [i for i in held if m["items"][i]["source_family"] == "JSPLib"]
    j30_lossy = next(i for i in sm if m["items"][i]["family"] == "j30" and f["items"][i] > 0)
    j60_lossy = next(i for i in sm if m["items"][i]["family"] == "j60" and f["items"][i] > 0)
    sysr = [_rec(i, m, below=i in (j30_lossy, j60_lossy)) for i in sm] + [_rec(i, m, gap=0.01) for i in jsp]
    leg = [_rec(i, m, below=(i == j60_lossy), joint=False, gap=0.1) for i in sm + jsp]
    s = v2.summarise(sysr, leg, manifest=m)
    a = s["RCPSP-SM"]["artifacts"]
    assert a["below_bks"] == sorted([j30_lossy, j60_lossy], key=lambda x: int(x.split("-")[1]))
    assert a["below_proven_optimal"] == [j30_lossy]  # only j30 BKS are proven optima
    assert a["legacy_below_bks"] == [j60_lossy]  # the same rule applies to the legacy row
    clean = s["RCPSP-SM"]["clean_text_subset"]
    assert clean["n"] == 6 and clean["n_excluded_lossy"] == 114 and clean["below_bks"]["k"] == 0
    js = s["JSPLib"]
    assert js["n"] == 120 and js["exposed_items"] == EXPOSED and js["analysis"].startswith("SECONDARY")
    assert js["primary_unexposed"]["n"] == 110 and js["primary_unexposed"]["paired_vs_legacy"]["n_pairs"] == 110
    # model rows (any record with item_id + scored fields) are annotated the same way
    ann = v2.annotate({"item_id": j30_lossy, "below_bks": True}, m, f)
    assert ann["below_proven_optimal"] and ann["lossy_text_lines"] > 0 and not ann["exposed_to_engine_dev"]
