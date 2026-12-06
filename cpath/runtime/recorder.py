"""Replay recorder: `python -m cpath.api record --out web/public/replay`.

Calls the live API in-process (FastAPI TestClient; no network) and writes every response as JSON for the UI's
offline "replay" mode. Every number in the fixtures was computed by the API at record time; nothing is typed.

Output (the client contract agreed with the UI shell):
  manifest.json  {"gets": {"/api/meta": "meta.json", ...},
                  "posts": [{"path": "/api/recompute", "body": {...}, "file": "posts/recompute/0.json"}, ...]}
                 POSTs are matched on the exact body (canonical JSON, sorted keys); bodies are stored as sent.
                 A GET with no entry falls back to <path without /api/>.json, which is also how GET files are named.
  INDEX.json     {"meta": {"mode": "replay", "commit", "recorded_at"}, "mapping": <how files are named>,
                  "entries": [{method, path, label, request, file, status, description}], "scenarios": [...]}
  meta.json      GET /api/meta, rewritten to mode "replay" (+ recorded_at, human_login_available false)

The fixed scenario set (SCENARIOS below):
  GET   meta, project, schedule, card, analyzers, envelopes/{each decision-card analyzer}, evidence/samples,
        benchmarks, limitations, openapi.json
  POST  /api/recompute  "deadline_102": {"deadline_day": 102}
  POST  /api/recompute  "target95_cs_off": {"target": 0.95, "levers_off": ["L-CS-FAST"]}
  POST  /api/evidence/preview  the scripted SYNTHETIC scene email (cpath.demo.scene_email)
  POST  /api/compile    a recover job (ok) and an ambiguous request (needs_human)
  POST  /api/verify_certificate  the diagnose envelope's certificate (result.milestones[0].certificate), and
                        the replay-recover job's optimality certificate with job_id (job-aware)
  job story "replay-chase" (the demo's chase job, mirroring the demo's "days" scene):
        POST /api/jobs {text, job_id}                 -> plan drafted, waiting for human approval, nothing sent
        (a SIMULATED human approves that plan through the same staging path as POST .../approve -
         human.stage_approval, channel "cli:simulated": recorded, bound to the plan hash, NOT dispatched;
         the approve endpoint itself is never recorded)
        POST /api/jobs/replay-chase/events  the scene email arrives between approval and dispatch -> replan,
                                            the staged approval is invalidated (reported with its reason)
        POST /api/jobs/replay-chase/advance {"plan_hash_prefix": <old plan, 8 chars>}  the dispatch step:
                                            nothing is sent, the job awaits approval of the NEW plan
        (the simulated human approves the NEW plan, staged the same way)
        POST /api/jobs/replay-chase/advance {"plan_hash_prefix": <new plan, 8 chars>}  dispatch: each approved
                                            email sent once (0 duplicates)
        (the two advance calls are told apart by their bodies, as the replay client matches POSTs on the body)
        POST /api/jobs/replay-chase/restart {}        kill-and-restart simulation (subprocesses, scratch copy)
  job "replay-recover": POST /api/jobs {text: the recover request, job_id}
  then GET /api/jobs, and for each job: detail, events, actions, outbox (final state).

Never recorded: /api/session, approve, any token, cookie, CSRF value or approval signature (job events mask
signatures as "(signed)"). Jobs and the human token used for the simulated approvals live in a temporary
directory that is deleted afterwards; absolute local paths are replaced by placeholders before writing.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Optional

from cpath.project import ROOT

CHASE_JOB = "replay-chase"
RECOVER_JOB = "replay-recover"
RECOVER_TEXT = "Recover ENERGIZE-H2 by day 95 at minimum cost"
AMBIGUOUS_TEXT = "Make the project better"
SIMULATED_APPROVER = "simulated human (replay recorder; scripted, not a person)"

RECOMPUTE_SCENARIOS = [
    ("deadline_102", "milestone required day moved to 102 (the unrecovered earliest finish)", {"deadline_day": 102}),
    ("target95_cs_off", "reliability target 0.95 and lever L-CS-FAST switched off",
     {"target": 0.95, "levers_off": ["L-CS-FAST"]}),
]

MAPPING = ("GET <path> -> <path without the leading /api/>.json (so /api/envelopes/risk -> envelopes/risk.json, "
           "/api/jobs/<id>/events -> jobs/<id>/events.json, /api/openapi.json -> openapi.json); "
           "POST <path> #i -> posts/<path without /api/>/<i>.json, matched on its exact request body; "
           "manifest.json lists every file explicitly")


def _get_file(path: str) -> str:
    rel = path[len("/api/"):]
    return rel if rel.endswith(".json") else rel + ".json"


class _Recorder:
    def __init__(self, client, out: Path, scrub: list[tuple[str, str]]):
        self.client, self.out, self.scrub = client, out, scrub
        self.entries: list[dict] = []
        self.gets: dict[str, str] = {}
        self.posts: list[dict] = []
        self._post_n: dict[str, int] = {}

    def _write(self, file: str, data: Any) -> None:
        text = json.dumps(data, indent=1, sort_keys=False, ensure_ascii=False, default=str)
        for raw, placeholder in self.scrub:
            text = text.replace(raw, placeholder)
        p = self.out / file
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")

    def get(self, path: str, label: str = "", description: str = "", transform=None) -> Any:
        r = self.client.get(path)
        if r.status_code != 200:
            raise RuntimeError(f"recording GET {path} failed: {r.status_code} {r.text[:300]}")
        data = r.json()
        if transform is not None:
            data = transform(data)
        file = _get_file(path)
        self._write(file, data)
        self.gets[path] = file
        self.entries.append({"method": "GET", "path": path, "label": label, "request": None, "file": file,
                             "status": r.status_code, "description": description})
        return data

    def post(self, path: str, body: dict, label: str, description: str, expect: int = 200,
             headers: Optional[dict] = None) -> Any:
        r = self.client.post(path, json=body, headers=headers or {})  # headers (auth) are never recorded
        if r.status_code != expect:
            raise RuntimeError(f"recording POST {path} ({label}) failed: {r.status_code} {r.text[:300]}")
        data = r.json()
        rel = path[len("/api/"):]
        i = self._post_n.get(rel, 0)
        self._post_n[rel] = i + 1
        file = f"posts/{rel}/{i}.json"
        self._write(file, data)
        self.posts.append({"path": path, "body": body, "file": file, "label": label})
        self.entries.append({"method": "POST", "path": path, "label": label, "request": body, "file": file,
                             "status": r.status_code, "description": description})
        return data


def _scrub_pairs(*paths: tuple[Path, str]) -> list[tuple[str, str]]:
    """(raw text, placeholder) for every spelling of each local absolute path, longest first."""
    pairs = []
    for p, name in paths:
        s = str(Path(p).resolve())
        for v in {s, s.replace("\\", "/"), json.dumps(s)[1:-1], str(p), str(p).replace("\\", "/"),
                  json.dumps(str(p))[1:-1]}:
            if v and len(v) > 3:
                pairs.append((v, name))
    return sorted(set(pairs), key=lambda x: -len(x[0]))


def record(out: Path, restart: bool = True, now: Optional[str] = None) -> dict:
    from fastapi.testclient import TestClient

    from cpath import api
    from cpath.runtime import human

    out = Path(out)
    tmp = Path(tempfile.mkdtemp(prefix="cpath-record-"))
    saved = {k: os.environ.get(k) for k in ("CPATH_JOBS_DIR", human.TOKEN_ENV)}
    os.environ["CPATH_JOBS_DIR"] = str(tmp / "jobs")
    os.environ[human.TOKEN_ENV] = str(tmp / "human_token")
    try:
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        scrub = _scrub_pairs((tmp, "<tmp>"), (Path(tempfile.gettempdir()), "<tmpdir>"), (ROOT, "<repo>"),
                             (Path.home(), "<home>"))
        client = TestClient(api.create_app(mode="live"))
        rec = _Recorder(client, out, scrub)
        recorded_at = now or _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()
        commit = api.git_commit()

        def as_replay(meta: dict) -> dict:
            return {**meta, "mode": "replay", "recorded_at": recorded_at, "commit": commit,
                    "human_login_available": False, "login_token_consumed": False}

        rec.get("/api/meta", "meta", "API metadata (rewritten: mode replay, recorded_at)", transform=as_replay)
        for p, d in [("/api/project", "the project state (synthetic Project Alpha)"),
                     ("/api/schedule", "CPM schedule"),
                     ("/api/card", "the decision card: every card analyzer's Envelope"),
                     ("/api/analyzers", "installed analyzers")]:
            rec.get(p, p.rsplit("/", 1)[-1], d)
        from cpath.runtime.judge import CARD

        for a in CARD:
            rec.get(f"/api/envelopes/{a}", a, f"the {a} analyzer's Envelope")
        samples = rec.get("/api/evidence/samples", "samples", "prepared SYNTHETIC evidence emails")
        rec.get("/api/benchmarks", "benchmarks", "recorded benchmark results as committed")
        rec.get("/api/limitations", "limitations", "LIMITATIONS.md and BENCHMARKS.md")
        rec.get("/api/openapi.json", "openapi", "the API's OpenAPI schema")

        for label, desc, body in RECOMPUTE_SCENARIOS:
            rec.post("/api/recompute", body, label, f"judge mode: {desc}")
        scene = next((s for s in samples["samples"] if s["id"] == "scene-cs-reply" and s["document"]), None)
        if scene is None:
            raise RuntimeError("the demo scene email is unavailable; cannot record the evidence scenarios")
        doc = scene["document"]
        rec.post("/api/evidence/preview", {"document": doc}, "scene_email",
                 "evidence preview of the scripted SYNTHETIC scene email")
        rec.post("/api/compile", {"text": RECOVER_TEXT}, "recover", "compile a minimum-cost recovery request (no execution)")
        rec.post("/api/compile", {"text": AMBIGUOUS_TEXT}, "ambiguous", "an ambiguous request -> needs_human")

        from cpath.demo import JOB_TEXT, SCENE_SUBMITTAL

        rec.post("/api/jobs", {"text": JOB_TEXT, "job_id": CHASE_JOB}, "chase_created",
                 "the chase job runs until it needs human approval; nothing is sent")
        h1 = (client.get(f"/api/jobs/{CHASE_JOB}").json().get("pending_approval") or {}).get("plan_hash")
        if not h1:
            raise RuntimeError("the chase job is not waiting for approval; cannot record the replan story")
        g = human.stage_approval(CHASE_JOB, h1, SIMULATED_APPROVER, "cli:simulated")
        if not g.get("approved"):
            raise RuntimeError(f"simulated approval failed: {g}")
        rec.post(f"/api/jobs/{CHASE_JOB}/events",
                 {"kind": "email_received", "payload": {"document": doc, "submittal_id": SCENE_SUBMITTAL}},
                 "scene_email", "after a SIMULATED human approved the plan, and before the dispatch step, the "
                                "vendor's scripted synthetic email arrives: replan, that approval is invalidated")
        auth = {"X-Human-Token": human.ensure_token()}  # temp token, deleted afterwards; headers are not recorded
        a1 = rec.post(f"/api/jobs/{CHASE_JOB}/advance", {"plan_hash_prefix": h1[:8]}, "advance_stale",
                      "the dispatch step after the evidence: the old approval is void, nothing is sent",
                      headers=auth)
        if a1.get("dispatched"):
            raise RuntimeError(f"a stale approval dispatched messages: {a1}")
        h2 = (client.get(f"/api/jobs/{CHASE_JOB}").json().get("pending_approval") or {}).get("plan_hash")
        if not h2 or h2 == h1:
            raise RuntimeError("the scene email did not change the plan; cannot record the replan story")
        g2 = human.stage_approval(CHASE_JOB, h2, SIMULATED_APPROVER, "cli:simulated")
        if not g2.get("approved"):
            raise RuntimeError(f"simulated approval of the new plan failed: {g2}")
        rec.post(f"/api/jobs/{CHASE_JOB}/advance", {"plan_hash_prefix": h2[:8]}, "advance_approved",
                 "the dispatch step after the NEW plan was approved: each approved email is sent once",
                 headers=auth)
        if restart:
            rec.post(f"/api/jobs/{CHASE_JOB}/restart", {}, "restart",
                     "kill-and-restart simulation of the finished chase job (subprocesses, scratch copy)")
        rec.post("/api/jobs", {"text": RECOVER_TEXT, "job_id": RECOVER_JOB}, "recover_created",
                 "a minimum-cost recovery job, run and recorded")
        diag = client.get("/api/envelopes/diagnose").json()["result"]
        rec.post("/api/verify_certificate", {"certificate": diag["milestones"][0]["certificate"]},
                 "diagnose_certificate", "independent re-check of the diagnose envelope's certificate "
                                         "(result.milestones[0].certificate)")
        opt = ((client.get(f"/api/jobs/{RECOVER_JOB}").json().get("envelope") or {}).get("result") or {})             .get("optimality")
        if opt:
            rec.post("/api/verify_certificate", {"certificate": opt, "job_id": RECOVER_JOB},
                     "recover_job_optimality", "job-aware re-check of the recover job's optimality certificate "
                                               "(envelope.result.optimality, with job_id)")

        jl = rec.get("/api/jobs", "jobs", "every job (final state)")
        for j in jl:
            jid = j["job_id"]
            rec.get(f"/api/jobs/{jid}", jid, "job detail (final state)")
            for part in ("events", "actions", "outbox"):
                rec.get(f"/api/jobs/{jid}/{part}", f"{jid}:{part}", f"job {part} (final state)")

        meta = {"mode": "replay", "commit": commit, "recorded_at": recorded_at}
        manifest = {"meta": meta, "gets": rec.gets,
                    "posts": [{k: p[k] for k in ("path", "body", "file")} for p in rec.posts]}
        index = {"meta": meta, "mapping": MAPPING,
                 "simulated_approvals": ("the chase job's approvals in these fixtures were given in-process by a "
                                         "SIMULATED human (channel cli:simulated), as in the demo, through the same "
                                         "staging path as POST /api/jobs/{id}/approve (record now, dispatch on "
                                         "POST /api/jobs/{id}/advance); the approve endpoint is never recorded "
                                         "and replay mode refuses to approve or advance"),
                 "never_recorded": ["/api/session", "/api/jobs/{id}/approve", "tokens", "cookies", "CSRF values",
                                    "approval signatures"],
                 "entries": rec.entries}
        rec._write("manifest.json", manifest)
        rec._write("INDEX.json", index)
        human_token = (tmp / "human_token").read_text(encoding="utf-8").strip() \
            if (tmp / "human_token").exists() else ""
        leaks = [f.relative_to(out).as_posix() for f in out.rglob("*.json")
                 if human_token and human_token in f.read_text(encoding="utf-8")]
        if leaks:
            shutil.rmtree(out)
            raise RuntimeError(f"the human token leaked into {leaks}; nothing written")
        return index
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(tmp, ignore_errors=True)
