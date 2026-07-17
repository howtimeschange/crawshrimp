from __future__ import annotations

import re
from datetime import date, datetime
from math import isfinite
from typing import Any
from urllib.parse import urlsplit, urlunsplit


POLLUTION_KEYS = {"__proto__", "prototype", "constructor"}
LOCAL_PATH_VALUE_RE = re.compile(
    r"(?<![\w/])(?:/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\s,;}\"']+)*)",
    re.IGNORECASE,
)
WINDOWS_PATH_VALUE_RE = re.compile(r"(?<![\w])(?:[A-Za-z]:\\[^\s,;}\"']+)")
SECRET_VALUE_RE = re.compile(
    r"((?:token|api[_-]?key|authorization|password|secret|cookie)\s*[:=]\s*)([^\s,;}\"']+)",
    re.IGNORECASE,
)
LIFECYCLE_EVENT_TYPES = {
    "goal_identified",
    "plan_created",
    "skill_selected",
    "reasoning_summary",
    "capability_match_summary",
    "toolchain_trace",
    "evidence_chain",
    "ops_review",
}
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
    "run_failed",
    "error",
    "browser_binding_status",
    "binding_status",
    "browser_workspace_request",
    "result_files",
    "analysis_source",
    "explore_started",
    "explore_findings",
    "explore_choice_required",
    "explore_choice_resolved",
    "explore_one_off_completed",
    "explore_adapter_drafted",
    "explore_adapter_validated",
    "explore_installed",
    "explore_binding_acquired",
    "explore_binding_released",
    "explore_binding_release_blocked",
    "permission_request",
    "permission_decided",
    "shell_task",
    "workspace_diff",
    "memory_search",
    "memory_updated",
    "schedule_preview",
    "schedule_summary",
    "schedule_review",
    "heartbeat_status",
    *LIFECYCLE_EVENT_TYPES,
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
    "run_uid",
    "tool_call_id",
    "tool_name",
    "canonical_tool",
    "step_id",
    "code",
    "error",
    "reason",
    "product",
    "products",
    "item",
    "items",
    "evidence",
    "evidence_unavailable",
    "captured_at",
    "expand",
    "launch_required",
    "launchChromeRequired",
    "available",
    "run_ref",
    "adapter_id",
    "task_id",
    "files",
    "count",
    "filename",
    "label",
    "kind",
    "size_bytes",
    "output_ref",
    "result_count",
    "returned_count",
    "truncated",
    "top_hits",
    "summary",
    "arguments",
    "review_id",
    "classification",
    "severity",
    "action",
    "heartbeat_summary",
    "schedule_summary",
    "task_run_summary",
    "next_run",
    "next_run_source",
    "instance_uid",
    "choice",
    "choices",
    "solidify_available",
    "target_summary",
    "site_summary",
    "observed_constraints",
    "proposed_params",
    "risks",
    "test_evidence",
    "next_tool",
    "artifact_ref",
    "valid",
    "analysis_context",
    "permission_id",
    "decision_options",
    "shell_task_id",
    "exit_code",
    "cwd",
    "output",
    "checkpoint_id",
    "diff_stat",
    "lines_added",
    "lines_removed",
    "rollback_available",
    "rollback_status",
    "restored_count",
    "refused_count",
    "memory_id",
    "memories",
    "score",
    "scope",
    "memory_type",
    "source_ref",
    "source_goal_id",
    "source_review_id",
    "trusted_for_side_effects",
    "confidence",
    "expires_at",
    "deleted_at",
    "preview_id",
    "requires_confirmation",
    "params_summary",
    "risk_summary",
    "time_zone",
    "schedule_uid",
    "schedule",
    "schedules",
    "registered",
    "last_run",
    "heartbeat",
    "health",
    "heartbeat_age_seconds",
    "recommendation",
    "last_seen_at",
    "run_id",
    "frequency",
    "time_of_day",
    "weekday",
}
PUBLIC_LIFECYCLE_PAYLOAD_KEYS = {
    "goal_id",
    "plan_id",
    "review_id",
    "trace_id",
    "skill_id",
    "name",
    "version",
    "domain",
    "user_text",
    "target_platforms",
    "target_objects",
    "desired_outcome",
    "success_criteria",
    "status",
    "steps",
    "step_id",
    "label",
    "canonical_tool",
    "evidence_requirements",
    "required_inputs",
    "approval_points",
    "expected_outputs",
    "fallback_paths",
    "procedure_steps",
    "kind",
    "title",
    "summary",
    "items",
    "item_id",
    "purpose",
    "source",
    "safe_args_summary",
    "evidence_refs",
    "output_refs",
    "review_refs",
    "approval_id",
    "risk_summary",
    "outcome",
    "findings",
    "decisions",
    "persona_notes",
    "skill_trace",
    "memory_writes",
    "next_actions",
    "reusable_workflow_candidates",
    "principles_checked",
    "can_claim_success",
}
PUBLIC_HEARTBEAT_SUMMARY_KEYS = {
    "review_id",
    "classification",
    "status",
    "severity",
    "action",
    "reason",
    "run_id",
    "run_uid",
    "phase",
    "heartbeat_age_seconds",
    "stale_after_seconds",
    "created_at",
    "output_ref",
    "schedule_uid",
}
PUBLIC_SCHEDULE_SUMMARY_KEYS = {
    "schedule_uid",
    "adapter_id",
    "task_id",
    "title",
    "enabled",
    "frequency",
    "time_of_day",
    "weekday",
    "last_run_id",
    "last_instance_uid",
    "last_status",
    "last_triggered_at",
    "next_run",
    "next_run_source",
}
PUBLIC_TASK_RUN_SUMMARY_KEYS = {
    "run_id",
    "run_uid",
    "adapter_id",
    "task_id",
    "status",
    "phase",
    "current_row",
    "records_count",
    "last_seen_at",
    "heartbeat_age_seconds",
    "output_ref",
    "output_files",
    "error",
}
LIFECYCLE_NESTED_LIST_KEYS = {"steps", "items", "skill_trace", "memory_writes"}
LIFECYCLE_PRIVATE_KEYS = {
    "providerpayload",
    "systemprompt",
    "hiddenreasoning",
    "chainofthought",
    "input",
    "output",
}
PUBLIC_RUN_FAILURE_PAYLOAD_KEYS = {
    "run_ref",
    "browser_binding_id",
    "code",
    "message",
    "can_request_control",
    "takeover_reason",
}
PUBLIC_TAKEOVER_REASONS = {"file_chooser", "os_permission", "captcha", "complex_ime", "site_blocked"}
EXPLORE_REVIEW_EVENT_TYPES = {
    "explore_started",
    "explore_findings",
    "explore_choice_required",
    "explore_choice_resolved",
    "explore_one_off_completed",
    "explore_adapter_drafted",
    "explore_adapter_validated",
    "explore_installed",
}
PUBLIC_EXPLORE_CHOICES = {"one_off", "solidify"}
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
    "task_id",
    "version",
    "files",
    "content_hash",
    "preview_id",
    "schedule_uid",
    "params_summary",
    "risk_summary",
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
    if "cookie" in normalized:
        return True
    if normalized == "token" or normalized.endswith("token"):
        return True
    return False


