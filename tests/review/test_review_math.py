"""R-math independent review (fresh session; wrote none of the production code). Reviewed: master 508209e (engine code as of 4f03b47).

Every finding is a minimal counterexample with the correct answer computed by hand (docstring) or by brute force
inside the test. A test marked xfail(strict=True, reason="R-MATH-<n> ...") FAILS on current production and will
flip to XPASS (turning the gate red, on purpose) once the defect is fixed: then remove the marker. Unmarked tests
are tricky cases on which production was CONFIRMED correct.

All projects here are synthetic test fixtures, not Project Alpha data. See review/REVIEW_MATH.md.
"""
from __future__ import annotations

import math
from itertools import product

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as hst

from cpath import registry
from cpath.checkers.composite_checks import check_buffer, check_delay_cost
from cpath.checkers.risk_checks import check_probability
from cpath.checkers.schedule_checks import check_budget, check_deadline
from cpath.engine import chance, stn, voi
from cpath.engine import stochastic as stc
from cpath.engine.checker import verify_certificate
from cpath.schemas import (Activity, Buffer, Budget, Certificate, Deadline, DelayCost, Document, Duration, Fact,
                           JobProgram, Lever, Milestone, Mode, Precedence, Probability, ProjectState, Question,
                           Reservation, SourceRef)

registry.load_plugins()
APX = pytest.approx


# --------------------------------------------------------------------------- fixtures / helpers


def proj(acts, precs=(), ms=(), levers=(), today=0, facts=(), docs=(), questions=()) -> ProjectState:
    return ProjectState(project_id="review", name="review fixture (synthetic)", day0_date="2026-12-07", today=today,
                        activities=list(acts), precedences=list(precs), milestones=list(ms), levers=list(levers),
                        facts=list(facts), documents=list(docs), questions=list(questions))


def act(i, d, r=None, **kw) -> Activity:
    return Activity(id=i, name=i, duration=Duration(nominal_days=d), release_day=r, **kw)


def uact(i, outcomes, probs, r=0) -> Activity:
    return Activity(id=i, name=i, duration=Duration(nominal_days=outcomes[0], outcomes=list(outcomes),
                                                    probs=list(probs)), release_day=r)


def ms(mid, a, day) -> Milestone:
    return Milestone(id=mid, name=mid, activity=a, required_day=day)


def lev(i, target, days, cost, **kw) -> Lever:
    return Lever(id=i, name=i, kind=kw.pop("kind", "shorten"), target=target, effect_days=days, cost_usd=cost, **kw)


def doc_fact(fid, value):
    text = f"synthetic review fixture {fid}"
    d = Document(doc_id=f"D-{fid}", kind="note", sender="fixture", sent_day=0, text=text)
    return d, Fact(id=fid, value=value, role="forecast",
                   source=SourceRef(doc_id=d.doc_id, start=0, end=len(text), quote=text))


def run(name, state, job=None):
    return registry.ANALYZERS[name].run(state, job)


# independent consistency check (own Bellman-Ford, virtual source), used as brute force for Delta*
def _consistent(state: ProjectState, deadlines: dict[str, int]) -> bool:
    edges = []
    for a in state.activities:
        d = a.duration.nominal_days
        edges += [(f"{a.id}.s", f"{a.id}.f", d), (f"{a.id}.f", f"{a.id}.s", -d),
                  (f"{a.id}.s", "Z", -max(a.release_day or 0, 0))]
    for p in state.precedences:
        edges.append((f"{p.after}.s", f"{p.before}.f", -p.lag_days))
    for m in state.milestones:
        edges.append(("Z", f"{m.activity}.f", deadlines.get(m.id, m.required_day)))
    nodes = {x for e in edges for x in e[:2]}
    dist = dict.fromkeys(nodes, 0)
    for _ in range(len(nodes) + 1):
        changed = False
        for u, v, w in edges:
            if dist[u] + w < dist[v]:
                dist[v] = dist[u] + w
                changed = True
        if not changed:
            return True
    return False


# =========================================================================== FINDINGS (xfail strict)
# Reviewed against master 508209e (engine wave 2, 4f03b47). IDs match review/REVIEW_MATH.md.


def _instant_value_bruteforce(outcomes, probs, R, required, rate, gain, price):
    """value_if_free_and_instant = Q_act - sum_y min_A sum_s P(s) R[s][y] (c_A + L(A, s)), A in {none, lever}."""
    def L(fin):
        return rate * max(0, fin - required)
    act_v = min(sum(p * L(o) for o, p in zip(outcomes, probs)),
                price + sum(p * L(o - gain) for o, p in zip(outcomes, probs)))
    inst = 0.0
    for y in range(len(outcomes)):
        w = [p * R[s][y] for s, p in enumerate(probs)]
        inst += min(sum(wi * L(o) for wi, o in zip(w, outcomes)),
                    sum(w) * price + sum(wi * L(o - gain) for wi, o in zip(w, outcomes)))
    return act_v - inst


