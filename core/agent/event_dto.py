from __future__ import annotations

from datetime import date, datetime
from math import isfinite
from typing import Any


POLLUTION_KEYS = {"__proto__", "prototype", "constructor"}
KNOWN_EVENT_TYPES = {
    "message_delta",
    "message",
    "assistant_message",
    "step_started",
    "step_completed",
    "tool_call",
    "tool_result",
    "approval_required",
    "approval_decided",
    "approval_resolved",
    "run_status",
    "turn_status",
    "error",
    "browser_binding_status",
    "binding_status",
}
PUBLIC_EVENT_KEYS = {
    "event_id",
    "id",
    "sequence",
    "session_id",
    "sessionId",
    "turn_id",
    "turnId",
    "type",
    "event_type",
    "payload",
    "created_at",
    "timestamp",
}
PUBLIC_PAYLOAD_KEYS = {
    "approval_id",
    "id",
    "title",
    "name",
    "description",
    "summary",
    "risk",
    "risk_level",
    "text",
    "message",
    "message_id",
    "delta",
    "content",
    "role",
    "status",
    "state",
    "decision",
    "progress",
    "progress_text",
    "browser_binding_id",
    "tool_call_id",
    "tool_name",
    "canonical_tool",
    "step_id",
    "code",
    "error",
    "product",
    "products",
    "item",
    "items",
    "evidence",
    "evidence_unavailable",
    "captured_at",
}
PUBLIC_APPROVAL_PAYLOAD_KEYS = {
    "approval_id",
    "id",
    "session_id",
    "sessionId",
    "title",
    "name",
    "description",
    "summary",
    "risk",
    "risk_level",
    "text",
    "message",
    "status",
    "state",
    "decision",
    "tool_call_id",
    "tool_name",
    "canonical_tool",
    "adapter_label",
    "task_label",
    "scope",
    "url",
    "captured_at",
    "evidence",
    "evidence_unavailable",
    "browser_binding_id",
    "adapter_id",
    "version",
    "files",
    "content_hash",
}
PUBLIC_EVIDENCE_KEYS = {
    "mime",
    "bytes",
    "url",
    "captured_at",
    "message",
    "evidence_unavailable",
}


def _canonical_key(key: str) -> str:
    return "".join(ch.lower() for ch in str(key or "") if ch.isalnum())


def is_forbidden_public_key(key: str) -> bool:
    raw = str(key or "")
    normalized = _canonical_key(raw)
    if raw in POLLUTION_KEYS:
        return True
    if normalized in {"targetid", "runtimegeneration", "targetgeneration", "browsergeneration"}:
        return True
    if "evidencehash" in normalized or "artifacthash" in normalized:
        return True
    if "apikey" in normalized or "credential" in normalized:
        return True
    if "websocket" in normalized or "browserws" in normalized or "cdp" in normalized:
        return True
    if "secret" in normalized or "nonce" in normalized or "path" in normalized:
        return True
    if normalized == "token" or normalized.endswith("token"):
        return True
    return False


def _is_safe_relative_adapter_file(value: str) -> bool:
    if not isinstance(value, str):
        return False
    candidate = value.strip()
    if not candidate:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
        return False
    if candidate.startswith(("/", "~", "\\")):
        return False
    if "\\" in candidate:
        return False
    if len(candidate) >= 2 and candidate[1] == ":" and candidate[0].isalpha():
        return False
    scheme_index = candidate.find(":")
    if scheme_index > 0:
        scheme = candidate[:scheme_index]
        if scheme[0].isalpha() and all(ch.isalnum() or ch in "+.-" for ch in scheme):
            return False
    first_segment = candidate.split("/", 1)[0]
    if "/" in candidate and "." in first_segment:
        suffix = first_segment.rsplit(".", 1)[-1]
        if len(suffix) >= 2 and suffix.isalpha():
            return False
    segments = candidate.split("/")
    return all(segment and segment not in {".", ".."} for segment in segments)


def _sanitize_adapter_files(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    files = [item.strip() for item in value if isinstance(item, str) and _is_safe_relative_adapter_file(item)]
    return files or None


def _clone_safe(value: Any, *, seen: set[int] | None = None, allow_evidence_binary: bool = False, allow_binary: bool = False) -> Any:
    if seen is None:
        seen = set()
    if value is None or isinstance(value, str) or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return list(bytes(value)) if allow_binary else None
    if isinstance(value, (list, tuple)):
        marker = id(value)
        if marker in seen:
            return "[Circular]"
        seen.add(marker)
        result = [
            item
            for item in (
                _clone_safe(child, seen=seen, allow_evidence_binary=allow_evidence_binary, allow_binary=allow_binary)
                for child in value
            )
            if item is not None
        ]
        seen.remove(marker)
        return result
    if not isinstance(value, dict):
        return str(value)

    marker = id(value)
    if marker in seen:
        return "[Circular]"
    seen.add(marker)
    result = {}
    for key, child in value.items():
        safe_key = str(key or "")
        if is_forbidden_public_key(safe_key):
            continue
        child_allow_binary = allow_binary or (allow_evidence_binary and safe_key in {"evidence", "bytes"})
        safe_child = _clone_safe(
            child,
            seen=seen,
            allow_evidence_binary=allow_evidence_binary,
            allow_binary=child_allow_binary,
        )
        if safe_child is not None:
            result[safe_key] = safe_child
    seen.remove(marker)
    return result


def _pick_public(source: dict, allowed_keys: set[str]) -> dict:
    result = {}
    for key, value in source.items():
        safe_key = str(key or "")
        if safe_key not in allowed_keys or is_forbidden_public_key(safe_key):
            continue
        if safe_key == "evidence":
            safe_value = _pick_public_evidence(value)
        elif safe_key == "files":
            safe_value = _sanitize_adapter_files(value)
        else:
            safe_value = _clone_safe(value)
        if safe_value is not None:
            result[safe_key] = safe_value
    return result


def _pick_public_evidence(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    result = {}
    for key, child in value.items():
        safe_key = str(key or "")
        if safe_key not in PUBLIC_EVIDENCE_KEYS or is_forbidden_public_key(safe_key):
            continue
        safe_value = _clone_safe(child, allow_binary=safe_key == "bytes")
        if safe_value is not None:
            result[safe_key] = safe_value
    return result


def public_agent_event(event: dict) -> dict:
    source = event if isinstance(event, dict) else {}
    result = _pick_public(source, PUBLIC_EVENT_KEYS)
    event_type = str(result.get("type") or result.get("event_type") or source.get("type") or source.get("event_type") or "")
    result["type"] = event_type
    payload = source.get("payload") if isinstance(source.get("payload"), dict) else {}
    if event_type == "approval_required":
        result["payload"] = _pick_public(payload, PUBLIC_APPROVAL_PAYLOAD_KEYS)
        if "session_id" not in result and "session_id" in result["payload"]:
            result["session_id"] = result["payload"]["session_id"]
    elif event_type in KNOWN_EVENT_TYPES:
        result["payload"] = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
    else:
        result["payload"] = _clone_safe(payload) or {}
    return result


def public_agent_events(events: list[dict]) -> list[dict]:
    return [public_agent_event(event) for event in events or []]
