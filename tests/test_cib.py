"""ConstructionIntervene-Bench: generator determinism, configs, leakage, case mix, and each track's systems on a
few dev items (engine vs independent ground truth)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from bench.construction import suite as S
from gen import generator as G

ROOT = Path(__file__).resolve().parent.parent
HIDDEN_KEYS = ["optimal_plans", "binding_chains", "opt_cost_usd", "true_model", "expectimax",
               "realised_world", "first_action_kind", "\"delivered\"", "final_status", "subsets",
               "hindsight", "greedy_gap", "misspecification", "gold_selection", "true_probabilities", "gold_v_",
               "tied_optimal"]


@pytest.mark.parametrize("track", G.TRACKS)
def test_generator_deterministic_by_seed(track):
    a = G.generate_item(track, "dev", 2)
    b = G.generate_item(track, "dev", 2)
    assert a == b
    assert a["seed"] == G.seed_for(track, "dev", 2)


def test_generator_does_not_import_cpath():
    src = (ROOT / "gen" / "generator.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+cpath", src, re.M)


def test_dev_and_heldout_configs_differ_in_structure_and_seeds():
    dev, ho = G.CONFIGS["dev"], G.CONFIGS["heldout"]
    for t in G.TRACKS:
        assert dev[t] != ho[t], t
    assert dev["phrasing"] != ho["phrasing"]
    seeds = lambda s: {G.seed_for(t, s, i) for t in G.TRACKS for i in range(G.DEFAULT_N[s][t])}  # noqa: E731
    assert not seeds("dev") & seeds("heldout")


@pytest.mark.parametrize("track", ["c1", "c3", "c4"])
def test_quotes_match_documents(track):
    it = G.generate_item(track, "heldout", 1)
    project = json.loads(it["visible"]["project.json"])
    docs = {d["doc_id"]: d["text"] for d in project["documents"]}
    for f in project["facts"]:
        s = f["source"]
        assert docs[s["doc_id"]][s["start"]:s["end"]] == s["quote"]


@pytest.mark.parametrize("track", G.TRACKS)
def test_leakage_agent_inputs_contain_no_answer_fields(track):
    root = S.DATA / "instances" / track / "dev"
    files = [p for p in root.rglob("*") if p.is_file()]
    assert files, f"no dev instances for {track}"
    for p in files:
        assert "answer" not in p.name.lower()
        text = p.read_text(encoding="utf-8")
        for k in HIDDEN_KEYS:
            assert k not in text, (p, k)
    # answers live in a separate tree, never under instances/
    assert (S.DATA / "answers" / track / "dev").is_dir()
    assert not (root.parent.parent / "answers").exists()


@pytest.mark.parametrize("track", G.TRACKS)
def test_every_instance_has_an_answer_and_case_mix(track):
    man = json.loads((S.DATA / f"manifest_{track}_dev.json").read_text(encoding="utf-8"))
    assert man["case_mix"], track
    for it in man["items"]:
        assert (S.DATA / "answers" / track / "dev" / f"{it['item_id']}.json").exists()


def test_c5_strata_cover_required_case_mix():
    mix = S.SUITE_C5.case_mix("dev")
    for tag in ("act-now-optimal", "wait-optimal", "ask-optimal", "no-intervention-optimal"):
        assert mix.get(tag, 0) > 0, tag
    assert mix.get("reserve+ask-optimal", 0) + mix.get("reserve-optimal", 0) > 0
    assert mix.get("greedy-info-acquisition-suboptimal", 0) > 0
    assert mix.get("misspecified-prior", 0) + mix.get("shifted-correlation", 0) > 0


@pytest.mark.parametrize("suite", [S.SUITE_C1, S.SUITE_C3])
def test_deterministic_engine_matches_brute_force(suite):
    for it in suite.items("dev", 12):
        assert suite.score(it, suite.run_engine(it))["correct"], it["item_id"]
        assert suite.score(it, suite.oracle_output(it))["correct"], it["item_id"]


def test_c3_scoring_rejects_bad_plans():
    it = S.SUITE_C3.items("dev", 1)[0]
    assert not S.SUITE_C3.score(it, {"plan": ["NOPE"], "zero_impact": []})["correct"]
    assert not S.SUITE_C3.score(it, None)["correct"]


def test_c4_reference_is_exact_and_scores_bad_plans():
    su = S.SUITE_C4
    for it in su.items("dev", 5):
        s = su.score(it, su.oracle_output(it))
        assert s["correct"]
        if "p_pred" in s["metrics"]:
            assert s["metrics"]["abs_err"] < 1e-12
    it = su.items("dev", 1)[0]
    assert not su.score(it, {"plan": ["NOPE"], "p_on_time": 0.5})["correct"]


def test_c4_engine_runs_and_is_scored():
    su = S.SUITE_C4
    it = su.items("dev", 1)[0]
    out = su.run_engine(it)
    s = su.score(it, out)
    assert set(s) == {"correct", "metrics", "detail"} and "target_met" in s["metrics"]


def test_c5_reference_has_zero_regret_and_matches_exact_value():
    su = S.SUITE_C5
    it = su.items("dev", 2)[1]
    out = su.oracle_output(it)
    s = su.score(it, out)
    assert s["correct"] and abs(s["metrics"]["regret_usd"]) < 1e-9
    if out["exact_loss"] is not None:
        assert out["exact_loss"] == pytest.approx(su._answer(it)["expectimax_under_true_model"], abs=1e-6)


def test_c5_production_policy_runs_without_errors():
    su = S.SUITE_C5
    it = su.items("dev", 1)[0]
    out = su.run_engine(it)
    assert out["policy_errors"] == [] and out["illegal_actions"] == 0
    assert su.score(it, out)["metrics"]["regret_usd"] >= -1e-6 or su._answer(it)["misspecification"]


def test_c6_reference_agrees_with_runtime_on_dev_streams():
    su = S.SUITE_C6
    for it in su.items("dev", 4):
        s = su.score(it, su.run_engine(it))
        assert s["correct"], s["detail"]


def test_pending_tracks_report_pending():
    for su in (S.SUITE_C7,):
        assert su.status.startswith("pending: depends on")
        assert su.items("dev") == []


# =========================================================================== C8 decision-critical verification


def _naive_c8_value(m, sel) -> tuple[float, float]:
    """Independent re-statement of the C8 semantics by plain loops: every profile, every individual answer vector
    (no merging of answers), every commit-now set, every lever set."""
    import itertools
    import math as _m

    import numpy as np

    sel = sorted(set(sel))
    ops = [m.opts[o] for o in sel]
    delay = max([o["delay_days"] for o in ops] or [0])
    cost = sum(o["cost_usd"] for o in ops)
    perish = sorted(lv["id"] for lv in m.levers
                    if delay > 0 and lv.get("valid_until_day") is not None and lv["valid_until_day"] < 1 + delay)
    answers = list(itertools.product(*[range(len(o["R"][0])) for o in ops]))

    def lik(y, prof):
        return _m.prod(o["R"][prof[m.fids.index(o["fact_id"])]][yj] for o, yj in zip(ops, y))

    best = None
    for n in range(len(perish) + 1):
        for A0 in itertools.combinations(perish, n):
            cols = [i for i, c in enumerate(m.sets) if set(c) & set(perish) == set(A0)]
            if not cols:
                continue
            tot_p, tot_q = 0.0, 0.0
            for y in answers:
                w = np.array([m.p[i] * lik(y, pr) for i, pr in enumerate(m.profiles)])
                wq = np.array([m.q[i] * lik(y, pr) for i, pr in enumerate(m.profiles)])
                vals = [float(w @ m.L[:, c]) for c in cols]
                j = int(np.argmin(vals))
                tot_p += vals[j]
                tot_q += float(wq @ m.L[:, cols[j]])
            if best is None or tot_p < best[0] - 1e-9:
                best = (tot_p, tot_q)
    return cost + best[0], cost + best[1]


def test_c8_gold_matches_naive_enumeration():
    import random as _r

    from gen import c8 as GC8

    su = S.SUITE_C8
    for it in su.items("dev", 6):
        m = su._model(it)
        a = su._answer(it)
        rng = _r.Random(it["seed"])
        sels = [a["gold_selection"], []] + [rng.sample(sorted(m.opts), rng.randint(1, min(4, len(m.opts))))
                                            for _ in range(4)]
        for sel in sels:
            v = m.value(sorted(set(sel)))
            vp, vq = _naive_c8_value(m, sel)
            assert v["v_stated"] == pytest.approx(vp, abs=1e-6), (it["item_id"], sel)
            assert v["v_true"] == pytest.approx(vq, abs=1e-6), (it["item_id"], sel)
        # the gold is the best budget-feasible, floor-meeting selection
        assert a["gold_v_stated"] == pytest.approx(min(m.value(s)["v_stated"] for s in
                                                       m.enumerate_selections(m.budget)), abs=1e-9)
        assert GC8.TIE_USD > 0


def test_c8_gold_agrees_with_production_single_fact_values():
    """Semantics check (no shared code): with every other fact collapsed to its recorded reading, the gold's value
    of one verification method on one fact equals verify_alloc's net value for it (timing, commit-now, latency)."""
    import copy

    from cpath.engine import verify_alloc as va
    from cpath.schemas import ProjectState
    from bench.construction import c8 as BC8
    from gen import c8 as GC8

    su = S.SUITE_C8
    n = 0
    for it in su.items("dev", 8):
        project, options = BC8._files(it)
        res = BC8._with_model_option(lambda: va.analyse(ProjectState.model_validate(project), budget_usd=None))
        for x in res["items"]:
            o2 = copy.deepcopy(options)
            for f in o2["facts"]:
                if f["fact_id"] != x["fact_id"]:
                    for j, r in enumerate(f["readings"]):
                        r["probability"] = 1.0 if j == 0 else 0.0
            m = GC8.C8Model(project, o2)
            v0 = m.value(())["v_stated"]
            for mm in x["methods"]:
                if mm["method"] == "code check":
                    continue
                oid = (f"{x['fact_id']}/model" if mm["method"] == va.MODEL_REREAD["method"]
                       else f"{x['fact_id']}/" + mm["method"].rsplit("-", 1)[1])
                assert v0 - m.value((oid,))["v_stated"] == pytest.approx(mm["net_usd"], abs=0.011), oid
                n += 1
    assert n > 20


