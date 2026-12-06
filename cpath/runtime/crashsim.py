"""Kill-and-restart simulation in a SEPARATE PROCESS (used by POST /api/jobs/{id}/restart).

    python -m cpath.runtime.crashsim --src <job store> --dst <scratch store> --project <repo-relative .json>
                                     [--crash-after K | --crash-before K]

Feeds the source job's recorded events, in their original batches, into the scratch store. With --crash-after K
the process hard-exits (os._exit, no cleanup: like a kill) right after step K commits; with --crash-before K it
dies after step K's side effect but before the step commits (for a send: after the provider accepted the
message). Without a crash flag it runs (resumes) to the end and prints a JSON summary. Exit code 86 = killed.
The source job is never modified.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

KILLED = 86


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m cpath.runtime.crashsim")
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--project", default="")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--crash-after", type=int, default=None)
    g.add_argument("--crash-before", type=int, default=None)
    a = ap.parse_args(argv)

    from cpath.runtime import jobs, service
    from cpath.runtime.replay import _batches
    from cpath.runtime.store import Store

    src = Store(a.src)
    js = src.load_state()
    events = [e for e in src.events() if e.seq < jobs.RUNTIME_SEQ_BASE]
    batches = _batches(src.actions(), max((e.seq for e in events), default=0))
    state = service.job_view(service.load_state(a.project), js.program)
    dst = Store(Path(a.dst), backend=src.backend)
    before = dst.load_state()
    resumed_from = before.step if before is not None else None  # where a restart picks up (None: fresh run)
    signed = bool((js.data or {}).get("signed_only"))
    for upto in batches:
        try:
            jobs.run_job(state, js.program, [e for e in events if e.seq <= upto], dst.dir,
                         require_signed_approvals=signed, crash_after_step=a.crash_after,
                         crash_before_persist=a.crash_before)
        except jobs.CrashForTest:
            sys.stdout.flush()
            os._exit(KILLED)  # a hard kill: no finally blocks, no cleanup
    st = dst.load_state()
    print(json.dumps({"status": st.status if st else None, "step": st.step if st else 0,
                      "resumed_from_step": resumed_from}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
