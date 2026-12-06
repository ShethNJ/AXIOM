"""Local API (cpath/api.py): read endpoints + the token-guarded human approval endpoint."""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cpath import api
from cpath.runtime import human, mcp_tools, service


@pytest.fixture
def env(monkeypatch):
    tdir = Path(tempfile.mkdtemp(prefix="cpath-api-"))
    monkeypatch.setenv("CPATH_HUMAN_TOKEN_FILE", str(tdir / "human_token"))
    name = f"test-api-{uuid.uuid4().hex[:10]}"
    token = human.ensure_token()
    yield name, token, TestClient(api.create_app())
    shutil.rmtree(service.store_dir(name), ignore_errors=True)
    shutil.rmtree(tdir, ignore_errors=True)


def test_approval_endpoint_requires_the_human_token(env):
    name, token, client = env
    h = mcp_tools.run_chase_job(job_store=name)["result"]["plan_hash"]
    body = {"plan_hash": h, "approved_by": "pm"}
    r = client.post(f"/jobs/{name}/approve", json=body)
    assert r.status_code == 401
    r = client.post(f"/jobs/{name}/approve", json=body, headers={"X-Human-Token": "0" * 64})
    assert r.status_code == 403
    assert mcp_tools.job_log(job_store=name)["mailbox"] == []
    r = client.post(f"/jobs/{name}/approve", json=body, headers={"X-Human-Token": token})
    assert r.status_code == 200, r.text
    assert r.json()["approved"] is True and r.json()["channel"] == "api"
    assert len(mcp_tools.job_log(job_store=name)["mailbox"]) == 7


def test_stale_hash_is_refused_with_409(env):
    name, token, client = env
    mcp_tools.run_chase_job(job_store=name)
    r = client.post(f"/jobs/{name}/approve", json={"plan_hash": "f" * 64, "approved_by": "pm"},
                    headers={"X-Human-Token": token})
    assert r.status_code == 409


def test_read_endpoints_never_return_the_token(env):
    name, token, client = env
    mcp_tools.run_chase_job(job_store=name)
    for path in (f"/jobs/{name}", f"/jobs/{name}/pending"):
        r = client.get(path)
        assert r.status_code == 200 and token not in r.text
    assert client.get("/jobs/no-such-job").status_code == 404


def test_token_file_created_private(env):
    p = human.token_path()
    assert p.exists() and len(p.read_text().strip()) == 64
    if __import__("os").name != "nt":
        assert (p.stat().st_mode & 0o077) == 0
