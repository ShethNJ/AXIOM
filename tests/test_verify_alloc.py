"""F1-F3 decision-critical verification: hand-computed EVPI / EVSI, brute-force cross-checks, Alpha property 11."""
from __future__ import annotations

import random

import numpy as np
import pytest

from cpath.checkers import verify_checks as vc
from cpath.engine import chance, verify_alloc as va
from cpath.engine import stochastic as st
from cpath.project import load_project
from cpath.schemas import (Activity, Document, Duration, Fact, Lever, Milestone, Precedence, ProjectState, Question,
                           Reading, SourceRef, VerificationRecord)

TEXT = ("SYNTHETIC. Review A takes 10 days. Lever L cuts A by 4 days for 2500. LDs are 1000 per day. "
        "Milestone M is due on day 10. Factor note. Second lever K cuts A by 2 days.")


def _src(q: str) -> SourceRef:
    i = TEXT.index(q)
    return SourceRef(doc_id="D1", start=i, end=i + len(q), quote=q)


def hand_state(alts=((10, 0.3), (14, 0.7)), mandatory=False, records=(), outcomes=None, lever_valid=None,
               extra_lever=False, questions=()) -> ProjectState:
    """One activity A -> milestone M (required day 10), delay cost $1,000/day, lever L (-4 d, $2,500)."""
    dur = Duration(nominal_days=10, outcomes=outcomes[0], probs=outcomes[1]) if outcomes else Duration(nominal_days=10)
    facts = [
        Fact(id="F-A-DUR", value={"activity": "A", "duration_days": 10}, source=_src("Review A takes 10 days"),
             role="committed", alternatives=[Reading(value=v, probability=p) for v, p in alts],
             mandatory_verification=mandatory, verification=list(records)),
        Fact(id="F-L", value={"lever": "L", "effect_days": 4, "cost_usd": 2500},
             source=_src("Lever L cuts A by 4 days for 2500"), role="committed"),
        Fact(id="F-LD", value={"kind": "delay_cost", "milestone": "M", "usd_per_day": 1000},
             source=_src("LDs are 1000 per day"), role="required"),
        Fact(id="F-M", value={"milestone": "M", "required_day": 10}, source=_src("Milestone M is due on day 10"),
             role="required"),
    ]
    levers = [Lever(id="L", name="cut A", kind="shorten", target="A", effect_days=4, cost_usd=2500,
                    valid_until_day=lever_valid, fact_ids=["F-L"])]
    if extra_lever:
        facts.append(Fact(id="F-K", value={"lever": "K", "effect_days": 2, "cost_usd": 900},
                          source=_src("Second lever K cuts A by 2 days"), role="committed"))
        levers.append(Lever(id="K", name="cut A a bit", kind="shorten", target="A", effect_days=2, cost_usd=900,
                            fact_ids=["F-K"]))
    return ProjectState(
        project_id="hand", name="hand", day0_date="2027-01-04", today=0,
        documents=[Document(doc_id="D1", kind="note", sender="pm@example.com", sent_day=0, text=TEXT)],
        facts=facts,
        activities=[Activity(id="A", name="A", duration=dur, release_day=0, fact_ids=["F-A-DUR"]),
                    Activity(id="END", name="end", duration=Duration(nominal_days=0))],
        precedences=[Precedence(before="A", after="END")],
        milestones=[Milestone(id="M", name="M", activity="END", required_day=10, fact_ids=["F-M"])],
        levers=levers, questions=list(questions))


def item(res, fid):
    return next(x for x in res["items"] if x["fact_id"] == fid)


# --------------------------------------------------------------------------- pure arithmetic


def test_evpi_from_losses_hand():
    # two readings x two plans: loss[r][a]; plan 0 chosen today
    assert va.evpi_from_losses([0.3, 0.7], [[0, 2500], [4000, 2500]], 0) == pytest.approx(0.7 * 1500)
    assert va.evpi_from_losses([0.3, 0.7], [[0, 2500], [4000, 2500]], 1) == pytest.approx(0.3 * 2500)
    assert va.evpi_from_losses([1.0], [[5, 3]], 1) == 0.0


