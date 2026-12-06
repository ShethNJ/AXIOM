"""Construction project -> shared scheduling model (OPT wave, worker B).

from_project(state, capacities, scenario="nominal"|"p50", milestone_ids=None, *, objective="max_lateness",
             deadlines=None, latest_start=None) -> SchedProblem
unsupported(state, capacities) -> list[str]   (empty = every input is modelled exactly)

Mapping (one Task per Activity, same id; integer days):
- durations: "nominal" = Duration.nominal_days; "p50" = the median outcome plus active factor shifts, exactly as
  cpath.engine.scheduler.p50_durations (for a mode: the mode's own median plus the activity's factor shift).
- modes: mode 0 is the activity as planned ("base": Activity.duration / Activity.resources, no extra cost);
  modes 1.. are Activity.modes in order. A Mode with an EMPTY resources dict inherits the activity's resources
  (conservative: an unstated usage never removes a capacity constraint; say {"crane": 0} for none).
- resources: one renewable Resource per ResourceCapacity (several entries for one resource -> the smallest
  capacity). Usage of a resource with no capacity declared is not a constraint and is not modelled.
- precedences: lag_days -> min_lag, max_lag_days -> max_lag. Release: max(release_day, 0).
- milestones (milestone_ids, default all): due = required_day on the milestone's activity (several
  milestones on one activity -> the earliest). `deadlines` {milestone id: day} (a job's Deadline primitives)
  -> hard finish deadline on that activity.
- objective: "max_lateness" (max finish - required day over the milestones), "sum_finish" (sum of milestone
  finishes, one unit of weight per milestone), "makespan" (latest activity finish), or "start_overrun" (sum
  over `latest_start` of max(0, start - latest start); needs latest_start).
- latest_start {activity: day}: with any objective but "start_overrun" a HARD start bound (start <= day);
  with "start_overrun" a soft one, measured by the objective.

Exact encodings with auxiliary tasks (ids start with "~"; never activities; listed in source["aux_tasks"]):
- start anchor "~anchor:A" (zero duration, finish-to-start lag exactly 0 into A, so its start = A's start):
  carries start bounds (latest_start) for single- and multi-mode activities alike.
- booking windows (Activity.windows: A may start only on one of these days, the scheduler's "snap" rule):
  A's allowed start days are W = {w in windows : w >= release}. The anchor is released at min W with a hard
  deadline at max W; a one-day probe "~probe:A" starts exactly with A on a private capacity-1 resource
  "~booking:A", and a fixed blocker "~block:A:k" occupies that resource over every gap between consecutive
  allowed days. So start(A) is in W exactly. No allowed day -> the anchor's window is empty and the solver
  proves infeasibility.
- start_overrun: "~over:A" (zero duration, released at the latest start day, after the anchor, weight 1):
  its earliest finish is max(latest, start(A)), so the sum_finish objective = sum of latest days + overrun.
- horizon: set explicitly to the model.py bound with R = max(release, every booking-window day) (OPT-7).
- With auxiliary tasks present "makespan" is encoded as max_lateness with due 0 on every activity (= the latest
  activity finish), so auxiliary finishes never count.

Not modelled -> unsupported(): ResourceCapacity.windows (their meaning is not fixed by the schema or the
contract), milestones on unknown activities, negative scenario durations, auxiliary-id collisions.
from_project raises UnsupportedProject(reasons) rather than drop any of them.
"""
from __future__ import annotations

from typing import Optional

from cpath.engine.opt.model import Mode, Precedence, Resource, SchedProblem, Task
from cpath.schemas import Duration, ProjectState, ResourceCapacity

AUX = "~"
OBJECTIVES = ("max_lateness", "sum_finish", "makespan", "start_overrun")


class UnsupportedProject(ValueError):
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


def _p50(d: Duration) -> int:
    if d.outcomes and d.probs and len(d.outcomes) == len(d.probs):
        cum = 0.0
        for o, pr in sorted(zip(d.outcomes, d.probs)):
            cum += pr
            if cum >= 0.5 - 1e-12:
                return int(o)
        return int(max(d.outcomes))
    return int(d.nominal_days)


def _shifts(state: ProjectState) -> dict[str, int]:
    shift: dict[str, int] = {}
    for f in state.facts:
        v = f.value
        if isinstance(v, dict) and v.get("kind") == "factor" and float(v.get("p_active") or 0) > 0.5:
            for a, d in (v.get("shift") or {}).items():
                shift[a] = shift.get(a, 0) + int(d)
    return shift


