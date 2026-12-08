"""Record a synthetic, rules-only Project Alpha mission through the real HTTP API.

Run from the repository root with `python -m web.scripts.record-flagship`.
The test client runs an isolated runtime and a short-lived test human session.
"""

import json
import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from cpath.api import create_app


OBJECTIVE = "Protect Hall 2 energization. Two suppliers flagged delays. Delay costs $20,000 per day."
EVENT = {"kind": "supplier_delay", "payload": {"activity": "XFMR-FAB", "days": 10}}
ROOT = Path(__file__).resolve().parents[2]


def read(response):
    response.raise_for_status()
    return response.json()


def record():
    public = ROOT / "web" / "public" / "v6"
    public.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="axiom-walkthrough-") as store:
        os.environ["CPATH_V6_MISSIONS"] = str(Path(store) / "missions")
        os.environ["CPATH_HUMAN_TOKEN_FILE"] = str(Path(store) / "human-token")
        token = secrets.token_urlsafe()
        (Path(store) / "human-token").write_text(token, encoding="utf-8")
        with TestClient(create_app(login_token=token, serve_ui=False)) as client:
            seed = read(client.post("/api/v6/missions", json={"objective": OBJECTIVE, "model_budget_usd": 0}))
            path = f"/api/v6/missions/{seed['mission_id']}"
            first = read(client.post(f"{path}/run", json={}))
            pending, = first["pending_approvals"]
            session = read(client.post("/api/session", json={"token": token}))
            read(client.post(f"{path}/approvals/{pending['id']}",
                             json={"plan_hash_prefix": pending["plan_hash"][:8]},
                             headers={"X-CSRF": session["csrf"]}))
            authorized = read(client.post(f"{path}/run", json={}))
            if not authorized["certificates"]:
                raise RuntimeError(f"Authorized demo did not execute: {authorized['reason']}; "
                                   f"{[entry['summary'] for entry in authorized['trace'] if entry['phase'] in ('execute', 'replan')]}")
            certificate = authorized["certificates"][-1]
            verified = read(client.post("/api/v6/verify_certificate",
                                        json={"mission_id": seed["mission_id"], "certificate": certificate}))
            read(client.post(f"{path}/events", json=EVENT))
            revised = read(client.post(f"{path}/run", json={}))
            sweep_specs = {
                "project": ("day", "delay_cost_usd_per_day", {}),
                "voc": ("p_misinterpretation", "consequence_usd", {"model_cost_usd": 0.05}),
            }
            sweeps = {
                label: read(client.get("/api/v6/decision/sweep", params={
                    "param_x": x, "param_y": y, "n": 9, "fixed": json.dumps(fixed),
                })) for label, (x, y, fixed) in sweep_specs.items()
            }

    def snapshot(mission, trace_from=0):
        decision = mission["last_decision"]
        return {
            "status": mission["status"],
            "worldVersion": mission["world_version"],
            "choice": decision["chosen"],
            "candidates": decision["candidates"],
            "trace": [
                {field: entry[field] for field in ("phase", "actor", "summary", "detail")}
                for entry in mission["trace"][trace_from:]
            ],
        }

    result = {
        "objective": OBJECTIVE,
        "event": EVENT,
        "mode": first["mode"],
        "terms": first["contract"]["terms"],
        "first": snapshot(first),
        "authorized": snapshot(authorized, len(first["trace"])),
        "revised": snapshot(revised, len(authorized["trace"])),
        "certificateVerdict": verified,
    }
    for file, data in (("flagship-mission.json", result), ("flagship-sweeps.json", sweeps)):
        (public / file).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    record()