def test_c8_systems_run_and_reference_has_zero_regret():
    su = S.SUITE_C8
    for it in su.items("dev", 4):
        s = su.score(it, su.oracle_output(it))
        assert s["correct"] and abs(s["metrics"]["regret_usd"]) < 1e-9 and s["metrics"]["selection_match"] == 1.0
        out = su.run_engine(it)
        assert set(out["selection"]) <= set(su._model(it).opts)
        su.score(it, out)
        for sid in ("baseline-verify-all", "baseline-most-uncertain-first", "baseline-verify-nothing",
                    "baseline-random-k"):
            m = su.score(it, su.run_system(sid, it))["metrics"]
            assert m["mandatory_violation"] == 0.0 and m["budget_violation"] == 0.0, sid
            assert m["stated_regret_usd"] >= -1e-9, sid


def test_c8_mandatory_floor_is_enforced_by_the_scorer():
    su = S.SUITE_C8
    it = next(i for i in su.items("dev") if "mandatory-present" in i["tags"])
    s = su.score(it, {"selection": []})
    assert not s["correct"] and s["metrics"]["mandatory_violation"] == 1.0
    assert s["metrics"]["stated_regret_usd"] >= -1e-9  # skipping the floor never beats the gold
    assert not su.score(it, {"selection": ["NOPE"]})["correct"]
    assert not su.score(it, None)["correct"]


