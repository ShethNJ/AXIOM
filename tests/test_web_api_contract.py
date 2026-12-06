"""API contract v1 (orchestration/UI_BRIEF.md) as the web UI relies on it. Owner: wUI-test (independent of wG).

FastAPI TestClient against cpath.api.create_app. Every job store lives in a temp CPATH_JOBS_DIR; the one-time
login token is generated here and never printed. Every v1 endpoint is implemented (w/runtime fb13d8c and later:
approve RECORDS, POST /api/jobs/{id}/advance dispatches), so nothing is xfail as "pending wG contract v1".
"""
from __future__ import annotations

import secrets
import shutil
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cpath import api

ROOT = Path(__file__).resolve().parents[1]
CHASE = "Chase every submittal more than a week late"
COOKIE = "cp_human_session"


@pytest.fixture
def jobs_env(monkeypatch):
    tdir = Path(tempfile.mkdtemp(prefix="cpath-webapi-"))
    monkeypatch.setenv("CPATH_JOBS_DIR", str(tdir / "jobs"))
    monkeypatch.setenv("CPATH_HUMAN_TOKEN_FILE", str(tdir / "human_token"))
    yield tdir
    shutil.rmtree(tdir, ignore_errors=True)


@pytest.fixture
def live(jobs_env):
    tok = secrets.token_urlsafe(24)
    yield TestClient(api.create_app(mode="live", login_token=tok, serve_ui=False)), tok


@pytest.fixture
def replay(jobs_env):
    tok = secrets.token_urlsafe(24)
    yield TestClient(api.create_app(mode="replay", login_token=tok, serve_ui=False)), tok


def _chase_job(c: TestClient, job_id: str | None = None) -> tuple[str, str]:
    body = {"text": CHASE} | ({"job_id": job_id} if job_id else {})
    r = c.post("/api/jobs", json=body)
    assert r.status_code == 200, r.text
    jid = r.json()["job_id"]
    assert jid
    d = c.get(f"/api/jobs/{jid}").json()
    assert d["status"] == "waiting_approval" and d["pending_approval"], d
    return jid, d["pending_approval"]["plan_hash"]


def _login(c: TestClient, tok: str) -> str:
    r = c.post("/api/session", json={"token": tok})
    assert r.status_code == 200, r.text
    return r.json()["csrf"]


def _scene_email(c: TestClient) -> dict:
    s = c.get("/api/evidence/samples").json()["samples"]
    doc = next(x["document"] for x in s if x["applies_to_project"] and x["document"])
    return {"kind": "email_received", "payload": {"document": doc}}


# --------------------------------------------------------------------------- meta + read endpoints


def test_meta_shape(live):
    c, tok = live
    m = c.get("/api/meta").json()
    for k, t in {"mode": str, "commit": str, "schema_version": int, "project_id": str, "project_name": str,
                 "today": int, "day0_date": str}.items():
        assert isinstance(m.get(k), t), (k, m)
    assert m["mode"] == "live" and m["api_version"] == "v1" and m["commit"] not in ("", "unknown")
    assert "recorded_at" in m and m["recorded_at"] is None  # live answers are never labelled as recorded
    assert m["human_login_available"] is True
    assert m["login_token_consumed"] is False
    _login(c, tok)
    after = c.get("/api/meta").json()
    # v1 semantics (fb13d8c): the server still offers human login; the one-time token has been used
    assert after["login_token_consumed"] is True and after["human_login_available"] is True


def test_meta_in_replay_mode_says_replay(replay):
    c, _ = replay
    assert c.get("/api/meta").json()["mode"] == "replay"