def _public_string(value: str) -> str:
    text = str(value or "")
    text = LOCAL_PATH_VALUE_RE.sub("[workspace]", text)
    text = WINDOWS_PATH_VALUE_RE.sub("[workspace]", text)
    text = SECRET_VALUE_RE.sub(r"\1[redacted]", text)
    return re.sub(r"\bsk-[A-Za-z0-9_-]+\b", "[redacted]", text)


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


def _is_safe_relative_workspace_path(value: str) -> bool:
    if not isinstance(value, str):
        return False
    candidate = value.strip()
    if not candidate or len(candidate) > 500:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
        return False
    if candidate.startswith(("/", "~", "\\")):
        return False
    if "\\" in candidate or "//" in candidate:
        return False
    if len(candidate) >= 2 and candidate[1] == ":" and candidate[0].isalpha():
        return False
    scheme_index = candidate.find(":")
    if scheme_index > 0:
        scheme = candidate[:scheme_index]
        if scheme[0].isalpha() and all(ch.isalnum() or ch in "+.-" for ch in scheme):
            return False
    denied_segments = {".ssh", "id_rsa", "cookies", "login data", "keychain"}
    for segment in candidate.split("/"):
        if not segment or segment in {".", ".."}:
            return False
        lowered = segment.lower()
        if lowered.startswith(".env") or lowered in denied_segments:
            return False
    return True


