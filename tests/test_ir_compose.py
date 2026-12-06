"""F4/F6: the job language. Kaya's official jobs verbatim + paraphrases, the five job kinds, the unseen combination,
program equivalence (canonical form), per-primitive verdicts, and "every primitive has a checker".

All quotations, spec sheets, crane data are SYNTHETIC fixtures (tests/fixtures/specialists), on Project Alpha
(itself synthetic). Kaya 1.3 ("work over days with failing tools, stops and restarts") is a runtime property,
not a job text: it is covered by the runtime tests; the monitor jobs below are its job-language part.
"""
from __future__ import annotations

import typing

import pytest

from cpath import llm, registry
from cpath.ir import llm_compile
from cpath.ir.compile import NeedsHuman, canonical, compile, compile_job, equivalent, split_clauses
from cpath.project import load_project
from cpath.schemas import (ApprovalRequired, Budget, ContactPolicy, Deadline, JobProgram, Primitive, Probability,
                           ResourceCapacity, Scope, SpecCompliance, Trigger, Window)
from cpath.specialists.common import with_logistics, with_procurement
from cpath.specialists.conductor import run_program

registry.load_plugins()
ALPHA = load_project("demo/project_alpha/project.json")
SP = with_procurement(ALPHA)
SL = with_logistics(ALPHA)
M = "ENERGIZE-H2"


def _types(p: JobProgram) -> set[str]:
    return {c.type for c in p.constraints}


def _verdicts(env) -> dict[str, bool]:
    out: dict[str, bool] = {}
    for v in env.checks:
        out[v.check] = out.get(v.check, True) and v.passed
    return out


# --------------------------------------------------------------------------- every primitive has a checker


def test_every_primitive_in_the_union_has_a_registered_checker():
    union = typing.get_args(Primitive)[0]
    kinds = [c.model_fields["type"].default for c in typing.get_args(union)]
    assert len(kinds) == len(set(kinds)) >= 12
    missing = [k for k in kinds if k not in registry.CHECKERS]
    assert not missing, f"primitive types without a checker: {missing}"


# --------------------------------------------------------------------------- Kaya 1.1 (verbatim + 3 paraphrases)

KAYA_11 = "Chase every submittal more than a week late"
KAYA_11_PARA = ["Chase all submittals that are more than 7 days late",
                "Follow up on every submittal over a week overdue",
                "Please chase each submittal that is more than one week behind"]


@pytest.mark.parametrize("text", [KAYA_11] + KAYA_11_PARA)
def test_kaya_11_and_paraphrases_compile_to_the_same_program(text):
    p = compile_job(text, ALPHA)
    assert p.objective == "chase"
    assert equivalent(p, compile_job(KAYA_11, ALPHA))
    assert ContactPolicy(rule="all_overdue", overdue_days=7) in p.constraints


def test_kaya_11_verdicts(tmp_path):
    env = run_program(ALPHA, compile_job(KAYA_11, ALPHA), events=[], store_dir=tmp_path)
    v = _verdicts(env)
    assert v["contact_policy"] and v["approval_required"]
    assert env.needs_human and "approval required" in env.reason  # nothing is sent without an approval


# --------------------------------------------------------------------------- Kaya 1.2 (verbatim + 3 paraphrases)

KAYA_12 = "Get the 480 V switchgear package for Project Alpha ordered by 2027-03-15 within budget X"
KAYA_12_NUM = KAYA_12.replace("budget X", "budget $50k")
KAYA_12_PARA = ["Order the 480 V switchgear by 15 March 2027, max $50,000",
                "Place the order for the 480V switchgear package by March 15, 2027 with a budget of $50,000",
                "Procure the 480 V switchgear for Project Alpha by 2027-03-15 for no more than USD 50k"]


def test_kaya_12_verbatim_placeholder_budget_needs_human():
    with pytest.raises(NeedsHuman, match="budget"):
        compile_job(KAYA_12, SP)


@pytest.mark.parametrize("text", [KAYA_12_NUM] + KAYA_12_PARA)
def test_kaya_12_numeric_and_paraphrases_are_equivalent(text):
    p = compile_job(text, SP)
    assert p.objective == "select_quote"
    assert equivalent(p, compile_job(KAYA_12_NUM, SP)), (canonical(p), canonical(compile_job(KAYA_12_NUM, SP)))
    assert Deadline(milestone="SWGR-ORDER", day=98) in p.constraints and Budget(max_usd=50_000) in p.constraints
    assert "spec_compliance" in _types(p)  # the project has a spec sheet for the package: technically compliant


def test_kaya_12_end_to_end_cheapest_compliant_quote():
    env = run_program(SP, compile_job(KAYA_12_NUM, SP))
    assert not env.needs_human, env.reason
    assert env.result["chosen_quote_id"] == "Q-SWGR-WES" and env.result["cost_usd"] == 49_900
    v = _verdicts(env)
    assert all(v[k] for k in ("deadline", "budget", "spec_compliance", "scope", "approval_required"))
    rej = {r["quote_id"]: " ".join(r["rejected_because"]) for r in env.result["quotes"]}
    assert "interrupting_ka" in rej["Q-SWGR-CAL"] and "expired" in rej["Q-SWGR-ORR"]
    assert "over budget" in rej["Q-SWGR-HAL"] and "late" in rej["Q-SWGR-NB"]