def mode_options(state: ProjectState, scenario: str = "nominal") -> dict[str, list[dict]]:
    """activity id -> [{"id", "duration", "resources", "cost_usd"}] in task-mode order (index 0 = base)."""
    if scenario not in ("p50", "nominal"):
        raise ValueError(f"unknown scenario {scenario}")
    shift = _shifts(state) if scenario == "p50" else {}

    def dur(d: Duration, aid: str) -> int:
        return (_p50(d) + shift.get(aid, 0)) if scenario == "p50" else int(d.nominal_days)

    out = {}
    for a in state.activities:
        base_res = dict(a.resources or {})
        opts = [{"id": "base", "duration": dur(a.duration, a.id), "resources": base_res, "cost_usd": 0.0}]
        for m in a.modes or []:
            opts.append({"id": m.id, "duration": dur(m.duration, a.id),
                         "resources": dict(m.resources) if m.resources else dict(base_res), "cost_usd": m.cost_usd})
        out[a.id] = opts
    return out


def capacity_map(capacities: list[ResourceCapacity]) -> dict[str, int]:
    cap: dict[str, int] = {}
    for c in capacities:
        cap[c.resource] = min(cap.get(c.resource, c.capacity), c.capacity)
    return cap


def unsupported(state: ProjectState, capacities: list[ResourceCapacity], scenario: str = "nominal",
                milestone_ids: Optional[list[str]] = None) -> list[str]:
    out = []
    for c in capacities:
        if c.windows:
            out.append(f"capacity windows on {c.resource} are not modelled (their meaning is not fixed by the schema)")
    acts = {a.id for a in state.activities}
    for a in acts:
        if a.startswith(AUX):
            out.append(f"activity id {a} collides with the auxiliary-task prefix {AUX!r}")
    ms = {m.id: m for m in state.milestones}
    for mid in milestone_ids or list(ms):
        if mid not in ms:
            out.append(f"unknown milestone {mid}")
        elif ms[mid].activity not in acts:
            out.append(f"milestone {mid} is on unknown activity {ms[mid].activity}")
    for p in state.precedences:
        if p.before not in acts or p.after not in acts:
            out.append(f"precedence {p.before}->{p.after} names an unknown activity")
    for aid, opts in mode_options(state, scenario).items():
        for o in opts:
            if o["duration"] < 0:
                out.append(f"{aid} mode {o['id']}: {scenario} duration {o['duration']} < 0")
    return out


