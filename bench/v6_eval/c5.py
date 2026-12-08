"""Use the unchanged CIB simulator, policy interface and scorer."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from typing import Iterator

from bench.construction.suite import SUITE_C5
from bench.construction import c5
from bench.v6_eval.agents.model import C5Decision
from cpath.v6.interfaces import canonical_hash
from gen.simulator import public_view


def cases(split: str) -> tuple[str, list[dict]]:
    return SUITE_C5.dataset_version(split), SUITE_C5.items(split)


@contextmanager
def registered_policy(decide: Callable[[dict], dict]) -> Iterator[str]:
    name = "v6-matched-current-row"  # one job per process
    prior = c5.POLICIES.get(name)
    cache: dict[str, C5Decision] = {}

    def factory(instance: dict):
        def policy(obs: dict) -> dict:
            visible = public_view(instance, obs)
            key = canonical_hash(visible)
            if key not in cache:
                cache[key] = C5Decision.model_validate(decide(visible))
            return cache[key].model_dump()

        return policy

    c5.register_policy(name, factory, "v6 matched policy")
    try:
        yield name
    finally:
        if prior is None:
            c5.POLICIES.pop(name, None)
        else:
            c5.POLICIES[name] = prior


def run_item(item: dict, decide: Callable[[dict], dict] | None) -> dict:
    suite = c5.C5Suite("c5")
    if decide is None:
        output = suite.run_engine(item)
    else:
        with registered_policy(decide) as name:
            output = suite.run_system(name, item)
    score = suite.score(item, output)
    return {"success": score["correct"], "metrics": score["metrics"], "detail": score["detail"]}
