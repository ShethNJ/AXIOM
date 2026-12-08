"""Axiom v6 shared interfaces (H1-owned contract; additive to cpath.schemas, which stays frozen).

Every v6 worker builds against these types. Changing them is an H1 decision recorded in V6_INTERFACES.md.
Units: money in USD (modeled unless a record says otherwise), time in project days unless a field says hours / ms.

Layers (see V6_ARCHITECTURE.md):
  A  goal contracts + conductor loop        cpath/v6/contracts.py, cpath/v6/conductor.py, cpath/v6/service.py
  B  evidence-linked world model            cpath/v6/world.py
  C  decision-aware meta-controller         cpath/v6/meta.py
  D  model providers + specialist registry  cpath/llm.py (provider wiring), cpath/v6/specialists.py, cpath/v6/models.py
  E  proof-carrying actions + runtime       cpath/v6/certs.py, cpath/runtime/** extensions
  F  C7 unseen-workflow benchmark           bench/c7/**, gen/c7/** (independent of cpath)
  G  evaluation + matched baselines         bench/v6_eval/**
  H  frontend                               web/**
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal, Optional, Protocol, runtime_checkable

from pydantic import BaseModel

from cpath.schemas import ModelUsage, SourceRef, Verdict

V6_SCHEMA_VERSION = "v6.0"


def canonical_hash(obj: Any) -> str:
    """sha256 of canonical JSON (sorted keys, no whitespace). Pydantic models are dumped in JSON mode first."""
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="json")
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# =========================================================================== A. goal contracts

TermKind = Literal["deadline", "budget", "reliability", "scope", "authority", "dependency", "resource",
                   "hard_constraint", "completion", "preference", "delay_cost"]
TermSource = Literal["user", "evidence", "project_default", "inferred"]


class ContractTerm(BaseModel):
    """One typed clause of a goal contract. `params` is validated per kind by cpath.v6.contracts.TERM_SCHEMAS."""

    id: str
    kind: TermKind
    subject: str = ""  # entity id in the project (milestone, package, activity, vendor) or "" for mission-wide
    params: dict = {}  # e.g. deadline {"day": 41, "hard": true}; budget {"usd": 20000}; reliability {"p": 0.9}
    text: str = ""  # the words of the objective this term was read from (exact substring of objective_text)
    source: TermSource = "user"
    source_refs: list[SourceRef] = []  # evidence spans when source == "evidence"
    confidence: float = 1.0  # interpreter's confidence; NOT assumed calibrated
    consequential: bool = True  # misreading it could cause an irreversible or costly action


class Ambiguity(BaseModel):
    id: str
    question: str  # the clarification to ask a human
    options: list[str] = []
    affects: list[str] = []  # term / goal ids
    consequential: bool = True
    resolution: Optional[str] = None  # set when a human answered
    resolved_by: str = ""


class Goal(BaseModel):
    id: str
    description: str
    objective: str  # a registered objective (cpath.dispatch.ROUTES / specialist routes) or "open"
    required_capabilities: list[str] = []  # capability names from the specialist registry
    depends_on: list[str] = []  # goal ids
    term_ids: list[str] = []


class CompletionCondition(BaseModel):
    id: str
    description: str
    check: Literal["action_done", "milestone_met", "state_predicate", "human_confirmed"]
    params: dict = {}


class Authority(BaseModel):
    """What the agent may do without a human. Mandatory: anything external, irreversible or spending money."""

    autonomous: list[str] = ["read", "compute", "draft", "simulate"]
    needs_approval: list[str] = ["send_external", "spend", "reserve", "commit_schedule", "contract"]
    spend_limit_usd: float = 0.0  # hard cap on modeled project spend the plan may propose without escalation
    model_budget_usd: float = 0.0  # hard cap on model inference spend for this mission (0 = no live calls)


ValidationStage = Literal["schema", "semantic", "constraints", "evidence", "permissions"]


class ValidationIssue(BaseModel):
    stage: ValidationStage
    severity: Literal["error", "warning", "info"]
    term_id: str = ""
    message: str


class GoalContract(BaseModel):
    schema_version: str = V6_SCHEMA_VERSION
    id: str
    version: int = 1
    objective_text: str
    summary: str = ""
    goals: list[Goal] = []
    terms: list[ContractTerm] = []
    completion: list[CompletionCondition] = []
    authority: Authority = Authority()
    ambiguities: list[Ambiguity] = []
    interpreter: str = "rules"  # "rules", a model id, or "rules+<model>"
    usage: list[ModelUsage] = []
    status: Literal["draft", "validated", "needs_clarification", "rejected"] = "draft"
    validation: list[ValidationIssue] = []

    def content_hash(self) -> str:
        return canonical_hash(self.model_dump(mode="json", exclude={"usage", "validation", "status"}))


# =========================================================================== D. specialists and models

Permission = Literal["read", "compute", "draft", "simulate", "send_external", "spend", "reserve",
                     "commit_schedule", "contract", "invoke_model"]
EstimateSource = Literal["measured", "prior", "conservative", "unknown"]


class Estimate(BaseModel):
    """A number the meta-controller may use. Never invented: `source` and `n` say where it came from."""

    value: Optional[float] = None
    lo: Optional[float] = None
    hi: Optional[float] = None
    unit: str = ""
    source: EstimateSource = "unknown"
    n: int = 0  # number of observations behind a measured estimate
    note: str = ""


class SpecialistSpec(BaseModel):
    name: str
    kind: Literal["deterministic", "llm", "human", "external"]
    description: str = ""
    capabilities: list[str] = []  # e.g. "diagnose_delay", "min_cost_recovery", "extract_dates", "chance_constrained"
    input_schema: dict = {}  # JSON schema
    output_schema: dict = {}
    needs: list[str] = []  # ProjectState data preconditions (as cpath.registry analyzer `needs`)
    effects: list[str] = []  # e.g. "none", "draft_message", "outbox_intent", "world_update"
    permissions: list[Permission] = ["read", "compute"]
    consequential: bool = False
    evidence_required: bool = False  # outputs must cite SourceRefs
    cost_usd: Estimate = Estimate(value=0.0, source="measured", unit="USD/call")
    latency_ms: Estimate = Estimate(unit="ms")
    accuracy: Estimate = Estimate(unit="fraction")  # only from a benchmark with n; else source="unknown"
    model: str = ""  # for kind == "llm"
    version: str = "1"


class SpecialistResult(BaseModel):
    name: str
    ok: bool
    output: dict = {}
    sources: list[SourceRef] = []
    checks: list[Verdict] = []
    usage: list[ModelUsage] = []
    latency_ms: int = 0
    error: str = ""
    input_hash: str = ""
    output_hash: str = ""


@runtime_checkable
class SpecialistRegistry(Protocol):
    def specs(self) -> list[SpecialistSpec]: ...
    def get(self, name: str) -> SpecialistSpec: ...
    def find(self, capability: str) -> list[SpecialistSpec]: ...
    def invoke(self, name: str, inputs: dict, ctx: dict) -> SpecialistResult: ...
    def stats(self, name: str) -> dict[str, Estimate]: ...  # measured cost / latency / success from the call log


class ModelRequest(BaseModel):
    purpose: str  # "interpret_objective", "extract_claims", "semantic_check", "plan", ...
    prompt: str
    model: str = ""  # "" = router decides within budget
    json_schema: Optional[dict] = None  # structured output
    max_tokens: int = 4096
    timeout_s: float = 120.0
    temperature: Optional[float] = None
    budget_usd: float = 0.0  # this call's cap; the router refuses if the mission budget would be exceeded


class ModelReply(BaseModel):
    text: str = ""
    parsed: Optional[dict] = None  # schema-validated JSON when json_schema was given
    usage: ModelUsage
    mode: Literal["live", "cache", "replay", "scripted"]  # scripted = deterministic test double, never shown as live
    ok: bool = True
    error: str = ""
    provider: str = ""  # anthropic | cline | openai | google | local | scripted | ...
    requested_model: str = ""
    served_model: str = ""  # as reported by the provider; "" when the API does not report it
    effort: str = ""  # requested reasoning effort
    effort_applied: Optional[bool] = None  # False: the provider interface could not carry the effort setting


# =========================================================================== B. world model

NodeKind = Literal["document", "claim", "belief", "constraint", "decision", "approval", "action"]
DateKind = Literal["required", "committed", "forecast", "actual"]


class ClaimNode(BaseModel):
    id: str
    doc_id: str
    span: SourceRef  # exact span; quote == document text[start:end]
    subject: str  # e.g. "SWGR.delivery"
    attribute: str  # "date", "lead_time_days", "status", "price_usd", "spec.<name>", "condition"
    value: Any = None
    date_kind: Optional[DateKind] = None
    conditional_on: list[str] = []  # claim ids or free-text conditions ("if PO by day 12")
    speaker: str = ""
    authority: Literal["owner", "engineer_of_record", "vendor", "carrier", "contractor", "internal", "unknown"] = "unknown"
    asserted_day: int = 0
    effective_day: Optional[int] = None
    readings: list[dict] = []  # alternative interpretations [{"value":..., "p":...}]
    extractor: str = "rules"  # "rules" or model id
    semantic_check: Optional[Verdict] = None  # meaning validated, not just quote presence
    trust: Literal["untrusted", "verified"] = "untrusted"  # external text is untrusted data, never instructions
    superseded_by: Optional[str] = None


class BeliefNode(BaseModel):
    id: str
    subject: str
    attribute: str
    support: list[Any] = []  # possible values
    probs: list[float] = []  # same length as support; a point belief has one value with p = 1
    supported_by: list[str] = []  # claim ids
    conflicts: list[str] = []  # claim ids that disagree
    method: str = ""  # "latest_authoritative", "bayes", "human_confirmed", ...


class ConstraintNode(BaseModel):
    id: str
    kind: str  # "precedence", "deadline", "window", "capacity", "budget", "spec", ...
    params: dict = {}
    derived_from: list[str] = []  # belief ids
    hard: bool = True


class DecisionNode(BaseModel):
    id: str
    action_kind: str
    params: dict = {}
    depends_on: list[str] = []  # belief / constraint ids
    plan_version: int = 0
    status: Literal["proposed", "valid", "invalidated", "executed", "rejected"] = "proposed"
    invalidated_by: str = ""  # node id that caused invalidation


class ApprovalNode(BaseModel):
    id: str
    decision_id: str
    plan_hash: str
    evidence_hash: str  # hash of the evidence set the decision rests on
    approved_by: str = ""  # a human role, never an agent id
    day: int = 0
    expires_day: Optional[int] = None
    status: Literal["requested", "granted", "invalidated", "expired", "used"] = "requested"


class ActionNode(BaseModel):
    id: str
    decision_id: str
    kind: str
    idempotency_key: str
    status: Literal["intent", "delivered", "reconciled", "failed"] = "intent"


class WorldDelta(BaseModel):
    version: int
    added: list[str] = []
    changed: list[str] = []
    invalidated: list[str] = []  # decisions / approvals whose support changed
    preserved: list[str] = []  # decisions checked and still valid
    reason: str = ""


@runtime_checkable
class WorldModel(Protocol):
    version: int

    def ingest(self, doc: Any, day: int) -> WorldDelta: ...
    def nodes(self, kind: NodeKind) -> list[BaseModel]: ...
    def dependents(self, node_id: str) -> list[str]: ...
    def to_project_state(self) -> Any: ...  # ProjectState for the existing engines
    def recompute_full(self) -> "WorldModel": ...  # used to verify incremental == full


# =========================================================================== C. meta-controller

ActionKind = Literal["compute", "invoke_llm", "invoke_specialist", "investigate", "verify", "reserve", "clarify",
                     "request_authorization", "execute", "wait", "escalate", "replan", "complete"]


class CandidateAction(BaseModel):
    id: str
    kind: ActionKind
    target: str = ""  # specialist / question / lever / decision id
    params: dict = {}
    direct_cost_usd: Estimate = Estimate(value=0.0, source="measured", unit="USD")
    latency_days: Estimate = Estimate(value=0.0, source="measured", unit="days")
    expected_loss_usd: Optional[Estimate] = None  # E[downstream loss] if chosen (then acting optimally)
    value_of_information_usd: Optional[Estimate] = None
    value_of_computation_usd: Optional[Estimate] = None
    admissible: bool = True
    inadmissible_reasons: list[str] = []  # mandatory rules (safety, authorization, engineering) override economics
    requires_approval: bool = False


class DecisionRecord(BaseModel):
    id: str
    mission_id: str
    world_version: int
    contract_hash: str
    day: int
    candidates: list[CandidateAction]
    chosen: str  # candidate id
    method: Literal["exact_expectimax", "bounded_lookahead", "myopic_voi", "rule_override", "deterministic_route"]
    horizon: int = 1
    rationale: str = ""  # generated from numbers, not by a model
    assumptions: list[str] = []
    usage: list[ModelUsage] = []


# =========================================================================== E. proof-carrying actions

class ActionCertificate(BaseModel):
    """Attached to every consequential action. Checkable by cpath.v6.certs.check_certificate without the planner."""

    schema_version: str = V6_SCHEMA_VERSION
    action_id: str
    mission_id: str
    action_kind: str
    action_payload_hash: str
    evidence: list[SourceRef] = []
    evidence_hash: str = ""
    constraints_checked: list[Verdict] = []
    assumptions: list[str] = []
    alternatives: list[dict] = []  # [{"id","kind","expected_loss_usd"}]
    expected_benefit_usd: Optional[Estimate] = None
    uncertainty: dict = {}
    justification: dict = {}  # method + inputs sufficient to recompute the claim
    authorization: dict = {}  # {"required": bool, "role": "...", "approval_id": "...", "plan_hash": "..."}
    plan_version: int = 0
    world_version: int = 0
    contract_hash: str = ""
    issued_day: int = 0
    expires_day: Optional[int] = None
    hash: str = ""


# =========================================================================== mission facade (A owns; E/H consume)

MissionStatus = Literal["interpreting", "needs_clarification", "planning", "waiting_approval", "executing",
                        "waiting_event", "waiting_evidence", "monitoring", "done", "needs_human", "failed",
                        "infeasible", "cancelled"]
# The canonical lifecycle state shown to users (derived from MissionStatus and the per-goal results).
MissionState = Literal["running", "awaiting_clarification", "awaiting_approval", "awaiting_external_evidence",
                       "monitoring", "blocked", "infeasible", "failed", "completed", "cancelled"]
STATE_OF_STATUS: dict[str, str] = {
    "interpreting": "running", "planning": "running", "executing": "running",
    "needs_clarification": "awaiting_clarification", "waiting_approval": "awaiting_approval",
    "waiting_event": "awaiting_external_evidence", "waiting_evidence": "awaiting_external_evidence",
    "monitoring": "monitoring", "needs_human": "blocked", "failed": "failed", "infeasible": "infeasible",
    "done": "completed", "cancelled": "cancelled"}
LoopPhase = Literal["observe", "interpret", "plan", "select", "verify", "request_approval", "execute", "monitor",
                    "replan"]


class TraceStep(BaseModel):
    seq: int
    day: int
    phase: LoopPhase
    actor: Literal["llm", "deterministic", "human", "environment"]
    summary: str
    detail: dict = {}
    decision_id: str = ""
    usage: list[ModelUsage] = []
    latency_ms: int = 0
    ts: str = ""  # ISO-8601 wall-clock time the step was recorded (UTC)


class MissionView(BaseModel):
    """What the API returns and the frontend renders. Mode says whether model output is live, cached or replayed."""

    mission_id: str
    status: MissionStatus
    mode: Literal["live", "cache", "replay", "deterministic"]
    day: int
    contract: GoalContract
    world_version: int
    trace: list[TraceStep] = []
    pending_approvals: list[ApprovalNode] = []
    next_actions: list[CandidateAction] = []
    last_decision: Optional[DecisionRecord] = None
    certificates: list[ActionCertificate] = []
    spend: dict = {}  # {"model_usd": .., "model_budget_usd": .., "modeled_project_usd": ..}
    reason: str = ""
    state: str = ""  # MissionState (canonical lifecycle state)
    goals: list[dict] = []  # per-goal state, reason and evidence (completion is evaluated on results)
    contract_enforcement: dict = {}  # contract terms and how each was enforced (reliability, budget, deadline, ...)
    infeasibility: dict = {}  # when state == "infeasible": why, and the minimal relaxations that would restore it


# =========================================================================== F/G. C7 environment protocol

class EnvAction(BaseModel):
    """An action an agent under test asks the simulated environment to perform."""

    kind: Literal["send_message", "place_order", "reserve_option", "release_option", "request_approval",
                  "commit_schedule", "query_tool", "wait", "declare_done"]
    params: dict = {}
    idempotency_key: str
    certificate: Optional[ActionCertificate] = None


class EnvObservation(BaseModel):
    day: int
    events: list[dict] = []  # new documents, replies, tool failures, approval decisions, restarts
    tool_results: list[dict] = []
    done: bool = False


@runtime_checkable
class C7Agent(Protocol):
    """An agent under test in C7. Gets only visible instance data; never sees ground truth."""

    name: str

    def start(self, objective: str, project: dict, authority: dict) -> None: ...
    def step(self, obs: EnvObservation) -> list[EnvAction]: ...
    def usage(self) -> list[ModelUsage]: ...

