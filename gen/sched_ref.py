"""Independent scheduling reference (wOPT-D): verifier, exact solvers and random instance generators.

Works on the PLAIN DICT form of a scheduling problem / solution (the JSON of SchedProblem / SchedSolution:
`model_dump()` output, or a hand-written dict with defaults omitted). It never imports the production package
(check.py enforces this for gen/): everything below is written from the mathematical definitions in the OPT
contract, not from the production solvers or the production checker.

Semantics (integer time; a task in mode m occupies the half-open interval [s, s + d_m)):
- every task gets exactly one start and one mode (`modes` omitted = mode 0); starts are integers >= 0;
- release:   s >= release;                    deadline (hard): s + d <= deadline;
- precedence (before b, after a, min_lag, max_lag): s_a - f_b >= min_lag and, if max_lag is set, <= max_lag;
- renewable capacity: at every integer instant t, the summed demand of tasks with s <= t < f is <= capacity.
  A zero-duration task therefore holds nothing (its interval is empty);
- reference-only task extensions for construction projects (NOT part of the OPT model; used to check
  cpath.engine.scheduler.sequence): "windows" = booking days, the start must be one of them (when the list is
  non-empty); "latest_start" = hard start <= day;
- horizon (if the problem gives one): every finish <= horizon (contract: "an upper bound on every finish the
  solver may use"). The reference treats a given horizon as a hard constraint;
- objective: makespan = max finish (0 with no tasks); max_lateness = max(f - due) over tasks with a due date
  (0 if none); sum_finish = sum of weight * f over tasks with weight > 0. All three are REGULAR (non-decreasing
  in every finish time), which the completeness proofs below rely on.

Differences from the production checker, on purpose: capacities are checked on a per-time-unit resource profile
array (one array cell per unit of time), not on an event sweep; precedences, release and deadlines are checked
per constraint with explicit messages; the objective is recomputed independently.

Exact solvers (three formulations, so that their agreement is evidence):
1. `exhaustive` - depth-first enumeration of the integer grid of (mode, start) for every task, with ONLY sound
   pruning (a pruned node provably has no feasible completion, or no completion better than the incumbent):
   * a simple temporal network (STN) relaxation: all-pairs shortest paths over start/finish nodes with each
     unassigned task's duration relaxed to [min usable duration, max usable duration]; fixing a task pins its
     start and finish through the time origin; an empty window (lb > ub) means no completion satisfies the
     temporal constraints, which every feasible schedule must;
   * per-time-unit capacity profile (adding tasks never lowers the load, so a violated partial schedule stays
     violated);
   * branch and bound with the objective evaluated on the earliest possible finishes (valid lower bound
     because the objectives are regular);
   * modes that can never run (positive duration and a demand above capacity) are dropped.
   Search horizon H (see `ref_horizon`): it is complete by the COMPRESSION LEMMA below.
2. `sgs_exhaustive` - every topological list x every mode vector through the serial schedule generation
   scheme. Complete only for acyclic precedences with min_lag >= 0 and no max lags (proof below); returns None
   when it does not apply.
3. `brute_force` - the literal definition: itertools.product over every (mode, start) for every task, each
   candidate checked by `violations`. Only for tiny instances; used to test 1 and 2.

COMPRESSION LEMMA (why the finite grid [0, H] is complete). Let R = max(0, max release),
H_ref = R + sum_j max_m d_jm + sum_prec max(0, min_lag) + sum_{prec with max_lag} max(0, -max_lag).
Claim: if a feasible schedule exists, one exists with every finish <= H_ref, and for a regular objective an
optimal one exists with every finish <= H_ref.
Proof. Take a feasible schedule S (with its modes). Call the unit [t, t+1) idle if no task has s <= t < f.
Suppose some idle unit has t >= R. Split the tasks into Left = {s <= t} (all finish <= t, because the unit is
idle) and Right = {s >= t + 1}, and move every Right task one unit earlier. Releases stay satisfied (new
s >= t >= R). Capacity: every Left interval ends by t and every moved Right interval starts at >= t, so no new
overlap is created and the load inside each part is unchanged. Deadlines and
the horizon: finishes only decrease. Precedences inside a part are unchanged. For b in Left, a in Right the gap
s_a - f_b drops by one; it was >= 1, so this is safe unless gap == min_lag (then min_lag >= 1 and the idle unit
lies inside [f_b, f_b + min_lag)). For b in Right, a in Left the gap rises by one and was <= -1; this is safe
unless gap == max_lag (then max_lag <= -1 and the unit lies inside [s_a, s_a - max_lag)). So if the move is
blocked, every idle unit at or after R lies in one of the intervals [f_b, f_b + min_lag) (min_lag > 0) or
[s_a, s_a - max_lag) (max_lag < 0), of total length <= sum max(0, min_lag) + sum max(0, -max_lag). Each move
lowers the sum of starts by >= 1, so repeating it terminates in a schedule with no movable idle unit; its
makespan is <= R + (busy units <= sum of durations) + (blocked idle units) <= H_ref. Moves never raise a
finish, so a regular objective never gets worse: applied to an optimal schedule this gives an optimal one
inside [0, H_ref]. With a given horizon the grid is [0, min(horizon, H_ref)]; moves keep the horizon. QED.
Extensions: take R = max(0, max release, every booking-window day). Then every idle unit t >= R has all windowed
tasks in Left (their starts are window days <= R <= t), so no moved task has a window; moves only lower starts,
so hard latest starts stay met. The proof is otherwise unchanged.

SGS LEMMA (completeness of `sgs_exhaustive`, acyclic, min_lag >= 0, no max lags, regular objective). Let S* be
optimal with modes M*. List the tasks by (s*_j, topological rank). Run the serial scheme with M*: each task j in
list order gets the earliest t >= max(release_j, f'_i + lag for its predecessors) at which it fits in the
capacity profile of the already scheduled tasks. Induction: s'_j <= s*_j. Predecessors precede j in the list
(min_lag >= 0 gives s*_j >= s*_i, ties broken topologically) and f'_i <= f*_i, so s*_j is precedence- and
release-feasible. For capacity, any earlier-listed task i is running in S' at a time u >= s*_j only if
u < s'_i + d_i <= s*_i + d_i, and since s*_i <= s*_j <= u it is running at u in S* too: the load S' puts on
[s*_j, ...) is a subset of the load S* puts there, so j fits at s*_j. Hence t <= s*_j; finishes, deadlines and
the horizon only improve, and obj(S') <= obj(S*). So the minimum over all topological lists and mode vectors
is the optimum, and if no list yields a feasible schedule the instance is infeasible. QED. (With a precedence
cycle - legal when every task on it has duration 0 and lags 0 - or with max lags, the lemma does not apply.)
"""
from __future__ import annotations

