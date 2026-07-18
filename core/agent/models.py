from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ModelRef(BaseModel):
    provider_id: str
    model_id: str


TrustProfileMode = Literal["operator_safe", "developer_workspace", "trusted_project", "restricted_prod"]
PermissionDecision = Literal["pending", "allow_once", "allow_session", "allow_project", "deny"]


class TrustProfile(BaseModel):
    mode: TrustProfileMode
    workspace_root: str
    writable_roots: list[str] = Field(default_factory=list)
    denied_paths: list[str] = Field(default_factory=list)
    shell_policy: str = "deny"
    network_policy: str = "deny"
    destructive_policy: str = "approval_required"
    max_runtime_seconds: int = 120
    max_output_bytes: int = 20000
    checkpoint_policy: str = "before_write"


class PermissionRequest(BaseModel):
    permission_id: str = ""
    session_id: str
    turn_id: str
    tool_call_id: str
    tool_name: str
    summary: str
    input_hash: str
    input_summary: dict = Field(default_factory=dict)
    destructive: bool = False
    decision: PermissionDecision = "pending"
    scope: str = "once"


class OpsGoal(BaseModel):
    goal_id: str
    session_id: str
    turn_id: str
    parent_goal_id: str = ""
    user_text: str
    domain: Literal["onboarding", "workspace", "schedule", "general"]
    target_platforms: list[str] = Field(default_factory=list)
    target_objects: list[str] = Field(default_factory=list)
    desired_outcome: str
    success_criteria: list[str] = Field(default_factory=list)


class OpsPlanStep(BaseModel):
    step_id: str
    label: str
    canonical_tool: str = ""
    status: Literal["planned", "running", "completed", "blocked", "failed", "skipped", "awaiting_approval"] = "planned"
    evidence_requirements: list[str] = Field(default_factory=list)


class OpsPlan(BaseModel):
    plan_id: str
    goal_id: str
    status: Literal["draft", "awaiting_input", "awaiting_approval", "running", "completed", "blocked", "failed"] = "draft"
    steps: list[OpsPlanStep] = Field(default_factory=list)
    required_inputs: list[str] = Field(default_factory=list)
    approval_points: list[str] = Field(default_factory=list)
    expected_outputs: list[str] = Field(default_factory=list)
    fallback_paths: list[str] = Field(default_factory=list)


class AgentPublicTraceItem(BaseModel):
    item_id: str
    label: str
    purpose: str
    source: Literal["planner", "skill", "capability_graph", "gateway_event", "tool_call", "review"]
    status: Literal["planned", "running", "completed", "blocked", "failed", "skipped", "awaiting_approval"]
    canonical_tool: str = ""
    safe_args_summary: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    review_refs: list[str] = Field(default_factory=list)
    approval_id: str = ""
    risk_summary: str = ""


class AgentPublicTrace(BaseModel):
    trace_id: str
    session_id: str
    turn_id: str
    goal_id: str
    kind: Literal["reasoning_summary", "toolchain_trace", "capability_match_summary", "evidence_chain"]
    title: str
    summary: str
    items: list[AgentPublicTraceItem] = Field(default_factory=list)


class OpsReview(BaseModel):
    review_id: str
    goal_id: str
    plan_id: str
    outcome: Literal["completed", "blocked", "failed", "cancelled", "interrupted", "one_off_completed", "solidified"]
    evidence_refs: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    decisions: list[str] = Field(default_factory=list)
    persona_notes: list[str] = Field(default_factory=list)
    skill_trace: list[dict[str, str]] = Field(default_factory=list)
    memory_writes: list[dict[str, Any]] = Field(default_factory=list)
    next_actions: list[str] = Field(default_factory=list)
    reusable_workflow_candidates: list[str] = Field(default_factory=list)


class CapabilityNode(BaseModel):
    capability_id: str
    source: str
    adapter_id: str = ""
    task_id: str = ""
    title: str
    platform: str = ""
    platform_aliases: list[str] = Field(default_factory=list)
    domains: list[str] = Field(default_factory=list)
    object_types: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    browser_required: bool = False
    risk_profile: dict[str, Any] = Field(default_factory=dict)
    prerequisites: list[str] = Field(default_factory=list)
    evidence_examples: list[str] = Field(default_factory=list)
    profile_hash: str
    node_hash: str
    execution_fingerprint: str = ""
    available: bool = True
    availability_reason: str = ""
    reliability_score: float = Field(default=0.5, ge=0.0, le=1.0)
    updated_at: str = ""


class Risk(BaseModel):
    effect_level: str
    egress_level: str


class ToolInvocation(BaseModel):
    session_id: str
    turn_id: str
    tool_call_id: str
    tool_name: str
    canonical_tool: str
    schema_version: int = 1
    args: dict = Field(default_factory=dict)
    artifact_hash: str = ""
    evidence_hash: str = ""
    risk: Risk | dict | None = None
    browser_generation: str | None = None
    browser_binding_id: str = ""
    runtime_generation: str = ""
    target_generation: int | None = None
    task_execution_fingerprint: str = ""
    approval_scope: str | None = None
    approval_nonce: str | None = None


class ApprovalStateConflict(RuntimeError):
    def __init__(self, approval_id: str, current: str, expected: set[str]):
        self.approval_id = approval_id
        self.current = current
        self.expected = set(expected)
        expected_label = ", ".join(sorted(expected))
        super().__init__(f"approval {approval_id} is {current}; expected one of: {expected_label}")


class AgentStateConflict(RuntimeError):
    def __init__(self, turn_id: str, current: str, expected: set[str]):
        self.turn_id = turn_id
        self.current = current
        self.expected = set(expected)
        expected_label = ", ".join(sorted(expected))
        super().__init__(f"turn {turn_id} is {current}; expected one of: {expected_label}")
