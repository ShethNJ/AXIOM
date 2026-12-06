"""Logistics specialist (objective coordinate_windows): delivery / installation windows and crane bookings.

- Window primitives: the activity must start inside [earliest, latest] (earliest raises its release day).
- Resource capacities: the job's ResourceCapacity primitives, else the project's resource_capacity facts
  (e.g. "one crane on site"), with Activity.resources giving each activity's usage.
- Booking windows (Activity.windows): an activity's start snaps to the next booking day.
- Sequencing: cpath.engine.scheduler.sequence on the NOMINAL durations (the same deterministic durations as
  diagnose / recover), exhaustive over the orders of <= 8 contending activities, ranked by days past the
  windows, then milestone lateness. The result is a partial-order schedule (sequencing arcs) checked
  independently by cpath.engine.checker.verify_sequence.
A window that no order can meet, an unsupported input, or a missed Deadline is handed to a human with the reason.
"""
from __future__ import annotations

from typing import Optional

from cpath.engine import scheduler
from cpath.engine.checker import verify_sequence
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Deadline, Envelope, JobProgram, ProjectState, ResourceCapacity, Window
from cpath.specialists.common import logged, needs_human, prims


def capacities(state: ProjectState, job: Optional[JobProgram]) -> tuple[list[ResourceCapacity], list[str]]:
    caps = prims(job, ResourceCapacity)
    if caps:
        return caps, []
    out, fids = [], []
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "resource_capacity":
            out.append(ResourceCapacity(resource=str(v["resource"]), capacity=int(v["capacity"])))
            fids.append(f.id)
    return out, fids


class LogisticsSpecialist:
    name = "logistics"
    description = ("Coordinate delivery and installation windows and shared equipment (e.g. one crane): finds a "
                   "resource-feasible sequence that meets every window, as a partial-order schedule with an "
                   "independent feasibility check. Synthetic data in this repository.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        return logged(self.name, lambda: self._run(state, job), state, job)

    def _run(self, state: ProjectState, job: Optional[JobProgram]) -> Envelope:
        acts = {a.id: a for a in state.activities}
        wins = prims(job, Window)
        bad = [w.activity for w in wins if w.activity not in acts]
        if bad:
            return needs_human(self.name, f"window on unknown activit{'y' if len(bad) == 1 else 'ies'}: {bad}")
        for w in wins:
            if w.earliest is not None and w.latest is not None and w.earliest > w.latest:
                return needs_human(self.name, f"window for {w.activity} is empty ({w.earliest} > {w.latest})")
        caps, cap_facts = capacities(state, job)
        work = state.model_copy(deep=True)
        wacts = {a.id: a for a in work.activities}
        latest: dict[str, int] = {}
        for w in wins:
            if w.earliest is not None:
                cur = wacts[w.activity].release_day
                wacts[w.activity].release_day = w.earliest if cur is None else max(cur, w.earliest)
            if w.latest is not None:
                latest[w.activity] = min(latest.get(w.activity, w.latest), w.latest)
        seq = scheduler.sequence(work, caps, scenario="nominal", latest_start=latest)
        if seq["status"] not in ("ok", "no_contention"):
            return needs_human(self.name, f"sequencing {seq['status']}: {seq.get('reason', '')}", {"sequence": seq})
        sched = seq["schedule"]
        wrows = []
        for w in wins:
            s = sched[w.activity][0]
            met = (w.earliest is None or s >= w.earliest) and (w.latest is None or s <= w.latest)
            wrows.append({"activity": w.activity, "earliest": w.earliest, "latest": w.latest, "start": s, "met": met})
        deadlines = {d.milestone: d.day for d in prims(job, Deadline) if d.milestone in {m.id for m in state.milestones}}
        fin = {m.id: sched[m.activity][1] for m in state.milestones}
        result = {**seq, "windows": wrows, "finish": fin, "deadlines": deadlines,
                  "milestones": [{"milestone_id": k, "earliest_day": v} for k, v in fin.items()],
                  "capacity_facts": cap_facts, "label": "synthetic logistics data"}
        v = verify_sequence(state, seq)
        problems = [f"{w['activity']} cannot start inside [{w['earliest']}, {w['latest']}]: earliest feasible start "
                    f"is day {w['start']}" for w in wrows if not w["met"]]
        problems += [f"{k} finishes day {fin[k]} > {d}" for k, d in deadlines.items() if fin[k] > d]
        if not v.passed:
            problems.append(f"independent check failed: {v.detail}")
        srcs = {}
        fids = set(cap_facts) | {f for a in state.activities if a.resources or a.windows for f in a.fact_ids}
        for f in state.facts:
            if f.id in fids:
                srcs[(f.source.doc_id, f.source.start, f.source.end)] = f.source
        return Envelope(run_id=new_run_id(), analyzer=self.name, result=result, checks=[v],
                        sources=list(srcs.values()), needs_human=bool(problems),
                        reason="; ".join(problems) if problems else None,
                        assumptions=["nominal (deterministic) durations",
                                     "crane usage and booking windows are synthetic fixture data"],
                        optimality_scope=seq.get("optimality_scope", ""))


register_analyzer(LogisticsSpecialist())
