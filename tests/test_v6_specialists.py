import json

import pytest

from cpath import llm, registry
from cpath.project import load_project
from cpath.schemas import Document, JobProgram
from cpath.v6 import models
from cpath.v6.interfaces import Authority, ClaimNode, SpecialistRegistry
from cpath.v6.providers import Completion, ScriptedProvider, accounting
from cpath.v6.specialists import Registry


@pytest.fixture
def tools(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "LEDGER_DIR", tmp_path / "ledger")
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(models, "_PROVIDERS", {})
    monkeypatch.delenv("REPLAY", raising=False)
    monkeypatch.delenv("CPATH_LLM_CONFIG", raising=False)
    return Registry()


def test_discovers_all_legacy_analyzers_and_typed_engines(tools):
    assert isinstance(tools, SpecialistRegistry)
    specs = {s.name: s for s in tools.specs()}
    assert set(registry.ANALYZERS) <= specs.keys()
    assert {"diagnose", "recover", "risk", "ask", "verify", "procurement", "logistics", "compliance", "monitor",
            "evidence", "conductor"} <= registry.ANALYZERS.keys()
    assert {s.name for s in tools.find("diagnose_delay")} == {"diagnose", "stn.diagnose"}
    assert all(spec.input_schema and spec.output_schema for spec in specs.values())


def test_validation_and_permissions(tools):
    state = load_project()
    ctx = {"authority": Authority(), "state": state}
    assert "validation failed" in tools.invoke("diagnose", {"state": "bogus"}, ctx).error
    assert "permission refused" in tools.invoke("diagnose", {}, {"authority": Authority(autonomous=["read"]),
                                                                "state": state}).error
    assert "permission refused" in tools.invoke("diagnose", {}, {"authority": Authority(needs_approval=["compute"]),
                                                                "state": state}).error
    assert "Authority" in tools.invoke("diagnose", {"authority": Authority()}, {}).error
    assert "preconditions" in tools.invoke("recover", {"state": state.model_copy(update={"levers": []})}, ctx).error
    assert tools.stats("diagnose")["latency_p50_ms"].source == "unknown"


def test_deterministic_routes_produce_checked_and_hashed_results(tools):
    state = load_project()
    ctx = {"authority": Authority(), "state": state}
    milestone = state.milestones[0].id
    diagnose = tools.invoke("diagnose", {}, ctx)
    assert diagnose.ok, diagnose.error
    assert diagnose.input_hash and diagnose.output_hash and diagnose.checks
    relaxed = tools.invoke("stn.diagnose", {"milestone_id": milestone}, ctx)
    assert relaxed.ok, relaxed.error
    assert relaxed.output["delta"] == diagnose.output["result"]["milestones"][0]["slip_days"]
    effects = tools.invoke("counterfactual.levers", {"milestone_id": milestone}, ctx)
    assert effects.ok, effects.error
    assert set(effects.output["single_gain"]) == {lv.id for lv in state.levers}
    evidence = tools.invoke("evidence", {}, ctx)
    assert evidence.ok, evidence.error
    assert evidence.sources


def test_composite_specialist_cannot_start_chase(tools):
    ctx = {"authority": Authority(), "state": load_project()}
    chain = JobProgram(job_id="demo-chase", raw_text="synthetic", objective="composite", sub_jobs=[
        JobProgram(job_id="chase", raw_text="synthetic", objective="chase")])
    reply = tools.invoke("conductor", {"job": chain}, ctx)
    assert not reply.ok and "authorized runtime" in reply.error


def test_engine_schemas_match_runtime_results(tools):
    state = load_project()
    milestone = state.milestones[0].id
    ctx = {"authority": Authority(), "state": state}
    cases = {
        "chance.frontier": {"milestone": milestone, "n_search": 20},
        "chance.min_cost_for_reliability": {"milestone": milestone, "minimum": .5, "n_search": 20, "n_valid": 30},
        "chance.min_expected_loss": {"milestone": milestone, "usd_per_day": 1000, "n_search": 20, "n_valid": 30},
        "voi.evaluate_questions": {"milestone": milestone, "delay_cost_usd_per_day": 1000},
        "verify_alloc": {"budget_usd": 0},
        "opt.solve": {"problem": {"tasks": [{"id": "synthetic", "modes": [{"duration": 2}]}]}, "workers": 1},
    }
    for name, inputs in cases.items():
        reply = tools.invoke(name, inputs, ctx)
        # A low-sample reliability query may legitimately need human review.
        assert reply.output and reply.output_hash, (name, reply.error)
        if name == "opt.solve":
            assert reply.ok and reply.output["checked"]


