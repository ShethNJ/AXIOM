"""Runtime tests: chase job (Kaya 1.1) + durability / idempotency / approvals (Kaya 1.3). Uses a stub floats_fn,
so it does not depend on the engine."""
from __future__ import annotations

import json
from collections import Counter

import pytest

from cpath.ir.compile import compile as compile_job
from cpath.runtime.jobs import CrashForTest, mailbox, action_log, run_job
from cpath.runtime.outbox import MailboxTransport
from cpath.runtime.store import Store
from cpath.schemas import Activity, Duration, Event, ProjectState, Submittal

FLOATS = {"SUB-SWGR-SD-REV": -7, "SUB-SWGR-CS-REV": -4, "SUB-XFMR-REV": 3, "SUB-BUSWAY-REV": 52,
          "SUB-TRAY-REV": 68, "SUB-LIGHT-REV": 73, "SUB-FA-REV": 71, "SUB-BMS-REV": 73, "SUB-GEN-REV": 36,
          "UPS-FAB": 30}

SUBS = [  # id, title, vendor, due_day, status, gates
    ("SUB-SWGR-SD", "480 V switchgear shop drawings", "Northbridge Switchgear", -12, "open", "SUB-SWGR-SD-REV"),
    ("SUB-SWGR-CS", "Breaker coordination study", "Northbridge Switchgear", -9, "open", "SUB-SWGR-CS-REV"),
    ("SUB-XFMR", "2.5 MVA pad-mount transformer", "Kestrel Transformers", -10, "open", "SUB-XFMR-REV"),
    ("SUB-UPS", "UPS product data", "Halden Power Systems", -30, "approved", "UPS-FAB"),
    ("SUB-BUSWAY", "Busway", "Corvane Busway", -15, "open", "SUB-BUSWAY-REV"),
    ("SUB-TRAY", "Cable tray", "Linfield Tray", -8, "open", "SUB-TRAY-REV"),
    ("SUB-LIGHT", "Lighting fixtures", "Brightmoor Lighting", -11, "open", "SUB-LIGHT-REV"),
    ("SUB-FA", "Fire alarm", "Sentra Life Safety", -20, "open", "SUB-FA-REV"),
    ("SUB-BMS", "BMS points list", "Axiom Controls", -4, "open", "SUB-BMS-REV"),
    ("SUB-GEN", "Standby generator", "Tarn Generators", -3, "open", "SUB-GEN-REV"),
]
CHASED = {"SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR", "SUB-BUSWAY", "SUB-TRAY", "SUB-LIGHT", "SUB-FA"}
AT_RISK = {"SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR"}


@pytest.fixture(autouse=True, params=["jsonl", "sqlite"])
def backend(request, monkeypatch):
    """Every runtime test runs against BOTH store backends (new stores use DEFAULT_BACKEND)."""
    import cpath.runtime.store as store_mod

    monkeypatch.setattr(store_mod, "DEFAULT_BACKEND", request.param)
    monkeypatch.delenv(store_mod.BACKEND_ENV, raising=False)
    return request.param


