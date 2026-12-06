"""Demo data must match DEMO_SPEC.md exactly, and every number must be backed by a checked quote.

Does not import the engine. A tiny independent forward/backward pass at the bottom re-derives the DEMO_SPEC
expected numbers from the data alone, as a cross-check of the data (not of the engine).
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path

import pytest

from cpath.project import DEMO_PROJECT, load_project, quote_ok

ROOT = Path(__file__).resolve().parent.parent

# ---- DEMO_SPEC tables, typed in by hand -------------------------------------------------------------------------

ACTIVITIES = {  # id: (duration, release_day, predecessors)
    "SUB-SWGR-SD-REV": (10, 0, []),
    "SUB-SWGR-CS-REV": (7, 0, []),
    "SWGR-FAB": (56, None, ["SUB-SWGR-SD-REV", "SUB-SWGR-CS-REV"]),
    "SWGR-FAT": (5, None, ["SWGR-FAB"]),
    "SWGR-SHIP": (14, None, ["SWGR-FAT"]),
    "SWGR-INST": (10, None, ["SWGR-SHIP"]),
    "SUB-XFMR-REV": (7, 0, []),
    "XFMR-FAB": (60, None, ["SUB-XFMR-REV"]),
    "XFMR-SHIP": (12, None, ["XFMR-FAB"]),
    "XFMR-INST": (6, None, ["XFMR-SHIP"]),
    "UPS-FAB": (30, 0, []),
    "UPS-SHIP": (20, None, ["UPS-FAB"]),
    "UPS-INST": (8, None, ["UPS-SHIP"]),
    "SUB-BUSWAY-REV": (5, 0, []),
    "BUSWAY-FAB": (25, None, ["SUB-BUSWAY-REV"]),
    "BUSWAY-INST": (6, None, ["BUSWAY-FAB"]),
    "SUB-TRAY-REV": (5, 0, []),
    "TRAY-INST": (15, None, ["SUB-TRAY-REV"]),
    "SUB-LIGHT-REV": (5, 0, []),
    "LIGHT-INST": (10, None, ["SUB-LIGHT-REV"]),
    "SUB-FA-REV": (5, 0, []),
    "FA-INST": (12, None, ["SUB-FA-REV"]),
    "SUB-BMS-REV": (5, 0, []),
    "BMS-INT": (10, None, ["SUB-BMS-REV"]),
    "SUB-GEN-REV": (7, 0, []),
    "GEN-FAB": (40, None, ["SUB-GEN-REV"]),
    "GEN-INST": (5, None, ["GEN-FAB"]),
    "ENERGIZE-H2": (7, None, ["SWGR-INST", "XFMR-INST", "UPS-INST", "BUSWAY-INST", "TRAY-INST", "LIGHT-INST",
                              "FA-INST", "BMS-INT", "GEN-INST"]),
}

LEVERS = {  # id: (target, effect_days, cost_usd, valid_until_day)
    "L-UPS-AIR": ("UPS-SHIP", 12, 40000, 10),
    "L-SWGR-OT": ("SWGR-FAB", 5, 18000, None),
    "L-SWGR-AIR": ("SWGR-SHIP", 9, 26000, 10),
    "L-SWGR-CREW": ("SWGR-INST", 3, 9000, None),
    "L-SD-FAST": ("SUB-SWGR-SD-REV", 4, 2500, None),
    "L-CS-FAST": ("SUB-SWGR-CS-REV", 3, 1500, None),
    "L-XFMR-EXPRESS": ("XFMR-SHIP", 6, 22000, 3),  # Phase B: zero days at nominal, rising price, slot hold
}

SUBMITTALS = {  # id: (vendor, due_day, status, gates)
    "SUB-SWGR-SD": ("Northbridge Switchgear", -12, "open", "SUB-SWGR-SD-REV"),
    "SUB-SWGR-CS": ("Northbridge Switchgear", -9, "open", "SUB-SWGR-CS-REV"),
    "SUB-XFMR": ("Kestrel Transformers", -10, "open", "SUB-XFMR-REV"),
    "SUB-UPS": ("Halden Power Systems", -30, "approved", "UPS-FAB"),
    "SUB-BUSWAY": ("Corvane Busway", -15, "open", "SUB-BUSWAY-REV"),
    "SUB-TRAY": ("Linfield Tray", -8, "open", "SUB-TRAY-REV"),
    "SUB-LIGHT": ("Brightmoor Lighting", -11, "open", "SUB-LIGHT-REV"),
    "SUB-FA": ("Sentra Life Safety", -20, "open", "SUB-FA-REV"),
    "SUB-BMS": ("Axiom Controls", -4, "open", "SUB-BMS-REV"),
    "SUB-GEN": ("Tarn Generators", -3, "open", "SUB-GEN-REV"),
}

DOC_IDS = {"D-OWNER-01", "D-EOR-01", "D-SWGR-01", "D-XFMR-01", "D-UPS-01", "D-ELEC-01", "D-SCHED-01", "D-SUBLOG-01",
           "D-BUSWAY-02",
           # Phase B (V1 risk, V2 ask/reserve)
           "D-CONTRACT-01", "D-OWNER-02", "D-SWGR-02", "D-XFMR-02", "D-UPS-02", "D-HAUL-01", "D-QA-01"}


@pytest.fixture(scope="module")
def state():
    return load_project()


# ---- provenance -------------------------------------------------------------------------------------------------


def test_header(state):
    assert state.project_id == "project-alpha"
    assert state.name == "Project Alpha (synthetic)"
    assert state.day0_date == "2026-12-07"
    assert state.today == 0
    assert {d.doc_id for d in state.documents} == DOC_IDS


def test_every_quote_is_exact_and_unique(state):
    ids = [f.id for f in state.facts]
    assert len(ids) == len(set(ids))
    for f in state.facts:
        assert quote_ok(state, f.source), f.id
        assert f.source.quote
        assert state.doc(f.source.doc_id).text.count(f.source.quote) == 1, f.id


def test_every_document_is_labelled_synthetic(state):
    for d in state.documents:
        assert "SYNTHETIC DEMO DATA" in d.text, d.doc_id


def test_every_object_has_known_facts(state):
    fact_ids = {f.id for f in state.facts}
    for obj in [*state.activities, *state.precedences, *state.milestones, *state.levers, *state.submittals]:
        assert obj.fact_ids, obj
        assert set(obj.fact_ids) <= fact_ids, obj


def test_fact_roles(state):
    assert state.fact("F-OWNER-REQ-H2").role == "required"
    assert state.fact("F-OWNER-REQ-H2").authority == "owner"
    for f in state.facts:
        assert f.authority, f.id


# ---- DEMO_SPEC numbers ------------------------------------------------------------------------------------------


def test_activities_match_spec(state):
    assert {a.id for a in state.activities} == set(ACTIVITIES)
    preds = {(p.before, p.after) for p in state.precedences}
    assert len(preds) == len(state.precedences)
    expected_preds = {(b, a) for a, (_, _, ps) in ACTIVITIES.items() for b in ps}
    assert preds == expected_preds
    assert all(p.lag_days == 0 for p in state.precedences)
    for a in state.activities:
        dur, rel, _ = ACTIVITIES[a.id]
        assert a.duration.nominal_days == dur, a.id
        assert a.release_day == rel, a.id


def test_duration_facts_carry_the_number(state):
    """The fact linked to each activity states the same duration as the network."""
    for a in state.activities:
        vals = [state.fact(fid).value for fid in a.fact_ids]
        durs = {v.get("duration_days") for v in vals if isinstance(v, dict) and "duration_days" in v}
        assert durs == {a.duration.nominal_days}, a.id
        if a.release_day is not None:
            rels = {v.get("release_day") for v in vals if isinstance(v, dict) and "release_day" in v}
            assert rels == {a.release_day}, a.id


def test_milestone(state):
    assert len(state.milestones) == 1
    m = state.milestone("ENERGIZE-H2")
    assert m.activity == "ENERGIZE-H2"
    assert m.required_day == 95
    assert state.fact(m.fact_ids[0]).value["required_day"] == 95
    assert "12 March 2027" in state.fact(m.fact_ids[0]).source.quote


def test_levers_match_spec(state):
    assert {lv.id for lv in state.levers} == set(LEVERS)
    for lv in state.levers:
        target, effect, cost, valid = LEVERS[lv.id]
        assert (lv.kind, lv.target, lv.effect_days, lv.cost_usd, lv.valid_until_day) == ("shorten", target, effect, cost, valid), lv.id
        offer = state.fact(lv.fact_ids[0]).value
        assert (offer["effect_days"], offer["cost_usd"], offer["target"]) == (effect, cost, target), lv.id
        cost_text = f"${cost:,}"
        assert cost_text in state.fact(lv.fact_ids[0]).source.quote, lv.id
        if valid is not None:
            deadline = [state.fact(f) for f in lv.fact_ids if "valid_until_day" in state.fact(f).value]
            assert deadline and deadline[0].value["valid_until_day"] == valid
            want = ("Unless you confirm it or hold it, we release the express slot after 10 December 2026"
                    if lv.id == "L-XFMR-EXPRESS" else "booking must be confirmed by 17 December 2026")
            assert deadline[0].source.quote == want


def test_submittals_match_spec(state):
    assert len(state.submittals) == 10
    assert {s.id for s in state.submittals} == set(SUBMITTALS)
    for s in state.submittals:
        vendor, due, status, gates = SUBMITTALS[s.id]
        assert (s.vendor, s.due_day, s.status, s.gates_activity) == (vendor, due, status, gates), s.id
        row = state.fact(s.fact_ids[0])
        assert row.value["due_day"] == due and row.value["status"] == status
        assert s.id in row.source.quote and gates in row.source.quote
        assert s.vendor_email.endswith(".example")


def test_ambiguous_busway_fact_is_off_network(state):
    f = state.fact("F-BUSWAY-ATTIC-SHIP")
    assert f.source.doc_id == "D-BUSWAY-02" and "03/04" in f.source.quote
    assert f.role == "forecast"
    assert {r.value for r in f.alternatives} == {"2027-03-04", "2027-04-03"}
    linked = {fid for obj in [*state.activities, *state.precedences, *state.milestones, *state.levers,
                              *state.submittals] for fid in obj.fact_ids}
    assert f.id not in linked


def test_builder_is_deterministic(state):
    sys.path.insert(0, str(ROOT / "demo"))
    try:
        import build_project_alpha
    finally:
        sys.path.pop(0)
    rebuilt = build_project_alpha.build().model_dump_json(indent=2) + "\n"
    assert rebuilt == Path(DEMO_PROJECT).read_text(encoding="utf-8")


# ---- independent cross-check of the designed numbers (data only, no engine) -------------------------------------


def _finish(state, shorten: dict[str, int] | None = None) -> tuple[dict, dict]:
    shorten = shorten or {}
    dur = {a.id: a.duration.nominal_days - shorten.get(a.id, 0) for a in state.activities}
    rel = {a.id: a.release_day or 0 for a in state.activities}
    preds: dict[str, list[str]] = {a: [] for a in dur}
    succs: dict[str, list[str]] = {a: [] for a in dur}
    for p in state.precedences:
        preds[p.after].append(p.before)
        succs[p.before].append(p.after)
    ef: dict[str, int] = {}
    while len(ef) < len(dur):
        for a in dur:
            if a not in ef and all(b in ef for b in preds[a]):
                ef[a] = max([rel[a]] + [ef[b] for b in preds[a]]) + dur[a]
    lf: dict[str, int] = {}
    while len(lf) < len(dur):
        for a in dur:
            if a not in lf and all(s in lf for s in succs[a]):
                lf[a] = min([95] + [lf[s] - dur[s] for s in succs[a]])
    return ef, {a: lf[a] - ef[a] for a in dur}


def test_designed_numbers_hold_on_the_data(state):
    ef, tf = _finish(state)
    assert ef["ENERGIZE-H2"] == 102  # Delta* = 7
    assert (tf["SUB-SWGR-SD-REV"], tf["SUB-SWGR-CS-REV"], tf["SUB-XFMR-REV"], tf["UPS-FAB"]) == (-7, -4, 3, 30)

    chased = {s.id for s in state.submittals if s.status != "approved" and -s.due_day > 7}
    assert chased == {"SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR", "SUB-BUSWAY", "SUB-TRAY", "SUB-LIGHT", "SUB-FA"}
    at_risk = {s.id for s in state.submittals if s.id in chased and tf[s.gates_activity] <= 5}
    assert at_risk == {"SUB-SWGR-SD", "SUB-SWGR-CS", "SUB-XFMR"}
    assert all(tf[s.gates_activity] >= 20 for s in state.submittals if s.id in chased - at_risk)

    gains = {lv.id: 102 - _finish(state, {lv.target: lv.effect_days})[0]["ENERGIZE-H2"] for lv in state.levers}
    assert gains == {"L-UPS-AIR": 0, "L-SWGR-OT": 5, "L-SWGR-AIR": 9, "L-SWGR-CREW": 3, "L-SD-FAST": 3, "L-CS-FAST": 0,
                     "L-XFMR-EXPRESS": 0}

    feasible = []
    for r in range(len(state.levers) + 1):
        for combo in itertools.combinations(state.levers, r):
            cut: dict[str, int] = {}
            for lv in combo:
                cut[lv.target] = cut.get(lv.target, 0) + lv.effect_days
            if _finish(state, cut)[0]["ENERGIZE-H2"] <= 95:
                feasible.append((sum(lv.cost_usd for lv in combo), sorted(lv.id for lv in combo)))
    feasible.sort()
    assert feasible[0] == (13000, ["L-CS-FAST", "L-SD-FAST", "L-SWGR-CREW"])
    assert feasible[1][0] > 13000  # unique cheapest


# ---- Phase B inputs (V1 risk, V2 ask/reserve). Must not move any deterministic number above. ---------------------

UNCERTAIN = {  # activity: (outcomes, probs, factors)  -- probs are synthetic assumptions (PRIORS.md)
    "SWGR-FAB": ([56, 60], [0.75, 0.25], ["FX-NB-CONGESTION"]),
    "SWGR-FAT": ([5, 8], [0.85, 0.15], []),
    "SWGR-SHIP": (None, None, ["FX-ROUTE-WINTER"]),
    "XFMR-FAB": ([60, 67], [0.75, 0.25], []),
    "XFMR-SHIP": (None, None, ["FX-ROUTE-WINTER"]),
    "UPS-FAB": ([30, 35], [0.70, 0.30], []),
    "UPS-SHIP": ([14, 20, 30], [0.25, 0.45, 0.30], []),
}
FACTORS = {  # name: (p_active, shift)
    "FX-NB-CONGESTION": (0.20, {"SWGR-FAB": 4}),
    "FX-ROUTE-WINTER": (0.15, {"SWGR-SHIP": 3, "XFMR-SHIP": 3}),
}
QUESTIONS = {  # id: (latent, cost_usd, delay_days)
    "Q-UPS-ETA": ("UPS-SHIP", 150, 2),
    "Q-XFMR-WITNESS": ("XFMR-FAB", 3000, 5),
}


def _kind(state, kind):
    return [f for f in state.facts if isinstance(f.value, dict) and f.value.get("kind") == kind]


def test_duration_outcomes_are_well_formed(state):
    for a in state.activities:
        d = a.duration
        if a.id not in UNCERTAIN:
            assert d.outcomes is None and d.probs is None and d.factors == [], a.id
            continue
        outcomes, probs, factors = UNCERTAIN[a.id]
        assert (d.outcomes, d.probs, d.factors) == (outcomes, probs, factors), a.id
        if d.outcomes is not None:
            assert len(d.probs) == len(d.outcomes)
            assert sum(d.probs) == pytest.approx(1.0, abs=1e-12), a.id
            assert all(0 < p < 1 for p in d.probs)
            assert d.nominal_days in d.outcomes, a.id
    for act, (outcomes, _probs, _f) in UNCERTAIN.items():
        if outcomes is None:
            continue
        ranges = [f for f in _kind(state, "duration_outcomes") if f.value["activity"] == act]
        assert len(ranges) == 1 and ranges[0].value["outcomes"] == outcomes, act
        # every non-nominal outcome is stated in the quote
        for o in outcomes:
            assert str(o) in ranges[0].source.quote or o == ACTIVITIES[act][0], (act, o)


def test_factor_facts(state):
    facs = {f.value["name"]: f for f in _kind(state, "factor")}
    assert set(facs) == set(FACTORS)
    for name, (p, shift) in FACTORS.items():
        v = facs[name].value
        assert (v["p_active"], v["shift"]) == (p, shift)
        assert all(act in ACTIVITIES for act in shift)
        for act, days in shift.items():
            assert f"{days} days" in facs[name].source.quote, name
            assert name in state.activity(act).duration.factors, (name, act)


def test_delay_cost_and_reliability_target(state):
    (ld,) = _kind(state, "delay_cost")
    assert ld.value == {"kind": "delay_cost", "milestone": "ENERGIZE-H2", "usd_per_day": 20000.0}
    assert "$20,000 per calendar day" in ld.source.quote and ld.authority == "owner"
    (rt,) = _kind(state, "reliability_target")
    assert rt.value == {"kind": "reliability_target", "milestone": "ENERGIZE-H2", "minimum": 0.9}
    assert "at least a 90% chance" in rt.source.quote


def test_questions(state):
    assert {q.id for q in state.questions} == set(QUESTIONS)
    qfacts = {f.value["question"]: f for f in _kind(state, "question")}
    for q in state.questions:
        latent, cost, delay = QUESTIONS[q.id]
        assert (q.latent, q.cost_usd, q.delay_days) == (latent, cost, delay), q.id
        assert q.owner_role
        lat = state.activity(q.latent)
        assert lat.duration.outcomes and not lat.duration.factors  # the answer reveals the latent's own outcome
        n = len(lat.duration.outcomes)
        assert len(q.reliability) == n
        for i, row in enumerate(q.reliability):
            assert len(row) == n and sum(row) == pytest.approx(1.0, abs=1e-12)
            assert row[i] == max(row)  # the answer is informative
        f = qfacts[q.id]
        assert (f.value["latent"], f.value["cost_usd"], f.value["delay_days"]) == (latent, cost, delay)
        assert f"${cost:,}" in f.source.quote and f"{delay} calendar days" in f.source.quote
    # Q1 latent has large uncertainty but ample slack; Q2 latent has small uncertainty on a +3-day-float chain
    _, tf = _finish(state)
    assert tf["UPS-SHIP"] == 30 and tf["XFMR-FAB"] == 3


def test_express_lever_v2_fields(state):
    lv = state.lever("L-XFMR-EXPRESS")
    assert lv.cost_schedule == [(0, 22000.0), (2, 25000.0), (4, 30000.0)]
    assert lv.reservation is not None and (lv.reservation.cost_usd, lv.reservation.hold_days) == (2000.0, 14)
    assert lv.valid_until_day == 3
    witness = next(q for q in state.questions if q.id == "Q-XFMR-WITNESS")
    assert lv.valid_until_day < state.today + witness.delay_days  # the slot expires before the answer arrives
    assert state.today + witness.delay_days <= lv.reservation.hold_days  # ...but a hold bought today outlives it
    costs = [c for _, c in lv.cost_schedule]
    assert costs == sorted(costs) and lv.cost_schedule[0] == (0, lv.cost_usd)
    quotes = {state.fact(fid).value.get("from_day"): state.fact(fid).source.quote for fid in lv.fact_ids}
    for day, cost in lv.cost_schedule:
        assert f"${cost:,.0f}" in quotes[day]
    hold = next(state.fact(fid) for fid in lv.fact_ids if "hold_days" in state.fact(fid).value)
    assert "$2,000" in hold.source.quote and "14 days" in hold.source.quote


def test_uncertainty_never_breaks_float_story(state):
    """Worst case of every outcome and every factor: the UPS chain still has slack (Q1 must be no_flip)."""
    worst = {a: max(o) for a, (o, _p, _f) in UNCERTAIN.items() if o}
    for _p, shift in FACTORS.values():
        for act, days in shift.items():
            worst[act] = worst.get(act, ACTIVITIES[act][0]) + days
    ups_end = worst["UPS-FAB"] + worst["UPS-SHIP"] + ACTIVITIES["UPS-INST"][0]
    assert ups_end <= 95 - ACTIVITIES["ENERGIZE-H2"][0]


def test_new_documents_are_synthetic_and_fictional(state):
    for d in state.documents:
        assert d.text.startswith("SYNTHETIC DEMO DATA"), d.doc_id
        for token in d.sender.replace("<", " ").replace(">", " ").split():
            if "@" in token:
                assert token.endswith(".example"), (d.doc_id, token)