def test_project_schedule_card_and_envelopes(live):
    c, _ = live
    p = c.get("/api/project").json()
    assert {"activities", "precedences", "milestones", "levers", "facts", "documents", "questions"} <= set(p)
    s = c.get("/api/schedule").json()
    ms = s["milestones"][0]
    assert {"required_day", "earliest_day", "slip_days", "binding_chain"} <= set(ms)
    assert ms["binding_chain"] and all(e.get("sources") is not None for e in ms["binding_chain"])
    rows = s["schedule"]
    assert rows and {"activity_id", "es", "ef", "ls", "lf", "total_float"} <= set(rows[0])
    card = c.get("/api/card").json()
    assert set(card) >= {"diagnose", "recover", "risk", "ask", "verify", "evidence"}
    for name, env in card.items():
        assert env["analyzer"] == name and "result" in env and "needs_human" in env
    # the schedule is the diagnose envelope of the same baseline
    assert card["diagnose"]["result"]["milestones"][0]["earliest_day"] == ms["earliest_day"]
    assert c.get("/api/envelopes/risk").json()["analyzer"] == "risk"
    assert c.get("/api/envelopes/no-such-analyzer").status_code == 404
    assert c.get("/api/project", params={"project_path": "../../x.json"}).status_code in (400, 404)


def test_quotes_in_the_binding_chain_are_real_document_spans(live):
    """Evidence Explorer highlights quoted spans by offset: the API's quote must equal the document slice."""
    c, _ = live
    docs = {d["doc_id"]: d["text"] for d in c.get("/api/project").json()["documents"]}
    chain = c.get("/api/schedule").json()["milestones"][0]["binding_chain"]
    srcs = [s for e in chain for s in e["sources"]]
    assert srcs
    for s in srcs:
        assert docs[s["doc_id"]][s["start"]:s["end"]] == s["quote"], s


# --------------------------------------------------------------------------- judge mode: recompute writes nothing

DATA_DIRS = ["demo", "results", "examples", "tests/fixtures", "out", "var", "web/public"]


def _snapshot(extra: Path) -> dict[str, tuple[int, int]]:
    snap = {}
    for d in [ROOT / x for x in DATA_DIRS] + [extra]:
        for p in d.rglob("*") if d.exists() else []:
            rel = p.as_posix()
            if "__pycache__" in rel or "/var/pytest" in rel or not p.is_file():
                continue
            st = p.stat()
            snap[rel] = (st.st_mtime_ns, st.st_size)
    return snap


def test_recompute_never_writes_files_and_returns_a_diff(live, jobs_env):
    c, _ = live
    baseline = c.get("/api/card").json()
    p = c.get("/api/project").json()
    lever = p["levers"][0]["id"]
    sample = c.get("/api/evidence/samples").json()["samples"][0]["document"]
    bodies = [
        {"deadline_day": p["milestones"][0]["required_day"] + 5},
        {"target": 0.8},
        {"levers_off": [lever]},
        {"lever_prices": {lever: 1.0}},
        {"delay_cost": {"usd_per_day": 1.0}},
        {"documents": [sample]},
    ]
    before = _snapshot(jobs_env)
    for b in bodies:
        r = c.post("/api/recompute", json=b)
        assert r.status_code == 200, (b, r.text)
        out = r.json()
        assert {"diff", "applied", "overrides"} <= set(out) and out["applied"], (b, out.get("applied"))
        assert all({"n_changed", "changed", "truncated"} <= set(v) for v in out["diff"].values())
    assert _snapshot(jobs_env) == before, "POST /api/recompute wrote or touched a file"
    # the deadline move changes the decision and the diff says so
    moved = c.post("/api/recompute", json=bodies[0]).json()
    assert moved["diff"]["diagnose"]["n_changed"] > 0
    # baseline untouched (deep copy)
    assert c.get("/api/card").json()["diagnose"]["result"] == baseline["diagnose"]["result"]


def test_recompute_rejects_unknown_lever_and_milestone(live):
    c, _ = live
    assert c.post("/api/recompute", json={"levers_off": ["L-NOPE"]}).status_code == 422
    assert c.post("/api/recompute", json={"milestone": "NOPE", "deadline_day": 90}).status_code == 422
    assert c.post("/api/recompute", json={"target": 1.5}).status_code == 422