import itertools
import random
from typing import Any, Optional

OBJECTIVES = ("makespan", "max_lateness", "sum_finish")
_BIG = 10 ** 9


class OutsideModel(ValueError):
    """The problem uses something the OPT model does not define (the reference refuses, never guesses)."""


class LimitExceeded(RuntimeError):
    """The exact search hit its node limit: no proof either way."""


class _Infeasible(Exception):
    pass


# ----------------------------------------------------------------------------------------------- normalise
def normalize(problem: dict) -> dict:
    """Plain dict with every default filled in (the defaults of the OPT model)."""
    p = dict(problem)
    tasks = []
    for t in p.get("tasks", []):
        modes = [{"duration": m.get("duration", 0), "demands": dict(m.get("demands") or {})} for m in t.get("modes", [])]
        tasks.append({"id": t["id"], "modes": modes, "release": t.get("release", 0) or 0,
                      "deadline": t.get("deadline"), "due": t.get("due"), "weight": t.get("weight", 0) or 0,
                      "windows": sorted(set(t.get("windows") or [])), "latest_start": t.get("latest_start")})
    precs = [{"before": q["before"], "after": q["after"], "min_lag": q.get("min_lag", 0) or 0,
              "max_lag": q.get("max_lag")} for q in p.get("precedences", [])]
    res = [{"id": r["id"], "capacity": r["capacity"]} for r in p.get("resources", [])]
    return {"tasks": tasks, "precedences": precs, "resources": res,
            "objective": p.get("objective", "makespan") or "makespan", "horizon": p.get("horizon"), "_normalized": True}


def model_issues(problem: dict) -> list[str]:
    """Things outside the OPT model. An exact solver must refuse these (status 'unsupported'), not drop them."""
    p = normalize(problem)
    out: list[str] = []
    ids = [t["id"] for t in p["tasks"]]
    if len(set(ids)) != len(ids):
        out.append("duplicate task ids")
    rids = [r["id"] for r in p["resources"]]
    if len(set(rids)) != len(rids):
        out.append("duplicate resource ids")
    for r in p["resources"]:
        if r["capacity"] < 0:
            out.append(f"resource {r['id']}: negative capacity")
    known = set(ids)
    for t in p["tasks"]:
        if not t["modes"]:
            out.append(f"{t['id']}: no modes")
        for k, m in enumerate(t["modes"]):
            if m["duration"] < 0:
                out.append(f"{t['id']} mode {k}: negative duration")
            for r, u in m["demands"].items():
                if u < 0:
                    out.append(f"{t['id']} mode {k}: negative demand on {r}")
                elif u > 0 and r not in rids:
                    out.append(f"{t['id']} mode {k}: demand on undeclared resource {r}")
    for q in p["precedences"]:
        for end in ("before", "after"):
            if q[end] not in known:
                out.append(f"precedence {q['before']}->{q['after']}: unknown task {q[end]}")
    if p["objective"] not in OBJECTIVES:
        out.append(f"objective {p['objective']!r} not in the model")
    return out


def objective_of(p: dict, fin: dict[str, int]) -> int:
    """Objective of a complete schedule given its finish times (p normalised)."""
    if p["objective"] == "makespan":
        return max(fin.values(), default=0)
    if p["objective"] == "max_lateness":
        lates = [fin[t["id"]] - t["due"] for t in p["tasks"] if t["due"] is not None]
        return max(lates) if lates else 0
    return sum(t["weight"] * fin[t["id"]] for t in p["tasks"] if t["weight"] > 0)


