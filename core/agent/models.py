from __future__ import annotations

from pydantic import BaseModel, Field


class ModelRef(BaseModel):
    provider_id: str
    model_id: str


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
