"""Record the two pretested chat missions through the real HTTP API for the frontend's offline replay mode.

Run from the repository root:  python web/scripts/record-chat.py

The backend runs with REPLAY=1: objective interpretation is served from the DeepSeek V4.1 Flash replies recorded
during the live integration run (cache/llm), so no network call and no spend happen. Every other step (planning,
the mathematical engines, verification, the human approval through an authenticated web session, simulated
execution) runs for real. The output files are exact API responses and event streams, labelled as a replay.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

PROMPTS = {
    "reliability": "Hall 2 has to be energized by day 95. I need at least 90% confidence we make it, and the spend cap "
                   "is $80,000.",
    "chase": "Please chase up every submittal that's overdue.",
}


def read(response):
    if response.status_code >= 400:
        raise RuntimeError(f"{response.request.url}: HTTP {response.status_code} {response.text[:400]}")
    return response.json()


def record() -> None:
    out_dir = ROOT / "web" / "public" / "replay" / "chat"
    out_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="axiom-chat-") as store:
        os.environ.update({"REPLAY": "1", "CPATH_V6_MISSIONS": str(Path(store) / "missions"),
                           "CPATH_HUMAN_TOKEN_FILE": str(Path(store) / "human-token"),
                           "CPATH_MISSION_MODEL_BUDGET_USD": "0.05", "CPATH_LLM_PROCESS_BUDGET_USD": "0.05"})
        for key in ("CLINE_API_KEY", "ANTHROPIC_API_KEY", "CPATH_RUNTIME_MODEL", "CPATH_RUNTIME_PROVIDER"):
            os.environ.pop(key, None)
        from fastapi.testclient import TestClient

        from cpath import llm
        from cpath.api import create_app

        llm.LEDGER_DIR = Path(store) / "ledger"
        token = secrets.token_urlsafe()
        (Path(store) / "human-token").write_text(token, encoding="utf-8")
        with TestClient(create_app(login_token=token, serve_ui=False)) as client:
            runtime = read(client.get("/api/v6/runtime"))
            csrf = read(client.post("/api/session", json={"token": token}))["csrf"]
            for slug, objective in PROMPTS.items():
                steps = []
                view = read(client.post("/api/v6/missions", json={"objective": objective}))
                mid = view["mission_id"]
                path = f"/api/v6/missions/{mid}"
                steps.append({"action": "create", "view": view})
                seq = 0
                for _ in range(4):
                    view = read(client.post(f"{path}/run", json={}))
                    events = read(client.get(f"{path}/events", params={"after": seq}))["events"]
                    seq = events[-1]["seq"] if events else seq
                    steps.append({"action": "run", "events": events, "view": view})
                    pending = [a for a in view["pending_approvals"] if a["status"] == "requested"]
                    if view["status"] != "waiting_approval" or not pending:
                        break
                    view = read(client.post(f"{path}/approvals/{pending[0]['id']}",
                                            json={"plan_hash_prefix": pending[0]["plan_hash"][:8]},
                                            headers={"X-CSRF": csrf}))
                    events = read(client.get(f"{path}/events", params={"after": seq}))["events"]
                    seq = events[-1]["seq"] if events else seq
                    steps.append({"action": "approve", "approval_id": pending[0]["id"], "events": events, "view": view})
                if view["status"] != "done":
                    raise RuntimeError(f"{slug}: mission ended {view['status']}: {view['reason']}")
                record = {"label": "Recorded run (replay): backend REPLAY=1, interpretation from recorded DeepSeek "
                                   "V4.1 Flash replies; engines, verification and approval ran for real; execution "
                                   "simulated.",
                          "objective": objective, "runtime": runtime, "steps": steps}
                (out_dir / f"{slug}.json").write_text(json.dumps(record, indent=1, default=str) + "\n",
                                                      encoding="utf-8")
                print(slug, view["status"], view["mode"], len(steps), "steps", sum(len(s.get("events", [])) for s in steps),
                      "events")


if __name__ == "__main__":
    record()
