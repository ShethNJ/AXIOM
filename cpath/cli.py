"""CriticalPath command line: the human's side of the runtime.

    python -m cpath.cli serve   [--port 8765]   (local API + built UI on 127.0.0.1; prints a one-time login token)
    python -m cpath.cli run     "<job text>" [--store NAME] [--project P] [--events FILE.json]
    python -m cpath.cli status  <job_store>
    python -m cpath.cli approve <job_store> <plan_hash> [--approver NAME] [--action-id ID] [--yes] [--no-run]
    python -m cpath.cli replay  <job_store>
    python -m cpath.cli ingest  <document.json> [--store NAME] [--job "<job text>"] [--effective-day D]
    python -m cpath.cli mission new|step|run|status|approve ...

`approve` is a HUMAN approval channel (the MCP server has none). It shows the plan and the diff against the
previous plan, then asks you to type the first 8 characters of the plan hash. `--yes` skips the prompt; it
exists only for tests and the scripted demo, and the approval is recorded as given by a SIMULATED human.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from typing import Optional

CONFIRM_CHARS = 8


def _print_plan(p: dict) -> None:
    print(f"Job store : {p['job_store']}  (job {p['job_id']}, status {p['status']})")
    print(f"Plan hash : {p['plan_hash']}")
    d = p.get("plan_diff") or {}
    if d.get("from_hash"):
        print(f"Changes since plan {d['from_hash'][:10]}: added {d.get('added') or []}, "
              f"removed {d.get('removed') or []}, changed {[c['action_id'] for c in d.get('changed') or []]}")
        for c in d.get("changed") or []:
            for line in c.get("body_diff") or []:
                print(f"    {line}")
    print(f"Actions awaiting approval ({len(p['actions'])}):")
    for a in p["actions"]:
        print(f"  - {a['action_id']} -> {a['to']}: {a['subject']}")
    if p.get("already_committed"):
        print(f"Already committed (not affected by this approval): {', '.join(p['already_committed'])}")


def cmd_status(args) -> int:
    from cpath.runtime import service

    print(json.dumps(service.job_status(args.job_store), indent=1, sort_keys=True))
    return 0


def cmd_approve(args) -> int:
    from cpath.runtime import human, service

    pending = service.pending_approval(args.job_store)
    _print_plan(pending)
    current = pending["plan_hash"]
    if human.resolve_hash(args.plan_hash, current) is None:
        print(f"\nREFUSED: {args.plan_hash!r} is not the current plan hash ({current}). Nothing approved.")
        return 2
    if not pending["actions"]:
        print("\nNothing awaits approval.")
        return 0
    if args.yes:
        channel = "cli:simulated"
        print("\nSIMULATED HUMAN: --yes was given (tests / scripted demo only). The approval is recorded as "
              "given by a simulated human, not a person at the keyboard.")
    else:
        if not human.is_interactive():
            print("\nREFUSED: approval needs a person at an interactive terminal (or --yes, which is recorded as a "
                  "simulated human).")
            return 2
        typed = input(f"\nTo approve, type the first {CONFIRM_CHARS} characters of the plan hash: ").strip().lower()
        if typed != current[:CONFIRM_CHARS]:
            print("Not approved (confirmation did not match).")
            return 1
        channel = "cli"
    who = args.approver or getpass.getuser()
    out = human.grant_approval(args.job_store, current, who, channel, action_id=args.action_id,
                               run=not args.no_run, project_path=args.project)
    if not out["approved"]:
        print(f"Not approved: {out['reason']}")
        return 2
    print(f"Approved plan {current[:10]} for {args.action_id!r} by {who} via {channel} (event seq {out['event_seq']}).")
    job = out.get("job")
    if job:
        r = job["result"]
        print(f"Job resumed: status {r.get('status')}, messages sent {r.get('contacts_made')}, "
              f"awaiting approval {len(r.get('awaiting_approval') or [])}.")
    return 0


def _summary(env: dict) -> None:
    r = env.get("result") or {}
    print(f"{env.get('analyzer')}: needs_human={env.get('needs_human')}"
          + (f" ({env.get('reason')})" if env.get("reason") else ""))
    for k in ("job_store", "status", "plan_hash", "contacts_made", "summary"):
        if r.get(k) not in (None, ""):
            print(f"  {k}: {r[k]}")


def cmd_run(args) -> int:
    from cpath.runtime import service

    events = []
    if args.events:
        with open(args.events, encoding="utf-8") as f:
            events = json.load(f)
    env = service.run_any(args.job_text, events, args.store or "", args.project or "")
    if args.json:
        print(json.dumps(env, indent=1, sort_keys=True, default=str))
    else:
        _summary(env)
    return 0


def cmd_replay(args) -> int:
    from cpath.runtime import service

    rep = service.replay(args.job_store)
    print(json.dumps({k: v for k, v in rep.items() if k != "differences"}, indent=1, sort_keys=True))
    for d in rep["differences"]:
        print(f"  [{d['type']}] #{d['index']}: original={d['original']} replay={d['replay']}")
    return 0 if rep["faithful"] else 1


def cmd_ingest(args) -> int:
    from cpath.runtime import service

    with open(args.document, encoding="utf-8") as f:
        doc = json.load(f)
    out = service.ingest_document(doc, args.store or "", args.job or "", args.project or "", args.effective_day)
    print(f"{out['doc_id']} ({out['kind']}) concerns {out['submittals'] or 'no known submittal'}")
    if out.get("job"):
        _summary(out["job"])
    return 0


def cmd_serve(args) -> int:
    from cpath import api
    from cpath.runtime.session import new_login_token

    token = new_login_token()  # kept only as a hash inside the server process
    ui = "the built UI at /" if (api.WEB_DIST / "index.html").exists() else "no built UI (web/dist missing)"
    print(f"CriticalPath control tower: http://{api.HOST}:{args.port}/  ({ui}; API at /api, local only)")
    print("One-time human login token (enter it in the UI to approve actions; valid once, until the server stops):")
    print(f"    {token}")
    print("Do not share it. No endpoint and no MCP tool returns it.", flush=True)
    return api.serve(args.port, login_token=token)


def cmd_mission(args) -> int:
    from cpath.runtime import mission_input
    from cpath.v6 import service as missions

    if args.mission_cmd == "new":
        view = mission_input.call(missions.create_mission, args.objective, mission_input.public_project(args.project))
    else:
        mission_id = mission_input.plain_id(args.mission_id)
        if args.mission_cmd == "step":
            view = mission_input.call(missions.step, mission_id)
        elif args.mission_cmd == "run":
            if not 1 <= args.max_steps <= 1000:
                raise ValueError("--max-steps must be between 1 and 1000")
            view = mission_input.call(missions.run_until_blocked, mission_id, args.max_steps)
        else:
            view = mission_input.call(missions.get_view, mission_id)
    print(json.dumps(view.model_dump(mode="json"), indent=1, sort_keys=True))
    return 0


def cmd_mission_approve(args) -> int:
    from cpath.runtime import human, mission_input
    from cpath.v6 import service as missions

    if not human.is_interactive():
        raise PermissionError("mission approval needs a person at an interactive terminal")
    mission_id = mission_input.plain_id(args.mission_id)
    view = mission_input.call(missions.get_view, mission_id)
    pending = next((item for item in view.pending_approvals
                    if item.id == args.approval_id and item.status == "requested"), None)
    if pending is None:
        raise ValueError("no pending request for that approval id")
    decision = view.last_decision
    action = next((item for item in decision.candidates if item.id == decision.chosen), None) if (
        decision and pending.decision_id == decision.id) else None
    print(json.dumps({"approval_request": pending.model_dump(mode="json"),
                      "action": action.model_dump(mode="json") if action else None}, indent=1))
    if len(pending.plan_hash) < CONFIRM_CHARS:
        raise ValueError("the pending request has no valid plan hash")
    try:
        typed = input(f"Type the first {CONFIRM_CHARS} characters of the plan hash to approve: ").strip().lower()
    except EOFError:
        return 1
    if typed != pending.plan_hash[:CONFIRM_CHARS]:
        print("Confirmation did not match the plan hash.")
        return 1
    who = getpass.getuser()
    with human._verified_mission_human(who, "cli", mission_id, approval_id=pending.id, plan_hash_prefix=typed):
        view = mission_input.call(missions.approve, mission_id, pending.id, who, typed)
    print(json.dumps(view.model_dump(mode="json"), indent=1, sort_keys=True))
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m cpath.cli", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sv = sub.add_parser("serve", help="run the local API (+ web/dist) on 127.0.0.1 and print a one-time login token")
    sv.add_argument("--port", type=int, default=8765)
    sv.set_defaults(fn=cmd_serve)
    r = sub.add_parser("run", help="run any job described in plain English (chase jobs are durable)")
    r.add_argument("job_text")
    r.add_argument("--store", default=None, help="job store name under var/ (default: the job id)")
    r.add_argument("--project", default=None, help="project .json inside the repo (default: the demo project)")
    r.add_argument("--events", default=None, help="JSON file: list of {kind, day, payload} input events")
    r.add_argument("--json", action="store_true", help="print the whole Envelope")
    r.set_defaults(fn=cmd_run)
    rp = sub.add_parser("replay", help="re-run a job's event log into a fresh store and diff the action logs")
    rp.add_argument("job_store")
    rp.set_defaults(fn=cmd_replay)
    i = sub.add_parser("ingest", help="ingest a document (schemas.Document JSON) into a chase job")
    i.add_argument("document")
    i.add_argument("--store", default=None)
    i.add_argument("--job", default=None, help="job text (default: the default chase job when --store is given)")
    i.add_argument("--project", default=None)
    i.add_argument("--effective-day", type=int, default=None)
    i.set_defaults(fn=cmd_ingest)
    s = sub.add_parser("status", help="show a job's saved status")
    s.add_argument("job_store")
    s.set_defaults(fn=cmd_status)
    a = sub.add_parser("approve", help="HUMAN approval of a job's current plan (shows the plan; asks to confirm)")
    a.add_argument("job_store")
    a.add_argument("plan_hash", help="the full plan hash, or at least its first 8 characters")
    a.add_argument("--approver", default=None, help="your name (default: the OS user name)")
    a.add_argument("--action-id", default="*", help="approve one action id, or '*' for the whole plan")
    a.add_argument("--project", default=None, help="project .json inside the repo (default: the job's own)")
    a.add_argument("--no-run", action="store_true", help="record the approval but do not resume the job")
    a.add_argument("--yes", action="store_true",
                   help="skip the confirmation prompt. TESTS / SCRIPTED DEMO ONLY: recorded as a simulated human")
    a.set_defaults(fn=cmd_approve)
    m = sub.add_parser("mission", help="create, advance, inspect or approve a v6 mission")
    mission = m.add_subparsers(dest="mission_cmd", required=True)
    new = mission.add_parser("new", help="create a mission from an objective")
    new.add_argument("objective")
    new.add_argument("--project", default="")
    new.set_defaults(fn=cmd_mission)
    for command, help_text in (("step", "run one mission iteration"), ("run", "run until blocked"),
                               ("status", "show a mission's current view")):
        entry = mission.add_parser(command, help=help_text)
        entry.add_argument("mission_id")
        if command == "run":
            entry.add_argument("--max-steps", default=50, type=int)
        entry.set_defaults(fn=cmd_mission)
    approve = mission.add_parser("approve", help="confirm a pending mission approval at the terminal")
    approve.add_argument("mission_id")
    approve.add_argument("approval_id")
    approve.set_defaults(fn=cmd_mission_approve)
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    args = build_parser().parse_args(argv)
    from cpath.runtime.mission_input import MissionUnavailable
    from cpath.runtime.service import ServiceError
    from cpath.runtime.store import ConcurrentRunError

    try:
        return args.fn(args)
    except (ServiceError, OSError, ValueError, MissionUnavailable, ConcurrentRunError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
