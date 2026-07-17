from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlparse

SECRET_KEY_PATTERN = re.compile(r"api[_-]?key|token|authorization|password|secret|credential", re.I)


def _safe_root(root: str | Path) -> Path:
    return Path(root).expanduser().resolve()


def default_trust_profile(mode: str, workspace_root: str | Path) -> dict:
    root = _safe_root(workspace_root)
    safe_mode = str(mode or "operator_safe").strip()
    if safe_mode not in {"operator_safe", "developer_workspace", "trusted_project", "restricted_prod"}:
        safe_mode = "operator_safe"
    shell_policy = {
        "operator_safe": "deny",
        "developer_workspace": "allow_once",
        "trusted_project": "allow_session",
        "restricted_prod": "deny",
    }[safe_mode]
    network_policy = "allowlist" if safe_mode in {"developer_workspace", "trusted_project"} else "deny"
    writable_roots = [] if safe_mode in {"operator_safe", "restricted_prod"} else [str(root)]
    return {
        "mode": safe_mode,
        "workspace_root": str(root),
        "writable_roots": writable_roots,
        "denied_paths": [
            ".env",
            ".env.local",
            ".ssh",
            ".aws",
            ".config/gcloud",
            "chrome-profile",
            "Default/Cookies",
            "Cookies",
            "Login Data",
            "Keychain",
            "Library/Keychains",
        ],
        "shell_policy": shell_policy,
        "network_policy": network_policy,
        "allowed_hosts": [],
        "hooks": {},
        "destructive_policy": "approval_required",
        "max_runtime_seconds": 120,
        "max_output_bytes": 20000,
        "checkpoint_policy": "before_write",
    }


def is_denied_path(path: str | Path, profile: dict) -> bool:
    target = Path(path).expanduser()
    text = str(target).replace("\\", "/")
    name = target.name.lower()
    denied = [str(item).replace("\\", "/").strip().lower() for item in profile.get("denied_paths", [])]
    if name in {".env", ".env.local", "cookies", "login data"}:
        return True
    if any(part in {".ssh", ".aws"} for part in [p.lower() for p in target.parts]):
        return True
    if any(part == "agent-workspace-checkpoints" for part in [p.lower() for p in target.parts]):
        return True
    lowered = text.lower()
    return any(pattern and pattern in lowered for pattern in denied)


def normalize_allowed_hosts(hosts: list | tuple | set | None) -> list[str]:
    result: list[str] = []
    for raw in hosts or []:
        text = str(raw or "").strip().lower()
        if not text:
            continue
        if "://" in text:
            parsed = urlparse(text)
            text = parsed.hostname or ""
        if not text or "/" in text or "\\" in text or "@" in text:
            continue
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        if text not in result:
            result.append(text)
    return result


def stable_input_hash(tool_name: str, args: dict) -> str:
    body = json.dumps(
        {"tool_name": str(tool_name or ""), "args": args or {}},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def classify_permission_scope(decision: str) -> str:
    value = str(decision or "").strip()
    if value == "allow_once":
        return "once"
    if value == "allow_session":
        return "session"
    if value == "allow_project":
        return "project"
    if value == "deny":
        return "none"
    raise ValueError("permission decision must be allow_once, allow_session, allow_project, or deny")


def summarize_permission_input(args: dict) -> dict:
    result = {}
    for key, value in (args or {}).items():
        name = str(key or "")
        if SECRET_KEY_PATTERN.search(name):
            result[name] = "[redacted]"
        elif name in {"cwd", "workspace_root", "path", "file_path"}:
            result[name] = "[workspace]"
        elif isinstance(value, dict):
            result[name] = summarize_permission_input(value)
        elif isinstance(value, list):
            result[name] = [summarize_permission_input(item) if isinstance(item, dict) else item for item in value[:20]]
        elif isinstance(value, str):
            result[name] = value[:500]
        else:
            result[name] = value
    return result