def test_evidence_samples_and_preview_write_nothing(live, jobs_env):
    c, _ = live
    s = c.get("/api/evidence/samples").json()
    assert s["samples"] and "synthetic" in s["label"].lower()
    assert all("SYNTHETIC" in x["label"].upper() or x["label"] == "unavailable" for x in s["samples"])
    before = _snapshot(jobs_env)
    r = c.post("/api/evidence/preview", json={"document": s["samples"][0]["document"]})
    assert r.status_code == 200, r.text
    assert {"claims", "conflicts", "ambiguous", "changed_analyzers", "diff"} <= set(r.json())
    assert _snapshot(jobs_env) == before


# --------------------------------------------------------------------------- compile + jobs


def test_compile_does_not_execute(live):
    c, _ = live
    ok = c.post("/api/compile", json={"text": CHASE}).json()
    assert ok["ok"] is True and ok["program"]["objective"] == "chase" and ok["needs_human"] is False
    nh = c.post("/api/compile", json={"text": "Paint the fence green"}).json()
    assert nh["ok"] is False and nh["needs_human"] is True and nh["reason"]
    assert c.get("/api/jobs").json() == []  # compiling ran nothing


def test_job_lifecycle_read_endpoints(live):
    c, _ = live
    jid, h = _chase_job(c)
    lst = c.get("/api/jobs").json()
    row = next(j for j in lst if j["job_id"] == jid)
    assert row["objective"] == "chase" and row["status"] == "waiting_approval" and row["text"] == CHASE
    d = c.get(f"/api/jobs/{jid}").json()
    assert d["program"]["objective"] == "chase" and d["steps"] and len(h) == 64
    assert d["pending_approval"]["actions"]
    ev = c.get(f"/api/jobs/{jid}/events").json()["events"]
    assert [e["seq"] for e in ev] == sorted(e["seq"] for e in ev)
    assert c.get(f"/api/jobs/{jid}/actions").json()["actions"]
    ob = c.get(f"/api/jobs/{jid}/outbox").json()
    assert ob["mailbox"] == []  # nothing is sent before a human approves
    assert c.get("/api/jobs/no-such-job").status_code == 404


# --------------------------------------------------------------------------- the approval boundary


def test_session_login_is_one_time_and_sets_an_httponly_strict_cookie(live):
    c, tok = live
    assert c.post("/api/session", json={"token": "wrong"}).status_code == 401
    r = c.post("/api/session", json={"token": tok})
    assert r.status_code == 200
    sc = r.headers.get("set-cookie", "")
    assert sc.startswith(f"{COOKIE}=") and "httponly" in sc.lower() and "samesite=strict" in sc.lower()
    body = r.json()
    assert body["authenticated"] is True and body["csrf"] and body["csrf"] == body["csrf_token"]
    assert c.get("/api/session").json()["authenticated"] is True
    assert not c.get("/api/session").json().get("csrf")  # CSRF is returned once, at login only
    c2 = TestClient(c.app)
    assert c2.post("/api/session", json={"token": tok}).status_code == 401  # used once


def _mailbox(c: TestClient, jid: str) -> list:
    return c.get(f"/api/jobs/{jid}/outbox").json()["mailbox"]


