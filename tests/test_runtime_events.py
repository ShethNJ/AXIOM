"""G3-G6 runtime guarantees, on BOTH store backends: transactional outbox crash window, approval
revalidation before dispatch, duplicate / out-of-order events, tool-failure backoff, approval race, monitor."""
from __future__ import annotations

import shutil
import tempfile
from collections import Counter
from pathlib import Path

import pytest

import cpath.runtime.store as store_mod
from cpath.ir.compile import compile as compile_job
from cpath.runtime import monitor
from cpath.runtime.jobs import CrashForTest, action_log, mailbox, run_job
from cpath.runtime.outbox import MailboxTransport
from cpath.runtime.store import Store
from cpath.schemas import Event, Fact, SourceRef, Trigger

from tests.test_runtime import CHASED, approve, floats_stub, state  # noqa: F401  (fixture re-export)


@pytest.fixture(autouse=True, params=["jsonl", "sqlite"])
def backend(request, monkeypatch):
    monkeypatch.setattr(store_mod, "DEFAULT_BACKEND", request.param)
    monkeypatch.delenv(store_mod.BACKEND_ENV, raising=False)
    return request.param


@pytest.fixture
def tmp_path():
    d = Path(tempfile.mkdtemp(prefix="cpath-ev-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def program():
    return compile_job("Chase every submittal more than a week late")


def kinds(d):
    return [a["kind"] for a in action_log(d)]


def clean(d, n=7):
    msgs = mailbox(d)
    assert all(c == 1 for c in Counter(m["key"] for m in msgs).values()), "duplicate key in mailbox"
    assert len(msgs) == n, len(msgs)


def with_fact(state, value):  # noqa: F811
    """SUB-SWGR-SD's due date backed by a fact; changing the fact value is a change the plan depends on."""
    st = state.model_copy(deep=True)
    st.facts = [Fact(id="F-SD-DUE", value=value, role="required",
                     source=SourceRef(doc_id="D-LOG", start=0, end=4, quote="-12d"))]
    sd = next(s for s in st.submittals if s.id == "SUB-SWGR-SD")
    sd.fact_ids = ["F-SD-DUE"]
    return st


# --------------------------------------------------------------------------- G3 transactional outbox


def test_crash_between_provider_accept_and_local_ack(state, program, tmp_path):  # noqa: F811
    d0 = tmp_path / "base"
    h = run_job(state, program, [], d0, floats_fn=floats_stub).result["plan_hash"]
    run_job(state, program, [approve(1, h)], d0, floats_fn=floats_stub)
    deliver_step = next(a["step"] for a in action_log(d0) if a["kind"] == "send_delivered")

    d = tmp_path / "job"
    tr = MailboxTransport(Store(d).mailbox_path)
    with pytest.raises(CrashForTest):  # the provider accepted the message; the ack never committed
        run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub, transport=tr,
                crash_before_persist=deliver_step)
    assert len(mailbox(d)) == 1
    js = Store(d).load_state()
    row = next(iter(js.data["outbox"].values()))
    assert row["state"] == "dispatched"  # persisted BEFORE the provider call
    tr2 = MailboxTransport(Store(d).mailbox_path)
    r = run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub, transport=tr2).result
    assert tr2.refused == 1  # restart re-sent with the same key; the provider said "duplicate"
    js = Store(d).load_state()
    first = js.data["outbox"][row["msg"]["action_id"]]
    assert first["state"] == "acknowledged" and first["result"] == "already_delivered"
    assert r["contacts_made"] == 7 and r["status"] == "done"
    clean(d)
    st = Store(d)
    if st.backend == "sqlite":
        assert {x["state"] for x in st.outbox_rows()} == {"acknowledged"}
        phases = [a["phase"] for a in st.outbox_audit() if a["action_id"] == first["msg"]["action_id"]]
        assert phases == ["intent", "dispatched", "dispatched", "acknowledged"]


# --------------------------------------------------------------------------- G4 revalidation before dispatch


