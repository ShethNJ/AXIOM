"""Offline tests for the public-benchmark adapters (tiny inline examples; no network, no dataset needed)."""
from __future__ import annotations

import pytest

from bench.public import common, natural_plan as npl, np_official_eval as official, schedbench as sb, tcp


# ----------------------------------------------------------------------------- common
def test_wilson_known_values():
    lo, hi = common.wilson(96, 100)
    assert abs(lo - 0.9016) < 1e-3 and abs(hi - 0.9843) < 1e-3
    assert common.wilson(0, 0) == (0.0, 1.0)


def test_seeded_subset_is_deterministic_and_sorted():
    a = common.seeded_subset(list(range(300)), 50, seed=0)
    assert a == common.seeded_subset(list(reversed(range(300))), 50, seed=0)
    assert len(a) == 50 and a == sorted(a)


# ----------------------------------------------------------------------------- TCP
TCP_SHORT = {  # structure of TCP_short index 0 (gold answer 2022-08-03 11:00 GMT, min_hours 11)
    "kind": "short", "uid": "short-x", "agents": ["Sarah", "Ben"],
    "tasks": {"Specs": 1, "Servo": 1, "Pneumatic": 3},
    "dependency_graph": {"Specs": [], "Servo": ["Specs"], "Pneumatic": ["Specs"]},
    "agent_constraints_gmt": {
        "Sarah": {"working_hours": [8, 16], "lunch_break": [11, 12], "max_consecutive": 8, "break_after": 1},
        "Ben": {"working_hours": [7, 15], "lunch_break": [11, 12], "break_between": 1}},
    "project_start_datetime_gmt": "2022-08-03 00:00", "answer": "2022-08-03 11:00 GMT",
}
TCP_LONG = {  # structure of TCP_long index 1 (gold answer 2022-03-15, min_days 6)
    "kind": "long", "uid": "long-x", "agents": ["Eleanor", "Ben"],
    "tasks": {"Compile": 3, "Housing": 2, "Wages": 1},
    "dependency_graph": {"Compile": [], "Housing": ["Compile"], "Wages": ["Compile"]},
    "agent_constraints": {"Eleanor": {"max_consecutive": 3, "break_after": 1}, "Ben": {"break_between": 2}},
    "agent_unavailable_dates": {"Eleanor": None, "Ben": 5},
    "project_start_date": "2022-03-10", "answer": "2022-03-15",
    "dialogue": ["Eleanor: I'm pretty flexible and can work any day.",
                 "Ben: For me, I can only work weekdays. Also I need a break of at least 2 days between tasks."],
}


def test_tcp_answer_scoring():
    assert tcp.score_answer("The earliest is 2022-08-03 11:00 GMT.", "2022-08-03 11:00 GMT", "short")
    assert not tcp.score_answer("2022-08-03 12:00 GMT", "2022-08-03 11:00 GMT", "short")
    assert not tcp.score_answer("2022-08-03", "2022-08-03 11:00 GMT", "short")  # hour missing
    assert tcp.score_answer("Final answer: 2022-03-15", "2022-03-15", "long")
    assert not tcp.score_answer("no idea", "2022-03-15", "long")


def test_tcp_gold_structure_solver_short():
    assert tcp.solve_structure(TCP_SHORT) == 11
    assert tcp.structure_answer(TCP_SHORT) == "2022-08-03 11:00 GMT"


def test_tcp_gold_structure_solver_long_and_weekday_regex():
    assert tcp.weekdays_only_from_dialogue(TCP_LONG) == ["Ben"]
    assert tcp.structure_answer(TCP_LONG) == "2022-03-15"
    assert tcp.structure_answer(TCP_LONG, weekday_regex=True) == "2022-03-15"


def test_tcp_rest_rule():
    c = {"max_consecutive": 2, "break_after": 2}
    assert tcp._agent_ok(c, [[0, 1], [4]])
    assert not tcp._agent_ok(c, [[0, 1], [3]])      # rest too short after a full run
    assert not tcp._agent_ok(c, [[0, 1, 2]])        # run too long
    assert not tcp._agent_ok({"break_between": 1}, [[0], [1]])


