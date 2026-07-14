from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from core.agent.models import Risk
from core.agent.store import AgentStore
from core.agent.tool_registry import normalize_session_mode


CONSERVATIVE_RISK = Risk(effect_level="remote_mutate", egress_level="business_detail")

# auto/ask/manual only change how strict we are — never which tools exist.
APPROVAL_PREFERENCE_AUTO = "auto"
APPROVAL_PREFERENCE_ASK = "ask"
APPROVAL_PREFERENCE_MANUAL = "manual"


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


def normalize_approval_preference(mode: str) -> str:
    """Map session mode to approval preference. Legacy 执行/编写 → auto."""
    normalized = normalize_session_mode(mode)
    if normalized in {APPROVAL_PREFERENCE_ASK, APPROVAL_PREFERENCE_MANUAL}:
        return normalized
    return APPROVAL_PREFERENCE_AUTO


def effect_requires_approval(effect_level: str, preference: str = APPROVAL_PREFERENCE_AUTO) -> bool:
    """Whether a tool side-effect needs a human ticket under the user preference."""
    level = str(effect_level or "").strip()
    pref = normalize_approval_preference(preference)
    if level in {"", "local_read"}:
        return False
    if pref == APPROVAL_PREFERENCE_MANUAL:
        # Manual: every non-read side effect asks once.
        return level in {"local_write", "remote_mutate", "irreversible"}
    if pref == APPROVAL_PREFERENCE_ASK:
        # Ask: tighten beyond auto — local_write also pauses.
        return level in {"local_write", "remote_mutate", "irreversible"}
    # auto: match historical task-engine bias (mutate/irreversible).
    return level in {"remote_mutate", "irreversible"}


def allows_session_grant(preference: str = APPROVAL_PREFERENCE_AUTO) -> bool:
    """Session-wide allow is only available under auto preference."""
    return normalize_approval_preference(preference) == APPROVAL_PREFERENCE_AUTO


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
        approval_preference: str = APPROVAL_PREFERENCE_AUTO,
    ) -> PolicyDecision:
        normalized_level = str(level or "none")
        normalized_provider = str(provider_id or "")
        preference = normalize_approval_preference(approval_preference)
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

        # Stricter preferences also gate coarser summaries before they leave the device.
        if preference == APPROVAL_PREFERENCE_MANUAL and normalized_level in {"metadata", "business_summary"}:
            return PolicyDecision(
                allowed=False,
                requires_approval=True,
                reason=f"manual approval preference requires confirmation for {normalized_level} egress",
                provider_id=normalized_provider,
            )
        if preference == APPROVAL_PREFERENCE_ASK and normalized_level == "business_summary":
            return PolicyDecision(
                allowed=False,
                requires_approval=True,
                reason="ask approval preference requires confirmation for business_summary egress",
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
