"""CriticalPath contract: FROZEN for Phase A. Only H1 edits this file.

Rules: fields are only ADDED, never renamed or removed. Bump SCHEMA_VERSION when adding.
Optional fields marked (V1)/(V2)/(V3)/(V4) are reserved for later modules: they stay None/empty tonight.
Time is in integer project days. Day 0 = project data date (see ProjectState.day0_date).
"""
from __future__ import annotations

from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field

SCHEMA_VERSION = 2  # v2 (2026-12-06): additive only; v1 files load unchanged (all new fields default)

# --------------------------------------------------------------------------- evidence


class SourceRef(BaseModel):
    """A pointer into a source document. `quote` MUST equal document.text[start:end] (checked by code)."""

    doc_id: str
    start: int
    end: int
    quote: str


class Document(BaseModel):
    doc_id: str
    kind: Literal["email", "submittal_log", "schedule", "po", "note",
                  "contract", "shipping_notice", "quote", "spec_sheet", "inspection_report"]
    sender: str
    sent_day: int
    subject: str = ""
    text: str
    version: int = 1  # (v2) document revision
    effective_day: Optional[int] = None  # (v2) day the content is effective (may differ from sent_day)
    thread_id: Optional[str] = None  # (v2)
    supersedes: Optional[str] = None  # (v2) doc_id this document corrects / replaces
    quoted_spans: list[tuple[int, int]] = []  # (v2) [start, end) of quoted earlier messages (not new claims)


class Reading(BaseModel):  # (V4) an alternative interpretation of a fact
    value: Any
    probability: float
    note: str = ""


class Fact(BaseModel):
    id: str
    value: Any
    source: SourceRef
    role: Literal["required", "committed", "forecast", "actual", "other"]
    authority: str = ""  # who is entitled to state this (e.g. "vendor", "engineer of record")
    confidence: float = 1.0
    alternatives: list[Reading] = []  # (V4)
    subject: str = ""  # (v2) e.g. "SWGR.delivery"
    attribute: str = ""  # (v2) e.g. "date", "status", "lead_time_days"
    effective_day: Optional[int] = None  # (v2)
    doc_version: int = 1  # (v2)
    mandatory_verification: bool = False  # (v2) engineering / legal fact: human-confirmed before consequential use
    verification: list["VerificationRecord"] = []  # (v2)


class VerificationRecord(BaseModel):  # (v2, V4)
    level: Literal["code", "model", "human", "stakeholder"]
    verdict: Literal["confirmed", "refuted", "unclear"]
    by: str = ""  # check name, model id, or role (never a personal name in synthetic data)
    day: int = 0
    cost_usd: float = 0.0
    note: str = ""


# --------------------------------------------------------------------------- schedule network


class Duration(BaseModel):
    nominal_days: int
    outcomes: Optional[list[int]] = None  # (V1) discrete outcomes in days
    probs: Optional[list[float]] = None  # (V1)
    factors: list[str] = []  # (V1) shared latent factors (vendor congestion, route disruption)


class Activity(BaseModel):
    id: str
    name: str
    package: str = ""
    duration: Duration
    release_day: Optional[int] = None  # "not before": start >= release_day
    fact_ids: list[str] = []  # facts supporting duration / release
    resources: dict[str, int] = {}  # (v2) resource -> units used while running
    windows: list[int] = []  # (v2) booking-window start days: start snaps to the next window start
    modes: list["Mode"] = []  # (v2) alternative execution modes (V1 refuses: needs_human)


class Mode(BaseModel):  # (v2)
    id: str
    duration: Duration
    cost_usd: float = 0.0
    resources: dict[str, int] = {}


class Precedence(BaseModel):
    """after.start >= before.finish + lag_days"""

    before: str
    after: str
    lag_days: int = 0
    max_lag_days: Optional[int] = None  # (v2) after.start - before.finish <= max_lag_days
    fact_ids: list[str] = []


class Milestone(BaseModel):
    """Milestone is reached when `activity` finishes. Required: finish <= required_day."""

    id: str
    name: str
    activity: str
    required_day: int
    fact_ids: list[str] = []


class Reservation(BaseModel):  # (V2) pay now to keep a lever open longer
    cost_usd: float
    hold_days: int


class Lever(BaseModel):
    id: str
    name: str
    kind: Literal["shorten", "advance_release"]
    target: str  # activity id
    effect_days: int  # days removed from duration, or days the release moves earlier
    cost_usd: float
    owner_role: str = ""
    valid_until_day: Optional[int] = None  # (V2)
    cost_schedule: Optional[list[tuple[int, float]]] = None  # (V2) (from_day, cost)
    reservation: Optional[Reservation] = None  # (V2)
    excludes: list[str] = []  # lever ids that cannot be combined with this one
    fact_ids: list[str] = []
    prerequisites: list[str] = []  # (v2) lever ids that must also be bought
    mode_of: Optional[str] = None  # (v2) at most one lever per mode group
    monotone: bool = True  # (v2) False => enumeration only, never pruned
    effects: list[tuple[str, int]] = []  # (v2) extra (target activity, days) effects of the same kind