# ----------------------------------------------------------------------------- Natural Plan
NP_PROMPT = """...examples...
TASK: You need to schedule a meeting for Michelle, Steven and Jerry for one hour between the work hours of 9:00 to 17:00 on Monday.

Here are the existing schedules for everyone during the day:
Michelle has meetings on Monday during 11:00 to 12:00;
Steven has blocked their calendar on Monday during 9:00 to 9:30, 11:30 to 12:00, 13:30 to 14:00, 15:30 to 16:00;
Jerry has blocked their calendar on Monday during 9:00 to 9:30, 10:00 to 11:00, 11:30 to 12:30, 13:00 to 14:30, 15:30 to 16:00, 16:30 to 17:00;

Find a time that works for everyone's schedule and constraints.
SOLUTION: """
NP_GOLD = "Here is the proposed time: Monday, 14:30 - 15:30 "


def test_natural_plan_parser_solver_and_official_score():
    resp, why = npl.answer(NP_PROMPT)
    assert why is None
    assert official.compute_solve_rate([resp], [NP_GOLD]) == 1.0


def test_natural_plan_preferences_and_multiday():
    prompt = ("TASK: You need to schedule a meeting for Ann and Bob for half an hour between the work hours of "
              "9:00 to 17:00 on either Monday or Tuesday. \n\nHere are the existing schedules for everyone during "
              "the days: \nAnn is busy on Monday during 9:00 to 12:00, Tuesday during 9:00 to 9:30; \n"
              "Bobhas no meetings the whole week.\n\nAnn would rather not meet on Monday after 12:30. Tuesday. "
              "Find a time that works for everyone's schedule and constraints. \nSOLUTION: ")
    resp, why = npl.answer(prompt)
    assert why is None
    # Monday 12:00-12:30 ends at 12:30, so "not after 12:30" allows it; bare "Tuesday." bans Tuesday
    assert official._parse_response(resp) == ("Monday", 12.0, 12.5)


def test_natural_plan_parse_failure_counts_as_failure():
    prompt = NP_PROMPT.replace("Find a time", "Steven prefers mornings if possible. Find a time")
    resp, why = npl.answer(prompt)
    assert resp == "" and why.startswith("parse_failure")
    assert official.compute_solve_rate([resp], [NP_GOLD]) == 0.0


def test_vendored_official_eval_is_verbatim():
    path = common.DATA / "natural_plan" / "evaluate_calendar_scheduling.py"
    if not path.exists():
        pytest.skip("official file not downloaded (python -m bench.public.fetch natural_plan)")
    src = path.read_text(encoding="utf-8")
    body = src[src.index("def hour_to_num"):src.index("def main(_):")].rstrip()
    vendored = (common.HERE / "np_official_eval.py").read_text(encoding="utf-8")
    assert body in vendored


# ----------------------------------------------------------------------------- SCHEDBench (JSP)
JSP_TEXT = """Rules: ...
Where:
- Start times are non-negative integers.

In this workshop setting, there are 2 batches and 2 stations.

Batch Alpha: ordered steps. Step 1 uses the Cutting Station for 3 minutes. Step 2 runs on the Paint Booth for 2 minutes.
For Batch Beta, the steps are listed below. Step 1 is at the Paint Booth for 4 minutes. Step 2 uses the Cutting Station for 1 minute.
"""


def test_schedbench_jsp_parse_dispatch_check():
    inst = sb.parse_jsp(JSP_TEXT)
    assert inst["jobs"] == ["Batch Alpha", "Batch Beta"]
    assert inst["ops"]["Batch Beta"] == [("Paint Booth", 4), ("Cutting Station", 1)]
    resp = sb.render(sb.solve_jsp_dispatch(inst), inst)
    ok, ms, why = sb.check_jsp(inst, resp)
    assert ok, why
    assert ms >= 5 and sb.gap(ms, 5) >= 0