@pytest.fixture
def tmp_path():
    """Own temp dir (pytest's shared basetemp is not writable in some sandboxes); cleaned up afterwards."""
    import shutil
    import tempfile
    from pathlib import Path

    d = Path(tempfile.mkdtemp(prefix="cpath-rt-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def floats_stub(state):
    return dict(FLOATS)


@pytest.fixture
def state() -> ProjectState:
    acts = [Activity(id=a, name=f"Engineer review {a}", duration=Duration(nominal_days=5)) for a in FLOATS]
    subs = [Submittal(id=i, title=t, package=t, vendor=v,
                      vendor_email=v.lower().replace(" ", ".") + "@example.test", due_day=d, status=s,
                      gates_activity=g) for i, t, v, d, s, g in SUBS]
    return ProjectState(project_id="alpha", name="Project Alpha (synthetic)", day0_date="2026-12-07", today=0,
                        activities=acts, submittals=subs)


@pytest.fixture
def program():
    return compile_job("Chase every submittal more than a week late")


def approve(seq, h, who="pm@alpha.test", action_id="*"):
    return Event(seq=seq, day=0, kind="approval_given",
                 payload={"action_id": action_id, "plan_hash": h, "approved_by": who})


def first_plan_hash(state, program, tmp_path):
    env = run_job(state, program, [], tmp_path / "probe", floats_fn=floats_stub)
    return env.result["plan_hash"]


def assert_mailbox_clean(d, n=7):
    msgs = mailbox(d)
    keys = Counter(m["key"] for m in msgs)
    assert all(c == 1 for c in keys.values()), "duplicate idempotency key in mailbox"
    assert len(msgs) == n


# --------------------------------------------------------------------------- 1.1


def test_waits_for_approval_then_sends_all_seven(state, program, tmp_path, backend):
    d = tmp_path / "job"
    env = run_job(state, program, [], d, floats_fn=floats_stub)
    assert Store(d).backend == backend
    r = env.result
    assert {c["id"] for c in r["chased"]} == CHASED and len(r["chased"]) == 7
    assert {c["id"] for c in r["chased"] if c["at_risk"]} == AT_RISK and r["at_risk_count"] == 3
    skipped = {s["id"]: s["reason"] for s in r["skipped"]}
    assert skipped["SUB-BMS"] == "4 days late, not more than 7"
    assert skipped["SUB-GEN"] == "3 days late, not more than 7"
    assert "approved" in skipped["SUB-UPS"]
    # nothing is sent before approval
    assert r["contacts_made"] == 0 and not any(c["sent"] for c in r["chased"])
    assert mailbox(d) == []
    assert env.needs_human and r["status"] == "waiting_approval" and len(r["awaiting_approval"]) == 7
    sd = next(c for c in r["chased"] if c["id"] == "SUB-SWGR-SD")
    assert sd["float"] == -7 and "-7" in sd["reason"] and sd["days_late"] == 12
    bus = next(c for c in r["chased"] if c["id"] == "SUB-BUSWAY")
    assert bus["at_risk"] is False and "+52" in bus["reason"] and "cannot change the plan" in bus["reason"]
    assert r["recommendation"].startswith("4 of the 7 chases cannot change the plan")
    draft = next(x for x in r["drafts"] if x["action_id"] == "chase:SUB-SWGR-SD")
    assert "12 days late" in draft["body"] and "480 V switchgear shop drawings" in draft["body"]

    # approval with the current plan hash -> all 7 sent, exactly once
    env2 = run_job(state, program, [approve(1, r["plan_hash"])], d, floats_fn=floats_stub)
    r2 = env2.result
    assert r2["status"] == "done" and not env2.needs_human
    assert r2["contacts_made"] == 7 and all(c["sent"] for c in r2["chased"])
    assert_mailbox_clean(d)
    assert all(v.passed for v in env2.checks), env2.checks
    assert {v.check for v in env2.checks} == {"contact_policy", "approval_required"}

    # running again (e.g. a restart after done) sends nothing new
    run_job(state, program, [approve(1, r["plan_hash"])], d, floats_fn=floats_stub)
    assert_mailbox_clean(d)

    # vendor reply -> log updated, nothing re-sent, plan hash unchanged (sent drafts are frozen)
    reply = Event(seq=2, day=2, kind="submittal_reply",
                  payload={"submittal_id": "SUB-SWGR-SD", "new_status": "submitted",
                           "document": {"doc_id": "E-SD-REPLY", "text": "Shop drawings attached."}})
    env3 = run_job(state, program, [approve(1, r["plan_hash"]), reply], d, floats_fn=floats_stub)
    r3 = env3.result
    assert r3["submittal_log"]["SUB-SWGR-SD"]["status"] == "submitted"
    assert next(c for c in r3["chased"] if c["id"] == "SUB-SWGR-SD")["log_status"] == "submitted"
    assert r3["plan_hash"] == r2["plan_hash"] and r3["invalidated_approvals"] == []
    assert_mailbox_clean(d)
    # every step logged; event log persisted
    kinds = [a["kind"] for a in action_log(d)]
    assert kinds.count("send_delivered") == 7 and kinds.count("send_intent") == 7 and "restart" in kinds
    assert [e.seq for e in Store(d).events()] == [1, 2]


def test_stale_approval_is_not_executed(state, program, tmp_path):
    d = tmp_path / "job"
    h0 = first_plan_hash(state, program, tmp_path)
    email = Event(seq=2, day=0, kind="email_received",
                  payload={"document": {"doc_id": "E-BUSWAY-07", "sender": "corvane.busway@example.test",
                                        "sent_day": 0, "subject": "SUB-BUSWAY",
                                        "text": "We will issue the SUB-BUSWAY drawings by Friday."}})
    env = run_job(state, program, [approve(1, h0), email], d, floats_fn=floats_stub)
    r = env.result
    assert r["plan_hash"] != h0
    assert r["contacts_made"] == 0 and mailbox(d) == []
    assert [(a["action_id"], a["plan_hash"]) for a in r["invalidated_approvals"]] == [("*", h0)]
    assert "plan changed" in r["invalidated_approvals"][0]["reason"]
    assert r["status"] == "waiting_approval"
    bus = next(x for x in r["drafts"] if x["action_id"] == "chase:SUB-BUSWAY")
    assert "E-BUSWAY-07" in bus["body"]
    # an approval for the new plan executes
    env2 = run_job(state, program, [approve(1, h0), email, approve(3, r["plan_hash"])], d, floats_fn=floats_stub)
    assert env2.result["contacts_made"] == 7 and env2.result["status"] == "done"
    assert len(env2.result["invalidated_approvals"]) == 1
    assert_mailbox_clean(d)
    assert all(v.passed for v in env2.checks)


def test_approval_for_wrong_hash_never_sends(state, program, tmp_path):
    d = tmp_path / "job"
    env = run_job(state, program, [approve(1, "0" * 64)], d, floats_fn=floats_stub)
    assert env.result["contacts_made"] == 0 and mailbox(d) == []
    assert len(env.result["invalidated_approvals"]) == 1


def test_reply_before_send_drops_chase(state, program, tmp_path):
    d = tmp_path / "job"
    reply = Event(seq=1, day=0, kind="submittal_reply",
                  payload={"submittal_id": "SUB-FA", "new_status": "submitted", "document": {"doc_id": "E-FA"}})
    r = run_job(state, program, [reply], d, floats_fn=floats_stub).result
    assert len(r["chased"]) == 6 and "SUB-FA" not in {c["id"] for c in r["chased"]}
    env = run_job(state, program, [reply, approve(2, r["plan_hash"])], d, floats_fn=floats_stub)
    assert env.result["contacts_made"] == 6
    assert_mailbox_clean(d, 6)
    assert all(v.passed for v in env.checks)


def test_day_advanced_adds_new_chase_needing_new_approval(state, program, tmp_path):
    d = tmp_path / "job"
    h0 = first_plan_hash(state, program, tmp_path)
    ev = [approve(1, h0)]
    r = run_job(state, program, ev, d, floats_fn=floats_stub).result
    assert r["contacts_made"] == 7
    ev.append(Event(seq=2, day=5, kind="day_advanced", payload={"day": 5}))  # GEN now 8 days late, BMS 9
    r2 = run_job(state, program, ev, d, floats_fn=floats_stub).result
    assert {c["id"] for c in r2["chased"]} == CHASED | {"SUB-GEN", "SUB-BMS"}
    assert r2["contacts_made"] == 7 and r2["status"] == "waiting_approval"
    assert set(r2["awaiting_approval"]) == {"chase:SUB-GEN", "chase:SUB-BMS"}
    ev.append(approve(3, r2["plan_hash"]))
    r3 = run_job(state, program, ev, d, floats_fn=floats_stub).result
    assert r3["contacts_made"] == 9
    assert_mailbox_clean(d, 9)


# --------------------------------------------------------------------------- 1.3 kill at every step


def _strip(result):
    return json.loads(json.dumps(result, sort_keys=True))


def test_kill_at_every_step_then_restart(state, program, tmp_path, monkeypatch):
    import cpath.runtime.store as store_mod

    monkeypatch.setattr(store_mod, "FSYNC", False)  # kills here are exceptions, not power loss: skip fsync for speed
    h0 = first_plan_hash(state, program, tmp_path)
    events = [approve(1, h0)]
    base_dir = tmp_path / "base"
    base = run_job(state, program, events, base_dir, floats_fn=floats_stub).result
    total = Store(base_dir).load_state().step
    assert total >= 3 + 1 + 14  # init, risk, plan, 1 event, 7 x (intent + delivered)
    for mode in ("after", "before"):
        for k in range(1, total + 1):
            d = tmp_path / f"{mode}-{k}"
            kw = {"crash_after_step": k} if mode == "after" else {"crash_before_persist": k}
            with pytest.raises(CrashForTest):
                run_job(state, program, events, d, floats_fn=floats_stub, **kw)
            r = run_job(state, program, events, d, floats_fn=floats_stub).result  # restart
            assert _strip(r) == _strip(base), f"{mode} step {k}: result differs after restart"
            assert_mailbox_clean(d)
            assert Store(d).load_state().step == total


def test_double_crash_then_restart(state, program, tmp_path):
    h0 = first_plan_hash(state, program, tmp_path)
    events = [approve(1, h0)]
    d = tmp_path / "job"
    with pytest.raises(CrashForTest):
        run_job(state, program, events, d, floats_fn=floats_stub, crash_after_step=6)
    with pytest.raises(CrashForTest):
        run_job(state, program, events, d, floats_fn=floats_stub, crash_before_persist=11)
    r = run_job(state, program, events, d, floats_fn=floats_stub).result
    assert r["contacts_made"] == 7
    assert_mailbox_clean(d)


# --------------------------------------------------------------------------- tool failure


def test_transport_failure_is_retried_without_duplicates(state, program, tmp_path):
    h0 = first_plan_hash(state, program, tmp_path)
    d = tmp_path / "job"
    tr = MailboxTransport(Store(d).mailbox_path, fail_on_calls={3})
    env = run_job(state, program, [approve(1, h0)], d, floats_fn=floats_stub, transport=tr)
    r = env.result
    assert r["tool_failures"] == 1 and r["contacts_made"] == 7 and r["status"] == "done"
    assert_mailbox_clean(d)
    assert tr.refused == 0  # the job itself never tried a duplicate
    assert any(e.kind == "tool_failed" for e in Store(d).events())
    assert "send_failed" in [a["kind"] for a in action_log(d)]


def test_persistent_failure_waits_then_recovers(state, program, tmp_path):
    h0 = first_plan_hash(state, program, tmp_path)
    d = tmp_path / "job"
    tr = MailboxTransport(Store(d).mailbox_path, fail_on_calls=set(range(1, 100)))
    env = run_job(state, program, [approve(1, h0)], d, floats_fn=floats_stub, transport=tr)
    assert env.result["status"] == "waiting_event" and env.result["contacts_made"] == 0 and env.needs_human
    env2 = run_job(state, program, [approve(1, h0)], d, floats_fn=floats_stub)  # mail server is back
    assert env2.result["contacts_made"] == 7 and env2.result["status"] == "done"
    assert_mailbox_clean(d)


def test_mailbox_refuses_duplicate_key(tmp_path):
    from cpath.schemas import OutboxMessage

    tr = MailboxTransport(tmp_path / "mb.jsonl")
    m = OutboxMessage(key="k1", job_id="j", action_id="a", to="x@example.test", subject="s", body="b")
    assert tr.deliver(m) == "delivered"
    assert tr.deliver(m) == "already_delivered"
    assert len(tr.messages()) == 1


def test_floats_unavailable_is_reported_not_guessed(state, program, tmp_path):
    def broken(_):
        raise LookupError("analyzer 'diagnose' is not registered")

    r = run_job(state, program, [], tmp_path / "j", floats_fn=broken).result
    assert r["floats_error"] and all(c["at_risk"] is None for c in r["chased"])
    assert len(r["chased"]) == 7