def _capped_loss_state():
    """X: 10 d or 20 d (p .5 each), required day 10, $1,000/day with cap_usd $2,000 (INTERFACES v1 delay loss).
    Lever E (-10 d) costs $3,000. Expected loss: do nothing = 0.5 * min(10*1000, 2000) = $1,000;
    E = $3,000 + 0 = $3,000. Correct choice: do nothing ($1,000). Ignoring the cap: nothing = $5,000 -> buy E."""
    d, f = doc_fact("F-LD", {"kind": "delay_cost", "milestone": "M", "usd_per_day": 1000.0, "cap_usd": 2000.0})
    return proj([uact("X", [10, 20], [.5, .5])], [], [ms("M", "X", 10)], [lev("E", "X", 10, 3000)],
                facts=[f], docs=[d])


def _two_branch():
    """A (10 d, rel 0) -> C (1 d); B (8 d, rel 0) -> C. M = finish C, required 5. EF(C) = 11, Delta* = 6.
    Tight cycle (via A): 5 - 1 - 10 = -6. A NON-tight cycle via B: 5 - 1 - 8 = -4."""
    return proj([act("A", 10, 0), act("B", 8, 0), act("C", 1)],
                [Precedence(before="A", after="C"), Precedence(before="B", after="C")], [ms("M", "C", 5)])


# --------------------------------------------------------------------------- R-MATH-1 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-1 major: risk analyzer ignores the job's Deadline day (uses the "
                                       "contract day); answers 'no levers, P=100%' for a 50% plan, checks pass")
def test_r1_risk_ignores_job_deadline_day():
    """Job: 'P(M by day 8) >= 0.9' = Deadline(M, 8) + Probability(M, 0.9); contract required day 10.
    X takes 6 or 9 days (p .5). Without levers P(X <= 8) = 0.5; with E (-3 d, $1,000): 3 or 6 -> P = 1.
    Correct answer: buy E. Production evaluates P(X <= 10) = 1 -> 'no levers', and both dispatch checkers
    (deadline: nominal 6 <= 8; probability: LCB vs 0.9) pass, so the wrong answer is shown as checked."""
    from cpath import dispatch
    s = proj([uact("X", [6, 9], [.5, .5])], [], [ms("M", "X", 10)], [lev("E", "X", 3, 1000)])
    job = JobProgram(job_id="j", raw_text="t", objective="max_p_on_time",
                     constraints=[Deadline(milestone="M", day=8), Probability(milestone="M", minimum=0.9)])
    env = run("risk", s, job)
    failed = [v for v in dispatch.check_all(job, s, env.result) if not v.passed]
    if env.needs_human or failed:
        return  # refusing (or a failing check) is an acceptable fix
    assert env.result["required_day"] == 8 and env.result["best_plan"]["lever_ids"] == ["E"]


# --------------------------------------------------------------------------- R-MATH-2 (major)


def _max_lag_forces_delay():
    """A (5 d, rel 0) -> B (1 d, release 10) with lag 0 AND max lag 0 (B starts exactly when A ends); A -> C (1 d).
    Least feasible schedule: A must END on day 10 (B cannot start before 10), so C finishes day 11.
    M = finish C, required 6: 5 days late in EVERY scenario -> expected loss at $1,000/day = $5,000.
    The ASAP sample schedule (A 0-5, C 5-6) violates the max lag; P(on time) counts it as a failure (0),
    but the expected-loss paths use the ASAP finish (day 6, loss $0)."""
    a = Activity(id="A", name="A", duration=Duration(nominal_days=5, outcomes=[5], probs=[1.0]), release_day=0)
    return proj([a, act("B", 1, 10), act("C", 1)],
                [Precedence(before="A", after="B", lag_days=0, max_lag_days=0), Precedence(before="A", after="C")],
                [ms("M", "C", 6)])


def test_r2_premise_engine_says_day_11():
    s = _max_lag_forces_delay()
    assert stn.compute_schedule(s).ef["C"] == 11 and stc.unsupported(s) == []


@pytest.mark.xfail(strict=True, reason="R-MATH-2 major: chance.min_expected_loss ignores max-lag violations "
                                       "(P(on time) = 0 but expected delay loss $0; engine: 5 days late)")
def test_r2_expected_loss_ignores_max_lag_violation():
    r = chance.min_expected_loss(_max_lag_forces_delay(), "M", 1000.0, n_search=200, n_valid=500)
    assert r.get("needs_human") or r["validation"]["expected_loss_usd"] >= 5000.0 - 1e-6


@pytest.mark.xfail(strict=True, reason="R-MATH-2 major: VOI loss ignores max lags (Q_act $0 instead of $5,000)")
def test_r2_voi_ignores_max_lag():
    try:
        r = voi.rank_questions(_max_lag_forces_delay(), "M", 1000.0, two_step=False)
    except ValueError:
        return  # refusing max lags would also be a fix
    assert r["act"]["value"] == APX(5000.0)


# --------------------------------------------------------------------------- R-MATH-3 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-3 major: VOI ignores Lever.prerequisites (buys L at $1,000 without "
                                       "its $20,000 prerequisite)")