def test_schedbench_checker_rejects_bad_schedules():
    inst = sb.parse_jsp(JSP_TEXT)
    overlap = "Batch Alpha step 1: start=0\nBatch Alpha step 2: start=3\nBatch Beta step 1: start=0\nBatch Beta step 2: start=4"
    assert sb.check_jsp(inst, overlap)[0] is False           # Paint Booth used by both at t=3..4
    order = "Batch Alpha step 1: start=0\nBatch Alpha step 2: start=1\nBatch Beta step 1: start=0\nBatch Beta step 2: start=4"
    assert sb.check_jsp(inst, order)[0] is False             # Alpha step 2 before step 1 ends
    missing = "Batch Alpha step 1: start=0"
    assert sb.check_jsp(inst, missing)[0] is False
    good = "Batch Alpha step 1: start=0\nBatch Alpha step 2: start=4\nBatch Beta step 1: start=0\nBatch Beta step 2: start=4"
    assert sb.check_jsp(inst, good) == (True, 6, "ok")


def test_schedbench_parser_rejects_size_mismatch():
    with pytest.raises(sb.ParseError):
        sb.parse_jsp(JSP_TEXT.replace("there are 2 batches", "there are 3 batches"))


# ----------------------------------------------------------------------------- harness entry points
def test_suites_score_offline():
    from bench.public import suites
    assert suites.score("p3", {"gold": NP_GOLD}, NP_GOLD)["correct"]
    assert not suites.score("p3", {"gold": NP_GOLD}, "Monday, 9:00 - 10:00")["correct"]
    assert suites.score("p1", {"gold": "2022-03-15", "meta": {"kind": "long"}}, "2022-03-15")["correct"]
    item = {"gold": 6, "meta": {"problem_text": JSP_TEXT}}
    good = "Batch Alpha step 1: start=0\nBatch Alpha step 2: start=4\nBatch Beta step 1: start=0\nBatch Beta step 2: start=4"
    s = suites.score("p2", item, good)
    assert s["feasible"] and s["gap"] == 0 and s["correct"]
    assert suites.score("p2", item, "garbage")["feasible"] is False


# ----------------------------------------------------------------------------- SCHEDBench RCPSP-SM
RCPSP_TEXT = """Rules: ...
- Start times are non-negative integers.

This project has 2 real tasks and 4 total activities once the two milestones are included.

Kickoff is the start milestone; it lasts 0 time units and uses no renewable resources while active.
Dig Trench lasts 3 time units and uses 2 people from Crew A throughout its execution.
Pour Base runs for 2 time units and consumes 2 people from Crew A while it is active.
Handover is the finish milestone; it lasts 0 time units and uses no renewable resources while active.
Crew A has capacity 3.
Kickoff has to finish before any of Dig Trench and Pour Base can begin.
Dig Trench must finish before handover can start.
"""


def test_rcpsp_parse_solve_check():
    from bench.public import rcpsp
    inst = rcpsp.parse(RCPSP_TEXT)
    assert inst.names == ["Kickoff", "Dig Trench", "Pour Base", "Handover"]
    assert inst.dur == {"Kickoff": 0, "Dig Trench": 3, "Pour Base": 2, "Handover": 0}
    assert inst.cap == {"Crew A": 3} and inst.start == "Kickoff" and inst.finish == "Handover"
    assert inst.preds["Handover"] == {"Dig Trench", "Pour Base"}   # Pour Base -> Handover is implicit
    assert inst.lossy_lines == 1                                      # "must finish before <lower> can start"
    resp = rcpsp.render(inst, rcpsp.solve_sgs(inst))
    assert rcpsp.check(inst, resp) == (True, 5, "ok")                 # capacity 3 forbids overlap (2 + 2)
    overlap = "Kickoff: 0\nDig Trench: 0\nPour Base: 0\nHandover: 3"
    assert rcpsp.check(inst, overlap)[0] is False
    assert rcpsp.check(inst, "Kickoff: 0\nDig Trench: 0\nPour Base: 3\nHandover: 6") == (True, 6, "ok")  # idle tail
    assert rcpsp.check(inst, "Kickoff: 1\nDig Trench: 1\nPour Base: 4\nHandover: 6")[0] is False  # start != 0
    assert rcpsp.check(inst, "Kickoff: 0\nDig Trench: 0\nPour Base: 3\nHandover: 4")[0] is False  # sink early
    assert rcpsp.lower_bound(inst) == 4                               # ceil(10 / 3)


