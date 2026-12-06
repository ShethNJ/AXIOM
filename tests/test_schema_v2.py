"""Contract v2 is additive: v1 project files load unchanged; new fields default; new primitives parse."""
import json

from cpath.project import DEMO_PROJECT, load_project
from cpath.schemas import (SCHEMA_VERSION, Activity, Document, Fact, JobProgram, Lever, Precedence, ProjectState,
                           Quote, SpecCompliance, VerificationRecord, Window)


def test_v1_file_loads_with_defaults():
    raw = json.loads(DEMO_PROJECT.read_text(encoding="utf-8"))
    raw["schema_version"] = 1
    s = ProjectState.model_validate(raw)
    assert s.quotes == [] and s.belief_version == 0
    assert all(p.max_lag_days is None for p in s.precedences)
    assert all(lv.prerequisites == [] and lv.monotone for lv in s.levers)
    assert all(d.version == 1 for d in s.documents)
    assert SCHEMA_VERSION == 2


def test_demo_project_still_loads():
    s = load_project()
    assert s.milestone("ENERGIZE-H2").required_day == 95


def test_new_primitives_round_trip():
    p = JobProgram(job_id="j", raw_text="t", objective="select_quote", constraints=[
        {"type": "spec_compliance", "package": "480 V switchgear",
         "requirements": [{"attribute": "kaic", "op": ">=", "value": 65, "unit": "kA"}]},
        {"type": "window", "activity": "SWGR-SET", "earliest": 70, "latest": 80},
    ], sub_jobs=[JobProgram(job_id="j.1", raw_text="t1", objective="chase")])
    q = JobProgram.model_validate_json(p.model_dump_json())
    assert isinstance(q.constraints[0], SpecCompliance) and isinstance(q.constraints[1], Window)
    assert q.sub_jobs[0].objective == "chase"


def test_new_models():
    Quote(id="Q1", vendor="V", package="p", price_usd=1.0, lead_time_days=10)
    VerificationRecord(level="code", verdict="confirmed")
    Activity.model_validate({"id": "A", "name": "a", "duration": {"nominal_days": 3},
                             "modes": [{"id": "fast", "duration": {"nominal_days": 2}, "cost_usd": 5}]})
    Precedence(before="A", after="B", max_lag_days=4)
    Lever(id="L", name="l", kind="shorten", target="A", effect_days=1, cost_usd=1, prerequisites=["L0"], mode_of="g")
    Document(doc_id="D", kind="quote", sender="s", sent_day=0, text="x", version=2, supersedes="D0")
    Fact.model_validate({"id": "F", "value": 1, "role": "committed", "source": {"doc_id": "D", "start": 0, "end": 1,
                         "quote": "x"}, "verification": [{"level": "human", "verdict": "confirmed"}]})
