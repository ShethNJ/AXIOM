"""STOPGAP replay recorder for the web UI, until `python -m cpath.api record --out web/public/replay` (wG) exists.

It calls the RUNNING current API (cpath/api.py, pre-contract-v1 routes without the /api prefix) over HTTP and
writes the responses in the contract-v1 shapes the UI reads (orchestration/UI_BRIEF.md). Every figure in the
output is an API response: this script only re-arranges JSON, it never types or computes a number for display.
The judge-mode request bodies it records are INPUTS, derived from the project (its milestone's required day, its
levers and their prices, the delay-cost fact), never from expected outputs.

    C:/dev/cp-venv/Scripts/python.exe -m cpath.api --port 8765        # terminal 1
    C:/dev/cp-venv/Scripts/python.exe web/scripts/record_current_api.py --base http://127.0.0.1:8765

Output (web/public/replay/): manifest.json, meta.json, project.json, schedule.json, card.json,
envelopes/<analyzer>.json, recompute/<n>.json. Replace all of it with the real recorder's output when it lands.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

CARD = ("diagnose", "recover", "risk", "ask", "verify", "evidence")


def get(base: str, path: str):
    with urllib.request.urlopen(base + path, timeout=300) as r:
        return json.loads(r.read())


def post(base: str, path: str, body: dict):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def to_overrides(v1: dict) -> dict:
    """Contract v1 recompute body -> the current API's `overrides`."""
    ov: dict = {}
    if "deadline_day" in v1:
        ov["deadline_day"] = v1["deadline_day"]
    if "target" in v1:
        ov["reliability_target"] = v1["target"]
    if "levers_off" in v1:
        ov["levers_off"] = v1["levers_off"]
    if "lever_prices" in v1:
        ov["price_overrides"] = v1["lever_prices"]
    if "delay_cost" in v1:
        ov["delay_cost_usd_per_day"] = v1["delay_cost"]["usd_per_day"]
    return ov


def judge_bodies(project: dict, card: dict) -> list[dict]:
    """A fixed set of judge-mode inputs derived from the project (not from expected results)."""
    bodies: list[dict] = [{}]
    ms = project["milestones"][0]
    req = int(ms["required_day"])
    for d in (req - 3, req + 3, req + 7, req + 10):
        bodies.append({"deadline_day": d})
    for t in (0.5, 0.7, 0.8, 0.85, 0.9, 0.91, 0.95, 0.99):
        bodies.append({"target": t})
    rec = card["recover"]["result"]
    plan = (rec.get("best_plan") or {}).get("lever_ids") or []
    for lid in plan:
        bodies.append({"levers_off": [lid]})
    zero = [e["lever_id"] for e in rec.get("effects", []) if e.get("zero_impact")]
    for lid in zero:
        bodies.append({"levers_off": [lid]})
    prices = {lv["id"]: lv["cost_usd"] for lv in project["levers"]}
    for lid in plan:
        bodies.append({"lever_prices": {lid: prices[lid] * 4}})
    risk = card["risk"]["result"]
    rate = (risk.get("delay_loss") or {}).get("usd_per_day")
    if rate:
        for f in (0.25, 0.5, 2.0):
            bodies.append({"delay_cost": {"usd_per_day": rate * f}})
    seen, out = set(), []
    for b in bodies:  # a lever can be both in the plan and zero-impact alone: record each body once
        k = json.dumps(b, sort_keys=True)
        if k not in seen:
            seen.add(k)
            out.append(b)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8765")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "public" / "replay"))
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "envelopes").mkdir(parents=True)
    (out / "recompute").mkdir()

    def write(rel: str, obj) -> str:
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, separators=(",", ":"), sort_keys=True), encoding="utf-8")
        return rel

    gets: dict[str, str] = {}
    project = get(a.base, "/project")
    gets["/api/project"] = write("project.json", project)
    envs = {n: get(a.base, f"/envelopes/{n}") for n in CARD}
    for n, e in envs.items():
        gets[f"/api/envelopes/{n}"] = write(f"envelopes/{n}.json", e)
    gets["/api/card"] = write("card.json", envs)
    d = envs["diagnose"]
    gets["/api/schedule"] = write("schedule.json", {**d["result"], "checks": d["checks"], "run_id": d["run_id"]})
    root = Path(__file__).resolve().parents[2]
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    gets["/api/meta"] = write("meta.json", {
        "mode": "replay", "commit": commit, "schema_version": project["schema_version"],
        "project_id": project["project_id"], "project_name": project["name"], "today": project["today"],
        "day0_date": project["day0_date"],
        "recorded_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "recorded_by": "web/scripts/record_current_api.py (stopgap; replace with python -m cpath.api record)",
    })

    posts = []
    for i, body in enumerate(judge_bodies(project, envs)):
        raw = post(a.base, "/recompute", {"overrides": to_overrides(body)})
        res = {n: raw["envelopes"][n] for n in CARD if n in raw["envelopes"] and n != "evidence"}
        res["evidence_omitted"] = "stopgap recorder: no document injected, evidence unchanged"
        res["note"] = raw.get("note")
        if raw.get("judge") is not None:
            res["judge"] = raw["judge"]
        posts.append({"path": "/api/recompute", "body": body, "file": write(f"recompute/{i}.json", res)})
    write("manifest.json", {"gets": gets, "posts": posts,
                            "recorder": "web/scripts/record_current_api.py (stopgap)", "commit": commit})
    print(f"wrote {len(gets)} GET and {len(posts)} POST fixtures to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
