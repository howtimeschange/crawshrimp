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


def toolchain_trace_item(tool_call: dict, output: dict | None = None, error: str = "") -> dict:
    return {
        "kind": "toolchain_trace",
        "tool_call_id": str(tool_call.get("tool_call_id") or tool_call.get("id") or ""),
        "canonical_tool": str(tool_call.get("tool_name") or tool_call.get("canonical_tool") or ""),
        "safe_args_summary": redact_public(tool_call.get("input") or tool_call.get("args") or {}),
        "status": "failed" if error else str((output or {}).get("status") or "completed"),
        "output_summary": redact_public(output or {}),
        "error": redact_public(error) if error else "",
    }