# --------------------------------------------------------------------------- hand cases through the engine


def test_hand_two_readings_two_plans():
    """Primary 10 d (p 0.3) vs 14 d (p 0.7). Plans: nothing, or L ($2,500, -4 d).
    Today's plan (primary true): nothing. If 14 d: nothing loses 4 x 1000 = 4000, L costs 2500.
    EVPI = 0.3 x 0 + 0.7 x (4000 - 2500) = 1050. Under the mixture L is best (2500 < 0.7 x 4000 = 2800):
    mixture gain 300, textbook EVPI = 2500 - 0.7 x 2500 = 750; 1050 = 300 + 750."""
    res = va.analyse(hand_state())
    assert res["status"] == "ok"
    assert res["todays_plan"]["lever_ids"] == []
    x = item(res, "F-A-DUR")
    assert x["evpi_usd"] == pytest.approx(1050.0)
    assert x["mixture_gain_usd"] == pytest.approx(300.0)
    assert x["evpi_bayes_usd"] == pytest.approx(750.0)
    assert x["plan_under_mixture"] == ["L"]
    assert x["can_change_decision"] and res["critical"] == ["F-A-DUR"]
    r14 = next(r for r in x["readings"] if r["value"] == 14)
    assert (r14["plan_if_true"], r14["loss_if_true_usd"], r14["loss_of_todays_plan_usd"]) == (["L"], 2500.0, 4000.0)


def test_hand_evsi_methods():
    """Bayes plan today under the mixture = L (2500). Stakeholder (0.98, $25, 1 day, no expiry => no delay cost):
    y=10: P(r10)=.294, P(r14)=.014 -> nothing 56 vs L 770 -> 56; y=14: .006/.686 -> nothing 2744 vs L 1730 -> 1730.
    EVSI = 2500 - 1786 = 714; net = 714 - 25 = 689. Model re-read (0.90, $0.01): 280 + 1650 -> EVSI 570."""
    x = item(va.analyse(hand_state()), "F-A-DUR")
    m = {mm["level"]: mm for mm in x["methods"]}
    assert m["stakeholder"]["evsi_usd"] == pytest.approx(714.0)
    assert m["stakeholder"]["delay_cost_usd"] == pytest.approx(0.0)
    assert m["stakeholder"]["net_usd"] == pytest.approx(689.0)
    assert m["model"]["evsi_usd"] == pytest.approx(570.0)
    assert m["model"]["net_usd"] == pytest.approx(569.99)
    assert m["model"]["synthetic"] and m["stakeholder"]["synthetic"]
    assert m["code"]["evsi_usd"] == 0.0 and m["code"]["status"].startswith("done")
    # net = EVSI - cost - delay cost, for every method
    for mm in x["methods"]:
        assert mm["net_usd"] == pytest.approx(mm["evsi_usd"] - mm["cost_usd"] - mm["delay_cost_usd"], abs=0.011)


def test_hand_delay_cost_when_lever_expires():
    """L can only be bought until day 1 (execution day today + 1). A 1-day answer arrives too late to buy L
    afterwards unless L is committed now; the delay cost is EVSI - cost - net and must be > 0."""
    x = item(va.analyse(hand_state(lever_valid=1)), "F-A-DUR")
    hum = next(mm for mm in x["methods"] if mm["level"] == "stakeholder")
    assert hum["delay_cost_usd"] > 0
    assert hum["net_usd"] == pytest.approx(hum["evsi_usd"] - hum["cost_usd"] - hum["delay_cost_usd"], abs=0.011)