def test_approve_boundary_401_403_409_then_staged_web_approval(live):
    c, tok = live
    jid, h = _chase_job(c)
    url = f"/api/jobs/{jid}/approve"
    good = {"plan_hash_prefix": h[:8]}
    # no session cookie -> 401 (even with a CSRF header and the right prefix)
    assert c.post(url, json=good, headers={"X-CSRF": "x"}).status_code == 401
    csrf = _login(c, tok)
    # session but no / wrong CSRF -> 403
    assert c.post(url, json=good).status_code == 403
    assert c.post(url, json=good, headers={"X-CSRF": csrf + "x"}).status_code == 403
    hdr = {"X-CSRF": csrf}
    # wrong, short or missing prefix -> 409 with the current hash to retype
    wrong = "0" * 8 if not h.startswith("0" * 8) else "f" * 8
    for bad in ({"plan_hash_prefix": wrong}, {"plan_hash_prefix": h[:7]}, {}):
        r = c.post(url, json=bad, headers=hdr)
        assert r.status_code == 409, (bad, r.status_code, r.text)
        assert r.json()["detail"]["current_plan_hash"] == h
    assert _mailbox(c, jid) == []  # nothing sent by refused attempts
    r = c.post(url, json=good, headers=hdr)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["approved"] is True and out["channel"] == "web" and out["simulated_human"] is False
    assert out["plan_hash"] == h and out["dispatch"] == "pending"
    # approve RECORDS only: nothing is sent until the dispatch step
    assert _mailbox(c, jid) == []
    d = c.get(f"/api/jobs/{jid}").json()
    assert d["dispatch"] == "pending" and d["approved_awaiting_dispatch"]
    assert c.post(url, json=good, headers=hdr).status_code == 409  # already approved, awaiting dispatch


def test_advance_is_a_human_step_and_dispatches_once(live):
    c, tok = live
    jid, h = _chase_job(c)
    n_actions = len(c.get(f"/api/jobs/{jid}").json()["pending_approval"]["actions"])
    adv = f"/api/jobs/{jid}/advance"
    assert c.post(adv, json={}).status_code == 401  # no session
    csrf = _login(c, tok)
    assert c.post(adv, json={}).status_code == 403  # no CSRF
    assert c.post(adv, json={}, headers={"X-CSRF": "nope"}).status_code == 403
    hdr = {"X-CSRF": csrf}
    # advancing with nothing approved sends nothing
    out = c.post(adv, json={}, headers=hdr).json()
    assert out["dispatched"] == 0 and out["awaiting_approval"] is True and _mailbox(c, jid) == []
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers=hdr).status_code == 200
    out = c.post(adv, json={"plan_hash_prefix": h[:8]}, headers=hdr).json()
    assert out["plan_matches_expected"] is True
    assert out["dispatched"] == n_actions and out["duplicate_messages"] == 0 and out["status"] == "done", out
    assert [a["plan_hash"] for a in out["approvals_consumed"]] == [h]
    assert len(_mailbox(c, jid)) == n_actions
    # advancing again is idempotent: no second delivery
    again = c.post(adv, json={}, headers=hdr).json()
    assert again["dispatched"] == 0 and len(_mailbox(c, jid)) == n_actions
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers=hdr).status_code == 409
    # logout ends the session for both human steps
    assert c.delete("/api/session").json()["authenticated"] is False
    assert c.post(adv, json={}, headers=hdr).status_code == 401
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers=hdr).status_code == 401


def test_logout_cookie_deletion_keeps_the_flags(live):
    c, tok = live
    _login(c, tok)
    sc = c.delete("/api/session").headers.get("set-cookie", "").lower()
    assert sc.startswith(f"{COOKIE}=") and "max-age=0" in sc
    assert "httponly" in sc and "samesite=strict" in sc


def test_replay_mode_cannot_approve_or_dispatch(replay):
    c, tok = replay
    # the job store is shared on disk; create the job through a live app on the same CPATH_JOBS_DIR
    lc = TestClient(api.create_app(mode="live", serve_ui=False))
    jid, h = _chase_job(lc)
    csrf = _login(c, tok)
    r = c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf})
    assert r.status_code == 403
    assert c.post(f"/api/jobs/{jid}/advance", json={}, headers={"X-CSRF": csrf}).status_code == 403
    assert lc.get(f"/api/jobs/{jid}").json()["status"] == "waiting_approval"
    assert _mailbox(lc, jid) == []


