"""cpath.evidence: extraction, dates, authority, threads, truth maintenance, C6 checks, C7 evaluation.

Fixtures (tests/fixtures/evidence/*.json, SYNTHETIC, .example domains) hold one small e-mail set per phenomenon;
regenerate them with tests/fixtures/evidence/make_fixtures.py.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as hs

from cpath import llm
from cpath.evidence import authority as auth
from cpath.evidence.aliases import AliasTable
from cpath.evidence.checks import check_claim
from cpath.evidence.compiler import EvidenceCompiler, compile_documents, compile_state
from cpath.evidence.dates import find_dates, locale_prior, project_day
from cpath.evidence.evaluate import evaluate
from cpath.evidence.extract import ExtractContext, extract
from cpath.evidence.truth import TruthStore
from cpath.project import load_project
from cpath.schemas import Document, Fact, SourceRef

FIX = Path(__file__).resolve().parent / "fixtures" / "evidence"
DAY0 = dt.date(2027, 1, 4)  # Monday


def load_fixture(name: str):
    d = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    assert d["_label"].startswith("SYNTHETIC")
    docs = [Document(**x) for x in d["documents"]]
    assert all(".example" in x.sender for x in docs)
    return docs, d["day0"], AliasTable.from_dict(d["aliases"]), d["sender_roles"]


def compile_fixture(name: str, only=None, order=None):
    docs, day0, al, roles = load_fixture(name)
    if only is not None:
        docs = [x for x in docs if x.doc_id in only]
    if order is not None:
        docs = [docs[i] for i in order]
    return compile_documents(docs, day0, al, roles)


def claims_of(comp, doc_id):
    return [c for ex in comp.extractions if ex.doc_id == doc_id for c in ex.claims]


def date_of(claim):
    return claim.fact.value.get("date") if claim else None


ALL_FIXTURES = sorted(p.stem for p in FIX.glob("*.json"))

# --------------------------------------------------------------------------- dates (C2)


def _dates(text, anchor=DAY0, prior=None):
    return find_dates(text, anchor, prior)


def test_absolute_and_iso_dates_with_year_inference():
    ms = _dates("Hall 2 no later than 12 March 2027; ISO 2027-03-12; also March 12, 2027 and Mon 4 Jan.")
    got = [(m.text, m.readings[0].start.isoformat()) for m in ms]
    assert ("12 March 2027", "2027-03-12") in got and ("2027-03-12", "2027-03-12") in got
    assert ("March 12, 2027", "2027-03-12") in got
    m = next(m for m in ms if m.text.startswith("Mon"))
    assert m.readings[0].start == dt.date(2027, 1, 4) and m.year_inferred and not m.flags
    # a year-less date is placed in [-90, +275] days of the sent date
    assert _dates("ships 2 Dec", anchor=dt.date(2027, 1, 4))[0].readings[0].start == dt.date(2026, 12, 2)
    assert _dates("ships 2 Dec", anchor=dt.date(2027, 6, 4))[0].readings[0].start == dt.date(2027, 12, 2)
    assert "weekday mismatch" in _dates("Tuesday 4 January 2027")[0].flags[0]


def test_numeric_date_ambiguity_is_never_a_silent_pick():
    (m,) = _dates("will ship 03/04.")
    assert m.ambiguous and len(m.readings) == 2
    assert {r.start for r in m.readings} == {dt.date(2027, 3, 4), dt.date(2027, 4, 3)}
    assert abs(sum(r.probability for r in m.readings) - 1) < 1e-9
    assert {r.probability for r in m.readings} == {0.5}  # no locale evidence
    (m,) = _dates("passed on 12/21")  # only month/day is valid
    assert not m.ambiguous and m.readings[0].start == dt.date(2026, 12, 21)
    (m,) = _dates("passed on 21/12")
    assert not m.ambiguous and m.readings[0].start == dt.date(2026, 12, 21)
    assert not _dates("a 1/2 inch conduit, 2.5 MVA, 3-4 weeks, 24/7 support")


def test_locale_prior_from_domain_location_recipient_and_history():
    us = locale_prior("Jim <j@acme-pumps.us.example> (Houston, Texas, USA)")
    assert us.p_mdy == pytest.approx(0.8)
    assert locale_prior("R <r@x.example> (Inside Sales, Ohio, USA)").p_mdy == pytest.approx(0.8)
    us_to_in = locale_prior("Jim <j@acme-pumps.us.example>", "Site <t@pune-site.in.example> (Pune, India)")
    assert us_to_in.p_mdy == pytest.approx(4 / 5.5)
    hist = locale_prior("Jim <j@acme-pumps.us.example>", "Site <t@pune-site.in.example>", ["MDY"])
    assert hist.p_mdy == pytest.approx(36 / 37.5)
    india = locale_prior("P <p@deccan-pumps.in.example>", "", ["DMY", "DMY"])
    assert india.p_mdy == pytest.approx(0.03)  # clipped: both readings stay
    assert locale_prior("x <x@plain.example>").p_mdy == 0.5


def test_iso_weeks_relative_dates_and_ranges():
    (m,) = _dates("delivered to site in CW 12.")
    assert (m.readings[0].start, m.readings[0].end) == (dt.date(2027, 3, 22), dt.date(2027, 3, 28))
    (m,) = _dates("shipment planned for wk 32")
    assert m.readings[0].start == dt.date(2027, 8, 9)
    (m,) = _dates("2027-W10")
    assert m.readings[0].start == dt.date(2027, 3, 8)
    wed = dt.date(2027, 1, 6)
    (m,) = _dates("ships in two weeks", wed)
    assert m.readings[0].start == dt.date(2027, 1, 20)
    (m,) = _dates("ships next Friday", wed)
    assert m.ambiguous and [r.start for r in m.readings] == [dt.date(2027, 1, 8), dt.date(2027, 1, 15)]
    (m,) = _dates("ships next Friday", dt.date(2027, 1, 9))  # said on a Saturday: one reading
    assert not m.ambiguous and m.readings[0].start == dt.date(2027, 1, 15)
    assert _dates("by end of month", wed)[0].readings[0].start == dt.date(2027, 1, 31)
    assert _dates("by end of next month", wed)[0].readings[0].start == dt.date(2027, 2, 28)
    (m,) = _dates("mid-March")
    assert (m.readings[0].start, m.readings[0].end) == (dt.date(2027, 3, 11), dt.date(2027, 3, 20))
    assert not _dates("written report within 5 calendar days of the request")
    for text in ("between 10 and 14 March", "10-14 March 2027", "March 10-14, 2027", "from 10 March to 14 March"):
        (m,) = _dates(text)
        assert m.kind == "range" and (m.readings[0].start, m.readings[0].end) == (dt.date(2027, 3, 10),
                                                                                    dt.date(2027, 3, 14)), text
    assert [m.kind for m in _dates("moved from 10 March to 14 March")] == ["absolute", "absolute"]
    assert project_day(dt.date(2027, 3, 12), dt.date(2026, 12, 7)) == 95


# --------------------------------------------------------------------------- authority (C4)


def test_authority_table_is_explicit_and_ranks_as_documented():
    rows = auth.authority_rows()
    assert rows and all(set(r) == {"event_group", "role", "source_type", "rank", "rationale"} for r in rows)
    assert auth.rank("delivery", "committed", "po_ack") == 3
    assert auth.rank("delivery", "committed", "vendor_message") == 2
    assert auth.rank("delivery", "forecast", "schedule") < auth.rank("delivery", "forecast", "vendor_message")
    assert auth.rank("submittal", "actual", "engineer_message") > auth.rank("submittal", "actual", "vendor_message")
    assert auth.rank("delivery", "actual", "shipping_notice") == 3
    assert auth.rank("delivery", "required", "vendor_message") == 0  # a vendor cannot set the owner's date
    assert auth.rank("energization", "required", "owner_message") == 3
    st = load_project()
    roles = {d.doc_id: auth.classify_sender(d.sender) for d in st.documents}
    assert roles["D-OWNER-01"] == "owner" and roles["D-EOR-01"] == "engineer of record"
    assert roles["D-HAUL-01"] == "carrier" and roles["D-ELEC-01"] == "subcontractor"
    assert roles["D-SWGR-01"] == "vendor" and roles["D-SCHED-01"] == "general contractor"
    assert auth.source_type(st.doc("D-CONTRACT-01"), roles["D-CONTRACT-01"]) == "contract"


# --------------------------------------------------------------------------- phenomena (fixtures)


def test_out_of_order_latest_effective_forecast_wins():
    comp = compile_fixture("out_of_order", order=[2, 0, 1])
    ks = comp.state.keys[("CHLR.delivery", "date", "forecast")]
    assert date_of(comp.state.claims[ks.current]) == "2027-03-15"  # day 9, though it arrived first
    assert len(ks.stale) == 2 and not ks.conflict


def test_correction_retires_same_sender_claim_and_disregard_retracts():
    comp = compile_fixture("correction")
    st = comp.state
    chl = st.current("CHLR.ship", "date", "forecast")
    assert date_of(chl) == "2027-03-19"
    retired = st.keys[("CHLR.ship", "date", "forecast")].retired
    assert len(retired) == 1 and "corrected by COR-2" in next(iter(retired.values()))
    assert any(v["text"].startswith("12 March") for ex in comp.extractions for v in ex.negated_values)
    ahu = st.keys[("AHU.delivery", "date", "forecast")]
    assert ahu.current is None and "disregard" in next(iter(ahu.retired.values()))
    assert st.view("AHU.delivery", "date").best_estimate is None
    assert date_of(st.current("SWBD.delivery", "date", "forecast")) == "2027-03-09"  # other sender untouched
    assert not claims_of(comp, "COR-4")  # "send a confirmed date next week" is not a delivery date


def test_quoted_thread_dates_are_not_new_claims():
    comp = compile_fixture("quoted_thread")
    q1 = next(ex for ex in comp.extractions if ex.doc_id == "QT-1")
    assert {v["text"] for v in q1.quoted_values_ignored} >= {"2 March 2027", "5 March 2027"}
    assert [date_of(c) for c in claims_of(comp, "QT-1")] == ["2027-03-01"]
    assert [date_of(c) for c in claims_of(comp, "QT-2")] == ["2027-03-03"]
    st = comp.state
    assert date_of(st.current("SWBD.delivery", "date", "forecast")) == "2027-03-03"
    assert date_of(st.current("SWBD.delivery", "date", "required")) == "2027-03-01"
    for c in comp.claims:  # no claim value sits inside a quoted span
        ex = next(e for e in comp.extractions if e.doc_id == c.doc_id)
        assert not any(s <= c.value_span[0] < e for s, e in ex.quoted)


def test_explicit_quoted_spans_are_honoured():
    al = AliasTable.from_dict({"entities": [{"key": "CHLR", "aliases": ["chillers"]}]})
    text = "SYNTHETIC.\n\nThe chillers will ship on 12 March 2027.\nOld note: the chillers will ship on 2 March 2027.\n"
    s = text.index("Old note")
    d = Document(doc_id="QS", kind="email", sender="a <a@v.example> (Sales, V)", sent_day=1, text=text,
                 quoted_spans=[(s, len(text))])
    comp = compile_documents([d], DAY0, al)
    assert [date_of(c) for c in comp.claims] == ["2027-03-12"]


def test_ambiguous_numeric_date_us_vendor_to_indian_site():
    comp = compile_fixture("ambiguous_locale")
    (c,) = claims_of(comp, "AMB-1")
    rs = {r.value["date"]: r.probability for r in c.fact.alternatives}
    assert rs == {"2027-03-04": pytest.approx(4 / 5.5, abs=1e-4), "2027-04-03": pytest.approx(1.5 / 5.5, abs=1e-4)}
    assert c.fact.value["date"] == "2027-03-04" and c.needs_human_if_decision_relevant
    notes = " ".join(r.note for r in c.fact.alternatives)
    assert "sender domain" in notes and "recipient domain" in notes
    (c2,) = claims_of(comp, "AMB-2")  # Indian vendor: day/month favoured
    assert c2.fact.value["date"] == "2027-06-05" and len(c2.fact.alternatives) == 2
    assert comp.state.ambiguous == sorted([c.id, c2.id])


def test_ambiguous_numeric_date_uses_senders_other_messages():
    comp = compile_fixture("ambiguous_locale_history")
    (c,) = [x for x in claims_of(comp, "AMBH-2") if x.fact.attribute == "date"]
    assert {r.value["date"]: r.probability for r in c.fact.alternatives}["2027-03-04"] == pytest.approx(0.96)
    (c,) = [x for x in claims_of(comp, "AMBH-4") if x.fact.attribute == "date"]
    p = {r.value["date"]: r.probability for r in c.fact.alternatives}
    assert p == {"2027-06-05": pytest.approx(0.97), "2027-05-06": pytest.approx(0.03)}  # still two readings
    (fat,) = claims_of(comp, "AMBH-1")
    assert fat.fact.role == "actual" and not fat.fact.alternatives


def test_relative_dates_anchor_on_sent_day():
    comp = compile_fixture("relative_date")  # sent day 2 = Wednesday 6 January 2027
    assert date_of(comp.state.current("PANEL.ship", "date", "forecast")) == "2027-01-20"
    (fan,) = claims_of(comp, "REL-2")
    assert [r.value["date"] for r in fan.fact.alternatives] == ["2027-01-08", "2027-01-15"]
    assert date_of(comp.state.current("DRUM.delivery", "date", "forecast")) == "2027-01-31"


def test_iso_week_claims_are_ranges():
    comp = compile_fixture("iso_week")
    v = comp.state.current("GEN.delivery", "date", "forecast").fact.value
    assert (v["kind"], v["start"], v["end"]) == ("date_range", "2027-03-22", "2027-03-28")
    assert comp.state.current("XFMR.ship", "date", "forecast").fact.value["start"] == "2027-08-09"


def test_forecast_never_overwrites_commitment_and_stale_forecast():
    comp = compile_fixture("stale_vs_commitment", only={"STL-1", "STL-2"})
    v = comp.state.view("GEN.delivery", "date")
    st = comp.state
    assert date_of(st.claims[v.contractual]) == "2027-03-01" and st.claims[v.contractual].source_type == "po_ack"
    assert v.best_basis == "forecast" and date_of(st.claims[v.best_estimate]) == "2027-03-12"
    assert v.exposure_days == 11
    # a forecast older than a newer commitment is stale for the schedule
    comp = compile_fixture("stale_vs_commitment", only={"STL-3", "STL-4"})
    v = comp.state.view("CHLR.delivery", "date")
    assert v.best_basis == "committed" and date_of(comp.state.claims[v.best_estimate]) == "2027-03-01"
    assert v.stale_vs_commitment and v.stale_vs_commitment[0] in comp.state.stale
    # an actual (shipping notice) beats both
    comp = compile_fixture("stale_vs_commitment")
    v = comp.state.view("GEN.delivery", "date")
    assert v.best_basis == "actual" and date_of(comp.state.claims[v.best_estimate]) == "2027-01-26"
    assert date_of(comp.state.claims[v.contractual]) == "2027-03-01"


def test_conflict_between_equally_authoritative_sources():
    comp = compile_fixture("conflict")
    st = comp.state
    (cf,) = st.conflicts
    assert cf.rank == 2 and cf.effective_day == 7 and len(cf.claim_ids) == 2
    assert sorted(r.value["date"] for r in cf.readings) == ["2027-03-10", "2027-03-14"]
    assert all(r.probability == 0.5 for r in cf.readings)
    assert st.keys[("XFMR.delivery", "date", "forecast")].current is None  # no silent pick
    assert st.view("XFMR.delivery", "date").best_basis.startswith("conflict:")


def test_incoterm_shift_moves_the_date_to_origin():
    comp = compile_fixture("incoterm_shift")
    st = comp.state
    assert st.current("XFMR.delivery", "incoterm", "committed").fact.value["term"] == "EXW"
    assert date_of(st.current("XFMR.ship", "date", "forecast")) == "2027-03-10"
    assert st.keys[("XFMR.delivery", "date", "forecast")].current is None
    (shift,) = st.terms_shifts
    assert shift["from"] == ["DDP"] and shift["to"] == "EXW" and shift["delivery_dates_made_stale"]
    assert shift["derived_delivery"]["day"] == project_day(dt.date(2027, 3, 19), DAY0)


def test_status_authority_engineer_outranks_vendor():
    comp = compile_fixture("status_authority")
    ks = comp.state.keys[("SD.submittal", "status", "actual")]
    assert comp.state.claims[ks.current].fact.value["status"] == "revise_resubmit"
    assert len(ks.outranked) == 1  # the vendor's later "approved" is not entitled to override
    assert all(c.fact.mandatory_verification for c in comp.claims)


def test_versions_and_supersedes_retire_old_documents():
    al = AliasTable.from_dict({"entities": [{"key": "CHLR", "aliases": ["chillers"]}]})
    snd = "L <l@arctic-chillers.example> (Sales, Arctic Chillers)"
    v1 = Document(doc_id="S-1", kind="schedule", sender=snd, sent_day=1, version=1, text="The chillers ship 12 March 2027.")
    v2 = Document(doc_id="S-1", kind="schedule", sender=snd, sent_day=1, version=2, text="The chillers ship 20 March 2027.")
    comp = compile_documents([v2, v1], DAY0, al)
    assert date_of(comp.state.current("CHLR.ship", "date", "forecast")) == "2027-03-20"
    a = Document(doc_id="A", kind="email", sender=snd, sent_day=3, text="The chillers ship 12 March 2027.")
    b = Document(doc_id="B", kind="email", sender="o <o@other.example> (Sales, Other)", sent_day=2,
                 supersedes="A", text="The chillers ship 25 March 2027.")
    st = compile_documents([a, b], DAY0, al).state
    assert date_of(st.current("CHLR.ship", "date", "forecast")) == "2027-03-25"
    assert any("superseded by B" in r for r in st.retired.values())


# --------------------------------------------------------------------------- order independence (Hypothesis)


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(hs.sampled_from(ALL_FIXTURES), hs.randoms(use_true_random=False))
def test_document_arrival_order_does_not_change_the_state(name, rnd):
    docs, day0, al, roles = load_fixture(name)
    ref = compile_documents(docs, day0, al, roles).state.canonical()
    perm = list(docs)
    rnd.shuffle(perm)
    inc = EvidenceCompiler(day0, al, roles)
    for d in perm:  # incremental arrival
        inc.add_document(d)
    assert inc.compile().state.canonical() == ref


@settings(max_examples=40, deadline=None)
@given(hs.randoms(use_true_random=False))
def test_truth_store_claim_order_does_not_change_the_state(rnd):
    docs, day0, al, roles = [], None, None, None
    claims, metas = [], []
    for name in ("out_of_order", "correction", "conflict", "stale_vs_commitment", "incoterm_shift"):
        comp = compile_fixture(name)
        claims += comp.claims
        metas += list(comp.store._metas.values())
    ref = TruthStore(claims, metas).state().canonical()
    c2, m2 = list(claims), list(metas)
    rnd.shuffle(c2)
    rnd.shuffle(m2)
    store = TruthStore()
    while c2 or m2:  # arrive in random batches
        k = rnd.randint(1, 4)
        store.add(c2[:k], m2[:k])
        c2, m2 = c2[k:], m2[k:]
    assert store.state().canonical() == ref


@settings(max_examples=40, deadline=None)
@given(hs.lists(hs.tuples(hs.integers(0, 30), hs.integers(1, 28)), min_size=1, max_size=6, unique_by=lambda t: t[0]),
       hs.randoms(use_true_random=False))
def test_latest_effective_claim_wins_in_any_order(updates, rnd):
    al = AliasTable.from_dict({"entities": [{"key": "CHLR", "aliases": ["chillers"]}]})
    snd = "L <l@arctic-chillers.example> (Sales, Arctic Chillers)"
    docs = [Document(doc_id=f"U{i}", kind="email", sender=snd, sent_day=day,
                     text=f"Estimate: the chillers arrive on site on {dom} March 2027.")
            for i, (day, dom) in enumerate(updates)]
    rnd.shuffle(docs)
    st = compile_documents(docs, DAY0, al).state
    day, dom = max(updates)
    assert date_of(st.current("CHLR.delivery", "date", "forecast")) == f"2027-03-{dom:02d}"


# --------------------------------------------------------------------------- C6 semantic checks


def test_semantic_checks_refute_wrong_value_and_unnamed_subject():
    comp = compile_fixture("out_of_order")
    c = claims_of(comp, "OOO-1")[0]
    assert not any(v.verdict == "refuted" for v in c.fact.verification) and not c.needs_human_if_decision_relevant
    doc = next(d for d in comp.documents if d.doc_id == "OOO-1")
    c.fact.value = {"kind": "date", "date": "2027-03-11", "day": 66}
    c.fact.confidence = 1.0
    check_claim(c, doc, comp.ctx, locale_prior(doc.sender))
    rt = next(v for v in c.fact.verification if v.by == "value_roundtrip")
    assert rt.verdict == "refuted" and c.needs_human_if_decision_relevant and c.fact.confidence <= 0.5
    st = load_project()
    comp = compile_state(st)
    attic = next(c for c in comp.claims if c.doc_id == "D-BUSWAY-02")
    assert attic.entity.startswith("UNTRACKED:attic")  # not silently attached to the Hall 2 busway
    sm = next(v for v in attic.fact.verification if v.by == "subject_mention")
    assert sm.verdict == "refuted" and attic.needs_human_if_decision_relevant
    assert any("BUSWAY" in n for n in attic.notes)
    fab = next(c for c in comp.claims if c.fact.subject == "SWGR.fabrication" and c.fact.attribute == "duration_days"
               and c.modality == "assertion")
    assert fab.fact.value["days"] == 56 and {v.by: v.verdict for v in fab.fact.verification}["consistency"] == "confirmed"


def test_options_and_conditionals_do_not_overwrite_assertions():
    st = compile_state(load_project()).state
    sd = st.current("SUB-SWGR-SD.review", "duration_days", "committed")
    assert sd.fact.value["days"] == 10  # "expedited review in 6 calendar days" is an option, listed only
    assert st.current("SWGR.fabrication", "duration_days", "committed").fact.value["days"] == 56
    opts = [c for c in st.claims.values() if c.fact.subject == "SUB-SWGR-SD.review" and c.modality == "option"]
    assert {c.fact.value.get("days") for c in opts if c.fact.attribute == "duration_days"} == {6}


# --------------------------------------------------------------------------- model extractor


def _model_doc():
    al = AliasTable.from_dict({"entities": [{"key": "CHLR", "aliases": ["chiller"]}]})
    d = Document(doc_id="M-1", kind="email", sender="L <l@arctic-chillers.example> (Sales, Arctic Chillers)",
                 sent_day=1, text="SYNTHETIC.\n\nChiller submittal: Approved.\n")
    return d, al


def test_model_extractor_without_provider_is_skipped_not_guessed(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(llm, "_PROVIDERS", {})
    d, al = _model_doc()
    ex = extract(d, ExtractContext.build([d], DAY0, al, model="claude-opus-5-5"))
    assert not ex.claims and ex.model_candidates
    assert "NotConfigured" in ex.model_skipped[0]["reason"]
    ex = extract(d, ExtractContext.build([d], DAY0, al))  # no model id requested
    assert "not requested" in ex.model_skipped[0]["reason"]


def test_model_extractor_claims_are_checked_by_code(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path)
    replies = iter([
        json.dumps({"claims": [{"quote": "Approved", "kind": "status", "attribute": "status", "value": "approved",
                                "role": "actual"}]}),
        json.dumps({"claims": [{"quote": "Approved", "kind": "status", "attribute": "status", "value": "rejected",
                                "role": "actual"},
                               {"quote": "not in the sentence", "kind": "status", "attribute": "status",
                                "value": "approved", "role": "actual"}]}),
    ])
    monkeypatch.setattr(llm, "_PROVIDERS", {"anthropic": lambda prompt, model, params: (next(replies), 10, 5, 0.0)})
    d, al = _model_doc()
    ex = extract(d, ExtractContext.build([d], DAY0, al, model="claude-opus-5-5"))
    (c,) = ex.claims
    assert c.extractor == "model:claude-opus-5-5" and c.fact.value["status"] == "approved"
    assert {v.by: v.verdict for v in c.fact.verification}["value_roundtrip"] == "confirmed"
    assert ex.usage and not ex.usage[0].cached
    ex = extract(d, ExtractContext.build([d], DAY0, al, model="claude-opus-5-5"))  # cached reply, same claim
    assert ex.usage[0].cached and ex.claims[0].fact.value["status"] == "approved"
    d2 = d.model_copy(update={"doc_id": "M-2", "sent_day": 2})  # new prompt (sent date) -> second reply
    ex = extract(d2, ExtractContext.build([d2], DAY0, al, model="claude-opus-5-5"))
    (bad,) = ex.claims  # the quote that is not in the sentence was rejected
    assert {v.by: v.verdict for v in bad.fact.verification}["value_roundtrip"] == "refuted"
    assert bad.needs_human_if_decision_relevant
    assert any("rejected" in s["reason"] for s in ex.model_skipped)


# --------------------------------------------------------------------------- C7 evaluation


def _fact(fid, doc, s, e, value, role="forecast", attribute="date", subject="X.delivery", alts=()):
    return Fact(id=fid, value=value, source=SourceRef(doc_id=doc, start=s, end=e, quote="x" * (e - s)), role=role,
                attribute=attribute, subject=subject, alternatives=list(alts))


def test_evaluate_precision_recall_role_and_value_accuracy():
    d1 = {"kind": "date", "date": "2027-03-10", "day": 65}
    gold = [_fact("g1", "D", 0, 10, d1), _fact("g2", "D", 20, 30, {"kind": "duration", "days": 5},
                                                 role="committed", attribute="duration_days")]
    pred = [_fact("p1", "D", 2, 8, d1), _fact("p2", "D", 22, 28, {"kind": "duration", "days": 6}, role="forecast",
                                              attribute="duration_days"),
            _fact("p3", "D", 40, 50, d1)]
    r = evaluate(pred, gold)
    assert (r["precision"], r["recall"]) == (pytest.approx(2 / 3, abs=1e-4), 1.0)
    assert r["role_accuracy"] == 0.5 and r["value_accuracy"] == 0.5
    r = evaluate(pred, gold, restrict_to_gold_spans=True)
    assert r["precision"] == 1.0 and r["n_unannotated"] == 1
    assert evaluate(gold, gold)["f1"] == 1.0
    composite = [_fact("h", "D", 0, 30, {"lever": "L", "effect_days": 5, "cost_usd": 18000}, attribute="",
                       subject="")]
    r = evaluate([_fact("m", "D", 20, 25, {"kind": "money", "amount": 18000.0, "currency": "USD"}, attribute="cost")],
                 composite)
    assert r["recall"] == 1.0 and r["value_accuracy"] == 1.0


# --------------------------------------------------------------------------- analyzer on Project Alpha


def test_evidence_analyzer_on_project_alpha(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(llm, "_PROVIDERS", {})
    from cpath import registry
    from cpath.evidence import analyzer  # noqa: F401  (registers "evidence")

    st = load_project()
    before = [f.model_dump() for f in st.facts]
    env = registry.ANALYZERS["evidence"].run(st)
    assert [f.model_dump() for f in st.facts] == before  # informative only
    json.dumps(env.model_dump())
    assert all(v.passed for v in env.checks) and not env.needs_human
    r = env.result
    ag = r["agreement_with_project_facts"]["annotated_spans_only"]
    # every hand-authored fact that carries a value is recovered from its document (structural facts with no
    # value, e.g. predecessor lists, are reported in unmatched_gold)
    assert ag["recall_gold_with_values"] == 1.0
    assert set(ag["unmatched_gold"]) == {"F-ELEC-ENERGIZE-PRED", "F-ELEC-INSTALL-PRED", "F-SWGR-FAB-PRED",
                                         "F-XFMR-WITNESS-OFFER"}
    assert ag["value_accuracy"] >= 0.9 and ag["role_accuracy"] >= 0.9
    (amb,) = r["ambiguous"]
    hand = st.fact("F-BUSWAY-ATTIC-SHIP")
    assert {x["value"]["date"]: x["probability"] for x in amb["readings"]} == \
        {a.value: a.probability for a in hand.alternatives}
    assert r["model_extractor"]["skipped"] and all("NotConfigured" in s["reason"]
                                                  for s in r["model_extractor"]["skipped"])
    assert r["summary"]["conflicts"] == 0
    req = next(v for v in r["views"] if v["subject"] == "ENERGIZE.energization" and v["attribute"] == "date")
    assert r["claims"][[c["id"] for c in r["claims"]].index(req["required"])]["value"]["day"] == 95