def test_state_change_before_dispatch_invalidates_approval(state, program, tmp_path):  # noqa: F811
    d = tmp_path / "job"
    s1, s2 = with_fact(state, -12), with_fact(state, -11)
    h1 = run_job(s1, program, [], d, floats_fn=floats_stub).result["plan_hash"]
    # the human approves h1, but the project data the plan depends on changed before anything was sent
    env = run_job(s2, program, [approve(1, h1)], d, floats_fn=floats_stub)
    r = env.result
    assert "revalidation_failed" in kinds(d)
    assert r["plan_hash"] != h1 and r["contacts_made"] == 0 and mailbox(d) == []
    assert [a["plan_hash"] for a in r["invalidated_approvals"]] == [h1]
    assert r["status"] == "waiting_approval" and env.needs_human
    # approving the re-validated plan sends
    r2 = run_job(s2, program, [approve(1, h1), approve(2, r["plan_hash"])], d, floats_fn=floats_stub).result
    assert r2["contacts_made"] == 7
    clean(d)


def test_state_change_mid_batch_obsoletes_intent_and_reconciles_sent(state, program, tmp_path):  # noqa: F811
    s1, s2 = with_fact(state, -12), with_fact(state, -11)
    d0 = tmp_path / "base"
    h1 = run_job(s1, program, [], d0, floats_fn=floats_stub).result["plan_hash"]
    run_job(s1, program, [approve(1, h1)], d0, floats_fn=floats_stub)
    log0 = action_log(d0)
    third_intent = [a["step"] for a in log0 if a["kind"] == "send_intent"][2]

    d = tmp_path / "job"
    run_job(s1, program, [], d, floats_fn=floats_stub)
    with pytest.raises(CrashForTest):  # 2 sent, the 3rd recorded as intent, then the process dies
        run_job(s1, program, [approve(1, h1)], d, floats_fn=floats_stub, crash_after_step=third_intent)
    env = run_job(s2, program, [approve(1, h1)], d, floats_fn=floats_stub)  # restarts on changed data
    r = env.result
    assert r["contacts_made"] == 2 and len(mailbox(d)) == 2
    assert len(r["obsolete_actions"]) == 1 and "does not cover the current plan" in r["obsolete_actions"][0]["reason"]
    assert {n["action_id"] for n in r["reconciliation"]} == {c["action_id"] for c in r["chased"] if c["sent"]}
    assert all("nothing is unsent" in n["proposal"] for n in r["reconciliation"])
    assert r["status"] == "waiting_approval" and len(r["awaiting_approval"]) == 5
    assert "send_cancelled" in kinds(d)
    # the obsolete intent was never sent; re-approval sends the rest exactly once
    r2 = run_job(s2, program, [approve(1, h1), approve(2, r["plan_hash"])], d, floats_fn=floats_stub).result
    assert r2["contacts_made"] == 7
    clean(d)


def test_dispatched_row_with_stale_approval_is_reconciled_with_the_provider(state, program, tmp_path):  # noqa: F811
    s1, s2 = with_fact(state, -12), with_fact(state, -11)
    d0 = tmp_path / "base"
    h1 = run_job(s1, program, [], d0, floats_fn=floats_stub).result["plan_hash"]
    run_job(s1, program, [approve(1, h1)], d0, floats_fn=floats_stub)
    deliver = [a["step"] for a in action_log(d0) if a["kind"] == "send_delivered"][0]
    d = tmp_path / "job"
    run_job(s1, program, [], d, floats_fn=floats_stub)
    with pytest.raises(CrashForTest):
        run_job(s1, program, [approve(1, h1)], d, floats_fn=floats_stub, crash_before_persist=deliver)
    r = run_job(s2, program, [approve(1, h1)], d, floats_fn=floats_stub).result
    assert "send_reconciled" in kinds(d)  # provider had it: acknowledged, never re-sent under a stale plan
    assert r["contacts_made"] == 1 and len(mailbox(d)) == 1 and len(r["reconciliation"]) >= 1


def test_dispatched_row_without_provider_status_query_needs_human(state, program, tmp_path):  # noqa: F811
    class NoLookup(MailboxTransport):
        lookup = None

    s1, s2 = with_fact(state, -12), with_fact(state, -11)
    d0 = tmp_path / "base"
    h1 = run_job(s1, program, [], d0, floats_fn=floats_stub).result["plan_hash"]
    run_job(s1, program, [approve(1, h1)], d0, floats_fn=floats_stub)
    deliver = [a["step"] for a in action_log(d0) if a["kind"] == "send_delivered"][0]
    d = tmp_path / "job"
    run_job(s1, program, [], d, floats_fn=floats_stub)
    with pytest.raises(CrashForTest):
        run_job(s1, program, [approve(1, h1)], d, floats_fn=floats_stub, crash_before_persist=deliver)
    env = run_job(s2, program, [approve(1, h1)], d, floats_fn=floats_stub,
                  transport=NoLookup(Store(d).mailbox_path))
    assert env.needs_human and "cannot tell whether" in env.reason
    assert len(env.result["uncertain_actions"]) == 1 and len(mailbox(d)) == 1


