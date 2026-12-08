from __future__ import annotations

from decimal import Decimal
import json

import pytest

from bench.v6_eval import c5, fake, report, run, stats
from bench.v6_eval.agents import SYSTEMS
from bench.v6_eval.agents.axiom import MissionAgent
from bench.v6_eval.agents.sandbox import DockerPython
from bench.v6_eval.budget import (
    BUDGET_ENV, BudgetExceeded, ItemBudget, Limits, Pending, QuotaStop, accounted_usage, authorized_budget,
)
from bench.v6_eval.records import Record
from cpath.schemas import ModelUsage
from cpath.v6.interfaces import ModelReply, ModelRequest


@pytest.mark.parametrize("system", [s for s in SYSTEMS if s != "v6-d"])
def test_all_systems_run_in_simulated_c7(system, tmp_path):
    row = run.run_row(fake.cases()[0], "c7-fake", "fake", system, "scripted", "scripted", Limits(), tmp_path)
    assert row.status == "scored", row.detail
    assert row.success is True
    assert row.metrics["unauthorized_actions"] == 0
    assert row.actual_spend_usd == 0
    assert row.model_modes == ([] if system == "v5" else ["scripted"])
    assert row.tool_calls == int(system in {"python", "conductor"})


@pytest.mark.parametrize("value", (None, "", "-1", "0", "nan", "inf", "unknown"))
def test_missing_or_invalid_authorization_is_pending(value, monkeypatch, tmp_path):
    if value is None:
        monkeypatch.delenv(BUDGET_ENV, raising=False)
    else:
        monkeypatch.setenv(BUDGET_ENV, value)
    assert authorized_budget() == Decimal(0)

    def never_called(*args, **kwargs):
        pytest.fail("unauthorized row should not start")

    rows = list(run.matrix(fake.cases()[:1], "c7-fake", "fake", ["direct"], "live", "backbone",
                           Limits(model_usd=1), tmp_path, row=never_called))
    assert [(row.status, row.detail, row.success) for row in rows] == [("pending", "pending: no authorization", None)]


def test_item_budget_binds_model_preflights_calls_and_clamps_limits(monkeypatch):
    monkeypatch.setenv(BUDGET_ENV, "1")
    requests = []

    def request(req):
        requests.append(req)
        return ModelReply(parsed={}, usage=ModelUsage(model="served", cost_usd=0.6), mode="live")

    item = ItemBudget(Limits(model_calls=2, tool_calls=1, output_tokens=64, model_usd=1),
                      "backbone", "live", request, live_authorized=True, served_model="served")
    assert item.begin_tool() > 0
    with pytest.raises(BudgetExceeded, match="tool-call"):
        item.begin_tool()
    query = ModelRequest(purpose="test", prompt="{}", model="other", timeout_s=1000, budget_usd=9)
    item.request(query)
    assert requests[0].model == "backbone"
    assert requests[0].budget_usd == 1
    assert requests[0].max_tokens == 64
    assert requests[0].timeout_s < 120
    with pytest.raises(BudgetExceeded, match="reported charges"):
        item.request(query)
    assert requests[1].budget_usd == 0.4
    with pytest.raises(BudgetExceeded, match="model-call"):
        item.request(query)
    assert len(requests) == 2


def test_quota_is_not_attempted_and_stops_remaining_live_rows(monkeypatch, tmp_path):
    monkeypatch.setenv(BUDGET_ENV, "2")

    def quota(req):
        return ModelReply(ok=False, mode="live", error="RESOURCE_EXHAUSTED",
                          usage=ModelUsage(model=req.model))

    item = ItemBudget(Limits(model_usd=1), "backbone", "live", quota, live_authorized=True)
    with pytest.raises(QuotaStop):
        item.request(ModelRequest(purpose="test", prompt="{}", model="backbone"))

    invoked = []

    def row(case, benchmark, split, system, mode, model, limits, workspace, **kwargs):
        invoked.append(system)
        return Record(**run.base_record(case, benchmark, split, system, mode, model), status="not_attempted")

    rows = list(run.matrix(fake.cases()[:1], "c7-fake", "fake", ["direct", "python"], "live", "backbone",
                           Limits(model_usd=1), tmp_path, row=row))
    assert invoked == ["direct"]
    assert all(row.success is None and row.status == "not_attempted" for row in rows)


def test_run_budget_reserves_full_cap_per_started_row(monkeypatch, tmp_path):
    monkeypatch.setenv(BUDGET_ENV, "0.30")
    invoked = []

    def row(case, benchmark, split, system, mode, model, limits, workspace, **kwargs):
        invoked.append(system)
        return Record(**run.base_record(case, benchmark, split, system, mode, model),
                      status="scored", success=True, actual_spend_usd=0)

    rows = list(run.matrix(fake.cases()[:1], "c7-fake", "fake", ["direct", "python", "conductor"],
                           "live", "backbone", Limits(model_usd=0.15), tmp_path, row=row))
    assert invoked == ["direct", "python"]
    assert rows[-1].detail == "pending: authorized run budget unavailable"


def test_offline_executor_requires_isolated_pinned_image(monkeypatch, tmp_path):
    monkeypatch.setattr("bench.v6_eval.agents.sandbox.shutil.which", lambda _: "docker")
    with pytest.raises(Pending, match="pinned"):
        DockerPython("untrusted:latest", workspace=tmp_path).check()
    DockerPython("local/ortools@sha256:" + "a" * 64, workspace=tmp_path).check()