def test_events_api_refuses_an_approval_event(live):
    c, _ = live
    jid, h = _chase_job(c)
    r = c.post(f"/api/jobs/{jid}/events",
               json={"kind": "approval_given", "payload": {"action_id": "*", "plan_hash": h, "approved_by": "x"}})
    assert 400 <= r.status_code < 500
    assert c.get(f"/api/jobs/{jid}").json()["status"] == "waiting_approval"
    assert _mailbox(c, jid) == []


def test_cors_allows_only_the_vite_dev_origin(live):
    c, _ = live
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "X-CSRF"}
    assert c.options("/api/jobs/x/approve", headers={"Origin": "http://evil.example", **pre}).status_code == 400
    ok = c.options("/api/jobs/x/approve", headers={"Origin": "http://127.0.0.1:5173", **pre})
    assert ok.status_code == 200
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    r = c.get("/api/meta", headers={"Origin": "http://evil.example"})
    assert r.headers.get("access-control-allow-origin") is None


def test_secrets_never_echoed_except_in_set_cookie(live, jobs_env):
    """Login token, session id and the CLI human token appear in no body and no header but Set-Cookie (HttpOnly)."""
    c, tok = live
    from cpath.runtime import human

    human_tok = human.ensure_token()  # the X-Human-Token secret in the temp token file
    seen = []

    def rec(r):
        seen.append(r)
        return r

    rec(c.post("/api/session", json={"token": "bad"}))
    login = rec(c.post("/api/session", json={"token": tok}))
    sid = c.cookies.get(COOKIE)
    csrf = login.json()["csrf"]
    assert sid and csrf and sid != tok
    jid, h = _chase_job(c)
    for path in ["/api/meta", "/api/session", "/api/jobs", f"/api/jobs/{jid}", f"/api/jobs/{jid}/events",
                 f"/api/jobs/{jid}/actions", f"/api/jobs/{jid}/outbox", "/api/benchmarks", "/api/limitations",
                 "/api/openapi.json"]:
        rec(c.get(path))
    rec(c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": "zzzzzzzz"}, headers={"X-CSRF": csrf}))
    rec(c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf}))
    rec(c.get(f"/api/jobs/{jid}"))
    rec(c.post(f"/api/jobs/{jid}/advance", json={}, headers={"X-CSRF": csrf}))
    rec(c.get(f"/api/jobs/{jid}/events"))
    rec(c.get(f"/api/jobs/{jid}/outbox"))
    rec(c.post(f"/api/jobs/{jid}/restart", json={}))
    rec(c.post("/api/session", json={"token": tok}))
    rec(c.delete("/api/session"))
    for r in seen:
        for secret, name in ((tok, "login token"), (sid, "session id"), (human_tok, "human token")):
            assert secret not in r.text, f"{name} echoed in the body of {r.request.method} {r.request.url}"
            for k, v in r.headers.items():
                if k.lower() == "set-cookie" and name == "session id":
                    if secret in v:
                        assert "httponly" in v.lower() and "samesite=strict" in v.lower(), v
                    continue
                assert secret not in v, f"{name} in header {k} of {r.request.url}"
        assert csrf not in r.text or r is login, f"CSRF re-sent by {r.request.method} {r.request.url}"
    # the approval signature is masked in the event log
    sigs = [e["payload"].get("sig") for e in c.get(f"/api/jobs/{jid}/events").json()["events"]
            if e["kind"] == "approval_given"]
    assert sigs and all(s == "(signed)" for s in sigs)


# --------------------------------------------------------------------------- events, replan, restart


def test_evidence_before_approval_replans_and_the_old_prefix_is_refused(live):
    c, tok = live
    jid, h = _chase_job(c)
    r = c.post(f"/api/jobs/{jid}/events", json=_scene_email(c))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["replanned"] is True and out["plan_hash_before"] == h and out["plan_hash_after"] != h
    csrf = _login(c, tok)
    r = c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf})
    assert r.status_code == 409 and r.json()["detail"]["current_plan_hash"] == out["plan_hash_after"]