def test_plan_hash_covers_plan3_contents(state, program, tmp_path):  # noqa: F811
    """Program, facts (value + doc version) and belief_version all move the hash; identical inputs do not."""
    from cpath.runtime.approvals import plan_contents, plan_hash

    s1 = with_fact(state, -12)
    base = plan_hash(plan_contents(s1, program, [{"a": 1}], fact_ids=["F-SD-DUE"]))
    assert base == plan_hash(plan_contents(with_fact(state, -12), program, [{"a": 1}], fact_ids=["F-SD-DUE"]))
    assert base != plan_hash(plan_contents(with_fact(state, -11), program, [{"a": 1}], fact_ids=["F-SD-DUE"]))
    assert base != plan_hash(plan_contents(s1, program, [{"a": 2}], fact_ids=["F-SD-DUE"]))
    other = compile_job("Chase every submittal more than two weeks late")
    assert base != plan_hash(plan_contents(s1, other, [{"a": 1}], fact_ids=["F-SD-DUE"]))
    c = plan_contents(s1, program, [], fact_ids=["F-SD-DUE", "F-MISSING"])
    assert c["facts"][1]["doc_version"] == 1 and c["facts"][0] == {"id": "F-MISSING", "missing": True}
    assert c["belief_version"] == getattr(s1, "belief_version", 0)


# --------------------------------------------------------------------------- G5 events


def test_duplicate_event_is_ignored_and_logged(state, program, tmp_path):  # noqa: F811
    d = tmp_path / "job"
    mail = {"external_id": "msg-001@corvane", "document": {"doc_id": "E-BUS-1", "sender": "corvane.busway@example.test",
                                                           "text": "SUB-BUSWAY drawings Friday."}}
    evs = [Event(seq=1, day=0, kind="email_received", payload=mail),
           Event(seq=2, day=0, kind="email_received", payload=mail)]  # the same email delivered twice
    r = run_job(state, program, evs, d, floats_fn=floats_stub).result
    assert r["duplicates_ignored"] == [{"seq": 2, "kind": "email_received", "external_id": "msg-001@corvane",
                                        "first_seq": 1}]
    assert len(r["submittal_log"]["SUB-BUSWAY"]["messages"]) == 1
    assert "duplicate_event_ignored" in kinds(d)
    st = Store(d)
    assert [e.seq for e in st.events()] == [1, 2]  # both kept in the log (replay is faithful)
    if st.backend == "sqlite":
        assert st.duplicate_events() == {2: 1}


def test_out_of_order_event_replans_from_its_day_and_reconciles(state, program, tmp_path):  # noqa: F811
    d = tmp_path / "job"
    evs = [Event(seq=1, day=5, kind="day_advanced", payload={"day": 5})]
    h = run_job(state, program, evs, d, floats_fn=floats_stub).result["plan_hash"]
    evs.append(approve(2, h))
    r = run_job(state, program, evs, d, floats_fn=floats_stub).result
    assert r["contacts_made"] == 9  # GEN and BMS are overdue by day 5
    # a vendor reply dated day 2 arrives only now: earlier than day 5, already processed
    evs.append(Event(seq=3, day=2, kind="submittal_reply",
                     payload={"submittal_id": "SUB-SWGR-SD", "new_status": "submitted", "document": {"doc_id": "R-SD"}}))
    env = run_job(state, program, evs, d, floats_fn=floats_stub)
    r = env.result
    assert r["out_of_order"][0]["effective_day"] == 2 and r["out_of_order"][0]["processed_day"] == 5
    plan_steps = [a for a in action_log(d) if a["kind"] == "plan"]
    assert plan_steps[-1]["detail"]["replan_from_day"] == 2 and "out-of-order" in plan_steps[-1]["detail"]["why"]
    assert [n["action_id"] for n in r["reconciliation"]] == ["chase:SUB-SWGR-SD"]  # sent day 5 >= reply day 2
    assert r["submittal_log"]["SUB-SWGR-SD"]["status"] == "submitted"
    clean(d, 9)
    # time never moves backwards
    evs.append(Event(seq=4, day=1, kind="day_advanced", payload={"day": 1}))
    r = run_job(state, program, evs, d, floats_fn=floats_stub).result
    assert r["today"] == 5 and r["out_of_order"][-1]["action"].startswith("ignored")


