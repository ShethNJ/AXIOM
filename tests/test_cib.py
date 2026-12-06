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
               "hindsight", "greedy_gap", "misspecification"]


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
    for su in (S.SUITE_C2, S.SUITE_C7, S.SUITE_C8):
        assert su.status.startswith("pending: depends on")
        assert su.items("dev") == []
