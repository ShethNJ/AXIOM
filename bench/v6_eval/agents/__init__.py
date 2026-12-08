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
        System("v6-d", "Axiom v6 complete, deterministic configuration (rules interpreter, model budget 0; "
                       "protocol arm S6-d, entry point cpath.v6.c7agent:V6Agent)", uses_model=False),
    )
}