class Quote(BaseModel):  # (v2) a vendor quotation (procurement specialist)
    id: str
    vendor: str
    package: str
    price_usd: float
    lead_time_days: int
    valid_until_day: Optional[int] = None
    attributes: dict[str, Any] = {}
    fact_ids: list[str] = []


class Submittal(BaseModel):
    id: str
    title: str
    package: str
    vendor: str
    vendor_email: str
    due_day: int  # day it was due (negative = in the past)
    status: Literal["open", "submitted", "approved", "approved_as_noted", "revise_resubmit"]
    gates_activity: str  # network activity that cannot start until this submittal is approved
    fact_ids: list[str] = []


class Question(BaseModel):  # (V2)
    id: str
    latent: str
    cost_usd: float
    delay_days: int
    owner_role: str
    reliability: Optional[list[list[float]]] = None


class ProjectState(BaseModel):
    schema_version: int = SCHEMA_VERSION
    project_id: str
    name: str
    day0_date: str  # ISO date of day 0
    today: int = 0
    documents: list[Document] = []
    facts: list[Fact] = []
    activities: list[Activity] = []
    precedences: list[Precedence] = []
    milestones: list[Milestone] = []
    levers: list[Lever] = []
    submittals: list[Submittal] = []
    questions: list[Question] = []  # (V2)
    quotes: list[Quote] = []  # (v2)
    belief_version: int = 0  # (v2) bumped whenever the belief changes; part of the plan hash

    def doc(self, doc_id: str) -> Document:
        return next(d for d in self.documents if d.doc_id == doc_id)

    def fact(self, fact_id: str) -> Fact:
        return next(f for f in self.facts if f.id == fact_id)

    def activity(self, activity_id: str) -> Activity:
        return next(a for a in self.activities if a.id == activity_id)

    def lever(self, lever_id: str) -> Lever:
        return next(lv for lv in self.levers if lv.id == lever_id)

    def milestone(self, milestone_id: str) -> Milestone:
        return next(m for m in self.milestones if m.id == milestone_id)

    def sources_for(self, fact_ids: list[str]) -> list[SourceRef]:
        return [self.fact(f).source for f in fact_ids]


# --------------------------------------------------------------------------- analyzer results


class Constraint(BaseModel):
    """One edge of the distance graph: t[to] - t[frm] <= weight. Nodes: 'Z' (day 0), '<act>.s', '<act>.f'."""

    kind: Literal["duration", "precedence", "release", "deadline"]
    frm: str
    to: str
    weight: int
    description: str
    sources: list[SourceRef] = []


class Certificate(BaseModel):
    """infeasible: constraints form a cycle whose weights sum to `total` < 0.
    feasible:   `schedule` (node -> day) satisfies every constraint of the stated network.
    zero_impact: lever target has total float >= effect_days... see `claim`."""

    kind: Literal["infeasible", "feasible", "zero_impact", "min_relaxation", "optimal_over_candidates"]
    # min_relaxation / optimal_over_candidates carry extra fields: validate them with
    # cpath.engine.checker.RelaxationCertificate / OptimalityCertificate, or call checker.verify_any.
    claim: str
    constraints: list[Constraint] = []
    total: Optional[int] = None
    schedule: Optional[dict[str, int]] = None


class ScheduleRow(BaseModel):
    activity_id: str
    name: str
    es: int
    ef: int
    ls: int
    lf: int
    total_float: int  # relative to milestone required days; negative = late


class MilestoneStatus(BaseModel):
    milestone_id: str
    required_day: int
    earliest_day: int
    slip_days: int  # Delta* = max(0, earliest_day - required_day)
    feasible: bool
    binding_chain: list[Constraint]
    certificate: Certificate
    p_on_time: Optional[float] = None  # (V1)
    p_on_time_lcb: Optional[float] = None  # (V1)


class DiagnoseResult(BaseModel):
    milestones: list[MilestoneStatus]
    schedule: list[ScheduleRow]


class LeverEffect(BaseModel):
    lever_id: str
    name: str
    cost_usd: float
    days_gained: int
    zero_impact: bool
    reason: str
    certificate: Optional[Certificate] = None


class RecoveryPlan(BaseModel):
    lever_ids: list[str]
    cost_usd: float
    new_earliest_day: int
    feasible: bool
    certificate: Certificate


class RecoverResult(BaseModel):
    milestone_id: str
    slip_days: int
    effects: list[LeverEffect]
    best_plan: Optional[RecoveryPlan] = None
    infeasible_reason: Optional[str] = None


# --------------------------------------------------------------------------- output envelope


