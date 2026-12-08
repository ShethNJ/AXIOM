"""Available matched systems."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class System:
    id: str
    description: str
    uses_model: bool = True


SYSTEMS = {
    spec.id: spec for spec in (
        System("direct", "Frontier model, direct structured decision"),
        System("python", "Frontier model with offline Python and OR-Tools"),
        System("conductor", "Conventional model conductor with deterministic v6 specialists"),
        System("v5", "Axiom v5 rules and production routes", uses_model=False),
        System("v6-no-voc", "Axiom v6 with CPATH_V6_VOC=0"),
        System("v6", "Axiom v6 complete"),
    )
}
