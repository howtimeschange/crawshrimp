from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from core.agent.models import ApprovalStateConflict, Risk, ToolInvocation
from core.agent.policy import canonical_args_hash
from core.agent.store import AgentStore


class ApprovalError(RuntimeError):
    pass


class ApprovalNotUsable(ApprovalError):
    pass


class ApprovalAlreadyConsumed(ApprovalNotUsable):
    pass


class ApprovalExpired(ApprovalNotUsable):
    pass


class ApprovalBindingMismatch(ApprovalError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_iso(value: str) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class ApprovalService:
    def __init__(self, store: AgentStore):
        self.store = store

    def issue(self, invocation: ToolInvocation, expires_in: int, scope: str = "tool_call") -> dict:
        normalized = self._normalized_invocation(invocation)
        now = utc_now()
        ticket = {
            **normalized,
            "state": "pending",
            "scope": str(scope or "tool_call"),
            "expires_at": (now + timedelta(seconds=int(expires_in))).isoformat(),
            "nonce": secrets.token_urlsafe(32),
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "consumed_at": None,
        }
        return self.store.create_approval(ticket)

    def public_ticket(self, ticket: dict) -> dict:
        return {
            "approval_id": str(ticket.get("approval_id") or ""),
            "state": str(ticket.get("state") or ""),
            "session_id": str(ticket.get("session_id") or ""),
            "turn_id": str(ticket.get("turn_id") or ""),
            "tool_call_id": str(ticket.get("tool_call_id") or ""),
            "tool_name": str(ticket.get("tool_name") or ""),
            "canonical_tool": str(ticket.get("canonical_tool") or ""),
            "risk_effect_level": str(ticket.get("risk_effect_level") or ""),
            "risk_egress_level": str(ticket.get("risk_egress_level") or ""),
            "scope": str(ticket.get("scope") or ""),
            "expires_at": str(ticket.get("expires_at") or ""),
        }

    def decide(self, approval_id: str, decision: str) -> dict:
        normalized = str(decision or "").strip()
        if normalized in {"allow_once", "allow_session"}:
            state = "approved"
        elif normalized == "reject":
            state = "rejected"
        else:
            raise ValueError("approval decision must be allow_once, allow_session, or reject")
        expired = False
        with self.store.transaction(immediate=True) as conn:
            ticket = self.store.get_approval(approval_id, conn=conn)
            if ticket["state"] == "pending" and parse_iso(ticket["expires_at"]) <= utc_now():
                self.store.expire_approval(approval_id, conn=conn)
                expired = True
                updated = None
            else:
                updated = None
            if not expired and normalized == "allow_session" and ticket["risk_effect_level"] == "irreversible":
                raise ValueError("irreversible approvals can only be allowed once")
            if not expired:
                updated = self.store.update_approval_state(approval_id, state, conn=conn, decision=normalized)
                if normalized == "allow_session":
                    self.store.create_approval_grant(updated, conn=conn)
        if expired:
            raise ApprovalExpired("approval_expired")
        return updated

    def consume(self, approval_id: str, invocation: ToolInvocation) -> dict:
        expired = False
        consumed = None
        with self.store.transaction(immediate=True) as conn:
            ticket = self.store.get_approval(approval_id, conn=conn)
            if ticket["state"] == "consumed":
                self._assert_binding(ticket, invocation)
                raise ApprovalAlreadyConsumed(approval_id)
            if ticket["state"] == "pending":
                self._assert_binding(ticket, invocation)
                grant = self.store.find_active_approval_grant(ticket, conn=conn)
                if grant is None:
                    raise ApprovalNotUsable(ticket["state"])
                self.store.update_approval_state(approval_id, "approved", conn=conn)
                ticket = self.store.get_approval(approval_id, conn=conn)
            else:
                self._assert_binding(ticket, invocation)
            if ticket["state"] == "expired":
                expired = True
            elif ticket["state"] != "approved":
                raise ApprovalNotUsable(ticket["state"])
            if not expired:
                if parse_iso(ticket["expires_at"]) <= utc_now():
                    self.store.expire_approval(approval_id, conn=conn)
                    expired = True
                else:
                    consumed = self.store.mark_approval_consumed(approval_id, conn=conn)
        if expired:
            raise ApprovalExpired(approval_id)
        return consumed

    def _assert_binding(self, ticket: dict, invocation: ToolInvocation) -> None:
        normalized = self._normalized_invocation(invocation)
        fields = [
            "session_id",
            "turn_id",
            "tool_call_id",
            "canonical_tool",
            "schema_version",
            "args_hash",
            "artifact_hash",
            "risk_effect_level",
            "risk_egress_level",
            "scope",
            "nonce",
            "browser_generation",
            "browser_binding_id",
            "runtime_generation",
            "target_generation",
            "task_execution_fingerprint",
            "evidence_hash",
        ]
        for field in fields:
            if ticket.get(field) != normalized.get(field):
                raise ApprovalBindingMismatch(field)

    def _normalized_invocation(self, invocation: ToolInvocation) -> dict:
        item = invocation if isinstance(invocation, ToolInvocation) else ToolInvocation.model_validate(invocation)
        risk = Risk.model_validate(item.risk) if item.risk else Risk(effect_level="remote_mutate", egress_level="business_detail")
        return {
            "session_id": item.session_id,
            "turn_id": item.turn_id,
            "tool_call_id": item.tool_call_id,
            "tool_name": item.tool_name,
            "canonical_tool": item.canonical_tool,
            "schema_version": int(item.schema_version),
            "args_hash": canonical_args_hash(item.canonical_tool, int(item.schema_version), item.args),
            "artifact_hash": item.artifact_hash or "",
            "risk_effect_level": risk.effect_level,
            "risk_egress_level": risk.egress_level,
            "scope": item.approval_scope,
            "nonce": item.approval_nonce,
            "browser_generation": item.browser_generation,
            "browser_binding_id": str(item.browser_binding_id or ""),
            "runtime_generation": str(item.runtime_generation or ""),
            "target_generation": item.target_generation,
            "task_execution_fingerprint": str(item.task_execution_fingerprint or ""),
            "evidence_hash": str(item.evidence_hash or item.artifact_hash or ""),
        }