def test_evidence_after_approval_invalidates_it_before_dispatch_then_reapproval_sends_once(live):
    """Journey step 6 (D1 fix): approve -> evidence -> advance sends nothing and the old approval is invalidated
    -> re-approve the NEW prefix (old prefix 409) -> advance sends every action once -> restart: no duplicate."""
    c, tok = live
    jid, h = _chase_job(c)
    hdr = {"X-CSRF": _login(c, tok)}
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers=hdr).status_code == 200
    ev = c.post(f"/api/jobs/{jid}/events", json=_scene_email(c)).json()
    assert ev["replanned"] is True and ev["plan_hash_after"] != h
    assert [a["plan_hash"] for a in ev["invalidated_approvals"]] == [h]
    h2 = ev["plan_hash_after"]
    out = c.post(f"/api/jobs/{jid}/advance", json={"plan_hash_prefix": h[:8]}, headers=hdr).json()
    assert out["dispatched"] == 0 and out["awaiting_approval"] is True and out["plan_matches_expected"] is False
    assert _mailbox(c, jid) == []
    d = c.get(f"/api/jobs/{jid}").json()
    inv = d["invalidated_approvals"]
    assert [a["plan_hash"] for a in inv] == [h] and inv[0]["reason"] and inv[0]["channel"] == "web"
    assert d["pending_approval"]["plan_hash"] == h2 and not d["approved_awaiting_dispatch"]
    # the old prefix can no longer approve; the new one can
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers=hdr).status_code == 409
    n_actions = len(d["pending_approval"]["actions"])
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h2[:8]}, headers=hdr).status_code == 200
    out = c.post(f"/api/jobs/{jid}/advance", json={}, headers=hdr).json()
    assert out["dispatched"] == n_actions and out["duplicate_messages"] == 0 and out["status"] == "done", out
    mb = _mailbox(c, jid)
    assert len(mb) == n_actions and len({m["key"] for m in mb}) == len(mb)
    # and a kill-and-restart of this job delivers nothing twice
    rs = c.post(f"/api/jobs/{jid}/restart", json={}).json()
    assert rs["duplicate_messages"] == 0 and rs["faithful"] is True and rs["mailbox_messages"] == n_actions, rs


def test_restart_after_dispatch_has_no_duplicate_delivery(live):
    c, tok = live
    jid, h = _chase_job(c)
    hdr = {"X-CSRF": _login(c, tok)}
    assert c.post(f"/api/jobs/{jid}/approve", json={"plan_hash_prefix": h[:8]}, headers=hdr).status_code == 200
    assert c.post(f"/api/jobs/{jid}/advance", json={}, headers=hdr).json()["dispatched"] > 0
    sent = len(_mailbox(c, jid))
    for mode in ("after", "before"):
        r = c.post(f"/api/jobs/{jid}/restart", json={"mode": mode})
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["killed"] is True and out["duplicate_messages"] == 0 and out["faithful"] is True, out
        assert out["mailbox_messages"] == sent
    # the simulation runs on a scratch copy: the real job's outbox is unchanged
    assert len(_mailbox(c, jid)) == sent
    assert c.post(f"/api/jobs/{jid}/restart", json={"mode": "sideways"}).status_code == 422


# --------------------------------------------------------------------------- records


def test_benchmarks_and_limitations_are_records(live):
    c, _ = live
    b = c.get("/api/benchmarks").json()
    assert {"public", "cli_runs", "runs", "note"} <= set(b)
    lim = c.get("/api/limitations").json()
    assert lim["limitations"]["file"].endswith("LIMITATIONS.md")
    assert lim["limitations"]["missing"] or lim["limitations"]["text"]