def test_r3_voi_ignores_prerequisites():
    """X 10 or 20 d (p .5), required 10, $10,000/day. L (-10 d, $1,000) requires P ($20,000, no effect).
    Q_act = min(nothing 0.5*100,000 = 50,000; {P, L} = 21,000) = 21,000."""
    s = proj([uact("X", [10, 20], [.5, .5])], [], [ms("M", "X", 10)],
             [lev("P", "X", 0, 20000), lev("L", "X", 10, 1000, prerequisites=["P"])])
    try:
        r = voi.rank_questions(s, "M", 10000.0, two_step=False)
    except ValueError:
        return
    assert r["act"]["value"] == APX(21000.0) and sorted(r["act"]["lever_ids"]) == ["L", "P"]


@pytest.mark.xfail(strict=True, reason="R-MATH-3 major: VOI relevant_levers filters on Lever.target only; a lever "
                                       "whose v2 `effects` hit the milestone chain is dropped")
def test_r3_voi_drops_lever_acting_through_effects():
    """L targets unrelated B but its `effects` shorten X by 10 ($1,000). Q_act = 1,000 (else 50,000)."""
    s = proj([uact("X", [10, 20], [.5, .5]), act("B", 3, 0)], [], [ms("M", "X", 10)],
             [lev("L", "B", 1, 1000, effects=[("X", 10)])])
    r = voi.rank_questions(s, "M", 10000.0, two_step=False)
    assert r["act"]["value"] == APX(1000.0) and r["act"]["lever_ids"] == ["L"]


# --------------------------------------------------------------------------- R-MATH-4 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-4 major: delay_cost cap_usd/steps silently dropped by the VOI engine "
                                       "(Q_act $3,000 instead of $1,000); the risk engine handles them")
def test_r4_ask_act_value_ignores_cap():
    s = _capped_loss_state()
    s.questions.append(Question(id="Q", latent="X", cost_usd=100, delay_days=1, owner_role="vendor"))
    env = run("ask", s)
    assert env.needs_human or (env.result["act"]["value"] == APX(1000.0) and env.result["act"]["lever_ids"] == [])


# --------------------------------------------------------------------------- R-MATH-5 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-5 major: joint VOI keeps only the 10 cheapest relevant levers; "
                                       "the decisive $5,000 lever is dropped and Q_act is $30,000 instead of $5,000")
def test_r5_voi_drops_expensive_decisive_lever():
    """X: 10 d or 20 d (p .5), required 10, $10,000/day. U0..U9: -1 d, $3,000 each. E: -10 d, $5,000.
    Q_act = {E} = $5,000 (loss 0). Without E the best is all ten U's = $30,000
    (k U's: 3000k + 0.5*10000*(10-k), minimal at k=10). Truncation is only noted in `assumptions`."""
    us = [lev(f"U{i}", "X", 1, 3000) for i in range(10)]
    s = proj([uact("X", [10, 20], [.5, .5])], [], [ms("M", "X", 10)], us + [lev("E", "X", 10, 5000)])
    r = voi.rank_questions(s, "M", 10000.0, two_step=False)
    assert r["act"]["value"] == APX(5000.0) and r["act"]["lever_ids"] == ["E"]


# --------------------------------------------------------------------------- R-MATH-6 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-6 major: min_relaxation verifier trusts the certificate's own "
                                       "`deadlines`; 'no relaxation needed' verifies with M's day loosened 5 -> 11")
def test_r6_relaxation_certificate_deadlines_not_tied_to_state():
    from cpath.engine.checker import RelaxationCertificate, verify_any
    s = _two_branch()  # required 5, EF 11, true Delta* = 6
    rc = RelaxationCertificate(claim="No relaxation needed for M", deadlines={"M": 11}, delta=0,
                               schedule=stn.compute_schedule(s).as_dict())
    assert not verify_any(rc, s).passed


# --------------------------------------------------------------------------- R-MATH-7 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-7 major: check_deadline trusts the solver's reported finish day "
                                       "(day 5) instead of re-deriving it (day 10)")
def test_r7_check_deadline_trusts_reported_finish():
    s = proj([act("A", 10, 0)], [], [ms("M", "A", 8)])
    plan = {"milestone_id": "M", "best_plan": {"lever_ids": [], "cost_usd": 0.0, "new_earliest_day": 5}}
    assert not check_deadline(Deadline(milestone="M", day=8), s, plan).passed


@pytest.mark.xfail(strict=True, reason="R-MATH-7 major: check_buffer trusts the solver's reported finish day")
def test_r7_check_buffer_trusts_reported_finish():
    s = proj([act("A", 10, 0)], [], [ms("M", "A", 12)])  # true finish 10 > 12 - 3 = 9
    plan = {"milestone_id": "M", "best_plan": {"lever_ids": [], "cost_usd": 0.0, "new_earliest_day": 9}}
    assert not check_buffer(Buffer(milestone="M", days=3), s, plan).passed


# --------------------------------------------------------------------------- R-MATH-8 (major)


@pytest.mark.xfail(strict=True, reason="R-MATH-8 major: check_probability accepts z=1.645 although 3 claims were "
                                       "validated/displayed (Bonferroni needs z_{0.05/3}=2.128)")