def test_kaya_12_on_project_without_quotes_needs_human():
    env = run_program(ALPHA, compile_job(KAYA_12_NUM, ALPHA))
    assert env.needs_human and "no quotations" in env.reason


# --------------------------------------------------------------------------- the five job kinds


def test_kind_protect_milestone_under_budget_and_risk():
    p = compile_job("Get Hall 2 energized on time with 90% confidence for under $80k", ALPHA)
    assert p.objective == "max_p_on_time" and {"deadline", "probability", "budget"} <= _types(p)
    env = run_program(ALPHA, p)
    assert not env.needs_human, env.reason
    v = _verdicts(env)
    assert v["probability"] and v["deadline"] and v["budget"]


def test_kind_chase_overdue_submittals_of_one_package(tmp_path):
    p = compile_job("Chase the switchgear submittals more than a week late", ALPHA)
    assert p.objective == "chase" and Scope(packages=["switchgear"]) in p.constraints
    env = run_program(ALPHA, p, events=[], store_dir=tmp_path)
    assert _verdicts(env)["scope"]
    assert env.result["awaiting_approval"] == ["chase:SUB-SWGR-SD", "chase:SUB-SWGR-CS"]  # only the switchgear ones


def test_kind_coordinate_windows_with_one_crane():
    p = compile_job("Coordinate the switchgear installation between 2027-03-01 and 2027-03-12 with one crane on site",
                    SL)
    assert p.objective == "coordinate_windows"
    assert Window(activity="SWGR-INST", earliest=84, latest=95) in p.constraints
    assert ResourceCapacity(resource="crane", capacity=1) in p.constraints
    env = run_program(SL, p)
    assert not env.needs_human, env.reason
    v = _verdicts(env)
    assert v["window"] and v["resource_capacity"] and v["sequence:resource_feasible"]
    assert env.result["windows"][0]["start"] == 91  # Monday booking window inside [84, 95]


def test_kind_coordinate_windows_unmeetable_window_needs_human():
    env = run_program(SL, compile_job("Coordinate the switchgear installation no later than day 60 with one crane", SL))
    assert env.needs_human and "SWGR-INST" in env.reason


def test_kind_select_compliant_quote():
    p = compile_job("Pick the cheapest compliant switchgear quote that keeps Hall 2 on time under $55k", SP)
    assert p.objective == "select_quote" and {"spec_compliance", "deadline", "budget"} <= _types(p)
    env = run_program(SP, p)
    assert env.result["chosen_quote_id"] == "Q-SWGR-WES"
    assert _verdicts(env)["spec_compliance"] and _verdicts(env)["deadline"]


def test_kind_compliant_without_spec_needs_human():
    with pytest.raises(NeedsHuman, match="specification"):
        compile_job("Pick a compliant switchgear quote under $55k", ALPHA)


def test_kind_monitor_plan_triggers_and_replan():
    p = compile_job("Monitor the approved Hall 2 plan and alert me if P(on time) drops below 80%", ALPHA)
    assert p.objective == "monitor"
    assert p.constraints == [Trigger(metric="p_on_time", milestone=M, op="<", threshold=0.8)]
    env = run_program(ALPHA, p)
    assert _verdicts(env)["trigger"]
    assert env.result["fired"] and env.result["replan"]["lever_ids"]  # re-plan, needs a new approval
    assert env.needs_human and "approval" in env.reason


def test_kind_monitor_not_fired():
    env = run_program(ALPHA, compile_job("Watch Hall 2 energization and tell me if the cost to recover exceeds $20k",
                                         ALPHA))
    assert not env.needs_human and env.result["fired"] is False and _verdicts(env)["trigger"]


def test_monitor_without_trigger_needs_human():
    with pytest.raises(NeedsHuman, match="trigger"):
        compile_job("Monitor Hall 2 energization", ALPHA)


# --------------------------------------------------------------------------- the unseen combination

UNSEEN = ("pick a compliant switchgear quote that keeps Hall 2 on time with 90% confidence under $X and chase the "
          "vendor if the submittal slips")


def test_unseen_with_placeholder_budget_needs_human():
    with pytest.raises(NeedsHuman, match="budget"):
        compile_job(UNSEEN, SP)


def test_unseen_compiles_to_a_two_part_composite():
    p = compile_job(UNSEEN.replace("$X", "$60k"), SP)
    assert p.objective == "composite" and [s.objective for s in p.sub_jobs] == ["select_quote", "chase"]
    q, c = p.sub_jobs
    assert {"spec_compliance", "deadline", "probability", "budget"} <= _types(q)
    assert Probability(milestone=M, minimum=0.9) in q.constraints
    assert ContactPolicy(rule="all_overdue", overdue_days=0) in c.constraints  # "if the submittal slips"
    assert Scope(packages=["switchgear"]) in c.constraints and ApprovalRequired(action_kind="send_email") in c.constraints
    para = ("Choose the switchgear quotation that is compliant and keeps Hall 2 on time with 90% confidence, "
            "within $60,000, and chase the vendor if the submittal slips")
    assert equivalent(p, compile_job(para, SP))


