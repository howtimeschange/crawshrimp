from __future__ import annotations

import re

PATH_RE = re.compile(r"(?<![\w/])/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\s,;]+)?", re.I)
SECRET_RE = re.compile(r"(token|api[_-]?key|authorization|password|secret)\s*[:=]\s*[^\s,;}]+", re.I)


def redact_public(value):
    if isinstance(value, str):
        return SECRET_RE.sub(r"\1=[redacted]", PATH_RE.sub("[workspace]", value))
    if isinstance(value, list):
        return [redact_public(item) for item in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            name = str(key or "")
            if re.search(r"token|secret|credential|api[_-]?key|path|websocket|cdp", name, re.I):
                result[name] = "[redacted]"
            else:
                result[name] = redact_public(item)
        return result
    return value


def public_reasoning_summary(goal: dict, skills: list[dict], plan: dict) -> dict:
    domain = str((goal or {}).get("domain") or "general")
    skill_names = [str(skill.get("name") or "") for skill in skills or [] if skill.get("name")]
    return {
        "kind": "reasoning_summary",
        "title": "目标与方法",
        "summary": f"识别为 {domain} 目标；将使用 {', '.join(skill_names)}。",
        "goal": redact_public(goal or {}),
        "skills": skill_names,
        "plan": redact_public(plan or {}),
    }


def public_capability_match_summary(turn: dict, goal: dict, match: dict) -> dict:
    items = []
    for item in match.get("matches") or []:
        capability_id = str(item.get("capability_id") or "")
        risk = item.get("risk_summary") if isinstance(item.get("risk_summary"), dict) else {}
        items.append({
            "item_id": capability_id,
            "label": str(item.get("label") or capability_id),
            "purpose": str(item.get("reason") or ""),
            "source": "capability_graph",
            "status": "completed",
            "canonical_tool": "scripts.run" if capability_id.startswith("script:") else "",
            "safe_args_summary": {
                "capability_id": capability_id,
                "confidence": item.get("confidence", 0),
            },
            "evidence_refs": [],
            "output_refs": [],
            "review_refs": [],
            "approval_id": "",
            "risk_summary": str(risk.get("level") or ""),
        })
    return {
        "trace_id": f"trace:capability:{turn['turn_id']}",
        "session_id": turn["session_id"],
        "turn_id": turn["turn_id"],
        "goal_id": str(goal.get("goal_id") or ""),
        "kind": "capability_match_summary",
        "title": "现有能力匹配",
        "summary": str(match.get("summary") or ""),
        "fit": str(match.get("fit") or "no_match"),
        "confidence": match.get("confidence", 0),
        "catalog_revision": str(match.get("catalog_revision") or ""),
        "matches": list(match.get("matches") or [])[:8],
        "missing_capabilities": list(match.get("missing_capabilities") or [])[:20],
        "requires_approval": bool(match.get("requires_approval", False)),
        "items": items,
    }


def _public_tool_status(status: str) -> str:
    value = str(status or "").strip().lower()
    if value in {"completed", "failed", "running", "blocked", "skipped"}:
        return value
    if value in {"pending", "dispatched"}:
        return "running"
    return "blocked"


def _collect_output_refs(value) -> list[str]:
    refs: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"output_ref", "run_ref", "artifact_ref"} and isinstance(item, str) and item:
                refs.append(item)
            refs.extend(_collect_output_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_collect_output_refs(item))
    return list(dict.fromkeys(refs))[:20]


def project_toolchain_trace(store, tool_call_id: str) -> dict:
    call = store.get_tool_call(tool_call_id)
    turn = store.get_turn(call["turn_id"])
    goal_event = store.get_latest_event(call["turn_id"], "goal_identified")
    status = _public_tool_status(call.get("status"))
    safe_error = str(redact_public(call.get("error") or ""))
    summary = f"{call['tool_name']} {status}"
    if safe_error:
        summary = f"{summary}: {safe_error[:240]}"
    return {
        "trace_id": f"trace:tool:{tool_call_id}:{status}",
        "session_id": turn["session_id"],
        "turn_id": call["turn_id"],
        "goal_id": str((goal_event or {}).get("payload", {}).get("goal_id") or ""),
        "kind": "toolchain_trace",
        "title": "工具执行轨迹",
        "summary": summary,
        "items": [{
            "item_id": tool_call_id,
            "label": call["tool_name"],
            "purpose": f"执行 {call['tool_name']}",
            "source": "tool_call",
            "status": status,
            "canonical_tool": call["tool_name"],
            "safe_args_summary": redact_public(call.get("input") or {}),
            "evidence_refs": [],
            "output_refs": _collect_output_refs(call.get("output") or {}),
            "review_refs": [],
            "approval_id": "",
            "risk_summary": "",
        }],
    }
