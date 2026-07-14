from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core import data_sink
from core.agent.policy import AgentPolicy
from core.agent.store import AgentStore, file_object_fingerprint


class DataCapabilities:
    def __init__(
        self,
        store: AgentStore,
        table_reader=None,
        output_path_checker=None,
        policy=None,
    ):
        self.store = store
        self.table_reader = table_reader
        self.output_path_checker = output_path_checker or data_sink.is_output_file_path
        self.policy = policy or AgentPolicy(store)

    def list_outputs(self, session_id: str, limit: int = 50) -> dict:
        outputs = []
        for instance in data_sink.list_task_instances(status_group="", limit=limit):
            detail = data_sink.get_task_instance_detail(instance.get("instance_uid") or "")
            for artifact in detail.get("artifacts", []):
                canonical_path = self._canonical_registered_file(str(artifact.get("path") or ""))
                saved = self.store.save_output_ref(
                    session_id,
                    str(canonical_path),
                    {
                        "instance_uid": instance.get("instance_uid"),
                        "adapter_id": instance.get("adapter_id"),
                        "task_id": instance.get("task_id"),
                        "artifact_id": artifact.get("id"),
                        "kind": artifact.get("kind"),
                        "label": artifact.get("label"),
                    },
                )
                outputs.append(
                    {
                        "instance_uid": instance.get("instance_uid"),
                        "adapter_id": instance.get("adapter_id"),
                        "task_id": instance.get("task_id"),
                        "artifact_id": artifact.get("id"),
                        "kind": artifact.get("kind"),
                        "label": artifact.get("label"),
                        "output_ref": saved["output_ref"],
                        "expires_at": saved["expires_at"],
                    }
                )
        return {"outputs": outputs[: max(1, min(int(limit or 50), 100))]}

    def preview_table(
        self,
        session_id: str,
        turn_id: str,
        output_ref: str,
        provider_id: str,
        max_rows: int = 20,
        approval_preference: str = "auto",
    ) -> dict:
        rows = self._read_rows_for_ref(session_id, output_ref, max_rows=max_rows)
        fields = sorted({str(key) for row in rows for key in row.keys()})
        decision = self._authorize_egress(
            turn_id,
            provider_id,
            "business_detail",
            row_count=len(rows),
            fields=fields,
            approval_preference=approval_preference,
        )
        if not decision.allowed:
            return {"requires_approval": decision.requires_approval, "reason": decision.reason}
        return {"fields": fields, "rows": rows, "row_count": len(rows)}

    def summarize_output(
        self,
        session_id: str,
        turn_id: str,
        output_ref: str,
        provider_id: str,
        approval_preference: str = "auto",
    ) -> dict:
        rows = self._read_rows_for_ref(session_id, output_ref, max_rows=100)
        fields = sorted({str(key) for row in rows for key in row.keys()})
        decision = self._authorize_egress(
            turn_id,
            provider_id,
            "business_summary",
            row_count=len(rows),
            fields=fields,
            approval_preference=approval_preference,
        )
        if not decision.allowed:
            return {"requires_approval": decision.requires_approval, "reason": decision.reason}
        return {"field_count": len(fields), "row_count": len(rows), "fields": fields}

    def _authorize_egress(
        self,
        turn_id: str,
        provider_id: str,
        level: str,
        row_count: int = 0,
        fields: list[str] | None = None,
        approval_preference: str = "auto",
    ):
        try:
            return self.policy.authorize_egress(
                turn_id,
                provider_id,
                level,
                row_count=row_count,
                fields=fields,
                approval_preference=approval_preference,
            )
        except TypeError:
            # Test doubles / older policy stubs without preference kwarg.
            return self.policy.authorize_egress(
                turn_id,
                provider_id,
                level,
                row_count=row_count,
                fields=fields,
            )

    def _read_rows_for_ref(self, session_id: str, output_ref: str, max_rows: int) -> list[dict[str, Any]]:
        try:
            ref = self.store.resolve_output_ref(str(output_ref or ""), session_id)
        except KeyError as exc:
            raise PermissionError("data output ref is not valid") from exc
        target = self._revalidate_canonical_file(str(ref.get("canonical_path") or ""))
        expected_fingerprint = ref.get("fingerprint") if isinstance(ref.get("fingerprint"), dict) else {}
        if expected_fingerprint and file_object_fingerprint(target) != expected_fingerprint:
            raise PermissionError("data output file object changed")
        return self._read_rows(str(target), max_rows=max_rows)

    def _canonical_registered_file(self, path: str) -> Path:
        original = Path(str(path or "")).expanduser()
        if original.is_symlink():
            raise PermissionError("data output path cannot be a symlink")
        try:
            target = original.resolve(strict=True)
        except FileNotFoundError:
            raise
        if not target.is_file():
            raise PermissionError("data output path is not a regular file")
        if not self.output_path_checker(str(target)):
            raise PermissionError("data output path is not registered")
        return target

    def _revalidate_canonical_file(self, canonical_path: str) -> Path:
        target = Path(str(canonical_path or ""))
        if target.is_symlink():
            raise PermissionError("data output path cannot be a symlink")
        if not target.exists():
            raise FileNotFoundError(canonical_path)
        if not target.is_file():
            raise PermissionError("data output path is not a regular file")
        if not self.output_path_checker(str(target)):
            raise PermissionError("data output path is not registered")
        return target

    def _read_rows(self, path: str, max_rows: int) -> list[dict[str, Any]]:
        target = Path(path).expanduser()
        if not self.output_path_checker(str(target)):
            raise PermissionError("data output path is not registered")
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(path)
        safe_limit = max(1, min(int(max_rows or 20), 100))
        if target.suffix.lower() in {".xlsx", ".xls", ".xlsm", ".csv"}:
            if self.table_reader is None:
                raise RuntimeError("data table reader is not configured")
            table = self.table_reader(str(target), None, 1)
            if "error" in table:
                raise ValueError(str(table["error"]))
            rows = table.get("rows") or []
            return [dict(item) for item in rows[:safe_limit] if isinstance(item, dict)]
        if target.suffix.lower() == ".json":
            data = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [dict(item) for item in data[:safe_limit] if isinstance(item, dict)]
            if isinstance(data, dict):
                rows = data.get("rows")
                if isinstance(rows, list):
                    return [dict(item) for item in rows[:safe_limit] if isinstance(item, dict)]
                return [data]
            return []
        raise ValueError(f"unsupported data output format: {target.suffix.lower()}")