def _sanitize_adapter_files(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    files = [item.strip() for item in value if isinstance(item, str) and _is_safe_relative_adapter_file(item)]
    return files or None


def _sanitize_result_files(value: Any) -> list[dict] | None:
    if not isinstance(value, list):
        return None
    files: list[dict] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        output_ref = str(item.get("output_ref") or "").strip()
        if not output_ref:
            continue
        card = {
            "output_ref": output_ref[:200],
            "filename": str(item.get("filename") or item.get("label") or "result")[:240],
            "label": str(item.get("label") or item.get("filename") or "结果文件")[:240],
            "kind": str(item.get("kind") or "file")[:40],
            "size_bytes": max(0, int(item.get("size_bytes") or 0)),
        }
        adapter_id = str(item.get("adapter_id") or "").strip()
        task_id = str(item.get("task_id") or "").strip()
        if adapter_id:
            card["adapter_id"] = adapter_id[:120]
        if task_id:
            card["task_id"] = task_id[:120]
        files.append(card)
        if len(files) >= 50:
            break
    return files or None


def _sanitize_workspace_diff_files(value: Any) -> list[dict] | None:
    if not isinstance(value, list):
        return None
    files: list[dict] = []
    for item in value[:50]:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "").strip()
        if not _is_safe_relative_workspace_path(path):
            continue
        row = {
            "path": path,
            "operation": str(item.get("operation") or "")[:40],
            "lines_added": max(0, int(item.get("lines_added") or 0)),
            "lines_removed": max(0, int(item.get("lines_removed") or 0)),
        }
        for hash_key in ("old_hash", "new_hash"):
            hash_value = str(item.get(hash_key) or "")
            if re.fullmatch(r"[0-9a-f]{64}", hash_value):
                row[hash_key] = hash_value
        disposition = str(item.get("rollback_disposition") or "")
        if disposition in {"restored", "refused_diverged", "blocked"}:
            row["rollback_disposition"] = disposition
        files.append(row)
    return files or None


def _sanitize_analysis_context(value: Any) -> list[dict] | None:
    if not isinstance(value, list):
        return None
    context: list[dict] = []
    for item in value[:50]:
        if not isinstance(item, dict):
            continue
        output_ref = str(item.get("output_ref") or "").strip()
        filename = str(item.get("filename") or "").strip()
        kind = str(item.get("kind") or "file").strip()
        if not re.fullmatch(r"outref-[A-Za-z0-9_-]{8,200}", output_ref):
            continue
        if not filename or "/" in filename or "\\" in filename or len(filename) > 240:
            continue
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", kind):
            continue
        context.append({"output_ref": output_ref, "filename": filename, "kind": kind})
    return context or None


def _sanitize_params_summary(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, str] = {}
    for key, child in list(value.items())[:40]:
        safe_key = str(key or "")
        if not safe_key or is_forbidden_public_key(safe_key):
            continue
        if child is None or isinstance(child, (str, int, float, bool)):
            text = "" if child is None else _public_string(str(child))
            result[safe_key] = text if len(text) <= 240 else f"{text[:237]}..."
        elif isinstance(child, list):
            result[safe_key] = f"[列表 {len(child)} 项]"
        elif isinstance(child, dict):
            result[safe_key] = f"[对象 {len(child)} 键]"
    return result or None