def test_unlinked_fact_has_zero_evpi():
    s = hand_state()
    s.facts.append(Fact(id="F-NOTE", value="2027-03-04", source=_src("Factor note"), role="forecast",
                        alternatives=[Reading(value="2027-03-04", probability=0.8),
                                      Reading(value="2027-04-03", probability=0.2)]))
    res = va.analyse(s)
    x = item(res, "F-NOTE")
    assert x["evpi_usd"] == 0.0 and not x["linked"] and not x["can_change_decision"]
    assert "F-NOTE" in res["skipped"] and "cites this fact" in x["reason"]
    assert vc.check_unlinked_zero(s, res).passed


def test_milestone_date_reading_is_applied():
    """Required day read as day 10 (p .5) or day 14 (ISO date, p .5). Primary plan: buy L only if needed.
    Duration 14 (no alternatives on duration): plans nothing (4 late = 4000 if due 10) vs L 2500."""
    s = hand_state(alts=())
    s.activity("A").duration.nominal_days = 14
    f = s.fact("F-M")
    f.alternatives = [Reading(value="2027-01-14", probability=0.5), Reading(value="2027-01-18", probability=0.5)]
    res = va.analyse(s)
    x = item(res, "F-M")
    # today's plan (due day 10): L (2500 < 4000). If due day 14: nothing (0) -> regret 2500, p .5 -> EVPI 1250
    assert res["todays_plan"]["lever_ids"] == ["L"]
    assert x["evpi_usd"] == pytest.approx(1250.0)
    assert any("required_day=14" in c for c in x["changed_by_readings"])


def test_human_record_updates_the_posterior():
    rec = VerificationRecord(level="human", verdict="confirmed", by="engineer of record", day=0)
    x0 = item(va.analyse(hand_state()), "F-A-DUR")
    x1 = item(va.analyse(hand_state(records=[rec])), "F-A-DUR")
    # confirmed primary (10 d): P(10) = .3 x .98 / (.3 x .98 + .7 x .02) = .9545
    p10 = next(r for r in x1["readings"] if r["value"] == 10)["probability"]
    assert p10 == pytest.approx(0.294 / 0.308, abs=1e-6)
    assert x1["evpi_usd"] < x0["evpi_usd"]
    assert x1["posterior_from_records"]


def test_question_on_fact_overrides_synthetic_human():
    q = Question(id="Q-A", latent="F-A-DUR", cost_usd=40.0, delay_days=0, owner_role="reviewer",
                 reliability=[[1.0, 0.0], [0.0, 1.0]])
    x = item(va.analyse(hand_state(questions=[q])), "F-A-DUR")
    m = next(mm for mm in x["methods"] if mm.get("question_id") == "Q-A")
    # perfect and instant: EVSI = textbook EVPI = 750; net = 710
    assert m["evsi_usd"] == pytest.approx(750.0) and m["net_usd"] == pytest.approx(710.0)
    assert not any(mm["method"] == va.HUMAN_CONFIRM["method"] for mm in x["methods"])


# --------------------------------------------------------------------------- brute-force cross-checks


def _brute_evpi_latent(state, activity_id, latency=1):
    """EVPI of knowing activity_id's own outcome, by enumerating every valid lever subset on exact scenarios
    (stochastic.forward; not voi). Plans valid on the execution day, priced on it."""
    m = state.milestones[0]
    dl, _ = chance.delay_loss_from(state, None, m.id)
    d = st.enumerate_exact(state)
    te = state.today + latency
    s2 = state.model_copy(deep=True)
    s2.today = te
    subsets = chance.lever_subsets(s2)
    L = np.array([[*dl(np.maximum(0, st.forward(state, d.base, ids)[0][m.id] - m.required_day))] for ids, _ in subsets])
    cost = np.array([c for _, c in subsets])
    oi = d.outcome_idx[activity_id]
    tot = L @ d.weights + cost
    a0 = int(np.argmin(tot))
    evpi = 0.0
    for k in range(len(state.activity(activity_id).duration.outcomes)):
        w = d.weights * (oi == k)
        pr = w.sum()
        lr = L @ w / pr + cost
        evpi += pr * (lr[a0] - lr.min())
    return evpi, subsets[a0][0]


