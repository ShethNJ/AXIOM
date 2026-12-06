"""Analyzer "evidence": extraction + truth maintenance over state.documents (informative; never edits state.facts).

Registered via registry.register_analyzer when this module is imported. (H1: add "cpath.evidence" to
registry.PLUGIN_PACKAGES, or a one-line shim cpath/analyzers/evidence.py `import cpath.evidence.analyzer`.)
"""
from __future__ import annotations

import os
from typing import Optional

from cpath.evidence import authority as auth
from cpath.evidence import dates as dates_mod
from cpath.evidence.checks import PENALTY
from cpath.evidence.compiler import compile_state
from cpath.evidence.evaluate import evaluate
from cpath.evidence.model import DEFAULT_MODEL
from cpath.project import new_run_id
from cpath.registry import register_analyzer
from cpath.schemas import Envelope, JobProgram, ProjectState, Verdict

ASSUMPTIONS = [
    f"numeric dates with two valid readings keep both; locale prior: sender locale x{dates_mod.LR_SENDER_LOCALE:g}, "
    f"recipient locale x{dates_mod.LR_RECIPIENT_LOCALE:g}, each of the sender's own unambiguous numeric dates "
    f"x{dates_mod.LR_OWN_UNAMBIGUOUS:g} (cap x{dates_mod.MAX_OWN_FACTOR:g}), clipped to "
    f"[{dates_mod.P_CLIP[0]}, {dates_mod.P_CLIP[1]}]",
    f"a date without a year is placed within [{dates_mod.YEAR_WINDOW[0]}, +{dates_mod.YEAR_WINDOW[1]}] days of the "
    "sent date",
    "'next <weekday>' said earlier in the same week has two readings at 0.5 each",
    f"semantic-check confidence factors: unclear x{PENALTY['unclear']}, refuted x{PENALTY['refuted']}",
    "a conflict between equally authoritative sources is reported with an equal prior over the values",
    "authority ranks are the table in cpath/evidence/authority.py (result.authority_table)",
    "the analyzer is informative: state.facts (hand-authored) are compared, never replaced",
]


class EvidenceAnalyzer:
    name = "evidence"
    description = ("Compile the project's documents into cited claims (dates, durations, statuses, Incoterms, money, "
                   "PO numbers) and maintain the truth per subject: current value per role, best estimate vs "
                   "contractual commitment, conflicts, ambiguous dates with readings, stale and retracted claims, "
                   "and agreement with the project's recorded facts. Informative: never changes the project.")
    needs: set[str] = set()

    def run(self, state: ProjectState, job: Optional[JobProgram] = None) -> Envelope:
        model = os.environ.get("CPATH_EVIDENCE_MODEL", DEFAULT_MODEL) or None
        comp = compile_state(state, model=model)
        st = comp.state
        claims = comp.claims
        by_id = {c.id: c for c in claims}
        texts = {d.doc_id: d.text for d in comp.documents}
        quotes_ok = all(texts[c.doc_id][c.fact.source.start:c.fact.source.end] == c.fact.source.quote for c in claims)
        in_quoted = [c.id for c in claims for ex in comp.extractions if ex.doc_id == c.doc_id
                     for s, e in ex.quoted if s <= c.value_span[0] < e]
        ambiguous = [{"claim_id": i, "subject": by_id[i].fact.subject, "attribute": by_id[i].fact.attribute,
                      "quote": by_id[i].fact.source.quote, "doc_id": by_id[i].doc_id,
                      "readings": [r.model_dump() for r in by_id[i].fact.alternatives]} for i in st.ambiguous]
        agreement = evaluate([c.fact for c in claims], state.facts, day0=state.day0_date, restrict_to_gold_spans=True)
        agreement_all = evaluate([c.fact for c in claims], state.facts, day0=state.day0_date)
        skipped = [s for ex in comp.extractions for s in ex.model_skipped]
        cands = sum(len(ex.model_candidates) for ex in comp.extractions)
        used = sum(1 for c in claims if c.extractor.startswith("model:"))
        sources = []
        seen = set()
        for cid in [i for cf in st.conflicts for i in cf.claim_ids] + list(st.ambiguous):
            src = by_id[cid].fact.source
            k = (src.doc_id, src.start, src.end)
            if k not in seen:
                seen.add(k)
                sources.append(src)
        result = {
            "summary": {
                "documents": len(comp.documents), "claims": len(claims),
                "maintained_claims": sum(c.maintained for c in claims),
                "keys": len(st.keys), "conflicts": len(st.conflicts), "ambiguous": len(st.ambiguous),
                "stale": len(st.stale), "retired": len(st.retired),
                "quoted_values_ignored": sum(len(ex.quoted_values_ignored) for ex in comp.extractions),
                "negated_values": sum(len(ex.negated_values) for ex in comp.extractions),
                "needs_human_if_decision_relevant": sum(c.needs_human_if_decision_relevant for c in claims),
            },
            "claims": [c.to_dict() for c in claims],
            "keys": [k.to_dict() for k in (st.keys[x] for x in sorted(st.keys))],
            "views": [v.to_dict() for v in (st.views[x] for x in sorted(st.views))],
            "conflicts": [c.to_dict() for c in st.conflicts],
            "ambiguous": ambiguous,
            "stale": dict(sorted(st.stale.items())),
            "retired": dict(sorted(st.retired.items())),
            "terms_shifts": st.terms_shifts,
            "quoted_values_ignored": [v for ex in comp.extractions for v in ex.quoted_values_ignored],
            "negated_values": [v for ex in comp.extractions for v in ex.negated_values],
            "needs_human_if_decision_relevant": sorted(c.id for c in claims if c.needs_human_if_decision_relevant),
            "model_extractor": {"model": model, "candidate_sentences": cands, "claims_from_model": used,
                                "skipped": skipped},
            "agreement_with_project_facts": {"annotated_spans_only": agreement, "all_claims": agreement_all},
            "authority_table": auth.authority_rows(),
        }
        checks = [
            Verdict(check="evidence:quotes_exact", passed=quotes_ok,
                    detail="every claim quote equals document.text[start:end]"),
            Verdict(check="evidence:no_claim_from_quoted_text", passed=not in_quoted,
                    detail=", ".join(in_quoted)),
        ]
        failed = [v for v in checks if not v.passed]
        return Envelope(run_id=new_run_id(), analyzer=self.name, result=result, sources=sources,
                        confidence=1.0, needs_human=bool(failed),
                        reason=("evidence check failed: " + "; ".join(v.check for v in failed)) if failed else None,
                        checks=checks, usage=comp.usage, assumptions=ASSUMPTIONS,
                        optimality_scope="")


ANALYZER = register_analyzer(EvidenceAnalyzer())
