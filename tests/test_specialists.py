"""F5: specialists (procurement, compliance, logistics, monitor, conductor) on SYNTHETIC fixture data
(tests/fixtures/specialists) layered over Project Alpha (synthetic). Each specialist is a registered analyzer
and logs an Envelope.specialist_calls entry; each new primitive checker rejects a tampered result."""
from __future__ import annotations

import copy

from cpath import registry
from cpath.checkers.composite_checks import check_trigger
from cpath.checkers.schedule_checks import check_budget, check_deadline
from cpath.checkers.spec_checks import check_spec_compliance
from cpath.checkers.window_checks import check_resource_capacity, check_window
from cpath.ir.compile import compile_job
from cpath.ir.evaluate import evaluate, evaluate_on_state
from cpath.project import load_project
from cpath.schemas import JobProgram, ResourceCapacity, SpecCompliance, SpecRequirement, Trigger, Window
from cpath.specialists.common import with_logistics, with_procurement
from cpath.specialists.compliance import check_one
from cpath.specialists.conductor import run_program

registry.load_plugins()
ALPHA = load_project("demo/project_alpha/project.json")
SP = with_procurement(ALPHA)
SL = with_logistics(ALPHA)
M = "ENERGIZE-H2"


def test_specialists_are_registered_analyzers():
    for name in ("procurement", "compliance", "logistics", "monitor", "conductor"):
        assert name in registry.ANALYZERS
        assert registry.ANALYZERS[name].description


def test_every_specialist_logs_its_call():
    job = compile_job("Pick the cheapest compliant switchgear quote under $55k", SP)
    for name in ("procurement", "compliance"):
        env = registry.ANALYZERS[name].run(SP, job)
        call = env.specialist_calls[-1]
        assert call["specialist"] == name and call["model"] == "none"
        assert len(call["input_hash"]) >= 16 and len(call["output_hash"]) >= 16 and call["latency_ms"] >= 0


def test_fixture_sources_quote_exact_text():
    docs = {d.doc_id: d.text for d in SP.documents}
    for f in SP.facts:
        if f.source.doc_id.startswith(("D-Q-SWGR", "D-SPEC-SWGR")):
            assert docs[f.source.doc_id][f.source.start:f.source.end] == f.source.quote


# --------------------------------------------------------------------------- compliance


def test_check_one_fails_closed():
    assert check_one({"interrupting_ka": 65}, {"attribute": "interrupting_ka", "op": ">=", "value": 65})[0] == "pass"
    assert check_one({"interrupting_ka": 42}, {"attribute": "interrupting_ka", "op": ">=", "value": 65})[0] == "fail"
    assert check_one({}, {"attribute": "interrupting_ka", "op": ">=", "value": 65})[0] == "unknown"
    assert check_one({"interrupting_ka": "n/a"}, {"attribute": "interrupting_ka", "op": ">=", "value": 65})[0] == "unknown"
    assert check_one({"listing": " ul 1558 "}, {"attribute": "listing", "op": "==", "value": "UL 1558"})[0] == "pass"


def test_compliance_specialist_lists_failures_with_sources():
    env = registry.ANALYZERS["compliance"].run(SP, compile_job("Pick a compliant switchgear quote under $60k", SP))
    assert set(env.result["compliant"]) == {"Q-SWGR-NB", "Q-SWGR-WES", "Q-SWGR-ORR", "Q-SWGR-HAL"}
    cal = next(q for q in env.result["quotes"] if q["quote_id"] == "Q-SWGR-CAL")
    assert not cal["compliant"] and "interrupting_ka" in cal["failed"][0]
    hal = next(q for q in env.result["quotes"] if q["quote_id"] == "Q-SWGR-HAL")
    assert hal["compliant"] and hal["deviations"]  # NEMA 3R vs NEMA 1 is a non-mandatory deviation
    assert env.sources


# --------------------------------------------------------------------------- procurement + checkers


def _procure(text="Pick the cheapest compliant switchgear quote that keeps Hall 2 on time under $55k"):
    job = compile_job(text, SP)
    return job, registry.ANALYZERS["procurement"].run(SP, job)


def test_procurement_chooses_cheapest_valid_and_checkers_agree():
    job, env = _procure()
    r = env.result
    assert r["chosen_quote_id"] == "Q-SWGR-WES" and r["cost_usd"] == 49_900
    spec = next(p for p in job.constraints if isinstance(p, SpecCompliance))
    assert check_spec_compliance(spec, SP, r).passed
    dl = next(p for p in job.constraints if p.type == "deadline")
    assert check_deadline(dl, SP, r).passed  # day 92, re-derived with the quote's own lead time
    bud = next(p for p in job.constraints if p.type == "budget")
    assert check_budget(bud, SP, r).passed


def test_checkers_reject_tampered_procurement_results():
    job, env = _procure()
    spec = next(p for p in job.constraints if isinstance(p, SpecCompliance))
    bad = copy.deepcopy(env.result)
    bad["chosen_quote_id"] = "Q-SWGR-CAL"  # 42 kA
    assert not check_spec_compliance(spec, SP, bad).passed
    weak = SpecCompliance(package=spec.package, requirements=[r for r in spec.requirements
                                                              if r.attribute != "interrupting_ka"])
    assert not check_spec_compliance(weak, SP, env.result).passed  # drops a mandatory project requirement
    bad = copy.deepcopy(env.result)
    bad["cost_usd"] = 30_000.0
    assert not check_budget(next(p for p in job.constraints if p.type == "budget"), SP, bad).passed
    bad = copy.deepcopy(env.result)
    bad["chosen_quote_id"] = "Q-SWGR-NB"  # 75-day lead time: day 102
    assert not check_deadline(next(p for p in job.constraints if p.type == "deadline"), SP, bad).passed