def from_project(state: ProjectState, capacities: list[ResourceCapacity], scenario: str = "nominal",
                 milestone_ids: Optional[list[str]] = None, *, objective: str = "max_lateness",
                 deadlines: Optional[dict[str, int]] = None,
                 latest_start: Optional[dict[str, int]] = None) -> SchedProblem:
    if objective not in OBJECTIVES:
        raise ValueError(f"unknown objective {objective}")
    bad = unsupported(state, capacities, scenario, milestone_ids)
    latest_start = dict(latest_start or {})
    acts = {a.id: a for a in state.activities}
    bad += [f"latest start on unknown activity {a}" for a in latest_start if a not in acts]
    if objective == "start_overrun" and not latest_start:
        bad.append("objective start_overrun needs latest_start")
    ms = {m.id: m for m in state.milestones}
    deadlines = dict(deadlines or {})
    bad += [f"deadline on unknown milestone {m}" for m in deadlines if m not in ms]
    if bad:
        raise UnsupportedProject(bad)
    cap = capacity_map(capacities)
    opts = mode_options(state, scenario)
    mids = list(milestone_ids) if milestone_ids is not None else list(ms)
    notes: list[str] = []
    uncapped = sorted({r for a in state.activities for o in opts[a.id] for r, u in o["resources"].items()
                       if u > 0 and r not in cap})
    if uncapped:
        notes.append(f"no capacity declared for {uncapped}: their usage is not a constraint")
    if any(len(v) > 1 for v in opts.values()):
        notes.append("mode 0 = the activity as planned; empty Mode.resources inherit the activity's resources")

    tasks: dict[str, Task] = {}
    for a in state.activities:
        modes = [Mode(duration=o["duration"], demands={r: int(u) for r, u in o["resources"].items()
                                                       if r in cap and u > 0}) for o in opts[a.id]]
        tasks[a.id] = Task(id=a.id, label=a.name, modes=modes, release=max(a.release_day or 0, 0))
    weight: dict[str, int] = {}
    for mid in mids:
        m = ms[mid]
        t = tasks[m.activity]
        t.due = m.required_day if t.due is None else min(t.due, m.required_day)
        weight[m.activity] = weight.get(m.activity, 0) + 1
    for mid, day in deadlines.items():
        t = tasks[ms[mid].activity]
        t.deadline = day if t.deadline is None else min(t.deadline, day)
    if objective == "sum_finish":
        for aid, w in weight.items():
            tasks[aid].weight = w

    precs = [Precedence(before=p.before, after=p.after, min_lag=p.lag_days, max_lag=p.max_lag_days)
             for p in state.precedences]
    resources = [Resource(id=r, capacity=c, label=r) for r, c in cap.items()]
    aux: list[Task] = []

    def anchor(aid: str) -> Task:
        tid = f"{AUX}anchor:{aid}"
        for t in aux:
            if t.id == tid:
                return t
        t = Task(id=tid, modes=[Mode(duration=0)], label=f"start of {aid}")
        aux.append(t)
        precs.append(Precedence(before=tid, after=aid, min_lag=0, max_lag=0))
        return t

    for a in state.activities:
        if not a.windows:
            continue
        rel = max(a.release_day or 0, 0)
        allowed = sorted({int(w) for w in a.windows if w >= rel})
        an = anchor(a.id)
        if not allowed:
            an.release, an.deadline = rel, min(int(w) for w in a.windows)  # empty: proved infeasible downstream
            notes.append(f"{a.id}: no booking window on or after its release day {rel}")
            continue
        an.release = max(an.release, allowed[0])
        an.deadline = allowed[-1] if an.deadline is None else min(an.deadline, allowed[-1])
        if len(allowed) == 1 or allowed[-1] - allowed[0] == len(allowed) - 1:
            continue  # contiguous days: the anchor's [first, last] range is exact
        res = f"{AUX}booking:{a.id}"
        resources.append(Resource(id=res, capacity=1, label=f"booking windows of {a.id}"))
        probe = Task(id=f"{AUX}probe:{a.id}", modes=[Mode(duration=1, demands={res: 1})], label=f"start day of {a.id}")
        aux.append(probe)
        precs.append(Precedence(before=an.id, after=probe.id, min_lag=0, max_lag=0))
        for k, (w0, w1) in enumerate(zip(allowed, allowed[1:])):
            if w1 - w0 > 1:
                aux.append(Task(id=f"{AUX}block:{a.id}:{k}", modes=[Mode(duration=w1 - w0 - 1, demands={res: 1})],
                                release=w0 + 1, deadline=w1, label=f"no booking for {a.id} on days {w0 + 1}..{w1 - 1}"))

    for aid, day in latest_start.items():
        an = anchor(aid)
        if objective == "start_overrun":
            aux.append(Task(id=f"{AUX}over:{aid}", modes=[Mode(duration=0)], release=max(day, 0), weight=1,
                            label=f"latest start of {aid}"))
            precs.append(Precedence(before=an.id, after=f"{AUX}over:{aid}", min_lag=0))
        else:
            an.deadline = day if an.deadline is None else min(an.deadline, day)

    obj = objective
    if objective == "start_overrun":
        obj = "sum_finish"
        for t in tasks.values():
            t.weight = 0
        notes.append("start_overrun = sum_finish of the ~over tasks minus a constant (their release days); "
                     "re-derive it with construction.start_overrun")
    elif objective == "makespan" and aux:
        obj = "max_lateness"
        for t in tasks.values():
            t.due = 0
        notes.append("makespan encoded as max_lateness with due 0 on every activity (auxiliary tasks excluded)")

    all_tasks = list(tasks.values()) + aux
    # horizon per model.py (OPT-7): R = max(release, every booking-window day) + sum of max mode durations +
    # positive min lags + |negative max lags| (+ positive max lags: looser, never needed)
    win_days = [int(w) for a in state.activities for w in (a.windows or [])]
    horizon = (max([0] + [t.release for t in all_tasks] + win_days)
               + sum(max(m.duration for m in t.modes) for t in all_tasks)
               + sum(max(0, pr.min_lag) for pr in precs)
               + sum(abs(pr.max_lag) for pr in precs if pr.max_lag is not None))
    notes.append(f"horizon {horizon}: max release or booking-window day + sum of max mode durations + positive min "
                 "lags + |max lags| (model.py bound)")
    return SchedProblem(name=f"{state.project_id}:{scenario}", kind="construction", tasks=all_tasks, horizon=horizon,
                        precedences=precs, resources=resources, objective=obj,
                        source={"project_id": state.project_id, "scenario": scenario, "objective": objective,
                                "milestones": mids, "aux_tasks": [t.id for t in aux],
                                "mode_ids": {a: [o["id"] for o in v] for a, v in opts.items()},
                                "latest_start": latest_start,
                                "notes": notes})


def start_overrun(problem: SchedProblem, starts: dict[str, int]) -> int:
    """Total days past the latest starts, re-derived from the activity starts (not from the objective)."""
    return sum(max(0, starts[a] - d) for a, d in (problem.source.get("latest_start") or {}).items())