# ------------------------------------------------------------------------------------------------ verifier
def violations(problem: dict, starts: dict, modes: Optional[dict] = None) -> tuple[list[str], Optional[int]]:
    """Every violated constraint of the schedule (empty list = feasible) and its objective (None if the
    schedule is not even complete)."""
    p = problem if problem.get("_normalized") else normalize(problem)
    modes = modes or {}
    out: list[str] = [] if p.get("_issues_checked") else [f"problem outside the model: {x}" for x in model_issues(p)]
    ids = [t["id"] for t in p["tasks"]]
    idset = set(ids)
    for k in starts:
        if k not in idset:
            out.append(f"start given for unknown task {k}")
    for k in modes:
        if k not in idset:
            out.append(f"mode given for unknown task {k}")
    missing = [i for i in ids if i not in starts]
    if missing:
        out.append(f"tasks without a start: {missing[:5]}")
        return out, None
    caps = {r["id"]: r["capacity"] for r in p["resources"]}
    st: dict[str, int] = {}
    fin: dict[str, int] = {}
    chosen: dict[str, dict] = {}
    for t in p["tasks"]:
        tid = t["id"]
        s, m = starts[tid], modes.get(tid, 0)
        if isinstance(s, bool) or not isinstance(s, int):
            out.append(f"{tid}: start {s!r} is not an integer")
            return out, None
        if isinstance(m, bool) or not isinstance(m, int) or not 0 <= m < len(t["modes"]):
            out.append(f"{tid}: mode {m!r} does not exist (task has {len(t['modes'])})")
            return out, None
        mode = t["modes"][m]
        st[tid], fin[tid], chosen[tid] = s, s + mode["duration"], mode
        if s < 0:
            out.append(f"{tid}: start {s} < 0")
        if s < t["release"]:
            out.append(f"{tid}: start {s} before release {t['release']}")
        if t["windows"] and s not in t["windows"]:
            out.append(f"{tid}: start {s} is not a booking-window day {t['windows'][:8]}")
        if t["latest_start"] is not None and s > t["latest_start"]:
            out.append(f"{tid}: start {s} after latest start {t['latest_start']}")
        if t["deadline"] is not None and fin[tid] > t["deadline"]:
            out.append(f"{tid}: finish {fin[tid]} after deadline {t['deadline']}")
        if p["horizon"] is not None and fin[tid] > p["horizon"]:
            out.append(f"{tid}: finish {fin[tid]} beyond the given horizon {p['horizon']}")
    for q in p["precedences"]:
        b, a = q["before"], q["after"]
        if b not in idset or a not in idset:
            continue  # reported by model_issues
        gap = st[a] - fin[b]
        if gap < q["min_lag"]:
            out.append(f"precedence {b}->{a}: start-gap {gap} < min_lag {q['min_lag']}")
        if q["max_lag"] is not None and gap > q["max_lag"]:
            out.append(f"precedence {b}->{a}: start-gap {gap} > max_lag {q['max_lag']}")
    # per-time-unit resource profile: one cell per unit [t, t+1)
    lo = min([0] + list(st.values()))
    T = max([0] + list(fin.values()))
    profile = {r: [0] * (T - lo) for r in caps}
    for tid, mode in chosen.items():
        for r, u in mode["demands"].items():
            if u <= 0 or r not in profile:
                continue  # undeclared resources: reported by model_issues
            row = profile[r]
            for t in range(st[tid], fin[tid]):
                row[t - lo] += u
    for r, row in profile.items():
        over = [(t + lo, x) for t, x in enumerate(row) if x > caps[r]]
        if over:
            t, x = over[0]
            out.append(f"resource {r}: load {x} > capacity {caps[r]} during [{t}, {t + 1}) ({len(over)} units over)")
    return out, objective_of(p, fin)


INFEASIBLE = "infeasible"


def verify(problem: dict, solution: dict, optimum: Any = None) -> tuple[bool, list[str], Optional[int]]:
    """Check a solver's answer. `optimum` = the exact optimum when known (an int), INFEASIBLE when infeasibility
    is proved, None when unknown. Returns (ok, violations, objective recomputed from the schedule or None).

    For status optimal/feasible: the schedule satisfies every constraint; the reported objective equals the
    recomputed one; bound <= objective; and with a known optimum: bound <= optimum, objective >= optimum, and
    "optimal" only if objective == optimum. For status infeasible: not contradicted by a known optimum. For any
    status: a reported bound never exceeds a known optimum."""
    p = normalize(problem)
    status = solution.get("status")
    bound = solution.get("bound")
    out: list[str] = []
    obj: Optional[int] = None
    if status in ("optimal", "feasible"):
        out, obj = violations(p, solution.get("starts") or {}, solution.get("modes") or {})
        rep = solution.get("objective")
        if obj is not None:
            if rep is not None and rep != obj:
                out.append(f"reported objective {rep} != recomputed {obj}")
            if bound is not None and bound > obj:
                out.append(f"bound {bound} > objective {obj} of its own schedule")
            if optimum == INFEASIBLE:
                out.append("a schedule was returned for an instance the reference proved infeasible")
            elif optimum is not None:
                if obj < optimum and not out:
                    out.append(f"objective {obj} below the exact optimum {optimum} (reference defect?)")
                if status == "optimal" and obj != optimum:
                    out.append(f"status optimal but objective {obj} != exact optimum {optimum}")
    elif status == "infeasible":
        if optimum is not None and optimum != INFEASIBLE:
            out.append(f"status infeasible but the reference found a schedule with objective {optimum}")
    elif status not in ("unknown", "unsupported", "error"):
        out.append(f"status {status!r} is not a contract status")
    if bound is not None and optimum is not None and optimum != INFEASIBLE and bound > optimum:
        out.append(f"bound {bound} > exact optimum {optimum}")
    return (not out), out, obj


