from __future__ import annotations

import os
import secrets
import shutil
import tempfile
from pathlib import Path

from core import adapter_loader, runtime_paths
from core.agent.adapter_validator import validate_adapter as validate_adapter_dir
from core.agent.store import AgentStore


class ArtifactPathError(ValueError):
    pass


class AgentInstallPolicyError(ValueError):
    pass


class ArtifactHashMismatch(ValueError):
    pass


ALLOWED_EXACT_FILES = {"manifest.yaml", "manifest.yml"}
ALLOWED_SUFFIXES = {".js", ".json", ".md", ".yaml", ".yml"}
ALLOWED_TOP_LEVEL_DIRS = {"scripts", "notes", "assets", "templates"}


def resolve_artifact_path(root: Path, relative_path: str) -> Path:
    raw = str(relative_path or "").replace("\\", "/").strip()
    if not raw or "\x00" in raw:
        raise ArtifactPathError("artifact path is empty or invalid")
    normalized = Path(raw)
    if normalized.is_absolute() or any(part == ".." for part in normalized.parts):
        raise ArtifactPathError(f"artifact path must stay inside adapter artifact: {relative_path}")
    if raw not in ALLOWED_EXACT_FILES:
        if normalized.suffix.lower() not in ALLOWED_SUFFIXES:
            raise ArtifactPathError(f"artifact file suffix is not allowed: {relative_path}")
        if not normalized.parts or normalized.parts[0] not in ALLOWED_TOP_LEVEL_DIRS:
            raise ArtifactPathError(f"artifact file location is not allowed: {relative_path}")
    base = Path(root).resolve()
    target = (base / normalized).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ArtifactPathError(f"artifact path escapes root: {relative_path}") from exc
    return target


