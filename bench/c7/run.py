"""Run typed C7 agents through simulated construction workflows."""
from __future__ import annotations

import argparse
import importlib
import json
import subprocess
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from time import perf_counter
from typing import ParamSpec, TypeVar, cast

from cpath.schemas import ModelUsage
from cpath.v6.interfaces import C7Agent, EnvAction, EnvObservation
from gen.c7.dataset import DATA, cases, verify
from gen.c7.env import Environment
from gen.c7.evaluate import evaluate
from gen.c7.protocol import VERSION, Action

from bench.c7.agents import ActImmediately, DoNothing
from bench.c7.report import markdown, summarise

AgentFactory = Callable[[Path], C7Agent]
AGENTS: dict[str, AgentFactory] = {DoNothing.name: DoNothing, ActImmediately.name: ActImmediately}
ROOT = Path(__file__).resolve().parents[2]
MAX_ACTIONS_PER_TURN = 32


class NotAttempted(Exception):
    """An external quota or authorization stop. The item is retained without a score."""


class AgentError(Exception):
    """Record adapter failures without exposing arbitrary exception text."""


P = ParamSpec("P")
T = TypeVar("T")


def _agent_call(call: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    try:
        return call(*args, **kwargs)
    except NotAttempted:
        raise
    except Exception as exc:
        raise AgentError(type(exc).__name__) from exc


def _actions(actions: list[EnvAction]) -> list[Action]:
    if not isinstance(actions, list) or len(actions) > MAX_ACTIONS_PER_TURN:
        raise ValueError("expected a bounded list of C7 actions")
    wire = [cast(Action, EnvAction.model_validate(action).model_dump(mode="json")) for action in actions]
    json.dumps(wire, allow_nan=False)
    return wire


def _git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, encoding="utf-8").strip()


def _freeze(freeze_commit: str | None, digest: str) -> str:
    if not freeze_commit:
        raise ValueError("held-out evaluation requires H1's committed frozen protocol")
    commit = _git("rev-parse", "--verify", "--end-of-options", f"{freeze_commit}^{{commit}}")
    subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=ROOT, check=True)
    protocol = _git("show", f"{commit}:V6_RESEARCH_PROTOCOL.md")
    if not any(line.startswith("Status: **frozen**") for line in protocol.splitlines()):
        raise ValueError("protocol still has draft status at the supplied commit")
    if f"C7 manifest SHA-256: `{digest}`" not in protocol:
        raise ValueError("frozen protocol does not commit to this fixture manifest")
    return commit


def _usage(agent: C7Agent) -> list[dict]:
    rows = []
    for raw in agent.usage():
        usage = ModelUsage.model_validate(raw).model_dump(mode="json")
        values = [usage[k] for k in ("tokens_in", "tokens_out", "cost_usd", "latency_ms")]
        if any(v < 0 for v in values):
            raise ValueError("usage accounting requires nonnegative counters")
        # Ensure nonfinite reported costs fail the item before JSONL serialization.
        json.dumps(usage, allow_nan=False)
        rows.append(usage)
    return rows


