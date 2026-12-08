"""wRL-INT: the I1-I3 exporters on a tiny grid write the documented JSON with provenance, and their numbers equal
direct engine calls (spot cells). Also checks the committed replay files carry the same schema."""
from __future__ import annotations

import json

import pytest

from bench.research_lab.interactive import common, decision, frontier, timeline
from cpath import registry
from cpath.engine import chance, voi

STATE = common.load_state()
M = "ENERGIZE-H2"


def _prov(d: dict, fid: str) -> None:
    p = d["provenance"]
    assert p["figure_id"] == fid and len(p["git_commit"]) >= 7 and p["generated_at"]
    assert p["engine_functions"] and p["project"]["sha256"] == common.sha256_file(common.DEMO_PROJECT)
    assert "seeds" in p and "parameters" in p
    json.dumps(d, allow_nan=False)  # strict JSON


@pytest.fixture(scope="module")
def fr():
    return common.clean(frontier.export(targets=(0.9, 0.91), rates=(20000.0,)))


def test_frontier_matches_engine(fr):
    _prov(fr, "I1")
    assert fr["schema"] == "axiom.research.interactive.frontier/v1"
    assert len(fr["subsets"]) == 2 ** len(STATE.levers)
    chance.clear_cache()
    direct = chance.frontier(STATE, M)
    assert [r["cost_usd"] for r in fr["frontier"]] == [r["cost_usd"] for r in direct]
    assert [r["p_on_time"] for r in fr["frontier"]] == [r["p_on_time"] for r in direct]
    assert {s["key"] for s in fr["subsets"] if not s["dominated"]} <= {r["key"] for r in fr["frontier"]}
    # spot cell: one toggled set equals the judge-mode recompute
    ids = ["L-SWGR-AIR", "L-SD-FAST"]
    row = next(s for s in fr["subsets"] if s["key"] == frontier.subset_key(ids))
    sel = chance.recompute(STATE, levers_on=ids, validate=False)["selected"]
    assert row["search"]["p_on_time"] == sel["p_on_time"] and row["cost_usd"] == sel["cost_usd"]
    # spot cell: the target row equals a fresh-session call
    chance.clear_ledger()
    res = chance.min_cost_for_reliability(STATE, M, 0.91)
    chance.clear_ledger()
    t = next(r for r in fr["targets"] if r["target"] == 0.91)
    assert [c["validation"]["lcb"] for c in t["claims"]] == [c["validation"]["lcb"] for c in res["claims"]]
    assert [c["verdict"] for c in t["claims"]] == [c["verdict"] for c in res["claims"]]
    el = chance.min_expected_loss(STATE, M, chance.delay_loss_from(STATE, None, M)[0])
    assert fr["expected_loss"][0]["validation"]["expected_loss_usd"] == el["validation"]["expected_loss_usd"]


def test_decision_matches_engine():
    d = common.clean(decision.export(grid=decision.TINY_GRID))
    _prov(d, "I2")
    sw = {s["id"]: s for s in d["sweeps"]}
    dl = chance.delay_loss_from(STATE, None, M)[0]
    # project's own parameters = the ask analyzer's call
    base = voi.rank_questions(STATE, M, 20000.0, approval_latency_days=1, delay_loss=dl)
    assert d["baseline"]["value"] == base["decision"]["value"] and d["baseline"]["choice"] == base["decision"]["choice"]
    # spot cell in the prior x cost sweep: prior 0.5, question cost $0
    g = decision.TINY_GRID["prior_cost"]
    c = next(c for c in sw["prior_cost"]["cells"] if c["xi"] == g["x"].index(0.5) and c["yi"] == g["y"].index(0.0))
    s = decision._with_prior_and_cost(STATE, "Q-XFMR-WITNESS", 0.5, 0.0)
    r = voi.rank_questions(s, M, 20000.0, approval_latency_days=1, delay_loss=dl)
    assert c["value"] == r["decision"]["value"] and c["class"] == decision.decision_class(r)
    assert [o["value"] for o in c["options"]] == [o["value"] for o in r["comparison"]]
    # spot cell in the rate x day sweep: day 4
    c2 = next(c for c in sw["rate_day"]["cells"] if c["yi"] == 1)
    r2 = voi.rank_questions(STATE, M, 20000.0, today=4, approval_latency_days=1, delay_loss=dl)
    assert c2["value"] == r2["decision"]["value"]


def test_timeline_markers_carry_engine_evidence():
    d = common.clean(timeline.export())
    _prov(d, "I3")
    registry.load_plugins()
    diag = registry.ANALYZERS["diagnose"].run(STATE, None).result["milestones"][0]
    assert d["milestone"]["earliest_day"] == diag["earliest_day"]
    binding = [m for m in d["markers"] if m["kind"] == "binding"]
    assert len(binding) == len(diag["certificate"]["constraints"])
    rec = registry.ANALYZERS["recover"].run(STATE, None).result
    never = {e["lever_id"] for e in rec["effects"]
             if rec["counterfactuals"][M]["levers"][e["lever_id"]]["zero_impact"]}
    assert {m["lever_id"] for m in d["markers"] if m["kind"] == "zero_impact" and m["subkind"] == "never"} == never
    quotes = {(f.source.doc_id, f.source.quote) for f in STATE.facts}
    for m in d["markers"]:
        assert m["evidence"], m["id"]
        for e in m["evidence"]:
            assert e["quote"] in STATE.documents[[x.doc_id for x in STATE.documents].index(e["doc_id"])].text
            if e["fact_id"]:
                assert (e["doc_id"], e["quote"]) in quotes


@pytest.mark.parametrize("name,schema", [("frontier", "frontier"), ("decision", "decision"), ("timeline", "timeline")])
def test_committed_replay_files(name, schema):
    p = common.WEB_OUT / f"{name}.json"
    if not p.exists():
        pytest.skip("replay file not generated")
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["schema"] == f"axiom.research.interactive.{schema}/v1"
    assert d["provenance"]["git_commit"] and d["provenance"]["engine_functions"]