def test_r8_checker_does_not_enforce_bonferroni():
    """9,050/10,000 on time, target 0.90. One-sided Wilson at z=1.645: 0.90012 (passes). With the Bonferroni z for
    the k = 3 claims shown, z = 2.12805: p=.905, z^2/n=4.529e-4, centre=.905226, rad=2.12805*sqrt(.905*.095/1e4
    + 4.529e-4/4e4)=.006243 -> LCB = (.905226-.006243)/1.000453 = 0.89858 < 0.90: must NOT be accepted."""
    z3 = chance._z(0.05 / 3)
    assert z3 == APX(2.128045, abs=1e-6)
    assert stc.wilson_lower(9050, 10000, z3) == APX(0.89858, abs=2e-5)
    plan = {"milestone_id": "M", "search": {"seed": 0, "stream": 0}, "k_claims": 3, "claims": [{}, {}, {}],
            "accepted": {"validation": {"seed": 0, "stream": 1, "n": 10000, "successes": 9050, "weighted": False,
                                        "z": stc.Z95_ONE, "alpha": 0.05, "k": 3}}}
    s = proj([act("A", 1, 0)], [], [ms("M", "A", 1)])
    assert not check_probability(Probability(milestone="M", minimum=0.9), s, plan).passed


# --------------------------------------------------------------------------- R-MATH-9 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-9 minor: infeasible certificate accepts any negative cycle; the "
                                       "claim's chain and 'needs N days' are never re-derived")
def test_r9_non_tight_cycle_with_false_claim_verifies():
    s = _two_branch()
    acts = {a.id: a for a in s.activities}
    cyc = [stn.deadline_constraint(s, s.milestones[0]), stn.duration_constraints(s, acts["C"])[1],
           stn.precedence_constraint(s, s.precedences[1]), stn.duration_constraints(s, acts["B"])[1],
           stn.release_constraint(s, acts["B"])]
    total = sum(c.weight for c in cyc)
    assert total == -4
    cert = Certificate(kind="infeasible", constraints=cyc, total=total,
                       claim="M cannot finish by day 5: the chain B(8) -> C(1) needs 9 days {milestone: M}")
    # True: the binding chain is A -> C and needs 11 days (Delta* = 6). The claim is false; it must not verify.
    assert not verify_certificate(cert, s).passed


# --------------------------------------------------------------------------- R-MATH-10 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-10 minor: feasible certificate verifies a plan using two mutually "
                                       "exclusive levers, one expired (admissibility only checked by the "
                                       "optimality certificate)")
def test_r10_feasible_certificate_ignores_excludes_and_expiry():
    """L1 excludes L2 and L2 expired on day -5 (today 0). No admissible plan meets day 6 (best: L1 alone, day 8)."""
    s = proj([act("A", 10, 0)], [], [ms("M", "A", 6)],
             [lev("L1", "A", 2, 1, excludes=["L2"]), lev("L2", "A", 2, 1, valid_until_day=-5)])
    sched = stn.compute_schedule(stn.apply_levers(s, ["L1", "L2"]))
    cert = Certificate(kind="feasible", claim="With L1, L2 ($2) M finishes day 6 <= 6 {levers: L1, L2} {milestone: M}",
                       constraints=[stn.deadline_constraint(s, s.milestones[0])], schedule=sched.as_dict())
    assert not verify_certificate(cert, s).passed


# --------------------------------------------------------------------------- R-MATH-11 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-11 minor: a job Deadline later than the contract day fails the "
                                       "certificate check (checker compares with the state's required day)")
def test_r11_later_job_deadline_false_needs_human():
    """Contract day 8, job asks 'finish by day 9'. L (-1 d, $5) -> day 9 <= 9: a correct, certified answer.
    Production: 'certificate check failed: ... looser than state' -> needs_human."""
    s = proj([act("A", 10, 0)], [], [ms("M", "A", 8)], [lev("L", "A", 1, 5)])
    env = run("recover", s, JobProgram(job_id="j", raw_text="t", objective="min_cost",
                                        constraints=[Deadline(milestone="M", day=9)]))
    assert not env.needs_human and env.result["best_plan"]["lever_ids"] == ["L"]


# --------------------------------------------------------------------------- R-MATH-12 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-12 minor: 'unreachable' message shows a Wilson lower bound computed "
                                       "on the same search sample used to pick the best set")
def test_r12_unreachable_bound_uses_selection_sample():
    s = proj([uact("X", [10, 20], [.5, .5])], [], [ms("M", "X", 10)],
             [lev("L1", "X", 5, 100, excludes=["L2"]), lev("L2", "X", 5, 100)])  # best P = 0.5 < 0.99
    r = chance.min_cost_for_reliability(s, "M", 0.99, n_search=500, n_valid=500)
    assert r["status"] == "unreachable"
    ba = r["best_achievable"]
    assert "validation" in ba and ba["validation"]["stream"] != r["search"]["stream"]


@pytest.mark.xfail(strict=True, reason="R-MATH-12 minor: every call validates rank i on the same stream 1+i, so a "
                                       "re-run with a re-tuned target re-uses validation samples already seen")