class Verdict(BaseModel):
    check: str
    passed: bool
    detail: str = ""


class ModelUsage(BaseModel):
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    cached: bool = False


class Envelope(BaseModel):
    """Every analyzer, MCP tool and job returns this."""

    run_id: str
    analyzer: str
    result: dict
    sources: list[SourceRef] = []
    confidence: float = 1.0
    needs_human: bool = False
    reason: Optional[str] = None
    checks: list[Verdict] = []
    usage: list[ModelUsage] = []
    assumptions: list[str] = []  # (v2) modelling assumptions the result depends on
    optimality_scope: str = ""  # (v2) e.g. "exact over the 128 subsets of 7 levers valid on day 0"
    specialist_calls: list[dict] = []  # (v2) conductor log: specialist, input/output hash, latency_ms, model


# --------------------------------------------------------------------------- job language (V3 shape)


class Deadline(BaseModel):
    type: Literal["deadline"] = "deadline"
    milestone: str
    day: int


class Budget(BaseModel):
    type: Literal["budget"] = "budget"
    max_usd: float


class ContactPolicy(BaseModel):
    type: Literal["contact_policy"] = "contact_policy"
    rule: Literal["voi_positive_only", "all_overdue", "none"]
    overdue_days: Optional[int] = None


class ApprovalRequired(BaseModel):
    type: Literal["approval_required"] = "approval_required"
    action_kind: str  # e.g. "send_email", "place_order"


class Scope(BaseModel):
    type: Literal["scope"] = "scope"
    packages: list[str] = []
    halls: list[str] = []


class Probability(BaseModel):  # (V1)
    type: Literal["probability"] = "probability"
    milestone: str
    minimum: float


class DelayCost(BaseModel):  # (V1)
    type: Literal["delay_cost"] = "delay_cost"
    milestone: str
    usd_per_day: float


class Buffer(BaseModel):  # (V3)
    type: Literal["buffer"] = "buffer"
    milestone: str
    days: int


class ResourceCapacity(BaseModel):  # (V3)
    type: Literal["resource_capacity"] = "resource_capacity"
    resource: str
    capacity: int
    windows: list[tuple[int, int]] = []


class SpecRequirement(BaseModel):  # (v2)
    attribute: str
    op: Literal["==", "<=", ">=", "in"]
    value: Any
    unit: str = ""
    mandatory: bool = True


class SpecCompliance(BaseModel):  # (v2) the chosen equipment must meet these requirements
    type: Literal["spec_compliance"] = "spec_compliance"
    package: str
    requirements: list[SpecRequirement] = []


class Window(BaseModel):  # (v2) an activity must start inside [earliest, latest]
    type: Literal["window"] = "window"
    activity: str
    earliest: Optional[int] = None
    latest: Optional[int] = None


class Trigger(BaseModel):  # (V3) typed: evaluated by an allowlisted evaluator, never eval()
    type: Literal["trigger"] = "trigger"
    metric: Literal["p_on_time", "float_days", "expected_days_late", "cost_to_target"]
    milestone: str
    op: Literal["<", "<=", ">", ">="]
    threshold: float


Primitive = Annotated[
    Union[
        Deadline, Budget, ContactPolicy, ApprovalRequired, Scope,
        Probability, DelayCost, Buffer, ResourceCapacity, Trigger, SpecCompliance, Window,
    ],
    Field(discriminator="type"),
]


class JobProgram(BaseModel):
    job_id: str
    raw_text: str
    objective: Literal["min_cost", "min_expected_loss", "max_p_on_time", "diagnose_only", "rank_risks", "chase",
                       "select_quote", "coordinate_windows", "monitor", "composite"]
    constraints: list[Primitive] = []
    confidence: float = 1.0
    compiler: str = "rules"  # "rules" or the model id that compiled it
    sub_jobs: list["JobProgram"] = []  # (v2) conductor decomposition of a composite job (depth 1)


# --------------------------------------------------------------------------- runtime


class Event(BaseModel):
    seq: int
    day: int
    kind: str  # registered in cpath.registry.EVENT_KINDS
    payload: dict = {}
    external_id: Optional[str] = None  # sender-side id (e.g. email Message-ID); the runtime ignores repeats


class OutboxMessage(BaseModel):
    key: str  # idempotency key: hash(job_id, action_id); the transport refuses duplicates
    job_id: str
    action_id: str
    to: str
    subject: str
    body: str


class Approval(BaseModel):
    action_id: str
    plan_hash: str
    approved_by: str
    day: int


class JobState(BaseModel):
    job_id: str
    program: JobProgram
    status: Literal["pending", "running", "waiting_approval", "waiting_event", "done", "needs_human"]
    step: int = 0
    plan_hash: str = ""
    data: dict = {}


# --------------------------------------------------------------------------- v2 forward references
for _m in (Fact, Activity, JobProgram, ProjectState):
    _m.model_rebuild()
