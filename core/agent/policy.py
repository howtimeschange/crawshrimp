from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from core.agent.models import Risk
from core.agent.store import AgentStore


CONSERVATIVE_RISK = Risk(effect_level="remote_mutate", egress_level="business_detail")


def canonical_args_hash(tool_name: str, schema_version: int, args: dict) -> str:
    body = json.dumps(
        {"tool": tool_name, "schema_version": int(schema_version), "args": args or {}},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def task_risk(task: Any) -> Risk:
    declared = getattr(task, "risk", None)
    if declared is None and isinstance(task, dict):
        declared = task.get("risk")
    if not declared:
        return CONSERVATIVE_RISK
    if hasattr(declared, "model_dump"):
        declared = declared.model_dump(mode="json")
    return Risk.model_validate(declared)


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    requires_approval: bool = False
    reason: str = ""
    provider_id: str = ""


class AgentPolicy:
    def __init__(self, store: AgentStore, max_detail_rows: int = 100):
        self.store = store
        self.max_detail_rows = int(max_detail_rows)

    def authorize_egress(
        self,
        turn_id: str,
        provider_id: str,
        level: str,
        row_count: int = 0,
        fields: list[str] | None = None,
    ) -> PolicyDecision:
        normalized_level = str(level or "none")
        normalized_provider = str(provider_id or "")
        if normalized_level == "sensitive_forbidden":
            return PolicyDecision(
                allowed=False,
                requires_approval=False,
                reason="sensitive data cannot leave the device",
                provider_id=normalized_provider,
            )
        if normalized_level == "business_detail" and int(row_count or 0) > self.max_detail_rows:
            return PolicyDecision(
                allowed=False,
                requires_approval=False,
                reason="business detail row limit exceeded",
                provider_id=normalized_provider,
            )

        previous = self.store.last_egress_provider(turn_id)
        if previous not in {None, normalized_provider}:
            return PolicyDecision(
                allowed=False,
                requires_approval=True,
                reason="provider changed; egress must be rechecked",
                provider_id=normalized_provider,
            )

        if normalized_level == "business_detail":
            return PolicyDecision(
                allowed=False,
                requires_approval=True,
                reason="business detail requires approval",
                provider_id=normalized_provider,
            )

        if normalized_level in {"none", "metadata", "business_summary"}:
            self.store.record_egress_provider(
                turn_id,
                normalized_provider,
                normalized_level,
                int(row_count or 0),
                fields=fields or [],
            )
            return PolicyDecision(allowed=True, requires_approval=False, provider_id=normalized_provider)

        return PolicyDecision(
            allowed=False,
            requires_approval=True,
            reason=f"unsupported egress level: {normalized_level}",
            provider_id=normalized_provider,
        )