# --------------------------------------------------------------------------------------------- exact solve
def ref_horizon(problem: dict) -> int:
    """H of the compression lemma (min with a given horizon)."""
    p = normalize(problem)
    R = max([0] + [t["release"] for t in p["tasks"]] + [w for t in p["tasks"] for w in t["windows"]])
    H = R + sum(max(m["duration"] for m in t["modes"]) for t in p["tasks"] if t["modes"])
    H += sum(max(0, q["min_lag"]) for q in p["precedences"])
    H += sum(max(0, -q["max_lag"]) for q in p["precedences"] if q["max_lag"] is not None)
    if p["horizon"] is not None:
        H = min(H, p["horizon"])
    return H


def _usable_modes(p: dict) -> list[list[int]]:
    caps = {r["id"]: r["capacity"] for r in p["resources"]}
    out = []
    for t in p["tasks"]:
        ok = []
        for k, m in enumerate(t["modes"]):
            if m["duration"] == 0 or all(u <= caps.get(r, 0) for r, u in m["demands"].items() if u > 0):
                ok.append(k)
        out.append(ok)
    return out


def _result(status: str, objective=None, starts=None, modes=None, nodes=0, horizon=None, method="") -> dict:
    return {"status": status, "objective": objective, "starts": starts or {}, "modes": modes or {},
            "nodes": nodes, "horizon": horizon, "method": method}


def exhaustive(problem: dict, limit: int = 2_000_000) -> dict:
    """Exact optimum by complete grid enumeration with sound pruning (see the module docstring).
    Returns {"status": "optimal"|"infeasible", "objective", "starts", "modes", "nodes", "horizon", "method"}.
    Raises OutsideModel for problems outside the model and LimitExceeded past `limit` search nodes."""
    issues = model_issues(problem)
    if issues:
        raise OutsideModel("; ".join(issues))
    p = normalize(problem)
    tasks = p["tasks"]
    n = len(tasks)
    H = ref_horizon(p)
    if n == 0:
        return _result("optimal", 0, nodes=1, horizon=H, method="exhaustive-grid")
    if H < 0:
        return _result("infeasible", nodes=1, horizon=H, method="exhaustive-grid")
    usable = _usable_modes(p)
    if any(not u for u in usable):
        return _result("infeasible", nodes=1, horizon=H, method="exhaustive-grid")
    idx = {t["id"]: i for i, t in enumerate(tasks)}
    caps = {r["id"]: r["capacity"] for r in p["resources"]}
    dur = [[m["duration"] for m in t["modes"]] for t in tasks]
    allowed = [set(t["windows"]) if t["windows"] else None for t in tasks]
    dem = [[{r: u for r, u in m["demands"].items() if u > 0} for m in t["modes"]] for t in tasks]
    V = 2 * n  # node 2i = start of task i, 2i+1 = finish of task i
    INF = _BIG
    D = [[INF] * V for _ in range(V)]  # D[u][v]: x_v - x_u <= D[u][v]
    for v in range(V):
        D[v][v] = 0
    for i in range(n):
        ds = [dur[i][k] for k in usable[i]]
        D[2 * i][2 * i + 1] = min(D[2 * i][2 * i + 1], max(ds))
        D[2 * i + 1][2 * i] = min(D[2 * i + 1][2 * i], -min(ds))
    for q in p["precedences"]:
        b, a = idx[q["before"]], idx[q["after"]]
        # s_a - f_b >= min_lag  <=>  f_b - s_a <= -min_lag
        D[2 * a][2 * b + 1] = min(D[2 * a][2 * b + 1], -q["min_lag"])
        if q["max_lag"] is not None:
            D[2 * b + 1][2 * a] = min(D[2 * b + 1][2 * a], q["max_lag"])
    for k in range(V):
        Dk = D[k]
        for u in range(V):
            duk = D[u][k]
            if duk >= INF:
                continue
            Du = D[u]
            for v in range(V):
                if Dk[v] < INF and duk + Dk[v] < Du[v]:
                    Du[v] = duk + Dk[v]
    if any(D[v][v] < 0 for v in range(V)):
        return _result("infeasible", nodes=1, horizon=H, method="exhaustive-grid")
    L0 = [0] * V
    U0 = [H] * V
    for i, t in enumerate(tasks):
        L0[2 * i] = max(0, t["release"])
        if t["latest_start"] is not None:
            U0[2 * i] = min(H, t["latest_start"])
        if t["deadline"] is not None:
            U0[2 * i + 1] = min(H, t["deadline"])
    lb = [max(L0[w] - D[v][w] for w in range(V) if D[v][w] < INF) for v in range(V)]
    ub = [min(U0[w] + D[w][v] for w in range(V) if D[w][v] < INF) for v in range(V)]
    if any(lb[v] > ub[v] for v in range(V)):
        return _result("infeasible", nodes=1, horizon=H, method="exhaustive-grid")

    obj_kind = p["objective"]
    dues = [t["due"] for t in tasks]
    wts = [t["weight"] for t in tasks]

    def obj_lb(lbv: list[int]) -> int:
        if obj_kind == "makespan":
            return max(lbv[2 * i + 1] for i in range(n))
        if obj_kind == "max_lateness":
            xs = [lbv[2 * i + 1] - dues[i] for i in range(n) if dues[i] is not None]
            return max(xs) if xs else 0
        return sum(wts[i] * lbv[2 * i + 1] for i in range(n) if wts[i] > 0)

    profile = {r: [0] * (H + 1) for r in caps}
    best: dict[str, Any] = {"obj": None, "starts": None, "modes": None}
    cur_s: dict[int, int] = {}
    cur_m: dict[int, int] = {}
    nodes = [0]

    def fits(i: int, k: int, s: int) -> bool:
        for r, u in dem[i][k].items():
            row, cap = profile[r], caps[r]
            for t in range(s, s + dur[i][k]):
                if row[t] + u > cap:
                    return False
        return True

    def place(i: int, k: int, s: int, sign: int) -> None:
        for r, u in dem[i][k].items():
            row = profile[r]
            for t in range(s, s + dur[i][k]):
                row[t] += sign * u

    def dfs(lbv: list[int], ubv: list[int], free: list[int]) -> None:
        nodes[0] += 1
        if nodes[0] > limit:
            raise LimitExceeded(f"exhaustive: more than {limit} nodes")
        val = obj_lb(lbv)
        if best["obj"] is not None and val >= best["obj"]:
            return
        if not free:
            best["obj"] = val
            best["starts"] = {tasks[i]["id"]: cur_s[i] for i in range(n)}
            best["modes"] = {tasks[i]["id"]: cur_m[i] for i in range(n)}
            return
        j = min(free, key=lambda i: (lbv[2 * i], ubv[2 * i] - lbv[2 * i], i))
        rest = [i for i in free if i != j]
        S, F = 2 * j, 2 * j + 1
        for k in usable[j]:
            d = dur[j][k]
            lo = max(lbv[S], lbv[F] - d)
            hi = min(ubv[S], ubv[F] - d)
            for s in range(lo, hi + 1):
                if allowed[j] is not None and s not in allowed[j]:
                    continue
                if not fits(j, k, s):
                    continue
                f = s + d
                DS, DF = D[S], D[F]
                nlb = [0] * V
                nub = [0] * V
                ok = True
                for v in range(V):
                    a = ubv[v]
                    x = DS[v]
                    if x < INF and s + x < a:
                        a = s + x
                    x = DF[v]
                    if x < INF and f + x < a:
                        a = f + x
                    b = lbv[v]
                    x = D[v][S]
                    if x < INF and s - x > b:
                        b = s - x
                    x = D[v][F]
                    if x < INF and f - x > b:
                        b = f - x
                    if b > a:
                        ok = False
                        break
                    nlb[v], nub[v] = b, a
                if not ok:
                    continue
                place(j, k, s, 1)
                cur_s[j], cur_m[j] = s, k
                dfs(nlb, nub, rest)
                place(j, k, s, -1)
                del cur_s[j], cur_m[j]

    dfs(lb, ub, list(range(n)))
    if best["obj"] is None:
        return _result("infeasible", nodes=nodes[0], horizon=H, method="exhaustive-grid")
    viol, obj = violations(p, best["starts"], best["modes"])
    if viol or obj != best["obj"]:  # belt and braces: the witness must pass the verifier
        raise AssertionError(f"exhaustive produced an invalid witness: {viol} obj {obj} vs {best['obj']}")
    return _result("optimal", obj, best["starts"], best["modes"], nodes[0], H, "exhaustive-grid")