def test_tool_failure_retries_with_exponential_backoff(state, program, tmp_path):  # noqa: F811
    d = tmp_path / "job"
    h = run_job(state, program, [], d, floats_fn=floats_stub).result["plan_hash"]
    slept = []
    tr = MailboxTransport(Store(d).mailbox_path, fail_on_calls={1, 2})
    r = run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub, transport=tr, sleep=slept.append).result
    assert slept == [0.05, 0.1]
    assert r["contacts_made"] == 7 and r["tool_failures"] == 2
    assert [x["outcome"].split(":")[0] for x in r["retries"]] == ["failed", "failed", "delivered"]
    fails = [a["detail"] for a in action_log(d) if a["kind"] == "send_failed"]
    assert [f["will_retry"] for f in fails] == [True, True] and fails[0]["next_backoff_s"] == 0.05
    clean(d)


def test_tool_failure_exhausted_needs_human(state, program, tmp_path):  # noqa: F811
    d = tmp_path / "job"
    h = run_job(state, program, [], d, floats_fn=floats_stub).result["plan_hash"]
    slept = []
    tr = MailboxTransport(Store(d).mailbox_path, fail_on_calls=set(range(1, 100)))
    env = run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub, transport=tr, sleep=slept.append)
    assert env.needs_human and "exponential backoff" in env.reason and env.result["contacts_made"] == 0
    assert slept[:2] == [0.05, 0.1] and len(slept) == 2 * 7  # bounded: 3 attempts per message per run
    assert sum(1 for e in Store(d).events() if e.kind == "tool_failed") == 21


# --------------------------------------------------------------------------- approval race


@pytest.mark.parametrize("order", ["stale_first", "current_first"])
def test_two_approvals_for_different_hashes(state, program, tmp_path, order):  # noqa: F811
    d = tmp_path / "job"
    h = run_job(state, program, [], d, floats_fn=floats_stub).result["plan_hash"]
    stale = "ab" * 32
    a, b = (approve(1, stale, "alice"), approve(2, h, "bob")) if order == "stale_first" else \
        (approve(1, h, "bob"), approve(2, stale, "alice"))
    r = run_job(state, program, [a, b], d, floats_fn=floats_stub).result
    assert r["contacts_made"] == 7 and all(c["approval"]["plan_hash"] == h for c in r["chased"])
    assert {c["approval"]["approved_by"] for c in r["chased"]} == {"bob"}
    assert [x["plan_hash"] for x in r["invalidated_approvals"]] == [stale]
    clean(d)


# --------------------------------------------------------------------------- G6 monitor


