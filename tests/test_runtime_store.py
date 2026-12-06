"""Store backends (G2): SQLite schema, transactions, duplicate external ids, backend selection, concurrency."""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

import cpath.runtime.store as store_mod
from cpath.ir.compile import compile as compile_job
from cpath.runtime.jobs import run_job
from cpath.runtime.sqlite_store import SqliteStore
from cpath.runtime.store import ConcurrentRunError, JsonlStore, Store
from cpath.schemas import Event

from tests.test_runtime import approve, floats_stub, state  # noqa: F401  (fixture re-export)


@pytest.fixture
def tmp_path():
    d = Path(tempfile.mkdtemp(prefix="cpath-st-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def program():
    return compile_job("Chase every submittal more than a week late")


def test_backend_selection(tmp_path, monkeypatch):
    monkeypatch.delenv(store_mod.BACKEND_ENV, raising=False)
    assert isinstance(Store(tmp_path / "a"), SqliteStore)  # default
    assert isinstance(Store(tmp_path / "b", backend="jsonl"), JsonlStore)
    monkeypatch.setenv(store_mod.BACKEND_ENV, "jsonl")
    assert isinstance(Store(tmp_path / "c"), JsonlStore)
    # an existing store is always reopened with its own backend
    assert isinstance(Store(tmp_path / "a"), SqliteStore)
    with pytest.raises(ValueError):
        Store(tmp_path / "d", backend="csv")


def test_sqlite_is_wal_and_tables_mirror_the_snapshot(state, program, tmp_path):  # noqa: F811
    d = tmp_path / "job"
    h = run_job(state, program, [], d, floats_fn=floats_stub).result["plan_hash"]
    run_job(state, program, [approve(1, h)], d, floats_fn=floats_stub)
    st = Store(d)
    assert st.backend == "sqlite"
    con = sqlite3.connect(st.path)
    try:
        assert con.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        con.close()
    assert {"jobs", "events", "documents", "claims", "plans", "actions", "approvals", "outbox", "tool_failures",
            "retries"} <= tables
    js = st.load_state()
    rows = st.outbox_rows()
    assert len(rows) == 7 and {r["state"] for r in rows} == {"acknowledged"}
    assert {r["action_id"] for r in rows} == set(js.data["outbox"])
    assert [(a["plan_hash"], a["status"]) for a in st.table("approvals")] == [(h, "active")]
    assert [p["hash"] for p in st.table("plans")] == [h]
    assert len(st.actions()) == len(st.table("actions"))
    audit = st.outbox_audit()
    assert [a["phase"] for a in audit].count("intent") == 7


def test_duplicate_external_id_is_recorded_once_as_original(tmp_path):
    st = SqliteStore(tmp_path)
    assert st.append_event(Event(seq=1, day=0, kind="email_received", payload={"external_id": "m-1"}))
    assert st.append_event(Event(seq=2, day=0, kind="email_received", payload={"external_id": "m-1"}))
    assert not st.append_event(Event(seq=2, day=0, kind="email_received", payload={}))  # same seq
    assert st.duplicate_events() == {2: 1}
    assert [e.seq for e in st.events()] == [1, 2]
    con = sqlite3.connect(st.path)
    try:  # the unique index forbids a second ORIGINAL with the same external id
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO events (seq, external_id, duplicate_of, day, kind, payload, recorded_at) "
                        "VALUES (3, 'm-1', NULL, 0, 'x', '{}', '')")
    finally:
        con.close()


@pytest.mark.parametrize("backend", ["sqlite", "jsonl"])
def test_concurrent_runner_cannot_overwrite(state, program, tmp_path, backend):  # noqa: F811
    d = tmp_path / "job"
    run_job(state, program, [], Store(d, backend=backend).dir, floats_fn=floats_stub)
    st = Store(d)
    js = st.load_state()
    stale = js.model_copy(deep=True)
    js.step += 1
    st.commit_step(js, "other_runner", {}, expect_step=js.step - 1)
    stale.step += 1
    with pytest.raises(ConcurrentRunError):
        st.commit_step(stale, "this_runner", {}, expect_step=stale.step - 1)
    assert Store(d).load_state().step == js.step


def test_meta_roundtrip_both_backends(tmp_path):
    for b in ("sqlite", "jsonl"):
        st = Store(tmp_path / b, backend=b)
        assert st.get_meta("project_path") is None
        st.set_meta("project_path", "demo/project_alpha/project.json")
        assert Store(tmp_path / b).get_meta("project_path") == "demo/project_alpha/project.json"