def _sanitize_schedule_payload(payload: dict) -> dict:
    picked = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
    picked.pop("params", None)
    picked.pop("heartbeat_summary", None)
    picked.pop("schedule_summary", None)
    picked.pop("task_run_summary", None)
    if isinstance(payload.get("heartbeat_summary"), dict):
        picked["heartbeat_summary"] = _pick_public(payload["heartbeat_summary"], PUBLIC_HEARTBEAT_SUMMARY_KEYS)
    if isinstance(payload.get("schedule_summary"), dict):
        picked["schedule_summary"] = _pick_public(payload["schedule_summary"], PUBLIC_SCHEDULE_SUMMARY_KEYS)
    if isinstance(payload.get("task_run_summary"), dict):
        picked["task_run_summary"] = _pick_public(payload["task_run_summary"], PUBLIC_TASK_RUN_SUMMARY_KEYS)
    if isinstance(payload.get("schedule"), dict):
        schedule = _pick_public(payload["schedule"], PUBLIC_PAYLOAD_KEYS)
        schedule.pop("params", None)
        summary = _sanitize_params_summary(payload["schedule"].get("params_summary"))
        if summary:
            schedule["params_summary"] = summary
        picked["schedule"] = schedule
    if isinstance(payload.get("schedules"), list):
        schedules = []
        for item in payload["schedules"][:100]:
            if not isinstance(item, dict):
                continue
            schedule = _pick_public(item, PUBLIC_PAYLOAD_KEYS)
            schedule.pop("params", None)
            summary = _sanitize_params_summary(item.get("params_summary"))
            if summary:
                schedule["params_summary"] = summary
            schedules.append(schedule)
        if schedules:
            picked["schedules"] = schedules
    summary = _sanitize_params_summary(payload.get("params_summary"))
    if summary:
        picked["params_summary"] = summary
    return picked


def _clone_safe(value: Any, *, seen: set[int] | None = None, allow_evidence_binary: bool = False, allow_binary: bool = False) -> Any:
    if seen is None:
        seen = set()
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _public_string(value)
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


def sanitize_public_browser_url(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return ""
    try:
        port = parts.port
    except ValueError:
        return ""
    host = parts.hostname or ""
    netloc = f"{host}:{port}" if port is not None else host
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "", "", ""))


def _sanitize_explore_binding_payload(payload: dict) -> dict:
    picked = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
    url = sanitize_public_browser_url(payload.get("url"))
    if url:
        picked["url"] = url
    return picked


def _sanitize_explore_review_payload(payload: dict) -> dict:
    picked = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
    if isinstance(payload.get("choices"), list):
        picked["choices"] = [
            choice
            for choice in (str(item or "").strip() for item in payload["choices"])
            if choice in PUBLIC_EXPLORE_CHOICES
        ]
    else:
        picked.pop("choices", None)
    if isinstance(payload.get("solidify_available"), bool):
        picked["solidify_available"] = payload["solidify_available"]
    else:
        picked.pop("solidify_available", None)
    return picked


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


def _sanitize_lifecycle_freeform(value: Any):
    cloned = _clone_safe(value)

    def scrub(item):
        if isinstance(item, list):
            return [scrub(child) for child in item]
        if not isinstance(item, dict):
            return item
        result = {}
        for key, child in item.items():
            safe_key = str(key or "")
            if is_forbidden_public_key(safe_key) or _canonical_key(safe_key) in LIFECYCLE_PRIVATE_KEYS:
                continue
            result[safe_key] = scrub(child)
        return result

    return scrub(cloned)