def _topo_orders(n: int, preds: list[set[int]]):
    placed: list[int] = []
    used = [False] * n

    def rec():
        if len(placed) == n:
            yield list(placed)
            return
        for i in range(n):
            if not used[i] and preds[i] <= set(placed):
                used[i] = True
                placed.append(i)
                yield from rec()
                placed.pop()
                used[i] = False
    yield from rec()


def sgs_exhaustive(problem: dict, limit: int = 2_000_000) -> Optional[dict]:
    """Exact optimum by serial SGS over every topological list x every mode vector (SGS lemma). Returns None
    when the lemma does not apply (max lags, negative min lags, precedence cycles)."""
    issues = model_issues(problem)
    if issues:
        raise OutsideModel("; ".join(issues))
    p = normalize(problem)
    if any(q["max_lag"] is not None or q["min_lag"] < 0 for q in p["precedences"]) or \
            any(t["windows"] or t["latest_start"] is not None for t in p["tasks"]):
        return None
    tasks = p["tasks"]
    n = len(tasks)
    idx = {t["id"]: i for i, t in enumerate(tasks)}
    preds: list[set[int]] = [set() for _ in range(n)]
    for q in p["precedences"]:
        if q["before"] == q["after"]:
            return None
        preds[idx[q["after"]]].add(idx[q["before"]])
    # cycle check (Kahn)
    indeg = [len(x) for x in preds]
    succ: list[list[int]] = [[] for _ in range(n)]
    for a in range(n):
        for b in preds[a]:
            succ[b].append(a)
    stack = [i for i in range(n) if indeg[i] == 0]
    seen = 0
    while stack:
        i = stack.pop()
        seen += 1
        for a in succ[i]:
            indeg[a] -= 1
            if indeg[a] == 0:
                stack.append(a)
    if seen != n:
        return None
    H = ref_horizon(p)
    caps = {r["id"]: r["capacity"] for r in p["resources"]}
    lags: dict[tuple[int, int], int] = {}
    for q in p["precedences"]:
        key = (idx[q["before"]], idx[q["after"]])
        lags[key] = max(lags.get(key, q["min_lag"]), q["min_lag"])
    in_lags = [[(b, lag) for (b, a), lag in lags.items() if a == i] for i in range(n)]
    best_obj, best_s, best_m, count = None, None, None, 0
    mode_space = [range(len(t["modes"])) for t in tasks]
    for order in _topo_orders(n, preds):
        for mv in itertools.product(*mode_space):
            count += 1
            if count > limit:
                raise LimitExceeded(f"sgs: more than {limit} (list, mode) pairs")
            profile = {r: [0] * max(H, 0) for r in caps}
            s_of: dict[int, int] = {}
            f_of: dict[int, int] = {}
            ok = True
            for i in order:
                t = tasks[i]
                d = t["modes"][mv[i]]["duration"]
                dem = {r: u for r, u in t["modes"][mv[i]]["demands"].items() if u > 0}
                est = max([0, t["release"]] + [f_of[b] + lag for b, lag in in_lags[i]])
                cap_end = H if t["deadline"] is None else min(H, t["deadline"])
                start = None
                for s in range(est, cap_end - d + 1):
                    if all(profile[r][x] + u <= caps[r] for r, u in dem.items() for x in range(s, s + d)):
                        start = s
                        break
                if start is None:
                    ok = False
                    break
                for r, u in dem.items():
                    for x in range(start, start + d):
                        profile[r][x] += u
                s_of[i], f_of[i] = start, start + d
            if not ok:
                continue
            fin = {tasks[i]["id"]: f_of[i] for i in range(n)}
            obj = objective_of(p, fin)
            if best_obj is None or obj < best_obj:
                best_obj = obj
                best_s = {tasks[i]["id"]: s_of[i] for i in range(n)}
                best_m = {tasks[i]["id"]: mv[i] for i in range(n)}
    if best_obj is None:
        return _result("infeasible", nodes=count, horizon=H, method="sgs")
    return _result("optimal", best_obj, best_s, best_m, count, H, "sgs")