def test_monitor_metrics_and_operators_are_allowlisted():
    assert set(monitor.METRICS) == {"p_on_time", "float_days", "expected_days_late", "cost_to_target"}
    assert set(monitor.OPS) == {"<", "<=", ">", ">="}
    import ast
    import inspect

    calls = {n.func.id for n in ast.walk(ast.parse(inspect.getsource(monitor)))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not calls & {"eval", "exec", "compile", "__import__"}


def test_monitor_evaluates_on_the_demo_project():
    from cpath.project import DEMO_PROJECT, load_project

    s = load_project(DEMO_PROJECT)
    fl = monitor.evaluate(Trigger(metric="float_days", milestone="ENERGIZE-H2", op="<", threshold=0), s)
    assert fl["value"] == -7 and fl["fired"] is True and fl["analyzer"] == "diagnose"
    cost = monitor.evaluate(Trigger(metric="cost_to_target", milestone="ENERGIZE-H2", op=">", threshold=20000), s)
    assert cost["value"] == 13000 and cost["fired"] is False
    bad = monitor.evaluate(Trigger(metric="float_days", milestone="NOPE", op="<", threshold=0), s)
    assert bad["fired"] is None and "NOPE" in bad["error"]
    assert s.today == load_project(DEMO_PROJECT).today  # never mutates the caller's state
    later = monitor.state_on_day(s, 9)
    assert later.today == 9 and s.today != 9


def test_fired_trigger_replans_and_invalidates_pending_approvals(program, tmp_path):
    from cpath.project import DEMO_PROJECT, load_project

    s = load_project(DEMO_PROJECT)
    floats = {r: 0 for r in [x.gates_activity for x in s.submittals]}
    prog = program.model_copy(update={"constraints": list(program.constraints) + [
        Trigger(metric="float_days", milestone="ENERGIZE-H2", op="<", threshold=0)]})
    d = tmp_path / "job"
    h = run_job(s, prog, [], d, floats_fn=lambda _s: floats).result["plan_hash"]
    evs = [approve(1, h), Event(seq=2, day=s.today, kind="day_advanced", payload={"day": s.today})]
    # the approval and the day tick arrive together: the trigger fires before anything is sent
    r = run_job(s, prog, evs, d, floats_fn=lambda _s: floats).result
    assert r["monitor"][0]["evaluations"][0]["fired"] is True
    assert [x["plan_hash"] for x in r["invalidated_approvals"]] == [h] and r["contacts_made"] == 0
    assert "monitor" in [a for a in action_log(d) if a["kind"] == "plan"][-1]["detail"]["why"]


def test_quiet_trigger_keeps_the_approval(program, tmp_path):
    from cpath.project import DEMO_PROJECT, load_project

    s = load_project(DEMO_PROJECT)
    floats = {r: 0 for r in [x.gates_activity for x in s.submittals]}
    prog = program.model_copy(update={"constraints": list(program.constraints) + [
        Trigger(metric="float_days", milestone="ENERGIZE-H2", op="<", threshold=-30)]})
    d = tmp_path / "job"
    h = run_job(s, prog, [], d, floats_fn=lambda _s: floats).result["plan_hash"]
    evs = [Event(seq=1, day=s.today, kind="day_advanced", payload={"day": s.today}), approve(2, h)]
    r = run_job(s, prog, evs, d, floats_fn=lambda _s: floats).result
    assert r["monitor"][0]["evaluations"][0]["fired"] is False
    assert r["invalidated_approvals"] == [] and r["status"] == "done"


def test_trigger_that_cannot_be_evaluated_fails_closed(state, program, tmp_path):  # noqa: F811
    prog = program.model_copy(update={"constraints": list(program.constraints) + [
        Trigger(metric="p_on_time", milestone="NO-SUCH-MS", op="<", threshold=0.5)]})
    d = tmp_path / "job"
    h = run_job(state, prog, [], d, floats_fn=floats_stub).result["plan_hash"]
    r = run_job(state, prog, [approve(1, h), Event(seq=2, day=0, kind="day_advanced", payload={"day": 0})], d,
                floats_fn=floats_stub).result
    assert r["monitor"][0]["evaluations"][0]["fired"] is None
    assert r["contacts_made"] == 0 and r["invalidated_approvals"]


# --------------------------------------------------------------------------- replay


def test_replay_reproduces_the_action_log_even_after_crashes(state, program, tmp_path):  # noqa: F811
    from cpath.runtime.replay import replay_store

    d0 = tmp_path / "base"
    h = run_job(state, program, [], d0, floats_fn=floats_stub).result["plan_hash"]
    run_job(state, program, [approve(1, h)], d0, floats_fn=floats_stub)
    rep = replay_store(d0, state, floats_fn=floats_stub)
    assert rep["identical"] and rep["faithful"] and rep["mailbox_identical"] and rep["batches"] == [0, 1]

    deliver = [a["step"] for a in action_log(d0) if a["kind"] == "send_delivered"][2]
    d = tmp_path / "crashed"
    run_job(state, program, [], d, floats_fn=floats_stub)
    with pytest.raises(CrashForTest):
        run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub, crash_before_persist=deliver)
    with pytest.raises(CrashForTest):
        run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub, crash_after_step=deliver + 3)
    run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub)
    rep = replay_store(d, state, floats_fn=floats_stub)
    assert rep["faithful"] and not rep["identical"] and rep["mailbox_identical"], rep
    assert [x["type"] for x in rep["differences"]] == ["provider_outcome"]  # "already_delivered" vs "delivered"

    # a changed project is NOT reproduced: replay reports where it diverges
    rep = replay_store(d0, with_fact(state, 3), floats_fn=floats_stub)
    assert not rep["faithful"] and rep["n_unexplained"] >= 1