def test_openapi_schema_is_served_under_api(live):
    c, _ = live
    paths = set(c.get("/api/openapi.json").json()["paths"])
    for p in ("/api/meta", "/api/project", "/api/schedule", "/api/card", "/api/envelopes/{analyzer}",
              "/api/recompute", "/api/evidence/preview", "/api/compile", "/api/jobs", "/api/jobs/{job_id}",
              "/api/jobs/{job_id}/events", "/api/jobs/{job_id}/actions", "/api/jobs/{job_id}/outbox",
              "/api/jobs/{job_id}/restart", "/api/session", "/api/jobs/{job_id}/approve", "/api/benchmarks"):
        assert p in paths, p


def test_built_ui_served_at_root_without_shadowing_the_api(jobs_env, tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><div id=root></div>", encoding="utf-8")
    monkeypatch.setattr(api, "WEB_DIST", dist)
    c = TestClient(api.create_app(serve_ui=True))
    assert "id=root" in c.get("/").text and "id=root" in c.get("/judge").text  # SPA routes
    assert c.get("/api/nope").status_code == 404
    assert c.get("/api/meta").json()["api_version"] == "v1"
    assert c.get("/../../pyproject.toml").status_code in (200, 404) and "[project]" not in c.get(
        "/%2e%2e/%2e%2e/pyproject.toml").text


# --------------------------------------------------------------------------- replay recorder


def test_recorder_writes_a_manifest_the_ui_client_can_read_and_no_secrets(tmp_path, jobs_env):
    """`python -m cpath.api record`: meta says replay, every manifest entry exists, POSTs carry their body
    (the UI matches them by canonical JSON), and no token / csrf / session cookie is recorded."""
    import json

    from cpath.runtime.recorder import record

    out = tmp_path / "replay"
    index = record(out, restart=False)
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "replay" and meta["recorded_at"] and meta["human_login_available"] is False
    assert index["meta"]["mode"] == "replay"
    man = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert man["gets"]["/api/meta"] == "meta.json"
    for path, f in man["gets"].items():
        assert path.startswith("/api/") and (out / f).is_file(), (path, f)
    assert man["posts"], "no POST (recompute / compile) recorded for judge mode"
    for p in man["posts"]:
        assert {"path", "body", "file"} <= set(p) and (out / p["file"]).is_file(), p
        assert not str(p["path"]).endswith(("/approve", "/session")), f"recorded a human-channel call: {p}"
    def secret_values(o, where):
        if isinstance(o, dict):
            for k, v in o.items():
                if k.lower() in {"csrf", "csrf_token", "token", "login_token", "session_id", "human_token"} \
                        and isinstance(v, str) and v:
                    yield f"{where}.{k}"
                yield from secret_values(v, f"{where}.{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                yield from secret_values(v, f"{where}[{i}]")

    for f in out.rglob("*.json"):
        text = f.read_text(encoding="utf-8")
        assert f"{COOKIE}=" not in text, f  # the cookie NAME may appear (OpenAPI default), never a value
        assert not list(secret_values(json.loads(text), f.name)), f


# --------------------------------------------------------------------------- v1.1 independent verify


def test_verify_certificate_accepts_the_real_one_and_rejects_a_tampered_one(live, jobs_env):
    """Evidence Explorer's "independently verify" action: read-only, and it is not a rubber stamp."""
    import copy

    c, _ = live
    cert = c.get("/api/card").json()["diagnose"]["result"]["milestones"][0]["certificate"]
    before = _snapshot(jobs_env)
    ok = c.post("/api/verify_certificate", json={"certificate": cert})
    assert ok.status_code == 200, ok.text
    assert ok.json()["passed"] is True and ok.json()["checked_by"]
    bad = copy.deepcopy(cert)
    dur = next(x for x in bad["constraints"] if x["kind"] == "duration")
    dur["weight"] = dur["weight"] // 2 if dur["weight"] else -1  # a shorter duration than the documents say
    r = c.post("/api/verify_certificate", json={"certificate": bad})
    assert r.status_code == 200 and r.json()["passed"] is False, r.text
    assert c.post("/api/verify_certificate", json={"certificate": {"kind": "nonsense"}}).status_code == 422
    assert _snapshot(jobs_env) == before