def brute_force(problem: dict, max_candidates: int = 300_000, extra: int = 0) -> Optional[dict]:
    """The literal definition: every (mode, start) combination on [0, H + extra] checked by `violations`
    (extra > 0 tests the compression lemma). Returns None if the candidate space exceeds max_candidates."""
    issues = model_issues(problem)
    if issues:
        raise OutsideModel("; ".join(issues))
    p = dict(normalize(problem), _issues_checked=True)
    H = ref_horizon(p) + extra
    tasks = p["tasks"]
    choices = []
    total = 1
    for t in tasks:
        c = [(k, s) for k, m in enumerate(t["modes"]) for s in range(0, max(H - m["duration"], -1) + 1)]
        choices.append(c)
        total *= max(len(c), 1)
    if total > max_candidates:
        return None
    best = None
    for combo in itertools.product(*choices):
        starts = {t["id"]: c[1] for t, c in zip(tasks, combo)}
        modes = {t["id"]: c[0] for t, c in zip(tasks, combo)}
        v, obj = violations(p, starts, modes)
        if not v and (best is None or obj < best["objective"]):
            best = _result("optimal", obj, starts, modes, total, H, "brute-force")
    return best or _result("infeasible", nodes=total, horizon=H, method="brute-force")


# ------------------------------------------------------------------------------------------ generators
def _task(tid: str, modes: list[tuple[int, dict]], **kw) -> dict:
    t = {"id": tid, "modes": [{"duration": d, "demands": dict(dm)} for d, dm in modes]}
    t.update({k: v for k, v in kw.items() if v is not None})
    return t


def _random_dag(rng: random.Random, n: int, p_edge: float) -> list[tuple[int, int]]:
    order = list(range(n))
    rng.shuffle(order)
    return [(order[i], order[j]) for i in range(n) for j in range(i + 1, n) if rng.random() < p_edge]


def gen_jobshop(seed: int) -> dict:
    """Job shop: jobs are chains of single-mode steps, each needs 1 unit of a capacity-1 machine."""
    rng = random.Random(("jobshop", seed).__repr__())
    n_m = rng.randint(2, 3)
    n_j = rng.randint(2, 3)
    tasks, precs = [], []
    total = 0
    for j in range(n_j):
        machines = list(range(n_m))
        rng.shuffle(machines)
        steps = machines[: rng.randint(1, n_m)]
        if total + len(steps) > 7:
            steps = steps[: max(1, 7 - total)]
        total += len(steps)
        prev = None
        for k, m in enumerate(steps):
            tid = f"j{j}s{k}"
            d = rng.choice([0, 1, 2, 3, 4, 5]) if rng.random() < 0.1 else rng.randint(1, 5)
            tasks.append(_task(tid, [(d, {f"M{m}": 1})]))
            if prev:
                precs.append({"before": prev, "after": tid})
            prev = tid
    return {"name": f"ref-jobshop-{seed}", "kind": "jobshop", "tasks": tasks, "precedences": precs,
            "resources": [{"id": f"M{m}", "capacity": 1} for m in range(n_m)], "objective": "makespan"}