def test_claim_specialist_labels_scripted_and_checks_exact_source(tools):
    doc = Document(doc_id="fixture", kind="email", sender="fixture", sent_day=1, text="Delivery is on day 4.")
    sample = ClaimNode(id="c1", doc_id=doc.doc_id, subject="fixture", attribute="date", value=4,
                       span={"doc_id": doc.doc_id, "start": 0, "end": len(doc.text), "quote": doc.text},
                       trust="verified")
    wrong = sample.model_copy(update={"span": sample.span.model_copy(update={"start": -1})})
    forged = sample.model_copy(update={"span": sample.span.model_copy(update={"quote": "Delivery is on day 2."})})
    replies = [Completion(json.dumps({"claims": [item.model_dump(mode="json")]})) for item in (sample, wrong, forged)]
    llm.register_transport("scripted", ScriptedProvider(replies))
    inputs = {"document": doc, "model": "scripted"}
    assert "invoke_model" in tools.invoke("extract_claims", inputs, {"authority": Authority()}).error
    authority = Authority(autonomous=["read", "compute", "invoke_model"])
    ctx = {"authority": authority, "mission_id": "synthetic-claim-test"}
    reply = tools.invoke("extract_claims", inputs, ctx)
    assert reply.ok, reply.error
    assert reply.output["mode"] == "scripted" and reply.output["data"]["claims"][0]["trust"] == "untrusted"
    assert reply.sources == [sample.span] and reply.usage
    # wrong offsets but a quote that occurs exactly once in the document: re-anchored to that occurrence
    anchored = tools.invoke("extract_claims", inputs, ctx)
    assert anchored.ok and anchored.sources == [sample.span]
    assert anchored.output["span_check"] == {"proposed": 1, "exact": 0, "re_anchored": 1, "dropped": 0}
    # a quote that is not document text: refused outright
    refused = tools.invoke("extract_claims", inputs, ctx)
    assert not refused.ok and "document span" in refused.error and not refused.output


def test_stats_from_synthetic_call_log(tools):
    assert all(e.source == "unknown" and e.n == 0 for e in tools.stats("diagnose").values())
    for latency, ok, cost, attempted in [(10, True, 0, True), (30, False, .2, True), (100, False, 0, False)]:
        accounting.append(tools.ledger_dir, {"kind": "specialist", "name": "diagnose", "latency_ms": latency,
                                            "ok": ok, "cost_usd": cost, "attempted": attempted})
    stats = tools.stats("diagnose")
    assert all(e.source == "measured" and e.n == 2 for e in stats.values())
    assert {k: v.value for k, v in stats.items()} == {"latency_p50_ms": 20, "latency_p90_ms": 30,
                                                     "cost_usd": .1, "success_rate": .5}


def test_registry_resolves_every_contract_capability_and_model_path_fails_closed():
    from cpath import llm
    from cpath.v6 import interpret
    from cpath.v6.contracts import INTENTS
    from cpath.v6.interfaces import ModelRequest
    from cpath.v6.specialists import Registry

    reg = Registry()
    caps = {c for row in INTENTS for c in row[2]}
    assert caps and all(reg.find(c) for c in caps), sorted(c for c in caps if not reg.find(c))
    from cpath.v6 import runtime_model

    # the runtime requester is the same accounted router, with the configured reasoning effort
    assert interpret.default_requester() is runtime_model.request
    for rq in (llm.request, runtime_model.request):
        for budget in (0.0, 0.5):  # no provider configured in tests: refused, nothing accounted
            r = rq(ModelRequest(purpose="interpret_objective", prompt="x", model="claude-opus-5-5", budget_usd=budget))
            assert not r.ok and r.usage.cost_usd == 0.0