@pytest.fixture(scope="module")
def alpha():
    return load_project()


@pytest.fixture(scope="module")
def alpha_res(alpha):
    from cpath.evidence.analyzer import EvidenceAnalyzer

    return va.analyse(alpha, evidence=EvidenceAnalyzer().run(alpha).result)


def test_alpha_evpi_matches_bruteforce(alpha, alpha_res):
    for a in ("XFMR-FAB", "SWGR-FAB", "SWGR-FAT", "UPS-FAB", "UPS-SHIP"):
        x = next(i for i in alpha_res["items"] if i.get("subject") == a)
        ev, plan = _brute_evpi_latent(alpha, a)
        assert x["evpi_usd"] == pytest.approx(ev, abs=0.01), a
        assert sorted(plan) == sorted(alpha_res["todays_plan"]["lever_ids"])


def test_alpha_independent_checker(alpha, alpha_res):
    v = vc.check_evpi_independent(alpha, alpha_res)
    assert v is not None and v.passed, v
    assert vc.check_evpi_arithmetic(alpha_res).passed


def test_random_instances_cross_checked():
    """Random small networks: the engine's per-reading losses and EVPI equal an independent pure-Python
    enumeration (verify_checks), and EVPI >= textbook EVPI >= 0."""
    rng = random.Random(7)
    checked = 0
    for trial in range(25):
        n = rng.randint(2, 4)
        acts = []
        for i in range(n):
            nom = rng.randint(3, 12)
            if rng.random() < 0.6:
                outs = sorted({nom, nom + rng.randint(1, 6)})
                p = round(rng.uniform(0.2, 0.8), 2)
                dur = Duration(nominal_days=nom, outcomes=outs, probs=[p, 1 - p]) if len(outs) == 2 else \
                    Duration(nominal_days=nom)
            else:
                dur = Duration(nominal_days=nom)
            acts.append(Activity(id=f"A{i}", name=f"A{i}", duration=dur, release_day=0 if i == 0 else None))
        prec = [Precedence(before=f"A{i}", after=f"A{i + 1}") for i in range(n - 1)]
        total = sum(a.duration.nominal_days for a in acts)
        text = "SYNTHETIC random instance."
        src = SourceRef(doc_id="D", start=0, end=9, quote="SYNTHETIC")
        facts = [Fact(id="F-LD", value={"kind": "delay_cost", "milestone": "M", "usd_per_day": rng.choice([500, 1000, 3000])},
                      source=src, role="required")]
        levers = [Lever(id=f"L{j}", name=f"L{j}", kind="shorten", target=f"A{rng.randrange(n)}",
                        effect_days=rng.randint(1, 4), cost_usd=rng.choice([300, 800, 1500, 4000]),
                        valid_until_day=rng.choice([None, None, 1, 3]))
                  for j in range(rng.randint(1, 3))]
        s = ProjectState(project_id=f"r{trial}", name="r", day0_date="2027-01-04",
                         documents=[Document(doc_id="D", kind="note", sender="x@example.com", sent_day=0, text=text)],
                         facts=facts, activities=acts, precedences=prec,
                         milestones=[Milestone(id="M", name="M", activity=f"A{n - 1}",
                                               required_day=total - rng.randint(0, 4))], levers=levers)
        res = va.analyse(s)
        assert res["status"] == "ok", res
        for x in res["items"]:
            assert x["evpi_usd"] >= -1e-9 and x["evpi_bayes_usd"] >= -0.011
            assert x["evpi_usd"] >= x["evpi_bayes_usd"] - 0.011
        v = vc.check_evpi_independent(s, res)
        assert v is not None and v.passed, (trial, v)
        assert vc.check_evpi_arithmetic(res).passed
        checked += len(res["items"])
    assert checked > 10


# --------------------------------------------------------------------------- Alpha: property 11 (honest result)


