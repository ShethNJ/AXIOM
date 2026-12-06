"""Property tests (Hypothesis) for the temporal engine on random DAGs with <= 12 activities.

Properties: CPM and Bellman-Ford schedules agree; the independent checker re-derives ES/EF/floats; ES <= LS and
float >= 0 on a network that meets every deadline; min float over constrained activities = min_m (R_m - EF_m);
Delta* equals the brute-force minimal integer relaxation (linear scan with a consistency check per d) and its
tight cycle has weight exactly -Delta*; every certificate verifies; tampered relaxations are rejected; with
max lags the engine and the checker agree on (in)consistency and earliest times; agreement with gen/oracle.
"""
from __future__ import annotations

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st_

from cpath.engine import certs, stn
from cpath.engine.checker import _Net, total_float, unconstrained_activities, verify_any, verify_certificate
from cpath.schemas import Activity, Duration, Milestone, Precedence, ProjectState

SETTINGS = dict(deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])


@st_.composite
def networks(draw, max_lags: bool = False, min_acts: int = 1):
    n = draw(st_.integers(min_acts, 12))
    ids = [f"A{i}" for i in range(n)]
    acts = [Activity(id=a, name=a, duration=Duration(nominal_days=draw(st_.integers(0, 15))),
                     release_day=draw(st_.one_of(st_.none(), st_.integers(-3, 12)))) for a in ids]
    precs = []
    for j in range(n):
        for i in range(j):
            if draw(st_.integers(0, 99)) < 30:
                lag = draw(st_.sampled_from([0, 0, 0, 1, 2, 4]))
                ml = None
                if max_lags and draw(st_.integers(0, 99)) < 35:
                    ml = lag + draw(st_.integers(-3, 6))  # may be < lag: an inherent contradiction
                precs.append(Precedence(before=ids[i], after=ids[j], lag_days=lag, max_lag_days=ml))
    state = ProjectState(project_id="p", name="prop (synthetic)", day0_date="2026-12-07",
                         activities=acts, precedences=precs)
    k = draw(st_.integers(1, min(3, n)))
    ms_acts = draw(st_.lists(st_.sampled_from(ids), min_size=k, max_size=k, unique=True))
    try:
        ef = stn.compute_schedule(state).ef
    except stn.PrecedenceCycleError:
        ef = {a: 0 for a in ids}
    state.milestones = [Milestone(id=f"M{i}", name=f"M{i}", activity=a,
                                  required_day=ef[a] + draw(st_.integers(-10, 3))) for i, a in enumerate(ms_acts)]
    return state


def _brute_delta(state: ProjectState, mid: str, required: int) -> int:
    d = 0
    while not stn.is_consistent(state, {mid: required + d}):
        d += 1
        assert d < 10_000
    return d


@settings(max_examples=500, **SETTINGS)
@given(networks())
def test_schedule_properties(state):
    sched = stn.compute_schedule(state)
    bf = stn.compute_schedule(state, "bf")
    assert (bf.es, bf.ef, bf.ls, bf.total_float, bf.unconstrained) == \
        (sched.es, sched.ef, sched.ls, sched.total_float, sched.unconstrained)
    net = _Net(state, [])
    assert net.earliest_finish() == sched.ef
    assert total_float(state) == sched.total_float
    assert unconstrained_activities(state) == sched.unconstrained
    constrained = [a for a in sched.order if a not in sched.unconstrained]
    late = {m.id: sched.ef[m.activity] - m.required_day for m in state.milestones}
    if constrained:
        assert min(sched.total_float[a] for a in constrained) == min(-x for x in late.values())
    if all(x <= 0 for x in late.values()):
        assert all(sched.es[a] <= sched.ls[a] for a in sched.order)
        assert all(sched.total_float[a] >= 0 for a in sched.order)
    for a in sched.order:  # binding chain length = earliest finish
        assert -sum(c.weight for c in stn.binding_chain(state, sched, a)) == sched.ef[a]


@settings(max_examples=500, **SETTINGS)
@given(networks())
def test_delta_star_brute_force_and_certificates(state):
    sched = stn.compute_schedule(state)
    for m in state.milestones:
        r = stn.minimum_relaxation(state, m.id)
        ds = r["delta"]
        assert ds == max(0, sched.ef[m.activity] - m.required_day) == _brute_delta(state, m.id, m.required_day)
        if ds > 0:
            assert r["per_milestone"][m.id]["cycle_total"] == -ds
        rc = certs.relaxation(state, m.id)
        assert verify_any(rc, state).passed
        if ds > 0:
            assert not verify_any(rc.model_copy(update={"delta": ds - 1}), state).passed
        assert not verify_any(rc.model_copy(update={"delta": ds + 1}), state).passed
    joint = stn.minimum_relaxation(state)
    assert joint["delta"] == joint["search_delta"] == max(
        [max(0, sched.ef[m.activity] - m.required_day) for m in state.milestones])
    assert verify_any(certs.relaxation(state), state).passed
    conflicts = certs.conflicts(state)
    assert bool(conflicts) == (joint["delta"] > 0)
    for c in conflicts:
        assert verify_certificate(c, state).passed


@settings(max_examples=500, **SETTINGS)
@given(networks(max_lags=True))
def test_max_lags_engine_and_checker_agree(state):
    net = _Net(state, [])
    try:
        sched = stn.compute_schedule(state)
    except stn.InherentContradiction as e:
        cert = certs.inherent_contradiction(e.cycle, e.total)
        assert verify_certificate(cert, state).passed
        assert stn.minimum_relaxation(state)["delta"] is None
        try:
            net.earliest_finish()
            raise AssertionError("checker found a schedule the engine calls contradictory")
        except ValueError:
            pass
        return
    assert net.earliest_finish() == sched.ef
    assert total_float(state) == sched.total_float
    full = sched.as_dict()
    for c in stn.network_constraints(state, include_deadlines=False):  # least solution satisfies everything
        assert full[c.to] - full[c.frm] <= c.weight
    for m in state.milestones:
        rc = certs.relaxation(state, m.id)
        assert rc.delta == max(0, sched.ef[m.activity] - m.required_day)
        assert rc.delta == _brute_delta(state, m.id, m.required_day)
        assert verify_any(rc, state).passed


@settings(max_examples=200, **SETTINGS)
@given(networks())
def test_agrees_with_independent_oracle(state):
    from gen import oracle as orc

    raw = state.model_dump()
    sched = stn.compute_schedule(state)
    assert orc.earliest_finishes(raw) == sched.ef
    tf = orc.total_floats(raw)
    for a in sched.order:
        assert (tf[a] is None) == (a in sched.unconstrained)
        if tf[a] is not None:
            assert tf[a] == sched.total_float[a]
    for m in state.milestones:
        assert orc.delta_star(raw, m.id) == stn.minimum_relaxation(state, m.id)["delta"]
    assert orc.joint_delta_star(raw) == stn.minimum_relaxation(state)["delta"]
