"""Evidence compiler: documents -> claims -> truth state (order-independent by construction).

`EvidenceCompiler` keeps the *set* of documents (keyed by doc_id and version). `compile()` re-derives every
claim with the full context (the sender's other messages feed the date-locale prior), then runs truth
maintenance, so the result is a function of the document set, not of the order documents arrived in.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Iterable, Optional

from cpath.evidence.aliases import AliasTable
from cpath.evidence.extract import Claim, DocExtraction, ExtractContext, extract
from cpath.evidence.truth import TruthState, TruthStore, metas_from
from cpath.schemas import Document, ProjectState


@dataclass
class Compiled:
    ctx: ExtractContext
    documents: list[Document]
    extractions: list[DocExtraction]
    store: TruthStore
    state: TruthState
    usage: list = field(default_factory=list)

    @property
    def claims(self) -> list[Claim]:
        return [c for ex in self.extractions for c in ex.claims]


class EvidenceCompiler:
    def __init__(self, day0: dt.date | str, aliases: AliasTable, sender_roles: Optional[dict[str, str]] = None,
                 model: Optional[str] = None):
        self.day0 = dt.date.fromisoformat(day0) if isinstance(day0, str) else day0
        self.aliases = aliases
        self.sender_roles = dict(sender_roles or {})
        self.model = model
        self._docs: dict[tuple[str, int], Document] = {}

    def add_document(self, doc: Document) -> None:
        self._docs[(doc.doc_id, doc.version)] = doc

    def add_documents(self, docs: Iterable[Document]) -> None:
        for d in docs:
            self.add_document(d)

    def compile(self) -> Compiled:
        docs = [self._docs[k] for k in sorted(self._docs)]
        ctx = ExtractContext.build(docs, self.day0, self.aliases, self.sender_roles, self.model)
        exs = [extract(d, ctx) for d in docs]
        store = TruthStore()
        store.add([c for ex in exs for c in ex.claims], metas_from(docs, exs, self.aliases))
        usage = [u for ex in exs for u in ex.usage]
        return Compiled(ctx=ctx, documents=docs, extractions=exs, store=store, state=store.state(), usage=usage)


def compile_documents(docs: Iterable[Document], day0: dt.date | str, aliases: AliasTable,
                      sender_roles: Optional[dict[str, str]] = None, model: Optional[str] = None) -> Compiled:
    c = EvidenceCompiler(day0, aliases, sender_roles, model)
    c.add_documents(docs)
    return c.compile()


def compile_state(state: ProjectState, documents: Optional[Iterable[Document]] = None,
                  aliases: Optional[AliasTable] = None, sender_roles: Optional[dict[str, str]] = None,
                  model: Optional[str] = None) -> Compiled:
    table = AliasTable.from_state(state)
    if aliases is not None:
        table = table.merged(aliases)
    return compile_documents(documents if documents is not None else state.documents, state.day0_date, table,
                             sender_roles, model)