def test_procurement_without_package_needs_human():
    env = registry.ANALYZERS["procurement"].run(SP, JobProgram(job_id="j", raw_text="t", objective="select_quote"))
    assert env.needs_human and "package" in env.reason


# --------------------------------------------------------------------------- logistics + checkers


def test_logistics_window_and_crane():
    job = compile_job("Coordinate the switchgear installation between 2027-03-01 and 2027-03-12 with one crane", SL)
    env = registry.ANALYZERS["logistics"].run(SL, job)
    assert not env.needs_human, env.reason
    w = next(p for p in job.constraints if isinstance(p, Window))
    assert check_window(w, SL, env.result).passed
    rc = next(p for p in job.constraints if isinstance(p, ResourceCapacity))
    assert check_resource_capacity(rc, SL, env.result).passed
    bad = copy.deepcopy(env.result)
    s, f = bad["schedule"]["SWGR-INST"]
    bad["schedule"]["SWGR-INST"] = [s + 7, f + 7]  # outside the window and breaks the verified schedule
    assert not check_window(w, SL, bad).passed
    assert not check_resource_capacity(ResourceCapacity(resource="crane", capacity=0), SL, env.result).passed


def test_logistics_crane_facts_used_without_capacity_in_job():
    env = registry.ANALYZERS["logistics"].run(SL, JobProgram(job_id="j", raw_text="t", objective="coordinate_windows",
                                                             constraints=[Window(activity="SWGR-INST", earliest=84)]))
    assert env.result["capacity_facts"] == ["F-LOGI-CRANE"] and env.result["capacities"] == {"crane": 1}


# --------------------------------------------------------------------------- monitor: one semantics, fail closed


def test_trigger_evaluator_allowlist_and_fail_closed():
    t = Trigger(metric="float_days", milestone=M, op="<", threshold=0)
    assert evaluate(t, {"float_days": -7}).fired
    assert evaluate(t, {"float_days": None}).status == "unknown"
    assert evaluate(t, {"float_days": float("inf")}).status == "unknown"
    assert evaluate_on_state(t, ALPHA).value == -7  # runtime.monitor's metric function


def test_unreachable_cost_to_target_is_unknown_and_goes_to_a_human():
    no_levers = ALPHA.model_copy(deep=True, update={"levers": []})
    t = Trigger(metric="cost_to_target", milestone=M, op=">", threshold=20_000)
    r = evaluate_on_state(t, no_levers)
    assert r.status == "unknown" and "no admissible lever set" in r.detail
    env = run_program(no_levers, JobProgram(job_id="j", raw_text="t", objective="monitor", constraints=[t]))
    assert env.needs_human
    assert not check_trigger(t, no_levers, env.result).passed


def test_check_trigger_rejects_a_wrong_value_or_status():
    t = Trigger(metric="float_days", milestone=M, op="<", threshold=0)
    env = registry.ANALYZERS["monitor"].run(ALPHA, JobProgram(job_id="j", raw_text="t", objective="monitor",
                                                              constraints=[t]))
    assert check_trigger(t, ALPHA, env.result).passed
    bad = copy.deepcopy(env.result)
    bad["triggers"][0]["value"] = 3.0
    assert not check_trigger(t, ALPHA, bad).passed
    bad = copy.deepcopy(env.result)
    bad["triggers"][0]["status"] = "not_fired"
    assert not check_trigger(t, ALPHA, bad).passed


def test_replan_fingerprint_is_the_runtime_plan_hash():
    from cpath.specialists.monitor import approval_still_valid

    t = Trigger(metric="float_days", milestone=M, op="<", threshold=0)
    env = registry.ANALYZERS["monitor"].run(ALPHA, JobProgram(job_id="j", raw_text="t", objective="monitor",
                                                              constraints=[t]))
    rp = env.result["replan"]
    assert rp["lever_ids"] and len(rp["plan_fingerprint"]) == 64
    assert not approval_still_valid("0" * 64, env.result)
    assert approval_still_valid(rp["plan_fingerprint"], env.result)


# --------------------------------------------------------------------------- conductor


def test_conductor_arms_a_conditional_sub_job_until_its_trigger_fires():
    sub = JobProgram(job_id="s", raw_text="recover if cost to target > $1M", objective="min_cost",
                     constraints=[Trigger(metric="cost_to_target", milestone=M, op=">", threshold=1_000_000)])
    job = JobProgram(job_id="c", raw_text="t", objective="composite", sub_jobs=[sub])
    env = registry.ANALYZERS["conductor"].run(ALPHA, job)
    assert env.result["sub_results"][0]["status"] == "armed" and not env.needs_human
    assert all(v.passed for v in env.checks)


def test_spec_requirement_model_round_trip():
    r = SpecRequirement(attribute="voltage_v", op="==", value=480, unit="V")
    assert SpecRequirement.model_validate(r.model_dump()) == r