def gen_rcpsp(seed: int) -> dict:
    """Single-mode RCPSP: random DAG, 1-2 cumulative resources, durations 0-4."""
    rng = random.Random(("rcpsp", seed).__repr__())
    n = rng.randint(3, 7)
    res = [{"id": f"R{r}", "capacity": rng.randint(1, 4)} for r in range(rng.randint(1, 2))]
    tasks = []
    for i in range(n):
        dm = {r["id"]: rng.randint(0, r["capacity"]) for r in res if rng.random() < 0.8}
        tasks.append(_task(f"t{i}", [(rng.choice([0, 1, 1, 2, 2, 3, 4]), dm)]))
    precs = [{"before": f"t{b}", "after": f"t{a}"} for b, a in _random_dag(rng, n, 0.25)]
    return {"name": f"ref-rcpsp-{seed}", "kind": "rcpsp", "tasks": tasks, "precedences": precs, "resources": res,
            "objective": "makespan"}


def gen_mrcpsp(seed: int) -> dict:
    """Multi-mode RCPSP: 1-3 modes per task trading duration against demand."""
    rng = random.Random(("mrcpsp", seed).__repr__())
    n = rng.randint(3, 6)
    res = [{"id": f"R{r}", "capacity": rng.randint(1, 3)} for r in range(rng.randint(1, 2))]
    tasks = []
    for i in range(n):
        modes = []
        for k in range(rng.randint(1, 3)):
            d = rng.randint(1, 4)
            dm = {r["id"]: max(0, min(r["capacity"], rng.randint(0, 3) - (d - 2))) for r in res}
            modes.append((d, dm))
        tasks.append(_task(f"t{i}", modes))
    precs = [{"before": f"t{b}", "after": f"t{a}"} for b, a in _random_dag(rng, n, 0.25)]
    return {"name": f"ref-mrcpsp-{seed}", "kind": "mrcpsp", "tasks": tasks, "precedences": precs, "resources": res,
            "objective": rng.choice(["makespan", "makespan", "sum_finish"])}


def gen_lags(seed: int) -> dict:
    """Generalised precedences: min lags (some negative), max lags (some negative), releases, hard deadlines,
    zero-duration tasks, all three objectives. A fair share of these is infeasible on purpose."""
    rng = random.Random(("lags", seed).__repr__())
    n = rng.randint(3, 6)
    res = [{"id": "R0", "capacity": rng.randint(1, 3)}]
    if rng.random() < 0.4:
        res.append({"id": "R1", "capacity": rng.randint(1, 2)})
    tasks = []
    for i in range(n):
        modes = []
        for _ in range(1 if rng.random() < 0.7 else 2):
            d = rng.choice([0, 1, 2, 3])
            modes.append((d, {r["id"]: rng.randint(0, r["capacity"]) for r in res}))
        kw = {}
        if rng.random() < 0.3:
            kw["release"] = rng.randint(0, 4)
        if rng.random() < 0.25:
            kw["deadline"] = rng.randint(2, 10)
        if rng.random() < 0.6:
            kw["due"] = rng.randint(0, 8)
        kw["weight"] = rng.choice([0, 1, 1, 2, 3])
        tasks.append(_task(f"t{i}", modes, **kw))
    precs = []
    for b, a in _random_dag(rng, n, 0.3):
        q = {"before": f"t{b}", "after": f"t{a}", "min_lag": rng.choice([0, 0, 0, 1, 2, -1])}
        if rng.random() < 0.4:
            q["max_lag"] = q["min_lag"] + rng.randint(0, 3)
        precs.append(q)
    if rng.random() < 0.2 and n >= 2:  # a backwards max-lag edge (start-start style coupling)
        precs.append({"before": "t1", "after": "t0", "min_lag": -6, "max_lag": rng.randint(-2, 2)})
    return {"name": f"ref-lags-{seed}", "kind": "generic", "tasks": tasks, "precedences": precs, "resources": res,
            "objective": rng.choice(OBJECTIVES)}


def gen_jobshop_extras(seed: int) -> dict:
    """Job-shop STRUCTURE (single mode, unit demand on capacity-1 machines, plain precedences) but with the
    features a job-shop-only solver could silently drop: releases, hard deadlines, due dates / max_lateness,
    weights / sum_finish, non-chain (DAG) precedences, zero durations."""
    rng = random.Random(("jsx", seed).__repr__())
    n_m = rng.randint(1, 3)
    n = rng.randint(3, 6)
    tasks = []
    for i in range(n):
        kw = {"weight": rng.randint(0, 3)}
        if rng.random() < 0.4:
            kw["release"] = rng.randint(0, 5)
        if rng.random() < 0.2:
            kw["deadline"] = rng.randint(3, 14)
        if rng.random() < 0.7:
            kw["due"] = rng.randint(1, 10)
        tasks.append(_task(f"t{i}", [(rng.choice([0, 1, 2, 3, 4]), {f"M{rng.randrange(n_m)}": 1})], **kw))
    precs = [{"before": f"t{b}", "after": f"t{a}"} for b, a in _random_dag(rng, n, 0.3)]
    return {"name": f"ref-jsx-{seed}", "kind": "jobshop", "tasks": tasks, "precedences": precs,
            "resources": [{"id": f"M{m}", "capacity": 1} for m in range(n_m)],
            "objective": rng.choice(OBJECTIVES)}


GENERATORS = {"jobshop": gen_jobshop, "rcpsp": gen_rcpsp, "mrcpsp": gen_mrcpsp, "lags": gen_lags,
              "jobshop_extras": gen_jobshop_extras}


