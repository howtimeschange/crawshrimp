"""Full-catalog agent experiment helpers (search → inspect → default params → run).

Used by automated matrix tests so every installed adapter task can be exercised
through the same Gateway tool surface the Pi worker uses.
"""

from __future__ import annotations

from typing import Any


def default_params_from_schema(params_schema: list | None) -> dict[str, Any]:
    """Build a minimal params dict that satisfies required fields for matrix runs.

    Prefer schema defaults; for required fields without defaults, inject safe
    synthetic placeholders (no real business data).
    """
    result: dict[str, Any] = {}
    for item in params_schema or []:
        if not isinstance(item, dict):
            continue
        param_id = str(item.get("id") or "").strip()
        if not param_id:
            continue
        if "default" in item and item.get("default") is not None:
            # Keep explicit empty-string defaults (e.g. time_range "").
            result[param_id] = item.get("default")
            continue
        if not item.get("required"):
            continue
        param_type = str(item.get("type") or "").strip().lower()
        options = item.get("options") if isinstance(item.get("options"), list) else []
        if param_type in {"select", "radio"} and options:
            for opt in options:
                if isinstance(opt, dict):
                    value = opt.get("value")
                else:
                    value = opt
                if value not in (None, ""):
                    result[param_id] = value
                    break
            else:
                result[param_id] = f"__agent_matrix__{param_id}"
        elif param_type == "number":
            minimum = item.get("min")
            result[param_id] = int(minimum) if minimum is not None else 1
        elif param_type in {"checkbox"}:
            result[param_id] = []
        elif param_type in {"file_excel", "file", "file_csv"}:
            result[param_id] = f"/tmp/crawshrimp-agent-matrix-{param_id}.xlsx"
        elif param_type == "directory":
            result[param_id] = f"/tmp/crawshrimp-agent-matrix-{param_id}"
        elif param_type == "date_range":
            result[param_id] = {"start": "2026-01-01", "end": "2026-01-07"}
        else:
            # text / textarea / unknown
            result[param_id] = f"__agent_matrix__{param_id}"
    return result


def required_param_ids(params_schema: list | None) -> list[str]:
    ids: list[str] = []
    for item in params_schema or []:
        if not isinstance(item, dict):
            continue
        param_id = str(item.get("id") or "").strip()
        if param_id and item.get("required"):
            ids.append(param_id)
    return ids


def format_matrix_row(
    *,
    adapter_id: str,
    task_id: str,
    adapter_name: str = "",
    task_name: str = "",
    search_ok: bool = False,
    inspect_ok: bool = False,
    run_ok: bool | None = None,
    required_params: list[str] | None = None,
    error: str = "",
    phase: str = "",
) -> dict[str, Any]:
    return {
        "adapter_id": adapter_id,
        "task_id": task_id,
        "adapter_name": adapter_name or adapter_id,
        "task_name": task_name or task_id,
        "search_ok": bool(search_ok),
        "inspect_ok": bool(inspect_ok),
        "run_ok": run_ok,
        "required_params": list(required_params or []),
        "error": str(error or ""),
        "phase": str(phase or ""),
    }
