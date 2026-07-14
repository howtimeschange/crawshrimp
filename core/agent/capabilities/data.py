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
                # Fail closed on unsafe artifacts (e.g. symlink) rather than skipping silently —
                # list_outputs is a policy boundary for minting output_refs.
                public = self._register_artifact_output(
                    session_id,
                    artifact,
                    instance_uid=instance.get("instance_uid"),
                    adapter_id=instance.get("adapter_id"),
                    task_id=instance.get("task_id"),
                    raise_on_error=True,
                )
                if public:
                    outputs.append(public)
        return {"outputs": outputs[: max(1, min(int(limit or 50), 100))]}

    def collect_run_outputs(
        self,
        session_id: str,
        *,
        task_run_id: int | str | None = None,
        instance_uid: str = "",
        adapter_id: str = "",
        task_id: str = "",
        limit: int = 20,
    ) -> dict:
        """Register terminal run artifacts as opaque output_refs for chat + analysis."""
        safe_limit = max(1, min(int(limit or 20), 50))
        files: list[dict] = []
        seen_paths: set[str] = set()

        def _add_path(path: str, meta: dict | None = None) -> None:
            nonlocal files
            if len(files) >= safe_limit:
                return
            try:
                canonical = self._canonical_registered_file(path)
            except (PermissionError, FileNotFoundError, OSError):
                return
            key = str(canonical)
            if key in seen_paths:
                return
            seen_paths.add(key)
            artifact_meta = dict(meta or {})
            saved = self.store.save_output_ref(
                session_id,
                key,
                {
                    "instance_uid": artifact_meta.get("instance_uid") or instance_uid,
                    "adapter_id": artifact_meta.get("adapter_id") or adapter_id,
                    "task_id": artifact_meta.get("task_id") or task_id,
                    "artifact_id": artifact_meta.get("artifact_id") or artifact_meta.get("id"),
                    "kind": artifact_meta.get("kind") or _guess_kind(key),
                    "label": artifact_meta.get("label") or canonical.name,
                },
            )
            files.append(
                {
                    "output_ref": saved["output_ref"],
                    "filename": canonical.name,
                    "label": str(artifact_meta.get("label") or canonical.name),
                    "kind": str(artifact_meta.get("kind") or _guess_kind(key)),
                    "size_bytes": int(canonical.stat().st_size) if canonical.exists() else 0,
                    "adapter_id": str(artifact_meta.get("adapter_id") or adapter_id or ""),
                    "task_id": str(artifact_meta.get("task_id") or task_id or ""),
                    "expires_at": saved["expires_at"],
                }
            )

        # Prefer instance artifacts when we have an instance uid; always also
        # harvest task_run.output_files when a task_run_id is known.
        uid = str(instance_uid or "").strip()
        if task_run_id not in (None, ""):
            try:
                run = data_sink.get_run(int(task_run_id))
            except Exception:
                run = None
            if isinstance(run, dict):
                # run_uid often doubles as instance uid for prepared agent runs.
                if not uid:
                    uid = str(run.get("run_uid") or "").strip()
                if not adapter_id:
                    adapter_id = str(run.get("adapter_id") or "")
                if not task_id:
                    task_id = str(run.get("task_id") or "")
                for raw in _parse_output_files(run.get("output_files")):
                    _add_path(raw, {"kind": _guess_kind(raw), "label": Path(str(raw)).name})

        if uid:
            try:
                detail = data_sink.get_task_instance_detail(uid)
            except Exception:
                detail = {}
            if isinstance(detail, dict) and detail:
                if not adapter_id:
                    adapter_id = str(detail.get("adapter_id") or "")
                if not task_id:
                    task_id = str(detail.get("task_id") or "")
                for artifact in detail.get("artifacts") or []:
                    if not isinstance(artifact, dict):
                        continue
                    public = self._register_artifact_output(
                        session_id,
                        artifact,
                        instance_uid=uid,
                        adapter_id=adapter_id,
                        task_id=task_id,
                    )
                    if public and public.get("output_ref"):
                        # Prefer rich public shape from list path.
                        files.append(
                            {
                                "output_ref": public["output_ref"],
                                "filename": str(public.get("filename") or public.get("label") or "result"),
                                "label": str(public.get("label") or "result"),
                                "kind": str(public.get("kind") or "file"),
                                "size_bytes": int(public.get("size_bytes") or 0),
                                "adapter_id": str(public.get("adapter_id") or adapter_id or ""),
                                "task_id": str(public.get("task_id") or task_id or ""),
                                "expires_at": public.get("expires_at"),
                            }
                        )
                for run in detail.get("runs") or []:
                    if not isinstance(run, dict):
                        continue
                    for raw in _parse_output_files(run.get("output_files")):
                        _add_path(
                            raw,
                            {
                                "instance_uid": uid,
                                "adapter_id": adapter_id,
                                "task_id": task_id,
                                "kind": _guess_kind(raw),
                                "label": Path(str(raw)).name,
                            },
                        )

        # Dedup by output_ref while preserving order.
        deduped: list[dict] = []
        seen_refs: set[str] = set()
        for item in files:
            ref = str(item.get("output_ref") or "")
            if not ref or ref in seen_refs:
                continue
            seen_refs.add(ref)
            deduped.append(item)
            if len(deduped) >= safe_limit:
                break
        return {"outputs": deduped, "count": len(deduped)}

    def public_result_file_card(self, item: dict) -> dict:
        """Allowlisted DTO for chat result-file attachments (no absolute paths)."""
        return {
            "output_ref": str(item.get("output_ref") or ""),
            "filename": str(item.get("filename") or item.get("label") or "result"),
            "label": str(item.get("label") or item.get("filename") or "结果文件"),
            "kind": str(item.get("kind") or "file"),
            "size_bytes": int(item.get("size_bytes") or 0),
            "adapter_id": str(item.get("adapter_id") or ""),
            "task_id": str(item.get("task_id") or ""),
        }

    def public_analysis_context(self, item: dict) -> dict:
        """Minimal opaque result reference used to seed a follow-up analysis turn."""
        return {
            "output_ref": str(item.get("output_ref") or ""),
            "filename": Path(str(item.get("filename") or item.get("label") or "result")).name or "result",
            "kind": str(item.get("kind") or "file"),
        }

    def resolve_openable_path(self, session_id: str, output_ref: str) -> Path:
        """Resolve an output_ref to a real file path for desktop open/reveal only."""
        try:
            ref = self.store.resolve_output_ref(str(output_ref or ""), session_id)
        except KeyError as exc:
            raise PermissionError("data output ref is not valid") from exc
        return self._revalidate_canonical_file(str(ref.get("canonical_path") or ""))

    def _register_artifact_output(
        self,
        session_id: str,
        artifact: dict,
        *,
        instance_uid: str = "",
        adapter_id: str = "",
        task_id: str = "",
        raise_on_error: bool = False,
    ) -> dict | None:
        try:
            canonical_path = self._canonical_registered_file(str(artifact.get("path") or ""))
        except (PermissionError, FileNotFoundError, OSError):
            if raise_on_error:
                raise
            return None
        saved = self.store.save_output_ref(
            session_id,
            str(canonical_path),
            {
                "instance_uid": instance_uid or artifact.get("instance_uid"),
                "adapter_id": adapter_id,
                "task_id": task_id,
                "artifact_id": artifact.get("id"),
                "kind": artifact.get("kind"),
                "label": artifact.get("label"),
            },
        )
        return {
            "instance_uid": instance_uid or artifact.get("instance_uid"),
            "adapter_id": adapter_id,
            "task_id": task_id,
            "artifact_id": artifact.get("id"),
            "kind": artifact.get("kind") or _guess_kind(str(canonical_path)),
            "label": artifact.get("label") or canonical_path.name,
            "filename": canonical_path.name,
            "size_bytes": int(canonical_path.stat().st_size) if canonical_path.exists() else 0,
            "output_ref": saved["output_ref"],
            "expires_at": saved["expires_at"],
        }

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


def _guess_kind(path: str) -> str:
    suffix = Path(str(path or "")).suffix.lower()
    if suffix in {".xlsx", ".xls", ".xlsm", ".csv"}:
        return "sheet"
    if suffix in {".json"}:
        return "json"
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        return "image"
    if suffix in {".pdf"}:
        return "pdf"
    if suffix in {".md", ".txt"}:
        return "document"
    return "file"


def _parse_output_files(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(item) for item in raw if str(item or "").strip()]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except Exception:
            return [text]
        if isinstance(parsed, list):
            return [str(item) for item in parsed if str(item or "").strip()]
        if isinstance(parsed, str) and parsed.strip():
            return [parsed.strip()]
    return []