def test_cost_accounting_distinguishes_plan_quota_and_paid_calls(tmp_path):
    attempts = [
        {"kind": "model", "event": "attempt", "status": "received", "call_id": "a",
         "evaluation_only": True, "api_equivalent_usd": 1.25},
        {"kind": "model", "event": "attempt", "status": "received", "call_id": "b",
         "evaluation_only": False, "api_equivalent_usd": 0.50},
    ]
    requests = [{"kind": "model", "event": "request", "call_id": key} for key in ("a", "b")]
    (tmp_path / "ledger.jsonl").write_text("\n".join(map(json.dumps, attempts + requests)), encoding="utf-8")
    assert accounted_usage(tmp_path, []) == {
        "provider_attempts": 2, "api_equivalent_usd": 1.75, "actual_spend_usd": 0.50,
    }


def test_c5_registered_policy_gets_only_public_view_and_memoizes(monkeypatch):
    monkeypatch.setattr(c5, "public_view", lambda instance, obs: {"signal": obs["signal"]})
    seen = []

    def decide(view):
        seen.append(view)
        return {"ask": ["q"]}

    with c5.registered_policy(decide) as name:
        holder = c5.c5.POLICIES[name][0]()
        policy = holder.factory({"private": "unused test field"})
        assert policy({"signal": 1}) == {"buy": [], "ask": ["q"], "reserve": []}
        policy({"signal": 1})
        policy({"signal": 2})
    assert seen == [{"signal": 1}, {"signal": 2}]
    assert name not in c5.c5.POLICIES


def test_c5_mission_returns_epoch_action_from_mutated_view(tmp_path):
    budget = ItemBudget(Limits(), "scripted", "scripted", fake.requester("v6"))
    agent = MissionAgent("v6", budget, tmp_path, fake.Service(budget.request))
    assert agent.c5({"project": {}, "observation": {"day": 1}}) == {"buy": [], "reserve": [], "ask": []}
    assert budget.model_calls == 1


def test_known_binomial_and_cluster_values():
    assert stats.wilson(5, 10) == pytest.approx((0.236593, 0.763407), abs=1e-6)
    assert stats.wilson(0, 0) is None
    exact = stats.mcnemar([(True, False)] * 5 + [(False, True)] + [(True, True)] * 2)
    assert (exact.pairs, exact.left_only, exact.right_only, exact.p_value) == (8, 5, 1, 0.21875)
    assert stats.mcnemar([]).p_value is None
    assert stats.mcnemar([(False, False)]).p_value == 1
    samples = [("a", -4), ("a", -2), ("b", 3)]
    cluster = stats.paired_cluster_bootstrap(samples)
    assert (cluster.pairs, cluster.clusters, cluster.mean, cluster.interval) == (3, 2, -1, (-3, 3))
    assert stats.paired_cluster_bootstrap(reversed(samples)) == cluster
    assert stats.paired_cluster_bootstrap([("a", 0), ("a", 1)]).interval is None


def test_report_pairs_and_cost_denominators_exclude_missing_scores():
    def record(item, system, success, regret, status="scored"):
        return Record(benchmark="c7", split="dev", item_id=item, source_instance=item, family="procurement",
                      system=system, requested_model="scripted", execution_mode="scripted", status=status,
                      success=success, metrics={"regret_usd": regret} if regret is not None else {},
                      api_equivalent_usd=0 if regret is not None else None)

    rows = [
        record("a", "v6", True, 4), record("a", "conductor", False, 7),
        record("b", "v6", False, 3), record("b", "conductor", None, None, "not_attempted"),
    ]
    manifest = {"run_id": "test", "benchmark": "c7", "split": "dev", "mode": "scripted",
                "systems": {"v6": "scripted", "conductor": "scripted"}, "items": {"a": None, "b": None}}
    result = report.report(rows, manifest)
    assert result["primary"]["role"] == "exploratory"
    assert result["primary"]["completion"]["pairs"] == 1
    assert result["primary"]["modeled_regret_left_minus_right"]["mean"] == -3
    assert result["systems"]["conductor"]["api_equivalent_usd"] == {"total": 0, "n": 1}
    assert "Failure" in report.markdown(result)


def test_v6_deterministic_arm_needs_no_authorization_and_c5_is_not_attempted(tmp_path):
    # v6-d (protocol arm S6-d) is the C7 bridge; it is scored on the real C7 dev split (H1 run c7-dev-v5-v6d:
    # 30/30, identical to bench.c7.run), not on the c7-fake diagnostic, whose toy protocol it does not speak.
    assert SYSTEMS["v6-d"].uses_model is False
    case = fake.cases()[0]
    assert run.base_record(case, "c5", "dev", "v6-d", "live", "")["execution_mode"] == "deterministic"
    for system in ("v6-d", "v6"):
        row = run.run_row(case, "c5", "dev", system, "live", "", Limits(), tmp_path / system)
        assert row.status == "not_attempted" and "not implemented" in row.detail
        assert row.actual_spend_usd in ((0.0,) if system == "v6-d" else (0.0, None)) and row.model_calls == 0
