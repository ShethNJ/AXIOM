"""Record the public trace for a synthetic Project Alpha mission through the real local API."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from cpath.api import create_app


OBJECTIVE = (
    "Recover Hall 2 energization by day 95 at minimum expected cost; "
    "delay costs $50,000 per day; budget $80,000."
)


def body(response):
    if response.is_error:
        raise RuntimeError(f"HTTP {response.status_code}: {response.json().get('detail')}")
    response.raise_for_status()
    return response.json()


def capture():
    with TemporaryDirectory(prefix="axiom-architecture-") as directory:
        os.environ["CPATH_V6_MISSIONS"] = str(Path(directory) / "missions")
        signing = Path(directory) / "authorization"
        os.environ["CPATH_HUMAN_TOKEN_FILE"] = str(signing)
        fd = os.open(signing, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(secrets.token_hex(32))
        token = secrets.token_urlsafe(32)
        with TestClient(create_app(login_token=token, serve_ui=False)) as api:
            view = body(api.post("/api/v6/missions", json={"objective": OBJECTIVE}))
            mission = f"/api/v6/missions/{view['mission_id']}"
            csrf = body(api.post("/api/session", json={"token": token}))["csrf"]

            def run():
                return body(api.post(f"{mission}/run", json={}))

            def authorize(view):
                request = next(item for item in view["pending_approvals"] if item["status"] == "requested")
                body(api.post(f"{mission}/approvals/{request['id']}", headers={"X-CSRF": csrf},
                              json={"plan_hash_prefix": request["plan_hash"][:8]}))

            first = run()
            assert first["status"] == "waiting_approval"
            authorize(first)
            waiting = run()
            assert waiting["status"] == "waiting_event", [step["summary"] for step in waiting["trace"]]
            body(api.post(f"{mission}/events", json={"kind": "question_answered", "payload": {
                "question_id": "Q-XFMR-WITNESS", "answer": 0,
            }}))
            revised = run()
            assert revised["status"] == "waiting_approval"
            authorize(revised)
            final = run()
            assert final["status"] == "done"
            chosen = [view["last_decision"] for view in (first, revised)]
            verdicts = [body(api.post("/api/v6/verify_certificate", json={
                "mission_id": final["mission_id"], "certificate": cert,
            })) for cert in final["certificates"]]

    return {
        "objective": OBJECTIVE,
        "mode": final["mode"],
        "status": final["status"],
        "spend": final["spend"]["modeled_project_usd"],
        "execution": final["spend"]["execution"],
        "terms": [{key: term[key] for key in ("kind", "text", "params")} for term in final["contract"]["terms"]],
        "verdicts": [{key: verdict[key] for key in ("check", "passed")} for verdict in verdicts],
        "decisions": [{"method": record["method"], "chosen": record["chosen"], "rationale": record["rationale"]}
                      for record in chosen],
        "trace": [{**{key: step[key] for key in ("seq", "day", "phase", "actor")},
                   "summary": re.sub(r"plan [0-9a-f]{12}\b", "plan [digest]", step["summary"])}
                  for step in final["trace"]],
    }


if __name__ == "__main__":
    target = Path(__file__).with_name("project-alpha-trace.json")
    target.write_text(json.dumps(capture(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