def test_alpha_property_11(alpha_res):
    p = va.demo_properties(alpha_res)["11"]
    assert p["attic_0304_evpi_usd"] == 0.0
    assert p["attic_0304_status"].startswith("skipped")
    x = item(alpha_res, "F-BUSWAY-ATTIC-SHIP")
    assert x["evidence_claim"] == "EV:D-BUSWAY-02:v1:384-389:date:UNTRACKED:attic-stock.ship"
    assert not x["linked"]
    assert alpha_res["critical"][0] == "F-RANGE-XFMR-FAB"
    assert set(alpha_res["critical"]) == {"F-RANGE-XFMR-FAB", "F-FACTOR-ROUTE-WINTER", "F-FACTOR-NB-CONGESTION",
                                          "F-RANGE-SWGR-FAB", "F-RANGE-SWGR-FAT"}
    for fid in ("F-RANGE-UPS-SHIP", "F-RANGE-UPS-FAB", "F-BUSWAY-ATTIC-SHIP"):
        assert fid in alpha_res["skipped"] and item(alpha_res, fid)["evpi_usd"] == 0.0
    assert alpha_res["counts"]["critical"] == 5


def test_alpha_methods_agree_with_ask(alpha, alpha_res):
    from cpath.analyzers.ask import APPROVAL_LATENCY_DAYS, AskAnalyzer

    assert va.APPROVAL_LATENCY_DAYS == APPROVAL_LATENCY_DAYS
    ask = AskAnalyzer().run(alpha).result
    assert alpha_res["todays_plan"]["lever_ids"] == ask["act"]["lever_ids"]
    assert alpha_res["todays_plan"]["expected_loss_usd"] == ask["act"]["value"]
    qs = {q["question_id"]: q for q in ask["ask"]}
    x = item(alpha_res, "F-RANGE-XFMR-FAB")
    w = next(mm for mm in x["methods"] if mm.get("question_id") == "Q-XFMR-WITNESS")
    assert w["net_usd"] == qs["Q-XFMR-WITNESS"]["net_value"]
    assert w["evsi_usd"] == qs["Q-XFMR-WITNESS"]["value_if_free_and_instant"]
    assert w["reserve"] == qs["Q-XFMR-WITNESS"]["reserve"]
    u = next(mm for mm in item(alpha_res, "F-RANGE-UPS-SHIP")["methods"] if mm.get("question_id") == "Q-UPS-ETA")
    assert u["net_usd"] == qs["Q-UPS-ETA"]["net_value"] == -150.0


# --------------------------------------------------------------------------- allocation (C8 hook)


def test_allocate_greedy_vs_bruteforce_hand():
    s = hand_state()
    for budget in (0.0, 0.01, 10.0, 25.0, 30.0, None):
        g = va.allocate(s, budget)
        b = va.allocate_bruteforce(s, budget)
        assert g["spent_usd"] <= (budget if budget is not None else 1e9) + 1e-9
        assert b["net_value_usd"] >= g["net_value_usd"] - 1e-9
    g = va.allocate(s, 0.01)
    assert [p["methods"] for p in g["plan"]] == [["model re-read"]] or g["plan"] == []  # model pending => skipped
    g = va.allocate(s, 30.0)
    assert g["plan"] and g["plan"][0]["fact_id"] == "F-A-DUR"
    # adaptive: the second method's value is recomputed given the first (combined answers)
    assert all(st_["marginal_net_usd"] > 0 for st_ in g["steps"])


def test_allocate_alpha(alpha):
    g = va.allocate(alpha, 5000.0)
    b = va.allocate_bruteforce(alpha, 5000.0)
    assert g["plan"] == b["plan"] == [{"fact_id": "F-RANGE-XFMR-FAB", "methods": ["ask Q-XFMR-WITNESS"],
                                       "cost_usd": 3000.0, "net_usd": 7653.66}]
    assert va.allocate(alpha, 1000.0)["plan"] == []