def test_r12_validation_streams_reused_across_targets():
    s = proj([uact("X", [10, 12, 20], [.5, .3, .2])], [], [ms("M", "X", 10)],
             [lev("L1", "X", 2, 100), lev("L2", "X", 10, 400)])
    a = chance.min_cost_for_reliability(s, "M", 0.75, n_search=500, n_valid=500)
    b = chance.min_cost_for_reliability(s, "M", 0.70, n_search=500, n_valid=500)
    used = {(c["validation"]["seed"], c["validation"]["stream"]) for c in a["claims"]}
    assert not used & {(c["validation"]["seed"], c["validation"]["stream"]) for c in b["claims"]}


# --------------------------------------------------------------------------- R-MATH-13 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-13 minor: lever on a positive-float branch is described as 'cannot "
                                       "move M' although with LA it adds 3 days (synergy only searched at float <= 0)")
def test_r13_positive_float_synergy_missed():
    """A (10 d) and B (8 d) -> C (1 d); M = C required 15 (EF 11, B float +6). LA: A -5 ($100); LB: B -5 ($100).
    Gains: LA alone 11 -> 9 (B binds) = 2; LB alone 0; {LA, LB}: max(5, 3) + 1 = 6 -> gain 5 > 2 + 0."""
    s = proj([act("A", 10, 0), act("B", 8, 0), act("C", 1)],
             [Precedence(before="A", after="C"), Precedence(before="B", after="C")], [ms("M", "C", 15)],
             [lev("LA", "A", 5, 100), lev("LB", "B", 5, 100)])
    pair = stn.compute_schedule(s).ef["C"] - stn.compute_schedule(stn.apply_levers(s, ["LA", "LB"])).ef["C"]
    assert pair == 5
    env = run("recover", s)
    assert "complementary" in env.result["counterfactuals"]["M"]["levers"]["LB"]["flags"]  # the table knows ...
    lb = next(e for e in env.result["effects"] if e["lever_id"] == "LB")
    assert "LA" in lb["reason"] or "cannot move" not in lb["reason"]  # ... the displayed reason does not


# --------------------------------------------------------------------------- R-MATH-14 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-14 minor: voi.outcome_index maps duplicate outcomes to the first "
                                       "index, so imperfect-answer Bayes is wrong (VOI $8,400 vs $4,200)")
def test_r14_duplicate_outcomes_break_bayes():
    """X outcomes [10, 10, 20], probs [.3, .3, .4]; reliability rows: true idx0 -> says idx0; idx1 -> says idx2;
    idx2 -> says idx2. Q_act = min(40,000, 14,000) = 14,000. Answer 0 (P .3): nothing, 0. Answer 2 (P .7):
    P(20 | says 20) = .4/.7 -> buy E: .7*14,000 = 9,800. Value if free and instant = 14,000 - 9,800 = 4,200."""
    R = [[1, 0, 0], [0, 0, 1], [0, 0, 1]]
    want = _instant_value_bruteforce([10, 10, 20], [.3, .3, .4], R, 10, 10000.0, 10, 14000.0)
    assert want == APX(4200.0)
    s = proj([uact("X", [10, 10, 20], [.3, .3, .4])], [], [ms("M", "X", 10)], [lev("E", "X", 10, 14000)],
             questions=[Question(id="Q", latent="X", cost_usd=0, delay_days=1, owner_role="v", reliability=R)])
    try:
        got = voi.rank_questions(s, "M", 10000.0, two_step=False)["ask"][0]["value_if_free_and_instant"]
    except ValueError:
        return  # refusing duplicate outcomes would also be a fix
    assert got == APX(want, abs=0.01)


# --------------------------------------------------------------------------- R-MATH-15 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-15 minor: check_delay_cost only compares the rate the engine says "
                                       "it used; the losses are not re-derived")
def test_r15_check_delay_cost_trusts_reported_rate():
    s = _capped_loss_state()
    result = {"delay_cost_usd_per_day": 20000.0,  # what the engine SAYS it used ...
              "expected_loss": {"usd_per_day": 1.0, "lever_ids": [], "cost_usd": 0.0,
                                "expected_days_late_search": 5.0, "expected_loss_usd_search": 5.0}}  # ... vs did
    assert not check_delay_cost(DelayCost(milestone="M", usd_per_day=20000.0), s, result).passed


# --------------------------------------------------------------------------- R-MATH-16 (minor)


@pytest.mark.xfail(strict=True, reason="R-MATH-16 minor: with a negative max lag the joint-relaxation search bound "
                                       "is too small; diagnose raises 'no deadline relaxation is consistent' for a "
                                       "consistent network (true Delta* = 40)")
def test_r16_negative_max_lag_breaks_joint_relaxation_bound():
    """A (1 d, rel 0), B (1 d, rel 0), A -> B with lag -60 and max lag -50: B.s - A.f in [-60, -50], so
    A.f >= B.s + 50 >= 50: EF(A) = 50 (engine agrees). M = finish A, required 10: Delta* = 40.
    _relax_upper = 1 + 1 + 0 = 2 < 50, so the binary search never brackets the answer."""
    s = proj([act("A", 1, 0), act("B", 1, 0)], [Precedence(before="A", after="B", lag_days=-60, max_lag_days=-50)],
             [ms("M", "A", 10)])
    assert stn.compute_schedule(s).ef["A"] == 50
    assert stn.minimum_relaxation(s, None)["delta"] == 40


