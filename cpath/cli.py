"""CriticalPath command line: the human's side of the runtime.

    python -m cpath.cli status  <job_store>
    python -m cpath.cli approve <job_store> <plan_hash> [--approver NAME] [--action-id ID] [--yes] [--no-run]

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


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m cpath.cli", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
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
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            pass
    args = build_parser().parse_args(argv)
    from cpath.runtime.service import ServiceError

    try:
        return args.fn(args)
    except ServiceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