def test_rcpsp_score_text_flags_possible_underspecification():
    res = sb.score_text("RCPSP-SM", RCPSP_TEXT, "Kickoff: 0\nDig Trench: 0\nPour Base: 3\nHandover: 5", bks=5)
    assert res["feasible"] and res["gap"] == 0 and res["joint"]
    assert res["verified"] is False and res["possibly_underspecified_lines"] == 1


def test_rcpsp_parse_failure_is_explicit():
    from bench.public import rcpsp
    with pytest.raises(sb.ParseError):
        rcpsp.parse(RCPSP_TEXT.replace("4 total activities", "5 total activities"))
    with pytest.raises(sb.ParseError):
        rcpsp.parse(RCPSP_TEXT + "Some sentence nobody wrote a rule for.\n")


# ----------------------------------------------------------------------------- bench/run.py registration
def test_suite_registry_contract_offline():
    from cpath import registry
    from bench.public import suite_registry as sr
    assert {"p1", "p2", "p3"} <= set(registry.SUITES)
    p3 = {"item_id": "x", "_row": {"prompt_5shot": NP_PROMPT, "golden_plan": NP_GOLD}}
    out = sr.SUITE_P3.run_engine(p3)
    s = sr.SUITE_P3.score(p3, out)
    assert s["correct"] and set(s) == {"correct", "metrics", "detail"}
    assert sr.SUITE_P3.score(p3, None)["correct"] is False
    p1 = {"item_id": "y", "_row": dict(TCP_SHORT, question="q", dialogue=[])}
    assert sr.SUITE_P1.score(p1, sr.SUITE_P1.run_engine(p1))["correct"]
    p2 = {"item_id": "z", "_row": {"source_family": "RCPSP-SM", "problem_text": RCPSP_TEXT, "bks": 5,
                                   "prompt_text": ""}}
    s2 = sr.SUITE_P2.score(p2, sr.SUITE_P2.run_engine(p2))
    assert s2["correct"] and s2["metrics"]["feasible"] == 1.0
    assert sr.SUITE_P2.score(p2, sr.SUITE_P2.parse_direct("garbage"))["correct"] is False
    assert sr.SUITE_P3.direct_prompt(p3) == NP_PROMPT  # official prompt, unchanged


# ----------------------------------------------------------------------------- TCP extraction scorer
def _tcp_short_full():
    r = dict(TCP_SHORT)
    r["dependencies"] = [["Specs", "Servo"], ["Specs", "Pneumatic"]]
    r["agent_constraints"] = {
        "Sarah": {"working_hours": [10, 18], "lunch_break": [13, 14], "tz_offset": 2, "max_consecutive": 8,
                  "break_after": 1},
        "Ben": {"working_hours": [7, 15], "lunch_break": [11, 12], "tz_offset": 0, "break_between": 1}}
    return r


def test_tcp_extraction_scorer():
    r = _tcp_short_full()
    gold = tcp.gold_extraction(r)
    s = tcp.score_extraction(gold, r)
    assert s["exact"] and s["answer_from_extraction_correct"] and s["dependency_f1"] == 1.0
    # paraphrased names still match; a wrong duration and a wrong timezone are caught
    pred = {"tasks": {"specs": 1, "servo": 1, "pneumatic": 2},
            "dependencies": [["specs", "servo"], ["specs", "pneumatic"]],
            "agents": {"sarah": dict(gold["agents"]["Sarah"], tz_offset=0), "ben": gold["agents"]["Ben"]}}
    s = tcp.score_extraction(pred, r)
    assert s["task_recall"] == 1.0 and abs(s["duration_acc"] - 2 / 3) < 1e-9 and not s["exact"]
    assert abs(s["agent_field_acc"] - 11 / 12) < 1e-9 and "Sarah.tz_offset" in s["detail"]
    assert tcp.score_extraction(None, r)["task_recall"] == 0.0
    assert tcp.score_extraction({"tasks": "x"}, r)["exact"] is False