# =========================================================================== FIXED ON MASTER (regression guards)
# Found by this review on ff41d25, fixed by the engine wave-2 merge (4f03b47) before hand-off; verified here.


def _max_lag_contradiction() -> ProjectState:
    """A (5 d, release 0) -> B (1 d) with min lag 3 and MAX lag 1: B.s - A.f >= 3 and <= 1 is a contradiction,
    so NO schedule exists (cycle A.f -> B.s (+1) -> A.f (-3) has weight -2 < 0)."""
    return proj([act("A", 5, 0), act("B", 1)], [Precedence(before="A", after="B", lag_days=3, max_lag_days=1)],
                [ms("M", "B", 20)])


def test_fixed_max_lag_contradiction_is_inherent():
    env = run("diagnose", _max_lag_contradiction())
    assert env.needs_human and env.result["inherent_contradiction"]["total"] == -2
    assert all(v.passed for v in env.checks)  # the contradiction certificate itself verifies


def test_fixed_checker_rejects_max_lag_violation():
    s = _max_lag_contradiction()
    sched = {"Z": 0, "A.s": 0, "A.f": 5, "B.s": 8, "B.f": 9}  # B.s - A.f = 3 > max lag 1
    cert = Certificate(kind="feasible", claim="M finishes day 9 <= 20 {milestone: M}", schedule=sched)
    assert not verify_certificate(cert, s).passed


def test_fixed_sampler_counts_max_lag_violation_as_failure():
    s = _max_lag_contradiction()
    ss = stc.sample(s, 200, 0)
    assert ss.violated is not None and ss.violated.all() and not ss.on_time("M", 20).any()


def test_fixed_v2_lever_fields_in_recover():
    """prerequisites: L (-2 d, $5) needs P ($1,000) -> {P, L} $1,005. mode_of: two -2 d levers of one group, need
    -4 d -> no plan. effects: L targets B but also shortens A by 2 -> {L} meets day 8."""
    s1 = proj([act("A", 10, 0)], [], [ms("M", "A", 8)], [lev("P", "A", 0, 1000), lev("L", "A", 2, 5, prerequisites=["P"])])
    p1 = run("recover", s1).result["best_plan"]
    assert sorted(p1["lever_ids"]) == ["L", "P"] and p1["cost_usd"] == APX(1005)
    s2 = proj([act("A", 10, 0)], [], [ms("M", "A", 6)], [lev("L1", "A", 2, 1, mode_of="g"), lev("L2", "A", 2, 1, mode_of="g")])
    e2 = run("recover", s2)
    assert e2.needs_human and e2.result["best_plan"] is None
    s3 = proj([act("A", 10, 0), act("B", 10, 0)], [], [ms("M", "A", 8)], [lev("L", "B", 2, 5, effects=[("A", 2)])])
    p3 = run("recover", s3).result["best_plan"]
    assert p3["lever_ids"] == ["L"] and p3["new_earliest_day"] == 8


def test_fixed_modes_and_windows_fail_closed():
    a = Activity(id="A", name="A", duration=Duration(nominal_days=10, outcomes=[10, 12], probs=[.5, .5]),
                 release_day=0, modes=[Mode(id="fast", duration=Duration(nominal_days=2), cost_usd=1)])
    assert stc.unsupported(proj([a], [], [ms("M", "A", 8)]))
    w = proj([act("A", 5, 0, windows=[30])], [], [ms("M", "A", 10)])
    assert stc.unsupported(w) and run("diagnose", w).needs_human and run("recover", w).needs_human


def test_fixed_recover_over_16_levers_fails_closed():
    xs = [lev(f"X{i:02d}", "A", 1, 1000 + i, excludes=[f"X{j:02d}" for j in range(16) if j != i]) for i in range(16)]
    s = proj([act("A", 10, 0)], [], [ms("M", "A", 6)], xs + [lev("Z", "A", 5, 10)])
    env = run("recover", s)
    assert env.needs_human and env.result["status"] == "unsupported_scale" and env.result["best_plan"] is None


def test_fixed_recover_restores_every_late_milestone():
    s = proj([act("A", 10, 0), act("B", 10, 0)], [], [ms("M1", "A", 8), ms("M2", "B", 8)],
             [lev("LA", "A", 2, 5), lev("LB", "B", 2, 5)])
    env = run("recover", s)
    assert not env.needs_human and sorted(env.result["best_plan"]["lever_ids"]) == ["LA", "LB"]
    assert all(v.passed for v in env.checks)


def test_fixed_risk_expected_loss_honours_cap():
    env = run("risk", _capped_loss_state(), JobProgram(job_id="j", raw_text="t", objective="min_expected_loss"))
    assert env.result["expected_loss"]["lever_ids"] == []


def test_fixed_check_budget_uses_price_on_day():
    s = proj([act("A", 10, 0)], [], [ms("M", "A", 8)], [lev("L", "A", 2, 5000, cost_schedule=[(0, 3000.0)])])
    assert check_budget(Budget(max_usd=4000), s, {"best_plan": {"lever_ids": ["L"], "cost_usd": 3000.0}}).passed