# --------------------------------------------------------------------------- F2 mandatory floor


def test_required_verifications_floor():
    s = hand_state(mandatory=True)
    req = va.required_verifications(s, ["L"])
    assert [r["fact_id"] for r in req] == ["F-A-DUR"] and req[0]["missing"] == ["human"] and req[0]["blocking"]
    assert "code" not in req[0]["missing"]  # the quote check passes and is run here
    # does not depend on the fact: no requirement
    s2 = hand_state(mandatory=True)
    assert va.required_verifications(s2, {"fact_ids": ["F-LD"]}) == []
    ok = VerificationRecord(level="human", verdict="confirmed", by="engineer of record", day=0)
    assert va.required_verifications(hand_state(mandatory=True, records=[ok]), ["L"]) == []
    bad = VerificationRecord(level="stakeholder", verdict="refuted", by="vendor", day=1)
    r = va.required_verifications(hand_state(mandatory=True, records=[ok, bad]), {"lever_ids": ["L"]})
    assert r and "refuted" in r[0]["reason"]
    # broken quote => code check missing too
    s3 = hand_state(mandatory=True)
    s3.fact("F-A-DUR").source.quote = "tampered"
    assert va.required_verifications(s3, ["L"])[0]["missing"] == ["code", "human"]
    # unknown reference fails closed
    assert va.required_verifications(s, ["NOPE"])[0]["blocking"]
    v = vc.check_mandatory_floor(s, ["L"], req)
    assert not v.passed


def test_alpha_floor_and_checks(alpha):
    from cpath.analyzers.verify import VerifyAnalyzer

    env = VerifyAnalyzer().run(alpha)
    assert not env.needs_human, env.reason
    assert env.checks and all(c.passed for c in env.checks)
    assert {c.check for c in env.checks} >= {"verify_evpi_arithmetic", "verify_evpi_independent",
                                             "verify_unlinked_zero", "verify_mandatory_floor"}
    assert env.result["todays_plan"]["required_verifications"] == []
    assert env.result["mandatory"]["flagged"] == []


def test_panel_numbers_equal_result(alpha):
    from cpath.analyzers.verify import VerifyAnalyzer
    from cpath.ui.panels.verify import render
    from cpath.ui.render import collect_numbers

    env = VerifyAnalyzer().run(alpha)
    shown = collect_numbers(render(env, alpha))
    r = env.result
    assert shown["verify.critical_count"] == r["counts"]["critical"] == 5
    assert shown["verify.skipped_count"] == r["counts"]["skipped"]
    for x in r["items"]:
        assert shown[f"verify.fact.{x['fact_id']}.evpi_usd"] == x["evpi_usd"]
        assert shown[f"verify.fact.{x['fact_id']}.status"] == x["status"]
    assert shown["verify.fact.F-BUSWAY-ATTIC-SHIP.evpi_usd"] == 0.0
    assert shown["verify.fact.F-RANGE-XFMR-FAB.best_method"] == "ask Q-XFMR-WITNESS"
    singles = [k for k in shown if k.startswith("verify.single.")]
    assert len(singles) == r["counts"]["skipped_single_reading"]


def test_floor_covers_buy_nothing_and_the_milestone_network():
    """C8 dev finding (wK2): "buy nothing" is a decision too, so a mandatory fact on the milestone network is required
    even when today's plan is empty; a narrow action (named facts only) keeps its narrow dependency set."""
    s = hand_state(mandatory=True)
    for plan in ([], {"lever_ids": []}):
        req = va.required_verifications(s, plan)
        assert [r["fact_id"] for r in req] == ["F-A-DUR"] and req[0]["blocking"]
        assert "buy nothing" in req[0]["depends_via"]
    assert va.required_verifications(s, {"fact_ids": []}) == []
    ok = VerificationRecord(level="human", verdict="confirmed", by="engineer of record", day=0)
    assert va.required_verifications(hand_state(mandatory=True, records=[ok]), []) == []