def test_c8_case_mix_covers_required_cases():
    mix = S.SUITE_C8.case_mix("dev")
    for tag in ("high-uncertainty-irrelevant-fact", "low-uncertainty-decisive-fact", "budget-binding",
                "nothing-worth-verifying", "mandatory-binds", "misspecified-probabilities"):
        assert mix.get(tag, 0) > 0, tag


@pytest.mark.xfail(reason="cpath fix pending from H1 (required_verifications ignores mandatory facts when today's "
                          "plan buys nothing); remove this mark after merging master with the fix", strict=False)
def test_c8_mandatory_critical_fact_is_required_even_when_todays_plan_is_empty():
    from cpath.engine import verify_alloc as va
    from cpath.schemas import ProjectState
    from bench.construction import c8 as BC8

    it = next(i for i in S.SUITE_C8.items("dev") if i["item_id"] == "c8-dev-0010")
    p, _ = BC8._files(it)
    st = ProjectState.model_validate(p)
    res = BC8._with_model_option(lambda: va.analyse(st, budget_usd=None))
    assert res["todays_plan"]["lever_ids"] == []
    assert "F-AMB2" in res["critical"] and st.fact("F-AMB2").mandatory_verification
    req = {r["fact_id"] for r in va.required_verifications(st, res["todays_plan"]["lever_ids"])}
    assert "F-AMB2" in req


def test_c6_reference_time_never_moves_backwards():
    """cib-gen-0.3 fix (PREREGISTRATION Amendment 2 / 4): a re-delivered older day event is ignored."""
    ref = G.C6Reference({"submittals": [{"id": "S1", "status": "open", "due_day": 0}], "today": 0}, 0)
    ref.apply({"kind": "advance", "day": 5})
    ref.apply({"kind": "advance", "day": 2})
    assert ref.today == 5
    assert G.TRACK_VERSION["c6"] == "cib-gen-0.3"


# =========================================================================== C2 contradictory evidence


def test_c2_reference_is_correct_and_scorer_rejects_wrong_answers():
    su = S.SUITE_C2
    for it in su.items("dev", 5):
        assert su.score(it, su.oracle_output(it))["correct"]
        bad = {k: {**v, "best_estimate": "1999-01-01"} for k, v in su.oracle_output(it).items()}
        assert not su.score(it, bad)["correct"]
    assert not su.score(su.items("dev", 1)[0], None)["correct"]


def test_c2_systems_run_and_case_mix_covers_every_scenario():
    from gen import c2 as GC2

    su = S.SUITE_C2
    it = su.items("dev", 1)[0]
    for out in (su.run_engine(it), su.run_system("baseline-latest-mention", it),
                su.run_system("baseline-latest-unquoted", it)):
        assert set(su.score(it, out)["metrics"]) >= {"fact_accuracy", "conflict_exact"}
    mix = su.case_mix("dev")
    for sc in GC2.SCENARIOS:
        assert mix.get(f"scenario:{sc}", 0) > 0, sc
