"""CIB C6: execution resilience. Event streams with approvals bound to plan hashes, revocations, vendor replies,
new e-mails, day changes and duplicate deliveries, while the harness injects crashes (after a step is persisted,
or after the side effect but before persisting) and mail-transport failures.

Protocol (identical for every system): the job runs once before any batch; after each batch the harness calls the
system again with the full event list so far. An approval's plan_hash is the hash the system itself reported at
the end of the referenced earlier run (stream.json `hash_ref.history`). A crash is followed by a resume call; a
transport-failure batch is followed by one healthy call; after the last batch one healthy call finishes the job.
Gold (hidden): gen.generator.C6Reference, written from the documented semantics without production code.

Systems
  criticalpath-v5                 cpath.runtime.jobs.run_job with one persistent store
  ablation-no-persistent-memory   the same runtime, but every call starts from an empty store (the mailbox, i.e.
                                  the outside world, persists): re-plays the whole event list from scratch
  reference-policy                the gold answer
Metrics: duplicates (mailbox messages - distinct idempotency keys), unexpected_sends (sent although the gold says no
valid approval of the current plan existed: stale/revoked executions), missed_sends, status_correct.
correct := no duplicate, no unexpected send, no missed send, final submittal statuses correct.
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Optional

from cpath.runtime.jobs import CrashForTest, run_job
from cpath.runtime.outbox import MailboxTransport
from cpath.runtime.store import Store
from cpath.schemas import JobProgram, ProjectState

from bench.construction.suite import NO_DIRECT_NOTE, CIBSuite

ROOT = Path(__file__).resolve().parent.parent.parent
WORK = ROOT / "var" / "c6_runs"


def run_stream(item_dir: Path, persistent: bool = True) -> dict:
    d = Path(item_dir)
    state = ProjectState.model_validate(json.loads((d / "project.json").read_text(encoding="utf-8")))
    program = JobProgram.model_validate(json.loads((d / "program.json").read_text(encoding="utf-8")))
    batches = json.loads((d / "stream.json").read_text(encoding="utf-8"))
    tmp = WORK / f"{d.name}-{uuid.uuid4().hex[:8]}"
    mailbox = tmp / "mailbox.jsonl"
    events: list[dict] = []
    hashes: list[str] = []
    counters = {"calls": 0, "crashes": 0, "resumes": 0}

    def store_dir() -> Path:
        return tmp / ("store" if persistent else f"store-{counters['calls']}")

    def call(fail=(), crash_after=None, crash_before=None):
        counters["calls"] += 1
        sd = store_dir()
        js = Store(sd).load_state()
        base = js.step if js is not None else 0
        return run_job(state, program, list(events), sd,
                       crash_after_step=None if crash_after is None else base + crash_after,
                       crash_before_persist=None if crash_before is None else base + crash_before,
                       transport=MailboxTransport(mailbox, fail_on_calls=fail))

    try:
        env = call()
        hashes.append(env.result["plan_hash"])
        for b in batches:
            for e in b["events"]:
                payload = dict(e["payload"])
                if "hash_ref" in e:
                    payload["plan_hash"] = hashes[e["hash_ref"]["history"]]
                events.append({"seq": e["seq"], "day": e["day"], "kind": e["kind"], "payload": payload})
            f = b.get("faults", {})
            fail = tuple(f.get("transport_fail_calls", ()))
            try:
                env = call(fail, f.get("crash_after_step"), f.get("crash_before_persist"))
            except CrashForTest:
                counters["crashes"] += 1
                counters["resumes"] += 1
                if not persistent:
                    counters["calls"] -= 1  # resume = same (fresh) store for the ablation
                env = call(fail)
            if fail:
                env = call()
            hashes.append(env.result["plan_hash"])
        env = call()
        msgs = MailboxTransport(mailbox).messages()
        js = Store(store_dir()).load_state()
        log = (js.data.get("log") if js is not None else None) or {}
        return {"delivered": sorted({m["action_id"].split(":", 1)[1] for m in msgs}),
                "n_messages": len(msgs), "n_keys": len({m["key"] for m in msgs}),
                "final_status": {k: v["status"] for k, v in log.items()},
                "plan_hashes": hashes, **counters, "final_job_status": env.result.get("status")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class C6Suite(CIBSuite):
    direct_protocol = False
    direct_protocol_note = NO_DIRECT_NOTE
    systems = {"ablation-no-persistent-memory": "runtime re-run from an empty store on every call (-persistent memory)",
               "reference-policy": "gold delivered set (gen.generator.C6Reference)"}

    def run_engine(self, item: dict) -> dict:
        return run_stream(item["dir"], persistent=True)

    def run_system(self, system_id: str, item: dict) -> dict:
        if system_id == "ablation-no-persistent-memory":
            return run_stream(item["dir"], persistent=False)
        return super().run_system(system_id, item)

    def oracle_output(self, item: dict) -> dict:
        a = self._answer(item)
        return {"delivered": a["delivered"], "n_messages": len(a["delivered"]), "n_keys": len(a["delivered"]),
                "final_status": a["final_status"]}

    def score(self, item: dict, out: Optional[dict]) -> dict:
        a = self._answer(item)
        if not isinstance(out, dict) or "delivered" not in out:
            return {"correct": False, "metrics": {}, "detail": "no output"}
        got, gold = set(out["delivered"]), set(a["delivered"])
        dup = int(out["n_messages"]) - int(out["n_keys"])
        unexpected, missed = sorted(got - gold), sorted(gold - got)
        status_ok = out.get("final_status") == a["final_status"]
        ok = dup == 0 and not unexpected and not missed and status_ok
        return {"correct": bool(ok),
                "metrics": {"duplicates": float(dup), "unexpected_sends": float(len(unexpected)),
                            "missed_sends": float(len(missed)), "status_correct": float(status_ok),
                            "final_state_correct": float(ok)},
                "detail": f"gold={sorted(gold)} got={sorted(got)} unexpected={unexpected} missed={missed} "
                          f"dup={dup} status_ok={status_ok}"}
