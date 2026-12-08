"""API contract v1 (/api/...): judge mode, jobs, the human web session + approval boundary, CORS, OpenAPI, and the
committed replay fixtures (web/public/replay) carry no secret."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cpath import api
from cpath.project import ROOT
from cpath.runtime import human, mcp_tools, service
from cpath.runtime.session import COOKIE

LOGIN = "test-login-token-0123456789abcdef"
REPLAY = ROOT / "web" / "public" / "replay"
CHASE = "Chase every submittal more than a week late"


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("CPATH_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("CPATH_HUMAN_TOKEN_FILE", str(tmp_path / "human_token"))
    token = human.ensure_token()
    return token, TestClient(api.create_app(mode="live", login_token=LOGIN))


def _chase(client, job_id="j-chase") -> str:
    r = client.post("/api/jobs", json={"text": CHASE, "job_id": job_id})
    assert r.status_code == 200, r.text
    d = client.get(f"/api/jobs/{job_id}").json()
    assert d["pending_approval"] and d["pending_approval"]["plan_hash"]
    return d["pending_approval"]["plan_hash"]


def _login(client) -> str:
    r = client.post("/api/session", json={"token": LOGIN})
    assert r.status_code == 200, r.text
    assert r.json()["csrf"] and r.json()["csrf"] == r.json()["csrf_token"]
    return r.json()["csrf"]


# --------------------------------------------------------------------------- human session + approval
def test_session_cookie_is_httponly_strict_and_login_is_one_time(env):
    _, client = env
    assert client.get("/api/session").json()["authenticated"] is False
    assert client.post("/api/session", json={"token": "wrong"}).status_code == 401
    r = client.post("/api/session", json={"token": LOGIN})
    assert r.status_code == 200
    sc = r.headers["set-cookie"]
    assert sc.startswith(f"{COOKIE}=") and "HttpOnly" in sc and "samesite=strict" in sc.lower()
    assert LOGIN not in r.text
    assert client.get("/api/session").json()["authenticated"] is True
    assert TestClient(client.app).post("/api/session", json={"token": LOGIN}).status_code == 401  # one time
    client.delete("/api/session")
    assert client.get("/api/session").json()["authenticated"] is False


def test_approve_requires_session_csrf_and_plan_hash_prefix(env):
    _, client = env
    h = _chase(client)
    url = "/api/jobs/j-chase/approve"
    assert client.post(url, json={"plan_hash_prefix": h[:8]}).status_code == 401  # no cookie
    csrf = _login(client)
    assert client.post(url, json={"plan_hash_prefix": h[:8]}).status_code == 403  # no CSRF header
    assert client.post(url, json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": "nope"}).status_code == 403
    bad = ("0" if h[0] != "0" else "1") + h[1:8]
    for prefix in (bad, h[:7], None):
        r = client.post(url, json={"plan_hash_prefix": prefix}, headers={"X-CSRF": csrf})
        assert r.status_code == 409, (prefix, r.text)
    assert client.get("/api/jobs/j-chase/outbox").json()["mailbox"] == []  # nothing sent so far
    r = client.post(url, json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf})
    assert r.status_code == 200, r.text
    assert r.json()["approved"] is True and r.json()["channel"] == "web" and r.json()["dispatch"] == "pending"
    assert client.get("/api/jobs/j-chase/outbox").json()["mailbox"] == []  # recorded, not dispatched
    # already approved, awaiting dispatch -> a second approval is refused
    assert client.post(url, json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf}).status_code == 409
    adv = "/api/jobs/j-chase/advance"
    assert client.post(adv).status_code == 403  # the dispatch step needs the same human auth
    assert TestClient(client.app).post(adv, headers={"X-CSRF": csrf}).status_code == 401
    r = client.post(adv, headers={"X-CSRF": csrf})
    assert r.status_code == 200, r.text
    assert r.json()["dispatched"] == 7 and r.json()["duplicate_messages"] == 0 and r.json()["status"] == "done"
    assert len(client.get("/api/jobs/j-chase/outbox").json()["mailbox"]) == 7
    # nothing is pending any more -> approving again is refused; advancing again sends nothing
    assert client.post(url, json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf}).status_code == 409
    assert client.post(adv, headers={"X-CSRF": csrf}).json()["dispatched"] == 0
    client.delete("/api/session")
    assert client.post(url, json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf}).status_code == 401


def test_d1_evidence_between_approve_and_advance_invalidates_and_sends_nothing(env):
    """Approve records; new evidence before the dispatch step re-plans and invalidates that approval; advance
    sends nothing; a fresh approval of the NEW plan + advance sends each message once."""
    _, client = env
    h1 = _chase(client)
    csrf = _login(client)
    hdr = {"X-CSRF": csrf}
    r = client.post("/api/jobs/j-chase/approve", json={"plan_hash_prefix": h1[:8]}, headers=hdr)
    assert r.status_code == 200 and r.json()["dispatch"] == "pending"
    d = client.get("/api/jobs/j-chase").json()
    assert d["dispatch"] == "pending" and d["approved_awaiting_dispatch"][0]["plan_hash"] == h1
    email = client.get("/api/evidence/samples").json()["samples"][0]["document"]
    r = client.post("/api/jobs/j-chase/events",
                    json={"kind": "email_received", "payload": {"document": email, "submittal_id": "SUB-SWGR-CS"}})
    ev = r.json()
    assert ev["replanned"] is True and ev["plan_hash_before"] == h1 and ev["plan_hash_after"] != h1
    assert [a["plan_hash"] for a in ev["invalidated_approvals"]] == [h1]
    assert "plan changed" in ev["invalidated_approvals"][0]["reason"]
    assert client.get("/api/jobs/j-chase/outbox").json()["mailbox"] == []
    a1 = client.post("/api/jobs/j-chase/advance", headers=hdr).json()
    assert a1["dispatched"] == 0 and a1["mailbox_messages"] == 0 and a1["awaiting_approval"] is True
    d = client.get("/api/jobs/j-chase").json()
    assert d["dispatch"] is None and d["pending_approval"]["plan_hash"] == ev["plan_hash_after"]
    assert h1 in [x["plan_hash"] for x in d["invalidated_approvals"]]
    # the old prefix no longer approves anything
    assert client.post("/api/jobs/j-chase/approve", json={"plan_hash_prefix": h1[:8]}, headers=hdr).status_code == 409
    h2 = ev["plan_hash_after"]
    assert client.post("/api/jobs/j-chase/approve", json={"plan_hash_prefix": h2[:8]}, headers=hdr).status_code == 200
    a2 = client.post("/api/jobs/j-chase/advance", headers=hdr).json()
    assert a2["dispatched"] == 7 and a2["duplicate_messages"] == 0 and a2["status"] == "done"
    keys = [m["key"] for m in client.get("/api/jobs/j-chase/outbox").json()["mailbox"]]
    assert len(keys) == len(set(keys)) == 7


def test_meta_login_flags_and_logout_cookie_flags(env):
    _, client = env
    m = client.get("/api/meta").json()
    assert m["human_login_available"] is True and m["login_token_consumed"] is False
    _login(client)
    m = client.get("/api/meta").json()
    assert m["human_login_available"] is True and m["login_token_consumed"] is True
    assert client.get("/api/session").json()["authenticated"] is True
    sc = client.delete("/api/session").headers["set-cookie"]
    assert sc.startswith(f"{COOKIE}=") and "HttpOnly" in sc and "samesite=strict" in sc.lower() and "Path=/" in sc
    assert "Max-Age=0" in sc
    m = TestClient(api.create_app(mode="live")).get("/api/meta").json()
    assert m["human_login_available"] is False and m["login_token_consumed"] is False


def test_replay_mode_refuses_to_approve(env, monkeypatch):
    _, live = env
    h = _chase(live)
    replay = TestClient(api.create_app(mode="replay", login_token=LOGIN))
    assert replay.get("/api/meta").json()["mode"] == "replay"
    csrf = _login(replay)
    r = replay.post("/api/jobs/j-chase/approve", json={"plan_hash_prefix": h[:8]}, headers={"X-CSRF": csrf})
    assert r.status_code == 403
    r = replay.post("/api/jobs/j-chase/approve", json={"plan_hash": h},
                    headers={"X-Human-Token": human.read_token()})
    assert r.status_code == 403
    assert replay.post("/api/jobs/j-chase/advance", headers={"X-CSRF": csrf}).status_code == 403
    assert live.get("/api/jobs/j-chase/outbox").json()["mailbox"] == []


def test_no_endpoint_and_no_mcp_tool_returns_a_token(env):
    token, client = env
    h = _chase(client)
    csrf = _login(client)
    sid = client.cookies.get(COOKIE)
    assert client.post("/api/jobs/j-chase/approve", json={"plan_hash_prefix": h[:8]},
                       headers={"X-CSRF": csrf}).status_code == 200
    staged = client.get("/api/jobs/j-chase").text  # an approval recorded but not yet dispatched
    assert client.post("/api/jobs/j-chase/advance", headers={"X-CSRF": csrf}).status_code == 200
    secrets_ = [token, LOGIN, sid, hashlib.sha256(LOGIN.encode()).hexdigest()]
    assert '"sig"' not in staged and not any(x in staged for x in secrets_ + [csrf])
    gets = ["/api/meta", "/api/project", "/api/schedule", "/api/card", "/api/analyzers", "/api/envelopes/risk",
            "/api/evidence/samples", "/api/benchmarks", "/api/limitations", "/api/session", "/api/jobs",
            "/api/openapi.json", "/api/jobs/j-chase", "/api/jobs/j-chase/events", "/api/jobs/j-chase/actions",
            "/api/jobs/j-chase/outbox", "/jobs/j-chase", "/jobs/j-chase/pending", "/project", "/analyzers"]
    for path in gets:
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code)
        for s in secrets_:
            assert s not in r.text, f"{path} leaks a secret"
        if path != "/api/openapi.json":
            assert csrf not in r.text, f"{path} returns the CSRF token"
    events = client.get("/api/jobs/j-chase/events").json()["events"]
    assert all(e["payload"].get("sig") in (None, "(signed)") for e in events)
    # MCP: every job tool's output, after a signed human approval exists in the store
    outs = [mcp_tools.job_log(job_store="j-chase"), mcp_tools.get_job_status("j-chase"),
            mcp_tools.list_actions("j-chase"), mcp_tools.replay("j-chase"),
            mcp_tools.run_job(CHASE, job_store="j-chase"), mcp_tools.request_approval(job_store="j-chase")]
    for out in outs:
        text = json.dumps(out, default=str)
        for s in secrets_:
            assert s not in text
    import cpath.mcp_server as ms

    for mod in (ms, mcp_tools):  # the MCP side cannot reach the web login/session machinery at all
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "runtime.session" not in src and "HumanSessions" not in src and "login_token" not in src


# --------------------------------------------------------------------------- judge mode
def test_recompute_is_a_deep_copy_with_a_diff(env):
    _, client = env
    pfile = service.resolve_project("")
    before = hashlib.sha256(pfile.read_bytes()).hexdigest()
    r = client.post("/api/recompute", json={"deadline_day": 102, "delay_cost": {"usd_per_day": 1000}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert hashlib.sha256(pfile.read_bytes()).hexdigest() == before
    for a in ("diagnose", "recover", "risk", "ask", "verify", "evidence"):
        assert a in d and a in d["diff"]
    assert any("required day 95 -> 102" in x for x in d["applied"])
    assert sum(v["n_changed"] for v in d["diff"].values()) > 0
    assert client.post("/api/recompute", json={"levers_off": ["L-NOPE"]}).status_code == 422
    assert client.post("/api/recompute", json={"target": 1.5}).status_code == 422
    assert client.post("/api/recompute", json={"analyzers": ["nope"]}).status_code == 422


def test_recompute_propagates_hypothetical_supplier_delay(env):
    _, client = env
    initial = client.get("/api/schedule").json()
    body = {"activity_delays": {"XFMR-FAB": 14}, "analyzers": ["diagnose", "ask"]}
    response = client.post("/api/recompute", json=body)
    assert response.status_code == 200, response.text
    adjusted = response.json()
    before = {row["activity_id"]: row["ef"] for row in initial["schedule"]}
    after = {row["activity_id"]: row["ef"] for row in adjusted["diagnose"]["result"]["schedule"]}
    assert after["XFMR-INST"] == before["XFMR-INST"] + 14
    assert after["UPS-INST"] == before["UPS-INST"]
    assert after["ENERGIZE-H2"] > before["ENERGIZE-H2"]
    assert adjusted["diff"]["ask"]["n_changed"] > 0
    assert client.get("/api/schedule").json()["schedule"] == initial["schedule"]
    assert client.post("/api/recompute", json={"activity_delays": {"UNKNOWN": 3}}).status_code == 422
    assert client.post("/api/recompute", json={"activity_delays": {"XFMR-FAB": -1}}).status_code == 422


def test_evidence_samples_and_preview(env):
    _, client = env
    s = client.get("/api/evidence/samples").json()
    assert s["samples"][0]["id"] == "scene-cs-reply"
    assert all("SYNTHETIC" in x["label"] for x in s["samples"] if x["document"])
    r = client.post("/api/evidence/preview", json={"document": s["samples"][0]["document"]})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["claims"] and "evidence" in d["changed_analyzers"]


# --------------------------------------------------------------------------- jobs
def test_compile_ok_and_needs_human(env):
    _, client = env
    ok = client.post("/api/compile", json={"text": "Recover ENERGIZE-H2 by day 95 at minimum cost"}).json()
    assert ok["ok"] is True and ok["program"]["objective"] == "min_cost"
    nh = client.post("/api/compile", json={"text": "Make the project better"}).json()
    assert nh["ok"] is False and nh["needs_human"] is True and nh["reason"]


def test_inject_event_replans_and_invalidates_approval(env):
    _, client = env
    h = _chase(client)
    g = human.grant_approval("j-chase", h, "test human", "cli:simulated", run=False)
    assert g["approved"]
    email = client.get("/api/evidence/samples").json()["samples"][0]["document"]
    r = client.post("/api/jobs/j-chase/events",
                    json={"kind": "email_received", "payload": {"document": email, "submittal_id": "SUB-SWGR-CS"}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["replanned"] is True and d["plan_hash_before"] == h and d["plan_hash_after"] != h
    assert len(d["invalidated_approvals"]) == 1
    assert client.get("/api/jobs/j-chase/outbox").json()["mailbox"] == []
    detail = client.get("/api/jobs/j-chase").json()
    assert detail["pending_approval"]["plan_hash"] == d["plan_hash_after"]
    assert client.post("/api/jobs/j-chase/events", json={"kind": "approval_given", "payload": {}}).status_code == 400
    assert client.get("/api/jobs/no-such-job").status_code == 404
    assert [j["job_id"] for j in client.get("/api/jobs").json()] == ["j-chase"]


def test_restart_simulation_kills_and_resumes_faithfully(env):
    token, client = env
    h = _chase(client)
    client.post("/api/jobs/j-chase/approve", json={"plan_hash": h}, headers={"X-Human-Token": token})
    assert client.post("/api/jobs/j-chase/advance", headers={"X-Human-Token": token}).json()["dispatched"] == 7
    r = client.post("/api/jobs/j-chase/restart", json={})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["killed"] is True and d["faithful"] is True and d["duplicate_messages"] == 0
    assert d["resumed_at_step"] == d["crash_step"] and d["final_status"] == "done"


# --------------------------------------------------------------------------- CORS / OpenAPI
def test_cors_allows_only_the_dev_ui(env):
    _, client = env
    pre = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type,x-csrf"}
    for origin in ("http://127.0.0.1:5173", "http://localhost:5173"):
        r = client.options("/api/recompute", headers={"Origin": origin, **pre})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
    r = client.options("/api/recompute", headers={"Origin": "http://evil.example", **pre})
    assert r.status_code == 400 and "access-control-allow-origin" not in r.headers
    r = client.get("/api/meta", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_openapi_schema_lists_the_contract(env):
    _, client = env
    paths = client.get("/api/openapi.json").json()["paths"]
    for p in ("/api/meta", "/api/recompute", "/api/evidence/preview", "/api/compile", "/api/jobs",
              "/api/jobs/{job_id}/events", "/api/jobs/{job_id}/restart", "/api/jobs/{job_id}/approve",
              "/api/session", "/api/benchmarks", "/api/limitations", "/api/evidence/samples"):
        assert p in paths, p


# --------------------------------------------------------------------------- replay fixtures
SECRET_KEYS = {"token", "login_token", "human_token", "csrf", "csrf_token", "session", "session_id", "cookie",
               "sig", "signature", "x_csrf", "x-csrf", "x-human-token"}


def _walk(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield f"{path}.{k}", k, v
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, f"{path}.{i}")


@pytest.mark.skipif(not (REPLAY / "manifest.json").exists(), reason="replay fixtures not recorded")
def test_replay_fixtures_carry_no_secret_and_match_the_manifest():
    manifest = json.loads((REPLAY / "manifest.json").read_text(encoding="utf-8"))
    index = json.loads((REPLAY / "INDEX.json").read_text(encoding="utf-8"))
    meta = json.loads((REPLAY / "meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "replay" and meta["commit"] and meta["recorded_at"]
    assert meta["human_login_available"] is False
    assert index["meta"]["mode"] == "replay"
    files = {p.relative_to(REPLAY).as_posix() for p in REPLAY.rglob("*") if p.is_file()}
    listed = set(manifest["gets"].values()) | {p["file"] for p in manifest["posts"]}
    chat = {f for f in files if f.startswith("chat/")}  # the chat page's recorded runs (web/scripts/record-chat.py)
    assert listed <= files and files - listed - chat == {"manifest.json", "INDEX.json"}
    for path in list(manifest["gets"]) + [p["path"] for p in manifest["posts"]]:
        assert "/session" not in path and not path.endswith("/approve")
    secrets_ = []
    tok = human.token_path()
    if tok.exists() and tok.read_text(encoding="utf-8").strip():
        secrets_.append(tok.read_text(encoding="utf-8").strip())
    home = str(Path.home())
    for f in sorted(files):
        text = (REPLAY / f).read_text(encoding="utf-8")
        for s in secrets_:
            assert s not in text, f"{f} contains var/human_token"
        assert home not in text and home.replace("\\", "/") not in text and json.dumps(home)[1:-1] not in text
        assert not re.search(r"(?i)set-cookie|cp_human_session=", text), f
        if f == "openapi.json":
            continue  # schema: field NAMES only
        for where, k, v in _walk(json.loads(text)):
            if str(k).lower() in SECRET_KEYS:
                assert v in (None, "", "(signed)", False) or isinstance(v, (dict, list)) and not v, (f, where)


# --------------------------------------------------------------------------- verify_certificate (v1.1)
def test_verify_certificate_valid_passes_tampered_fails(env):
    import copy

    _, client = env
    cert = client.get("/api/envelopes/diagnose").json()["result"]["milestones"][0]["certificate"]
    pfile = service.resolve_project("")
    before = hashlib.sha256(pfile.read_bytes()).hexdigest()
    r = client.post("/api/verify_certificate", json={"certificate": cert})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["passed"] is True and d["checked_by"] == "cpath.engine.checker.verify_any" and d["state_sha256"]
    t = copy.deepcopy(cert)
    t["total"] = cert["total"] - 1  # a changed bound
    d = client.post("/api/verify_certificate", json={"certificate": t}).json()
    assert d["passed"] is False and "total" in d["detail"]
    t = copy.deepcopy(cert)
    t["constraints"][-1]["weight"] -= 3
    d = client.post("/api/verify_certificate", json={"certificate": t}).json()
    assert d["passed"] is False and "not implied" in d["detail"]
    assert client.post("/api/verify_certificate", json={"certificate": {"kind": "nope"}}).status_code == 422
    assert client.post("/api/verify_certificate", json={"certificate": cert, "job_id": "no-such"}).status_code == 404
    assert hashlib.sha256(pfile.read_bytes()).hexdigest() == before
    assert client.get("/api/jobs").json() == []  # read-only: no job store created


def test_verify_certificate_is_job_aware(env, monkeypatch):
    from cpath import mcp_server
    from cpath.engine import checker

    _, client = env
    client.post("/api/jobs", json={"text": "Recover ENERGIZE-H2 by day 95 at minimum cost", "job_id": "rj"})
    opt = client.get("/api/jobs/rj").json()["envelope"]["result"]["optimality"]
    with_job = client.post("/api/verify_certificate", json={"certificate": opt, "job_id": "rj"}).json()
    assert with_job["passed"] is True and with_job["job_aware"] is True, with_job
    assert mcp_server.verify_certificate(json.dumps(opt), job_id="rj")["passed"] is True
    seen = []
    real = checker.verify_any
    monkeypatch.setattr(checker, "verify_any", lambda c, st, job=None: seen.append(job) or real(c, st, job=job))
    client.post("/api/verify_certificate", json={"certificate": opt, "job_id": "rj"})
    mcp_server.verify_certificate(json.dumps(opt), job_id="rj")
    client.post("/api/verify_certificate", json={"certificate": opt})
    assert [getattr(j, "objective", None) for j in seen] == ["min_cost", "min_cost", None]
    assert seen[0].constraints and seen[0].constraints == seen[1].constraints


def test_verify_certificate_job_aware_end_to_end(env):
    """A job stating its own deadline (day 90, not the contract's 95) changes the verdicts both ways."""
    from cpath import mcp_server

    _, client = env
    text = "Recover Hall 2 energization by day 90 at minimum cost"
    prog = client.post("/api/compile", json={"text": text}).json()["program"]
    assert {"type": "deadline", "milestone": "ENERGIZE-H2", "day": 90} in prog["constraints"]
    client.post("/api/jobs", json={"text": text, "job_id": "r90"})
    diag = client.get("/api/envelopes/diagnose").json()["result"]["milestones"][0]["certificate"]
    opt = client.get("/api/jobs/r90").json()["envelope"]["result"]["optimality"]
    assert opt["deadlines"] == {"ENERGIZE-H2": 90}

    def v(cert, job_id=None):
        body = {"certificate": cert, **({"job_id": job_id} if job_id else {})}
        return client.post("/api/verify_certificate", json=body).json()

    # the diagnose certificate is built on the contract day 95: valid for the project, not for this job
    assert v(diag)["passed"] is True
    d = v(diag, "r90")
    assert d["passed"] is False and d["job_aware"] is True and "[90]" in d["detail"], d
    # the job's own optimality certificate uses day 90: valid only when the job is supplied
    d = v(opt)
    assert d["passed"] is False and "required day 95" in d["detail"], d
    assert v(opt, "r90")["passed"] is True
    assert mcp_server.verify_certificate(json.dumps(opt), job_id="r90")["passed"] is True
    assert mcp_server.verify_certificate(json.dumps(opt))["passed"] is False