def test_unseen_end_to_end_is_honest_about_the_90_percent_target(tmp_path):
    env = run_program(SP, compile_job(UNSEEN.replace("$X", "$60k"), SP), events=[], store_dir=tmp_path)
    sub = env.result["sub_results"]
    assert sub[0]["status"] == "needs_human"  # no quote reaches a validated 90% (modelled)
    assert "lower bound" in sub[0]["reason"]
    assert sub[1]["objective"] == "chase" and env.needs_human


def test_unseen_at_70_percent_picks_a_validated_quote(tmp_path):
    p = compile_job(UNSEEN.replace("$X", "$60k").replace("90%", "70%"), SP)
    env = run_program(SP, p, events=[], store_dir=tmp_path)
    s0 = env.result["sub_results"][0]
    assert s0["status"] == "done", s0["reason"]
    assert s0["result"]["chosen_quote_id"] == "Q-SWGR-WES"
    for k in ("sub1:probability", "sub1:spec_compliance", "sub1:deadline", "sub1:budget"):
        assert _verdicts(env)[k], k


# --------------------------------------------------------------------------- program equivalence


def test_canonical_ignores_order_and_wording():
    a = compile_job("Find the cheapest way to energize Hall 2 with a 2-day buffer", ALPHA)
    b = a.model_copy(update={"constraints": list(reversed(a.constraints)), "raw_text": "x", "job_id": "y"})
    assert equivalent(a, b)
    c = a.model_copy(update={"constraints": [x for x in a.constraints if x.type != "buffer"]})
    assert not equivalent(a, c)


def test_split_clauses_keeps_modifiers_with_their_job():
    assert split_clauses("recover hall 2 energization; delays cost $20k per day; spend at most $15,000") == \
        ["recover hall 2 energization; delays cost $20k per day; spend at most $15,000"]
    assert len(split_clauses("order the switchgear by 2027-03-15 and chase the vendor if the submittal slips")) == 2


def test_test_compose_buffer_behaviour_kept():
    p = compile("Find the cheapest way to energize Hall 2 with a 2-day buffer", ALPHA)
    env = run_program(ALPHA, p)
    assert env.result["best_plan"]["cost_usd"] == 22_000 and env.result["best_plan"]["new_earliest_day"] == 93


# --------------------------------------------------------------------------- optional model compiler


def test_model_compiler_disabled_by_default(monkeypatch):
    monkeypatch.delenv("CPATH_COMPILE_MODEL", raising=False)
    on, why = llm_compile.enabled()
    assert not on and "disabled" in why
    assert equivalent(compile_job(KAYA_11, ALPHA), compile(KAYA_11, ALPHA))


def _fake(monkeypatch, tmp_path, replies):
    """A local fake provider (no network): returns the queued replies in order."""
    q = list(replies)
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path)
    monkeypatch.setitem(llm._PROVIDERS, "openai", lambda prompt, model, params: (q.pop(0), 10, 10, 0.0))
    return q


def test_model_compiler_agreement_is_accepted(monkeypatch, tmp_path):
    rules = compile(KAYA_11, ALPHA)
    _fake(monkeypatch, tmp_path, [rules.model_dump_json()])
    assert equivalent(compile_job(KAYA_11, ALPHA, model="fake-compiler"), rules)


def test_model_compiler_retries_once_then_disagreement_asks_one_question(monkeypatch, tmp_path):
    other = compile(KAYA_11, ALPHA).model_copy(update={"constraints": [ContactPolicy(rule="all_overdue",
                                                                                     overdue_days=14)]})
    q = _fake(monkeypatch, tmp_path, ["not json", other.model_dump_json()])
    with pytest.raises(NeedsHuman) as e:
        compile_job(KAYA_11, ALPHA, model="fake-compiler")
    assert not q  # one retry used
    assert e.value.question and e.value.question.startswith("Did you mean (a)")


def test_model_compiler_two_bad_replies_fall_back_to_rules(monkeypatch, tmp_path):
    _fake(monkeypatch, tmp_path, ["nope", '{"objective": "fly"}'])
    assert equivalent(compile_job(KAYA_11, ALPHA, model="fake-compiler"), compile(KAYA_11, ALPHA))


def test_model_only_reading_is_never_accepted(monkeypatch, tmp_path):
    prog = compile(KAYA_11, ALPHA)
    _fake(monkeypatch, tmp_path, [prog.model_dump_json()])
    with pytest.raises(NeedsHuman) as e:
        compile_job("Book the crane for Tuesday", ALPHA, model="fake-compiler")
    assert e.value.question and e.value.question.startswith("Did you mean")