class AuthorCapabilities:
    def __init__(self, store: AgentStore, data_root: str | Path | None = None):
        self.store = store
        self.data_root = Path(data_root) if data_root is not None else runtime_paths.data_root()

    def draft_adapter(
        self,
        session_id: str,
        files: dict[str, str],
        *,
        turn_id: str,
        review_id: str,
    ) -> dict:
        if not isinstance(files, dict) or not files:
            raise ValueError("author.draft_adapter requires files")
        owner = self._artifact_owner(turn_id, review_id)
        artifact_id = secrets.token_urlsafe(18)
        root = self._artifact_root(session_id, artifact_id)
        tmp_parent = root.parent
        tmp_parent.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix=f".{artifact_id}.", dir=tmp_parent))
        try:
            for relative_path, content in files.items():
                target = resolve_artifact_path(tmp_dir, relative_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(str(content), encoding="utf-8")
            os.replace(tmp_dir, root)
        except Exception:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise
        ref = secrets.token_urlsafe(32)
        try:
            self.store.save_capability_ref(
                ref,
                session_id=session_id,
                kind="author_artifact",
                catalog_revision="",
                payload={"artifact_id": artifact_id, **owner},
                expires_in=3600,
            )
        except Exception:
            shutil.rmtree(root, ignore_errors=True)
            raise
        return {"artifact_ref": ref, "artifact_id": artifact_id}

    def validate_adapter(
        self,
        session_id: str,
        artifact_ref: str,
        *,
        turn_id: str,
        review_id: str,
    ) -> dict:
        root = self._resolve_artifact_ref(
            session_id, artifact_ref, turn_id=turn_id, review_id=review_id,
        )
        return validate_adapter_dir(root).as_dict()

    def prepare_adapter_install_descriptor(
        self,
        session_id: str,
        artifact_ref: str,
        *,
        turn_id: str,
        review_id: str,
        install_mode: str = "copy",
    ) -> dict:
        if str(install_mode or "copy").strip().lower() != "copy":
            raise AgentInstallPolicyError("Agent installation only supports copy")
        root = self._resolve_artifact_ref(
            session_id, artifact_ref, turn_id=turn_id, review_id=review_id,
        )
        report = validate_adapter_dir(root)
        if not report.valid:
            raise AgentInstallPolicyError("; ".join(report.errors))
        manifest = adapter_loader._load_manifest(root)
        if manifest is None:
            raise AgentInstallPolicyError("adapter manifest is invalid")
        return {
            "artifact_ref": str(artifact_ref or ""),
            "install_mode": "copy",
            "adapter_id": manifest.id,
            "version": manifest.version,
            "content_hash": report.content_hash,
            "files": list(report.files),
            "errors": list(report.errors),
        }

    def install_validated_adapter(
        self,
        session_id: str,
        descriptor: dict,
        *,
        turn_id: str,
        review_id: str,
    ) -> dict:
        if str((descriptor or {}).get("install_mode") or "copy").strip().lower() != "copy":
            raise AgentInstallPolicyError("Agent installation only supports copy")
        artifact_ref = str((descriptor or {}).get("artifact_ref") or "")
        approved_hash = str((descriptor or {}).get("content_hash") or "")
        root = self._resolve_artifact_ref(
            session_id, artifact_ref, turn_id=turn_id, review_id=review_id,
        )
        report = validate_adapter_dir(root)
        if not report.valid:
            raise AgentInstallPolicyError("; ".join(report.errors))
        if report.content_hash != approved_hash:
            raise ArtifactHashMismatch(f"approved hash does not match artifact hash: {approved_hash} != {report.content_hash}")
        try:
            manifest = adapter_loader.install_from_dir(str(root), install_mode="copy", replace_existing=False)
        except FileExistsError as exc:
            raise AgentInstallPolicyError(str(exc)) from exc
        return {
            "adapter_id": manifest.id,
            "version": manifest.version,
            "content_hash": report.content_hash,
            "artifact_ref": artifact_ref,
        }

    def install_adapter(
        self,
        session_id: str,
        artifact_ref: str,
        approved_hash: str,
        *,
        turn_id: str,
        review_id: str,
        install_mode: str = "copy",
    ) -> dict:
        if str(install_mode or "copy").strip().lower() != "copy":
            raise AgentInstallPolicyError("Agent installation only supports copy")
        root = self._resolve_artifact_ref(
            session_id, artifact_ref, turn_id=turn_id, review_id=review_id,
        )
        report = validate_adapter_dir(root)
        if not report.valid:
            raise AgentInstallPolicyError("; ".join(report.errors))
        if report.content_hash != str(approved_hash or ""):
            raise ArtifactHashMismatch(f"approved hash does not match artifact hash: {approved_hash} != {report.content_hash}")
        try:
            manifest = adapter_loader.install_from_dir(str(root), install_mode="copy", replace_existing=False)
        except FileExistsError as exc:
            raise AgentInstallPolicyError(str(exc)) from exc
        return {
            "adapter_id": manifest.id,
            "version": manifest.version,
            "content_hash": report.content_hash,
            "artifact_ref": str(artifact_ref or ""),
        }

    def discard_artifact(
        self,
        session_id: str,
        artifact_ref: str,
        *,
        turn_id: str,
        review_id: str,
        installed_artifact_refs: set[str] | None = None,
    ) -> bool:
        safe_ref = str(artifact_ref or "")
        ref = self._resolve_artifact_metadata(
            session_id,
            safe_ref,
            turn_id=turn_id,
            review_id=review_id,
            allow_expired=True,
        )
        artifact_id = str((ref.get("payload") or {}).get("artifact_id") or "")
        root = self._artifact_root(session_id, artifact_id)
        if root.is_symlink():
            raise PermissionError("author artifact root cannot be a symlink")
        if not root.exists():
            return False
        if safe_ref in set(installed_artifact_refs or set()):
            return False
        shutil.rmtree(root)
        return True

    def _artifact_root(self, session_id: str, artifact_id: str) -> Path:
        root = (self.data_root / "agent-artifacts" / str(session_id) / str(artifact_id)).resolve()
        expected_parent = (self.data_root / "agent-artifacts" / str(session_id)).resolve()
        root.relative_to(expected_parent)
        return root

    @staticmethod
    def _artifact_owner(turn_id: str, review_id: str) -> dict[str, str]:
        owner = {
            "turn_id": str(turn_id or "").strip(),
            "review_id": str(review_id or "").strip(),
        }
        if not owner["turn_id"] or not owner["review_id"]:
            raise PermissionError("author artifact requires turn and review ownership")
        return owner

    def _resolve_artifact_metadata(
        self,
        session_id: str,
        artifact_ref: str,
        *,
        turn_id: str,
        review_id: str,
        allow_expired: bool = False,
    ) -> dict:
        owner = self._artifact_owner(turn_id, review_id)
        try:
            ref = self.store.resolve_capability_ref(
                str(artifact_ref or ""),
                session_id,
                kind="author_artifact",
                allow_expired=allow_expired,
            )
        except (KeyError, PermissionError, TimeoutError) as exc:
            raise PermissionError("author artifact ref is not valid for this session") from exc
        payload = ref.get("payload") if isinstance(ref.get("payload"), dict) else {}
        if payload.get("turn_id") != owner["turn_id"] or payload.get("review_id") != owner["review_id"]:
            raise PermissionError("author artifact ref is not valid for this turn and review")
        return ref

    def _resolve_artifact_ref(
        self,
        session_id: str,
        artifact_ref: str,
        *,
        turn_id: str,
        review_id: str,
    ) -> Path:
        ref = self._resolve_artifact_metadata(
            session_id, artifact_ref, turn_id=turn_id, review_id=review_id,
        )
        artifact_id = str((ref.get("payload") or {}).get("artifact_id") or "")
        root = self._artifact_root(session_id, artifact_id)
        if root.is_symlink():
            raise PermissionError("author artifact root cannot be a symlink")
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError("author artifact not found")
        return root
