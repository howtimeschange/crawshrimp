#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import adapter_loader
from core.agent.capabilities.script_profiles import build_script_capability_profile, profile_hash
from core.agent.capabilities.scripts import capture_installed_task_execution_snapshot


SCHEMA_PATH = ROOT / "docs" / "superpowers" / "verification" / "agent-script-capability-profile-report.schema.json"


def _get(obj: object, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _profile_leaks_sensitive_text(value: object) -> bool:
    text = json.dumps(value, ensure_ascii=False, default=str).lower()
    return "/users/" in text or "authorization" in text or "bearer " in text or "cookie" in text


def build_report() -> dict:
    rows = []
    failures = []
    weak_profiles = []
    total_tasks = 0
    for adapter in adapter_loader.scan_all() or []:
        adapter_id = str(_get(adapter, "id") or "")
        for task in _get(adapter, "tasks", []) or []:
            total_tasks += 1
            task_id = str(_get(task, "id") or "")
            try:
                snapshot = capture_installed_task_execution_snapshot(adapter, task)
                profile = build_script_capability_profile(
                    adapter,
                    task,
                    executable_files=dict(snapshot.executable_files),
                    manifest_sha256=snapshot.manifest_sha256,
                )
                row = {
                    "adapter_id": adapter_id,
                    "task_id": task_id,
                    "capability_id": profile["capability_id"],
                    "profile_hash": profile_hash(profile),
                    "purpose_summary": str(profile.get("purpose_summary") or ""),
                    "supported_actions": profile.get("supported_actions") or [],
                    "supported_entities": profile.get("supported_entities") or [],
                    "outputs": profile.get("outputs") or [],
                    "preconditions": profile.get("preconditions") or [],
                }
                if not row["supported_actions"] or not row["outputs"] or not row["purpose_summary"]:
                    weak_profiles.append(f"{adapter_id}/{task_id}")
                if _profile_leaks_sensitive_text(row):
                    failures.append(f"{adapter_id}/{task_id}: profile leaked sensitive text")
                rows.append(row)
            except Exception as exc:  # noqa: BLE001 - matrix must collect every catalog failure
                failures.append(f"{adapter_id}/{task_id}: {exc}")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_tasks": total_tasks,
        "profile_ok": not failures,
        "failures": failures,
        "weak_profiles": weak_profiles,
        "profiles": rows,
    }


def _schema_error_path(error: object) -> str:
    path = "$"
    for item in getattr(error, "absolute_path", []):
        if isinstance(item, int):
            path += f"[{item}]"
        elif str(item).isidentifier():
            path += f".{item}"
        else:
            path += f"[{json.dumps(str(item))}]"
    return path


def validate_report(report: dict, schema_path: Path = SCHEMA_PATH) -> None:
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(report), key=lambda error: list(error.absolute_path))
    if errors:
        first = errors[0]
        raise ValueError(f"profile report schema validation failed at {_schema_error_path(first)}: {first.message}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-report", default="")
    args = parser.parse_args()
    report = build_report()
    try:
        validate_report(report)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    body = json.dumps(report, ensure_ascii=False, indent=2)
    if args.write_report:
        path = Path(args.write_report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body + "\n", encoding="utf-8")
    print(body)
    return 0 if report["profile_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