def test_fixed_negative_lag_is_supported_by_sampler():
    s = proj([uact("A", [5, 6], [.5, .5]), act("B", 1)], [Precedence(before="A", after="B", lag_days=-2)],
             [ms("M", "B", 20)])
    assert stc.unsupported(s) == []


def test_ok_min_relaxation_certificate_is_tight_and_minimal():
    """Delta* = 6 for _two_branch: the relaxation certificate verifies; claiming 5 (schedule misses 5 + 5) or 7
    (cycle weight -6 != -7, not tight) fails."""
    from cpath.engine import certs
    from cpath.engine.checker import verify_any
    s = _two_branch()
    rc = certs.relaxation(s, "M")
    assert rc.delta == 6 and verify_any(rc, s).passed
    assert not verify_any(rc.model_copy(update={"delta": 5}), s).passed
    assert not verify_any(rc.model_copy(update={"delta": 7}), s).passed


# =========================================================================== CONFIRMED CORRECT (tricky cases)


def _random_net(draw):
    n = draw(hst.integers(2, 7))
    acts, precs = [], []
    for i in range(n):
        rel = draw(hst.one_of(hst.none(), hst.integers(-3, 12)))
        acts.append(act(f"T{i}", draw(hst.integers(0, 9)), rel))
    for j in range(1, n):
        for i in range(j):
            if draw(hst.integers(0, 2)) == 0:
                precs.append(Precedence(before=f"T{i}", after=f"T{j}", lag_days=draw(hst.integers(-3, 4))))
    m_act = f"T{draw(hst.integers(0, n - 1))}"
    return proj(acts, precs, [ms("M", m_act, draw(hst.integers(0, 40)))])


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(hst.data())
def test_ok_delta_star_is_min_relaxation_and_cycle_is_tight(data):
    """Random DAGs with releases (incl. negative), leads/lags: diagnose slip == brute-force minimal integer
    relaxation (own Bellman-Ford); the infeasibility cycle is tight (total == -Delta*) and verifies; ES <= LS."""
    s = _random_net(data.draw)
    env = run("diagnose", s)
    st = env.result["milestones"][0]
    R = s.milestones[0].required_day
    d = 0
    while not _consistent(s, {"M": R + d}):
        d += 1
        assert d < 500
    assert st["slip_days"] == d
    assert not env.needs_human
    if d > 0:
        assert st["certificate"]["kind"] == "infeasible" and st["certificate"]["total"] == -d
    for row in env.result["schedule"]:
        assert row["es"] <= row["ls"] + max(0, d)  # LS is anchored at the (possibly violated) required day


def test_ok_disconnected_negative_cycle_detected():
    """F-3: a contradiction between X and Y that is not reachable from Z is found (virtual source)."""
    from cpath.schemas import Constraint
    cs = [Constraint(kind="precedence", frm="X", to="Y", weight=-1, description="x"),
          Constraint(kind="precedence", frm="Y", to="X", weight=-1, description="y"),
          Constraint(kind="release", frm="A.s", to="Z", weight=0, description="a")]
    neg = stn.find_negative_cycle(cs)
    assert neg is not None and neg[1] == -2 and {c.frm for c in neg[0]} == {"X", "Y"}


def test_ok_reservation_counted_once_price_of_day_bought_with_latency():
    """KICKOFF §5 slot hold with a 1-day approval latency and a price rise on the answer day.
    Ask on day 0 ($1k, 2-day delay) -> answer day 2 -> purchase executes day 3; E ($14k, -10 d) valid to day 2.
    Hold ($2k, 5 days) executes day 1 -> E buyable to day 6. Q_act = 14,000 (buy E, executes day 1).
    Reserve+ask = 1,000 + 2,000 + 0.4 * 14,000 = 8,600 (net 5,400). Ask alone: E gone -> 1,000 + 40,000.
    With E's price rising to $16,000 from day 3: 1,000 + 2,000 + 0.4 * 16,000 = 9,400 (net 4,600)."""
    def state(schedule=None):
        return proj([uact("X", [10, 20], [.6, .4])], [], [ms("M", "X", 10)],
                    [lev("E", "X", 10, 14000, valid_until_day=2, cost_schedule=schedule,
                         reservation=Reservation(cost_usd=2000, hold_days=5))],
                    questions=[Question(id="Q", latent="X", cost_usd=1000, delay_days=2, owner_role="vendor")])
    for schedule, q_ask in ((None, 8600.0), ([(3, 16000.0)], 9400.0)):
        r = voi.rank_questions(state(schedule), "M", 10000.0, approval_latency_days=1, two_step=False)
        q = r["ask"][0]
        assert r["act"]["value"] == APX(14000.0)
        assert q["Q_ask"] == APX(q_ask) and q["net_value"] == APX(14000.0 - q_ask)
        assert q["reserve"] == ["E"] and q["reservation_cost_usd"] == APX(2000.0)
        assert q["ask_alone"] == APX(41000.0)
        assert r["decision"]["choice"] == "reserve+ask"


