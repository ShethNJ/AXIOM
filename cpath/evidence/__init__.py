"""Evidence compiler and truth maintenance (PLAN §4.C, worker wC-evidence).

Modules: dates (C2), aliases (subjects), authority (C4), threads (C3), extract (C1), checks (C6), model (optional
model extractor via cpath.llm), truth (C3-C5), compiler (documents -> truth state), evaluate (C7),
analyzer (registers the "evidence" analyzer on import).

Importing this package does NOT register the analyzer; import `cpath.evidence.analyzer` for that.
"""
from cpath.evidence.compiler import Compiled, EvidenceCompiler, compile_documents, compile_state  # noqa: F401
from cpath.evidence.evaluate import evaluate  # noqa: F401
from cpath.evidence.extract import Claim, ExtractContext, extract, extract_facts  # noqa: F401
from cpath.evidence.truth import TruthState, TruthStore  # noqa: F401