def _sanitize_lifecycle_payload(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    result = {}
    for key, child in value.items():
        safe_key = str(key or "")
        if safe_key not in PUBLIC_LIFECYCLE_PAYLOAD_KEYS or is_forbidden_public_key(safe_key):
            continue
        if safe_key in LIFECYCLE_NESTED_LIST_KEYS:
            if not isinstance(child, list):
                continue
            result[safe_key] = [
                _sanitize_lifecycle_payload(item)
                for item in child[:100]
                if isinstance(item, dict)
            ]
            continue
        if safe_key == "safe_args_summary":
            safe_value = _sanitize_lifecycle_freeform(child)
        else:
            safe_value = _sanitize_lifecycle_freeform(child)
        if safe_value is not None:
            result[safe_key] = safe_value
    return result


def _sanitize_capability_matches(value: Any) -> list[dict] | None:
    if not isinstance(value, list):
        return None
    allowed = {
        "capability_id",
        "label",
        "reason",
        "confidence",
        "matched_platforms",
        "matched_actions",
        "matched_objects",
        "matched_outputs",
        "risk_summary",
        "requires_approval",
    }
    matches = []
    for item in value[:8]:
        if not isinstance(item, dict):
            continue
        picked = {}
        for key, child in item.items():
            safe_key = str(key or "")
            if safe_key not in allowed or is_forbidden_public_key(safe_key):
                continue
            safe_value = _sanitize_lifecycle_freeform(child)
            if safe_value is not None:
                picked[safe_key] = safe_value
        if picked.get("capability_id"):
            matches.append(picked)
    return matches or None


def _sanitize_capability_match_summary(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    allowed = {
        "trace_id",
        "session_id",
        "turn_id",
        "goal_id",
        "kind",
        "title",
        "summary",
        "fit",
        "confidence",
        "catalog_revision",
        "missing_capabilities",
        "requires_approval",
        "items",
    }
    result = {}
    for key, child in value.items():
        safe_key = str(key or "")
        if safe_key == "matches":
            matches = _sanitize_capability_matches(child)
            if matches:
                result["matches"] = matches
            continue
        if safe_key not in allowed or is_forbidden_public_key(safe_key):
            continue
        if safe_key == "items":
            if not isinstance(child, list):
                continue
            result["items"] = [
                _sanitize_lifecycle_payload(item)
                for item in child[:100]
                if isinstance(item, dict)
            ]
            continue
        safe_value = _sanitize_lifecycle_freeform(child)
        if safe_value is not None:
            result[safe_key] = safe_value
    return result


def _sanitize_top_hits(value: Any) -> list[dict] | None:
    if not isinstance(value, list):
        return None
    hits: list[dict] = []
    for item in value[:12]:
        if not isinstance(item, dict):
            continue
        adapter_id = str(item.get("adapter_id") or "").strip()
        task_id = str(item.get("task_id") or "").strip()
        if not adapter_id or not task_id:
            continue
        hit = {
            "adapter_id": adapter_id[:120],
            "task_id": task_id[:120],
            "adapter_name": str(item.get("adapter_name") or adapter_id)[:160],
            "task_name": str(item.get("task_name") or task_id)[:160],
        }
        if item.get("score") is not None:
            try:
                hit["score"] = int(item.get("score"))
            except (TypeError, ValueError):
                pass
        profile = item.get("capability_profile") if isinstance(item.get("capability_profile"), dict) else None
        if profile:
            safe_profile = _clone_safe(profile)
            if isinstance(safe_profile, dict):
                hit["capability_profile"] = safe_profile
        hits.append(hit)
    return hits or None


def _sanitize_tool_summary(value: Any) -> dict | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, Any] = {}
    for key in ("result_count", "returned_count", "truncated", "message", "status", "success", "run_ref", "result_file_count", "output_count", "ok"):
        if key not in value:
            continue
        raw = value.get(key)
        if key in {"result_count", "returned_count", "result_file_count", "output_count"}:
            try:
                result[key] = int(raw)
            except (TypeError, ValueError):
                continue
        elif key in {"truncated", "success", "ok"}:
            result[key] = bool(raw)
        else:
            result[key] = str(raw)[:500]
    top_hits = _sanitize_top_hits(value.get("top_hits"))
    if top_hits:
        result["top_hits"] = top_hits
    return result or None


def public_agent_event(event: dict) -> dict:
    source = event if isinstance(event, dict) else {}
    result = _pick_public(source, PUBLIC_EVENT_KEYS)
    event_type = str(result.get("type") or result.get("event_type") or source.get("type") or source.get("event_type") or "")
    result["type"] = event_type
    payload = source.get("payload") if isinstance(source.get("payload"), dict) else {}
    if event_type == "approval_required":
        picked = _pick_public(payload, PUBLIC_APPROVAL_PAYLOAD_KEYS)
        params = _sanitize_params_summary(payload.get("params"))
        if params:
            picked["params"] = params
        result["payload"] = picked
        if "session_id" not in result and "session_id" in result["payload"]:
            result["session_id"] = result["payload"]["session_id"]
    elif event_type == "result_files":
        picked = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
        files = _sanitize_result_files(payload.get("files"))
        if files:
            picked["files"] = files
        analysis_context = _sanitize_analysis_context(payload.get("analysis_context"))
        if analysis_context:
            picked["analysis_context"] = analysis_context
        else:
            picked.pop("analysis_context", None)
        result["payload"] = picked
    elif event_type == "analysis_source":
        source_file = _sanitize_analysis_context([payload])
        result["payload"] = source_file[0] if source_file else {}
    elif event_type == "workspace_diff":
        picked = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
        files = _sanitize_workspace_diff_files(payload.get("files"))
        if files:
            picked["files"] = files
        else:
            picked.pop("files", None)
        if isinstance(payload.get("rollback_available"), bool):
            picked["rollback_available"] = payload["rollback_available"]
        else:
            picked.pop("rollback_available", None)
        if str(payload.get("rollback_status") or "") in {"available", "restored", "partial_refused", "blocked", "unavailable"}:
            picked["rollback_status"] = str(payload.get("rollback_status") or "")
        else:
            picked.pop("rollback_status", None)
        for count_key in ("restored_count", "refused_count"):
            if count_key in payload:
                picked[count_key] = max(0, int(payload.get(count_key) or 0))
        result["payload"] = picked
    elif event_type == "run_failed":
        picked = _pick_public(payload, PUBLIC_RUN_FAILURE_PAYLOAD_KEYS)
        if "can_request_control" in payload:
            picked["can_request_control"] = bool(payload.get("can_request_control"))
        takeover_reason = str(payload.get("takeover_reason") or "").strip()
        if takeover_reason in PUBLIC_TAKEOVER_REASONS:
            picked["takeover_reason"] = takeover_reason
        else:
            picked.pop("takeover_reason", None)
        result["payload"] = picked
    elif event_type in {"schedule_preview", "schedule_summary", "schedule_review", "heartbeat_status"}:
        result["payload"] = _sanitize_schedule_payload(payload)
    elif event_type in {"tool_result", "tool_finished"}:
        picked = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
        # Never pass raw result (may contain paths); only allowlisted summaries.
        picked.pop("result", None)
        if payload.get("result_count") is not None:
            try:
                picked["result_count"] = int(payload.get("result_count"))
            except (TypeError, ValueError):
                pass
        if payload.get("returned_count") is not None:
            try:
                picked["returned_count"] = int(payload.get("returned_count"))
            except (TypeError, ValueError):
                pass
        if "truncated" in payload:
            picked["truncated"] = bool(payload.get("truncated"))
        top_hits = _sanitize_top_hits(payload.get("top_hits"))
        if top_hits:
            picked["top_hits"] = top_hits
        summary = _sanitize_tool_summary(payload.get("summary"))
        if summary:
            picked["summary"] = summary
        result["payload"] = picked
    elif event_type == "capability_match_summary":
        result["payload"] = _sanitize_capability_match_summary(payload)
    elif event_type in {"explore_binding_acquired", "explore_binding_released", "explore_binding_release_blocked"}:
        result["payload"] = _sanitize_explore_binding_payload(payload)
    elif event_type in EXPLORE_REVIEW_EVENT_TYPES:
        result["payload"] = _sanitize_explore_review_payload(payload)
    elif event_type in LIFECYCLE_EVENT_TYPES:
        result["payload"] = _sanitize_lifecycle_payload(payload)
    elif event_type in KNOWN_EVENT_TYPES:
        result["payload"] = _pick_public(payload, PUBLIC_PAYLOAD_KEYS)
    else:
        result["payload"] = _clone_safe(payload) or {}
    return result


def public_agent_events(events: list[dict]) -> list[dict]:
    return [public_agent_event(event) for event in events or []]