def gen_any(seed: int) -> tuple[str, dict]:
    """Family chosen by seed (round robin), instance by seed."""
    fams = list(GENERATORS)
    fam = fams[seed % len(fams)]
    return fam, GENERATORS[fam](seed)


# ------------------------------------------------------------------------------- construction projects
def gen_construction(seed: int) -> tuple[dict, list[dict], dict]:
    """A small construction project as plain data: (ProjectState dict, capacities, latest_start). Booking
    windows, releases, min / max lags, alternative modes, milestones, latest starts. Base demands never exceed
    capacity (the scheduler refuses those outright)."""
    rng = random.Random(("construction", seed).__repr__())
    caps = [{"resource": "crane", "capacity": 1}, {"resource": "crew", "capacity": 2}]
    n = rng.randint(3, 6)
    acts = []
    for i in range(n):
        res = rng.choice([{"crane": 1}, {"crew": 1}, {"crew": 2}, {"crane": 1, "crew": 1}, {}])
        a = {"id": f"A{i}", "name": f"activity {i}", "duration": {"nominal_days": rng.randint(0, 4)},
             "resources": res, "release_day": rng.choice([None, None, 0, 1, 3])}
        if rng.random() < 0.3:
            a["windows"] = sorted(rng.sample(range(0, 16), rng.randint(2, 5)))
        if rng.random() < 0.35:
            a["modes"] = [{"id": f"fast{i}", "duration": {"nominal_days": max(0, a["duration"]["nominal_days"] - 1)},
                           "cost_usd": 100.0, "resources": {"crew": 2, **({"crane": 1} if "crane" in res else {})}}]
        acts.append(a)
    precs = []
    order = list(range(n))
    rng.shuffle(order)
    for x in range(n):
        for y in range(x + 1, n):
            if rng.random() < 0.3:
                q = {"before": f"A{order[x]}", "after": f"A{order[y]}", "lag_days": rng.choice([0, 0, 1, 2])}
                if rng.random() < 0.5:
                    q["max_lag_days"] = q["lag_days"] + rng.randint(0, 3)
                precs.append(q)
    if not precs and n >= 2:  # make sure the CP-SAT path is triggered most of the time
        precs.append({"before": "A0", "after": "A1", "lag_days": 0, "max_lag_days": rng.randint(0, 3)})
    ms = []
    for k, i in enumerate(rng.sample(range(n), rng.randint(0, min(2, n)))):
        ms.append({"id": f"M{k}", "name": f"milestone {k}", "activity": f"A{i}", "required_day": rng.randint(3, 14)})
    latest = {f"A{i}": rng.randint(0, 8) for i in range(n) if rng.random() < 0.2}
    project = {"project_id": f"ref-c{seed}", "name": f"reference construction {seed}", "day0_date": "2026-12-07",
               "activities": acts, "precedences": precs, "milestones": ms}
    return project, caps, latest


def construction_problem(project: dict, caps: list[dict], latest: Optional[dict] = None, phase: str = "primary",
                         lateness: Optional[int] = None) -> dict:
    """The reference's own reading of a construction project (nominal durations), from the schema docs:
    start >= max(0, release_day); start in Activity.windows when given; after.start - before.finish in
    [lag_days, max_lag_days]; mode 0 = the activity as planned, modes 1.. = Activity.modes (a mode with no
    resources inherits the activity's); usage of a resource without a declared capacity is no constraint;
    capacity = the smallest declared; latest_start = hard start bound.
    phase "primary": max lateness over milestones (due = earliest required day on the activity), makespan if
    there are none. phase "secondary": sum of milestone finishes (weight = milestones on the activity), every
    milestone held to required_day + lateness (hard)."""
    cap: dict[str, int] = {}
    for c in caps:
        cap[c["resource"]] = min(cap.get(c["resource"], c["capacity"]), c["capacity"])
    req: dict[str, list[int]] = {}
    for m in project.get("milestones", []):
        req.setdefault(m["activity"], []).append(m["required_day"])
    tasks = []
    for a in project["activities"]:
        base = a.get("resources") or {}
        modes = [(a["duration"]["nominal_days"], base)]
        for m in a.get("modes") or []:
            modes.append((m["duration"]["nominal_days"], m.get("resources") or base))
        t = {"id": a["id"], "modes": [{"duration": d, "demands": {r: u for r, u in dm.items() if r in cap and u > 0}}
                                      for d, dm in modes],
             "release": max(0, a.get("release_day") or 0), "windows": list(a.get("windows") or [])}
        if latest and a["id"] in latest:
            t["latest_start"] = latest[a["id"]]
        if a["id"] in req:
            if phase == "primary":
                t["due"] = min(req[a["id"]])
            else:
                t["weight"] = len(req[a["id"]])
                t["deadline"] = min(req[a["id"]]) + lateness
        tasks.append(t)
    objective = ("max_lateness" if req else "makespan") if phase == "primary" else "sum_finish"
    precs = [{"before": q["before"], "after": q["after"], "min_lag": q.get("lag_days", 0) or 0,
              "max_lag": q.get("max_lag_days")} for q in project.get("precedences", [])]
    return {"name": project.get("project_id", ""), "tasks": tasks, "precedences": precs,
            "resources": [{"id": r, "capacity": c} for r, c in cap.items()], "objective": objective}