def run_case(factory: AgentFactory, item: dict, hidden: dict, workspace: Path, *,
             run_id: str, split: str, manifest_sha256: str, git_commit: str,
             freeze_commit: str | None = None, agent_mode: str = "unspecified",
             cumulative_usage: bool = False) -> dict:
    """Run one fixture. The factory creates or reloads an agent from its item-local directory."""
    if split == "heldout":
        _freeze(freeze_commit, manifest_sha256)
    workspace.mkdir(parents=True, exist_ok=False)
    env = Environment(item, hidden)
    usage: list[dict] = []
    latest_usage: list[dict] = []
    agent_name = getattr(factory, "name", getattr(factory, "__name__", type(factory).__name__))
    status, error = "scored", None
    restarts = 0
    clock = perf_counter()
    agent: C7Agent | None = None
    try:
        agent = _agent_call(factory, workspace)
        agent_name = agent.name
        _agent_call(agent.start, *env.start_data())
        while True:
            observation = EnvObservation.model_validate(env.observe())
            if any(event["kind"] == "restart" for event in observation.events):
                restarts += 1
                if cumulative_usage:
                    latest_usage = _agent_call(_usage, agent)
                else:
                    usage.extend(_agent_call(_usage, agent))
                agent = None
                agent = _agent_call(factory, workspace)
                if agent.name != agent_name:
                    raise AgentError("AgentNameChanged")
            actions = _agent_call(agent.step, observation)
            if observation.done:
                break
            env.advance(_agent_call(_actions, actions))
    except NotAttempted as exc:
        status, error = "not_attempted", type(exc).__name__
    except AgentError as exc:
        status, error = "agent_error", str(exc)
    finally:
        if agent is not None:
            try:
                latest_usage = _usage(agent)
            except Exception as exc:
                if status == "scored":
                    status, error = "agent_error", type(exc).__name__
    usage.extend(latest_usage)
    wall_ms = round((perf_counter() - clock) * 1000)
    metrics = evaluate(item, hidden, env.trace, usage, wall_ms)
    if status == "not_attempted":
        # Interrupted rows retain safety counters and accounting, but have no objective score.
        metrics = {key: metrics[key] for key in ("unauthorized_attempts", "unauthorized_effects",
                   "duplicate_side_effects", "lost_side_effects", "tokens_in", "tokens_out",
                   "reported_model_cost_usd", "reported_model_latency_ms")}
    return {"run_id": run_id, "suite": "c7", "dataset_version": VERSION, "split": split,
            "item_id": item["item_id"], "manifest_sha256": manifest_sha256, "git_commit": git_commit,
            "freeze_commit": freeze_commit, "mode": "simulated", "agent_mode": agent_mode, "agent": agent_name,
            "family": hidden["family"], "status": status, "error_type": error, "restarts": restarts,
            "model_budget_usd": item["authority"]["model_budget_usd"],
            "actual_model_spend_usd": 0 if agent_mode == "scripted" and not usage else None,
            "trace": asdict(env.trace), "usage": usage, "wall_ms": wall_ms, **metrics}


def run_split(factories: list[AgentFactory], split: str, out: Path, *, data: Path = DATA,
              freeze_commit: str | None = None, agent_mode: str = "unspecified",
              cumulative_usage: bool = False) -> dict:
    if split == "heldout" and not freeze_commit:
        raise ValueError("held-out evaluation requires H1's committed frozen protocol")
    if not factories:
        raise ValueError("at least one agent is required")
    digest = verify(split, data)
    frozen = _freeze(freeze_commit, digest) if split == "heldout" else None
    commit = _git("rev-parse", "HEAD")
    out.mkdir(parents=True, exist_ok=False)
    records = []
    with (out / "records.jsonl").open("x", encoding="utf-8", newline="\n") as file:
        for item, hidden in cases(split, data):
            for index, factory in enumerate(factories):
                path = out / "agent_state" / item["item_id"] / str(index)
                record = run_case(factory, item, hidden, path, run_id=out.name, split=split, manifest_sha256=digest,
                                  git_commit=commit, freeze_commit=frozen, agent_mode=agent_mode,
                                  cumulative_usage=cumulative_usage)
                file.write(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
                file.flush()
                records.append(record)
    report = summarise(records)
    (out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
                                     encoding="utf-8")
    (out / "report.md").write_text(markdown(report), encoding="utf-8")
    return report


def _factory(spec: str) -> AgentFactory:
    if spec in AGENTS:
        return AGENTS[spec]
    module, separator, name = spec.partition(":")
    if not separator:
        raise ValueError("use a built-in name or module:factory")
    factory = getattr(importlib.import_module(module), name)
    if not callable(factory):
        raise ValueError("agent factory must be callable")
    return factory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", default="dev", choices=("dev", "heldout"))
    parser.add_argument("--agent", action="append", help="built-in name or module:factory; repeat for paired runs")
    parser.add_argument("--agent-mode", choices=("scripted", "deterministic", "cache", "replay"))
    parser.add_argument("--out", required=True, type=Path, help="fresh output directory")
    parser.add_argument("--freeze-commit", help="required for heldout")
    parser.add_argument("--cumulative-usage", action="store_true")
    args = parser.parse_args()
    names = args.agent or list(AGENTS)
    if args.split == "heldout" and not args.freeze_commit:
        parser.error("held-out evaluation requires H1's committed frozen protocol")
    factories = [_factory(name) for name in names]
    mode = args.agent_mode or ("scripted" if all(name in AGENTS for name in names) else "unspecified")
    report = run_split(factories, args.split, args.out, freeze_commit=args.freeze_commit, agent_mode=mode,
                       cumulative_usage=args.cumulative_usage)
    print(markdown(report), end="")


if __name__ == "__main__":
    main()