@settings(max_examples=40, deadline=None)
@given(hst.lists(hst.lists(hst.floats(0.01, 1.0), min_size=3, max_size=3), min_size=3, max_size=3),
       hst.lists(hst.floats(0.05, 1.0), min_size=3, max_size=3), hst.integers(5000, 30000))
def test_ok_imperfect_answer_bayes_matches_bruteforce(rows, pr, price):
    """Random 3x3 reliability matrices and priors: value_if_free_and_instant equals the brute-force Bayes value."""
    R = [[x / sum(r) for x in r] for r in rows]
    probs = [p / sum(pr) for p in pr]
    probs[-1] = 1.0 - sum(probs[:-1])
    outs = [8, 12, 20]
    want = _instant_value_bruteforce(outs, probs, R, 10, 5000.0, 10, float(price))
    s = proj([uact("X", outs, probs)], [], [ms("M", "X", 10)], [lev("E", "X", 10, float(price))],
             questions=[Question(id="Q", latent="X", cost_usd=0, delay_days=1, owner_role="v", reliability=R)])
    got = voi.rank_questions(s, "M", 5000.0, two_step=False)["ask"][0]["value_if_free_and_instant"]
    assert got == APX(want, abs=0.011)


def test_ok_sampler_equals_stn_per_sample_with_levers():
    """Each Monte Carlo sample re-solved by the deterministic STN (durations fixed to the sample, factor shift
    included, levers incl. over-shortening and release advanced below day 0) gives the same finish day."""
    rng = np.random.default_rng(11)
    d, f = doc_fact("F-FAC", {"kind": "factor", "name": "cong", "p_active": 0.4, "shift": {"A": 3, "C": 2}})
    s = proj([uact("A", [2, 4, 7], [.2, .5, .3], r=3), uact("B", [3, 9], [.6, .4], r=1), act("C", 2),
              uact("D", [1, 5], [.5, .5], r=None)],
             [Precedence(before="A", after="C", lag_days=1), Precedence(before="B", after="C", lag_days=-2),
              Precedence(before="C", after="D")], [ms("M", "D", 15)],
             [lev("S1", "B", 20, 1), lev("R1", "A", 9, 1, kind="advance_release"), lev("S2", "C", 1, 1)],
             facts=[f], docs=[d])
    for ids in ([], ["S1"], ["R1"], ["S1", "R1", "S2"]):
        dr = stc.draw(s, 60, int(rng.integers(0, 1000)))
        fin = stc.evaluate(s, dr, ids).finish["M"]
        for k in range(dr.n):
            t = s.model_copy(deep=True)
            for j, a in enumerate(t.activities):
                a.duration.nominal_days = int(dr.base[k, j])
            assert stn.earliest_finish(stn.apply_levers(t, ids), "D") == fin[k]


def test_ok_chance_bonferroni_matches_claims_displayed():
    """chance applies z_{alpha/k} with k = number of validated (displayed) claims, each on its own fresh stream,
    and the stated LCB equals a from-scratch one-sided Wilson bound."""
    s = proj([uact("X", [10, 12, 20], [.5, .3, .2])], [], [ms("M", "X", 10)],
             [lev("L1", "X", 2, 100), lev("L2", "X", 10, 400), lev("L3", "X", 10, 500)])
    r = chance.min_cost_for_reliability(s, "M", 0.75, n_search=2000, n_valid=4000)
    k = r["k_claims"]
    assert k == len(r["claims"]) >= 2
    streams = {c["validation"]["stream"] for c in r["claims"]} | {r["search"]["stream"]}
    assert len(streams) == k + 1
    z = r["z"]
    from statistics import NormalDist
    assert z == APX(NormalDist().inv_cdf(1 - 0.05 / k))
    for c in r["claims"]:
        v = c["validation"]
        p, n = v["successes"] / v["n"], v["n"]
        lcb = (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)
        assert v["lcb"] == APX(max(0.0, lcb), abs=1e-12) and v["weighted"] is False


def test_ok_exact_enumeration_with_factor_matches_bruteforce():
    """P(on time) and E[days late] from exact enumeration equal a hand enumeration over (factor, A, B)."""
    d, f = doc_fact("F-FAC", {"kind": "factor", "name": "f", "p_active": 0.3, "shift": {"A": 2, "B": 1}})
    s = proj([uact("A", [2, 4], [.5, .5]), uact("B", [3, 5], [.7, .3]), act("C", 1)],
             [Precedence(before="A", after="C"), Precedence(before="B", after="C")], [ms("M", "C", 6)],
             facts=[f], docs=[d])
    p_on, edl = 0.0, 0.0
    for on, (a, pa), (b, pb) in product((0, 1), ((2, .5), (4, .5)), ((3, .7), (5, .3))):
        w = (0.3 if on else 0.7) * pa * pb
        fin = max(a + 2 * on, b + on) + 1
        p_on += w * (fin <= 6)
        edl += w * max(0, fin - 6)
    ex = stc.enumerate_exact(s)
    stats = stc.milestone_stats(stc.evaluate(s, ex).finish["M"], 6, ex.weights)
    assert stats["p_on_time"] == APX(p_on) and stats["expected_days_late"] == APX(edl)
