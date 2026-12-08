"""Run a matched benchmark matrix, with one bounded worker process per item/system."""
from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from typing import Literal
from unittest.mock import patch

from cpath import llm
from cpath.v6.interfaces import ModelRequest
from bench.v6_eval import c5, c7, fake
from bench.v6_eval.agents import SYSTEMS, axiom
from bench.v6_eval.agents.model import ModelAgent
from bench.v6_eval.agents.sandbox import IMAGE_ENV, DockerPython
from bench.v6_eval.budget import (
    BudgetExceeded, InvalidReply, ItemBudget, Limits, Mode, Pending, QuotaStop, accounted_usage, authorized_budget,
)
from bench.v6_eval.records import Case, Record, Status

Benchmark = Literal["c5", "c7", "c7-fake"]
Split = Literal["dev", "heldout", "fake"]
ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "results" / "v6"
VOC_ENV = "CPATH_V6_VOC"
CLI_ENV = "CPATH_ALLOW_CLI_PROVIDERS"


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def frozen_protocol(revision: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{7,40}", revision):
        raise ValueError("held-out runs require the frozen protocol commit SHA")
    commit = git("rev-parse", f"{revision}^{{commit}}")
    git("merge-base", "--is-ancestor", commit, "HEAD")
    protocol = git("show", f"{commit}:V6_RESEARCH_PROTOCOL.md")
    if "Status: **frozen**" not in protocol:
        raise ValueError("V6_RESEARCH_PROTOCOL.md is not marked frozen at that commit")
    return commit


def case_list(benchmark: Benchmark, split: Split, freeze_commit: str | None) -> tuple[str, list[Case]]:
    if benchmark == "c7-fake":
        return fake.VERSION, fake.cases()
    if benchmark == "c7":
        return c7.cases(split, freeze_commit)
    version, items = c5.cases(split)
    return version, [
        Case(item_id=item["item_id"], source_instance=item["source_instance"], seed=item["seed"],
             family="C5", payload={**item, "dir": str(item["dir"])})
        for item in items
    ]


def base_record(case: Case, benchmark: Benchmark, split: Split, system: str, mode: Mode, model: str) -> dict:
    uses_model = SYSTEMS[system].uses_model
    return {**case.model_dump(exclude={"payload"}), "benchmark": benchmark, "split": split, "system": system,
            "requested_model": model if uses_model else None, "execution_mode": mode if uses_model else "deterministic"}


def _live_route(model: str) -> tuple[str, str]:
    """Resolve the configured provider/model up front and fail closed for tool-enabled CLIs."""
    eval_request = getattr(llm, "request_evaluation", None)
    if eval_request is None or not hasattr(llm, "LEDGER_DIR"):
        raise Pending("accounted v6 model router unavailable")
    from cpath.v6 import models

    route = models._route(model, models._config())
    if route.vendor in models.EXECUTABLES:
        if os.environ.get(CLI_ENV) != "1":
            raise Pending("vendor CLI providers disabled")
        if route.vendor != "claude-code":
            raise Pending("vendor CLI lacks an evaluation mode with filesystem tools disabled")
    return route.vendor, route.model


def run_row(case: Case, benchmark: Benchmark, split: Split, system: str, mode: Mode, model: str, limits: Limits,
            workspace: Path, *, live_authorized: bool = False, git_commit: str = "") -> Record:
    fields = base_record(case, benchmark, split, system, mode, model)
    uses_model = SYSTEMS[system].uses_model
    requester = fake.requester(system) if mode == "scripted" else getattr(llm, "request_evaluation", None)
    budget = ItemBudget(limits, model, mode, requester, live_authorized=live_authorized)
    status: Status = "scored"
    detail = ""
    success: bool | None = None
    metrics = {}
    ledger_dir = workspace / "model-ledger"
    stopped: Pending | QuotaStop | BudgetExceeded | InvalidReply | None = None

    def checked_request(req: ModelRequest):
        nonlocal stopped
        if stopped is not None:
            raise stopped
        try:
            return budget.request(req)
        except (Pending, QuotaStop, BudgetExceeded, InvalidReply) as exc:
            stopped = exc
            raise

    def checked_legacy_call(*args, **kwargs):
        raise Pending("unbudgeted legacy model call blocked")

    try:
        v6_c5 = benchmark == "c5" and system in {"v6", "v6-no-voc", "v6-d"}  # not implemented at freeze
        if uses_model and mode == "live" and not v6_c5:
            if not live_authorized or authorized_budget() < Decimal(str(limits.model_usd)):
                raise Pending("no authorization")
            _, budget.served_model = _live_route(model)
        with (
            patch.dict(os.environ, {VOC_ENV: "0" if system == "v6-no-voc" else "1",
                                    "CPATH_V6_MISSIONS": str(workspace / "missions"),
                                    "CPATH_LLM_PROCESS_BUDGET_USD": str(limits.model_usd)}),
            patch.object(llm, "LEDGER_DIR", ledger_dir, create=True),
            patch.object(llm, "CACHE_DIR", workspace / "model-cache"),
            patch.object(llm, "request", checked_request, create=True),
            patch.object(llm, "request_evaluation", checked_request, create=True),
            patch.object(llm, "call", checked_legacy_call),
        ):
            service = executor = registry = None
            if system in {"v6", "v6-no-voc"}:
                service = fake.Service(checked_request) if mode == "scripted" else axiom.production_service()
            elif system == "python":
                executor = fake.python_executor if mode == "scripted" else DockerPython(workspace=workspace)
                if isinstance(executor, DockerPython):
                    executor.check()
            elif system == "conductor":
                registry = fake.Registry() if mode == "scripted" else axiom.production_registry()

            def factory(path: Path):
                if system == "v5":
                    return axiom.RulesAgent(path)
                if system == "v6-d":
                    from cpath.v6.c7agent import V6Agent

                    return V6Agent(path)
                if service is not None:
                    return axiom.MissionAgent(system, budget, path, service)
                return ModelAgent(system, budget, executor=executor, registry=registry, workspace=path)

            if v6_c5:
                # V6_RESEARCH_PROTOCOL.md section 3: the v6 C5 track is not implemented at the freeze
                output = {"success": None, "metrics": {}, "status": "not_attempted",
                          "detail": "v6 C5 track not implemented at freeze (protocol v1.0)"}
            elif benchmark == "c5":
                agent = factory(workspace)
                output = c5.run_item(case.payload, None if isinstance(agent, axiom.RulesAgent) else agent.c5)
            elif benchmark == "c7-fake":
                output = fake.play(case, factory(workspace))
            else:
                output = c7.run_item(case, factory, workspace, split, budget, git_commit, fields["execution_mode"])
            success = output["success"]
            metrics = output["metrics"]
            detail = output.get("detail", "")
            status = output.get("status", "scored")
            fields["observed_event_types"] = output.get("event_types", [])
            if stopped is not None and status not in ("pending", "not_attempted", "budget_exhausted", "failed"):
                raise stopped
            if status == "scored":
                budget.remaining_time()
    except Pending as exc:
        status, detail, success, metrics = "pending", f"pending: {exc}", None, {}
    except QuotaStop:
        status, detail, success, metrics = "not_attempted", "provider quota stopped the item", None, {}
    except BudgetExceeded as exc:
        status, detail, success = "budget_exhausted", str(exc), False
    except InvalidReply as exc:
        status, detail, success = "failed", str(exc), False
    except Exception as exc:
        status, detail, success = "failed", f"row raised {type(exc).__name__}", False
    model_modes = sorted({reply.mode for reply in budget.replies})
    cost_observed = not uses_model or bool(budget.replies) or mode == "scripted" and status == "scored"
    actual_spend = 0.0 if not uses_model or (cost_observed and "live" not in model_modes
                                           and status in {"scored", "failed"} and
                                           (mode == "scripted" or budget.model_calls == len(budget.replies))) else None
    usage = budget.usage()
    costs = {"api_equivalent_usd": float(budget.api_equivalent) if cost_observed else None,
             "actual_spend_usd": actual_spend}
    costs.update(accounted_usage(ledger_dir, budget.replies))
    return Record(
        **fields, status=status, detail=detail, success=success, metrics=metrics,
        elapsed_ms=(time.perf_counter() - budget.started_at) * 1000,
        model_modes=model_modes, served_models=sorted({entry.model for entry in usage}),
        model_calls=budget.model_calls, tool_calls=budget.tool_calls,
        model_tokens_in=sum(entry.tokens_in for entry in usage), model_tokens_out=sum(entry.tokens_out for entry in usage),
        reported_model_latency_ms=sum(entry.latency_ms for entry in usage), **costs,
    )


def isolated_row(case: Case, benchmark: Benchmark, split: Split, system: str, mode: Mode, model: str, limits: Limits,
                 workspace: Path, *, live_authorized: bool, git_commit: str = "") -> Record:
    fields = base_record(case, benchmark, split, system, mode, model)
    try:
        output_path = workspace / "row.json"
        payload = {
            "case": case.model_dump(mode="json"), "benchmark": benchmark, "split": split, "system": system,
            "mode": mode, "model": model, "limits": asdict(limits), "workspace": str(workspace),
            "live_authorized": live_authorized, "output_path": str(output_path), "git_commit": git_commit,
        }
        subprocess.run([sys.executable, "-m", "bench.v6_eval.run", "_row"], cwd=ROOT,
                       input=json.dumps(payload), text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=limits.wall_seconds, check=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return Record.model_validate_json(output_path.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired:
        DockerPython.cleanup(workspace)
        return Record(**fields, status="budget_exhausted", success=False, detail="worker wall-clock limit",
                      elapsed_ms=limits.wall_seconds * 1000,
                      **accounted_usage(workspace / "model-ledger", []))
    except subprocess.CalledProcessError as exc:
        return Record(**fields, status="failed", success=False, detail=f"worker exited with code {exc.returncode}")


def _worker() -> None:
    payload = json.load(sys.stdin)
    output = Path(payload.pop("output_path"))
    payload["case"] = Case.model_validate(payload["case"])
    payload["limits"] = Limits(**payload["limits"])
    payload["workspace"] = Path(payload["workspace"])
    record = run_row(**payload)
    output.write_text(record.model_dump_json(), encoding="utf-8")


def matrix(cases: list[Case], benchmark: Benchmark, split: Split, systems: list[str], mode: Mode, model: str,
           limits: Limits, run_dir: Path, *, row: Callable = isolated_row, git_commit: str = ""):
    authorization = authorized_budget()
    reservation = Decimal(str(limits.model_usd))
    committed = Decimal(0)
    quota_stop = False
    for case in cases:
        for system in systems:
            fields = base_record(case, benchmark, split, system, mode, model)
            live = SYSTEMS[system].uses_model and mode == "live"
            if live and not authorization:
                yield Record(**fields, status="pending", detail="pending: no authorization")
                continue
            if live and quota_stop:
                yield Record(**fields, status="not_attempted", detail="provider quota stopped the run")
                continue
            if live and (not reservation or committed + reservation > authorization):
                yield Record(**fields, status="pending", detail="pending: authorized run budget unavailable")
                continue
            if live:
                committed += reservation  # conservative: retain the full reservation even if usage was not returned
            with TemporaryDirectory(dir=run_dir, prefix="item-") as temp:
                result = row(case, benchmark, split, system, mode, model, limits, Path(temp), live_authorized=live,
                             git_commit=git_commit)
            quota_stop |= live and result.status == "not_attempted"
            yield result


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", choices=("c5", "c7", "c7-fake"), required=True)
    parser.add_argument("--split", choices=("dev", "heldout", "fake"))
    parser.add_argument("--systems", nargs="+", choices=SYSTEMS, default=list(SYSTEMS))
    parser.add_argument("--mode", choices=("scripted", "live"), default="live")
    parser.add_argument("--model")
    parser.add_argument("--run-id")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--frozen-protocol", default="")
    parser.add_argument("--wall-seconds", type=float, default=120)
    parser.add_argument("--model-calls", type=int, default=12)
    parser.add_argument("--tool-calls", type=int, default=8)
    parser.add_argument("--output-tokens", type=int, default=4096)
    parser.add_argument("--item-budget-usd", type=float, default=0)
    args = parser.parse_args(argv)
    args.split = args.split or ("fake" if args.benchmark == "c7-fake" else "dev")
    if (args.benchmark == "c7-fake") != (args.split == "fake"):
        parser.error("use split fake only with c7-fake")
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    if args.split == "heldout" and (args.mode == "scripted" or args.limit is not None):
        parser.error("held-out runs use the full split and production systems")
    if args.mode == "scripted" and args.model not in {None, "scripted"}:
        parser.error("scripted mode uses the scripted test double")
    if args.mode == "live" and args.model == "scripted":
        parser.error("scripted is reserved for offline test doubles")
    if (args.mode == "live" and authorized_budget() and not args.model
            and any(SYSTEMS[system].uses_model for system in args.systems)):
        parser.error("authorized live runs require an explicit --model")
    try:
        protocol = frozen_protocol(args.frozen_protocol) if args.split == "heldout" else None
        limits = Limits(args.wall_seconds, args.model_calls, args.tool_calls, args.output_tokens, args.item_budget_usd)
        version, cases = case_list(args.benchmark, args.split, protocol)
    except (ValueError, Pending, FileNotFoundError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    cases = cases[:args.limit]
    if len({case.item_id for case in cases}) != len(cases):
        parser.error("benchmark returned duplicate item ids")
    systems = list(dict.fromkeys(args.systems))
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + f"-{args.benchmark}-{args.split}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", run_id):
        parser.error("invalid run id")
    run_dir = RESULTS / run_id
    model = args.model or ("scripted" if args.mode == "scripted" else "")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    manifest = {
        "schema_version": 1, "run_id": run_id, "git_commit": git("rev-parse", "HEAD"),
        "working_tree_dirty": bool(git("status", "--porcelain")), "frozen_protocol": protocol,
        "benchmark": args.benchmark, "split": args.split, "dataset_version": version, "mode": args.mode,
        "limits": asdict(limits), "authorized_budget_usd": str(authorized_budget()),
        "cli_providers_enabled": os.environ.get(CLI_ENV) == "1", "sandbox_image": os.environ.get(IMAGE_ENV) or None,
        "systems": {system: model if SYSTEMS[system].uses_model else None for system in systems},
        "items": {case.item_id: case.seed for case in cases}, "bootstrap_seed": 20261208,
    }
    if args.benchmark == "c7":
        manifest["c7_harness_sha256"] = c7.source_digest(args.split)
        if args.split == "dev":
            from gen.c7.dataset import DEV_SEED
            manifest["fixture_seed"] = DEV_SEED
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    with (run_dir / "records.jsonl").open("x", encoding="utf-8") as stream:
        for record in matrix(cases, args.benchmark, args.split, systems, args.mode, model, limits, run_dir,
                             git_commit=manifest["git_commit"]):
            stream.write(record.model_dump_json() + "\n")
            stream.flush()
    print(run_dir)
    return run_dir


if __name__ == "__main__":
    if sys.argv[1:] == ["_row"]:
        _worker()
    else:
        main()
