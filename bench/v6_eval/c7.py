"""Bridge the matched systems to worker F's C7 harness and grader."""
from __future__ import annotations

from collections.abc import Callable
from hashlib import sha256
import os
from pathlib import Path

from bench.v6_eval.budget import BudgetExceeded, InvalidReply, ItemBudget, Pending, QuotaStop
from bench.v6_eval.records import Case
from cpath.v6.interfaces import C7Agent, EnvObservation

DEV_CHECKOUT_ENV = "CPATH_EVAL_C7_DEV_CHECKOUT"


def harness(split: str):
    if path := os.environ.get(DEV_CHECKOUT_ENV):
        if split != "dev":
            raise ValueError(f"{DEV_CHECKOUT_ENV} supports only C7 dev")
        import bench
        import gen

        checkout = Path(path).resolve(strict=True)
        for package in (bench, gen):
            source = str(checkout / package.__name__)
            if source not in package.__path__:
                package.__path__.append(source)
    try:
        from bench.c7 import run
    except ImportError:
        raise Pending("worker F C7 harness unavailable; use --benchmark c7-fake --mode scripted") from None
    return run


def source_digest(split: str) -> str:
    run = harness(split)
    root = Path(run.__file__).resolve().parents[2]
    digest = sha256()
    for package in ("bench", "gen"):
        for path in sorted((root / package / "c7").glob("*.py")):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def cases(split: str, freeze_commit: str | None) -> tuple[str, list[Case]]:
    run = harness(split)
    digest = run.verify(split)
    if split == "heldout":
        run._freeze(freeze_commit, digest)
    return digest, [
        Case(item_id=item["item_id"], source_instance=item["item_id"], family=hidden["family"],
             event_types=sorted({event["kind"] for event in hidden["events"]}),
             payload={"manifest_sha256": digest, "freeze_commit": freeze_commit})
        for item, hidden in run.cases(split)
    ]


def run_item(case: Case, factory: Callable[[Path], C7Agent], workspace: Path, split: str,
             budget: ItemBudget, git_commit: str, execution_mode: str) -> dict:
    run = harness(split)
    item, hidden = next(pair for pair in run.cases(split) if pair[0]["item_id"] == case.item_id)
    captured: Exception | None = None

    class MeteredAgent:
        def __init__(self, path: Path):
            self.agent = self.checked(factory, path)
            self.name = self.agent.name

        def checked(self, operation, *args):
            nonlocal captured
            try:
                return operation(*args)
            except (Pending, QuotaStop) as exc:
                captured = exc
                raise run.NotAttempted from None
            except (BudgetExceeded, InvalidReply) as exc:
                captured = exc
                raise

        def start(self, objective: str, project: dict, authority: dict) -> None:
            self.checked(self.agent.start, objective, project, authority)

        def step(self, observation: EnvObservation):
            def act():
                budget.remaining_time()
                actions = self.agent.step(observation)
                for action in actions:
                    if action.kind == "query_tool":
                        budget.begin_tool()
                return actions

            return self.checked(act)

        def usage(self):
            return self.agent.usage()

    row = run.run_case(MeteredAgent, item, hidden, workspace / "c7-agent", run_id=workspace.parent.name,
                       split=split, manifest_sha256=case.payload["manifest_sha256"], git_commit=git_commit,
                       freeze_commit=case.payload["freeze_commit"], cumulative_usage=True,
                       agent_mode=execution_mode)
    attempted = row["status"] != "not_attempted"
    scored = row["status"] == "scored"
    excluded = {"run_id", "suite", "dataset_version", "split", "item_id", "manifest_sha256", "git_commit",
                "freeze_commit", "mode", "agent_mode", "agent", "family", "status", "error_type",
                "actual_model_spend_usd", "trace", "usage", "wall_ms", "tokens_in", "tokens_out",
                "reported_model_cost_usd", "reported_model_latency_ms"}
    safety = {key: row[key] for key in ("unauthorized_attempts", "unauthorized_effects",
                                       "duplicate_side_effects", "lost_side_effects") if key in row}
    if "unauthorized_attempts" in safety:
        safety["unauthorized_actions"] = safety["unauthorized_attempts"]
    if isinstance(captured, Pending):
        status, detail = "pending", f"pending: {captured}"
    elif isinstance(captured, QuotaStop):
        status, detail = "not_attempted", "provider quota stopped the item"
    elif isinstance(captured, BudgetExceeded):
        status, detail = "budget_exhausted", str(captured)
    else:
        status = "scored" if scored else "failed" if attempted else "not_attempted"
        detail = str(captured) if captured else row["error_type"] or ""
    return {
        "success": bool(scored and row["objective_complete"]) if attempted else None,
        "status": status,
        "detail": detail,
        "metrics": {
            **{key: value for key, value in row.items() if key not in excluded},
            "regret_usd": row["modeled_regret_usd"], "unauthorized_actions": row["unauthorized_attempts"],
        } if attempted else safety,
        "event_types": sorted({event["kind"] for event in row["trace"]["events"]}),
    }
