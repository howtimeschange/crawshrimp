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


class InstalledAdapterProvenanceMismatch(ArtifactHashMismatch):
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
        tool_call_id: str,
        approval_id: str,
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
        manifest = adapter_loader._load_manifest(root)
        if manifest is None:
            raise AgentInstallPolicyError("adapter manifest is invalid")
        adapter_id = str((descriptor or {}).get("adapter_id") or "")
        version = str((descriptor or {}).get("version") or "")
        if manifest.id != adapter_id or manifest.version != version:
            raise AgentInstallPolicyError("adapter install descriptor no longer matches the artifact manifest")
        destination = self._installed_adapter_root(adapter_id)
        existing = self.store.get_author_install_provenance(artifact_ref)
        if existing is None and (destination.exists() or destination.is_symlink()):
            raise AgentInstallPolicyError(f"adapter already exists: {adapter_id}")
        provenance, created = self.store.prepare_author_install_provenance(
            artifact_ref=artifact_ref,
            session_id=session_id,
            turn_id=turn_id,
            review_id=review_id,
            tool_call_id=tool_call_id,
            approval_id=approval_id,
            adapter_id=adapter_id,
            version=version,
            content_hash=approved_hash,
        )
        if not created and (destination.exists() or destination.is_symlink()):
            return self._reconcile_installed_destination(provenance)
        if not created and (
            provenance["tool_call_id"] != str(tool_call_id or "")
            or provenance["approval_id"] != str(approval_id or "")
        ):
            raise AgentInstallPolicyError("an unfinished adapter copy belongs to another approved tool call")
        if provenance["state"] != "prepared":
            raise InstalledAdapterProvenanceMismatch(
                f"installed adapter provenance is {provenance['state']} but its destination is missing"
            )
        try:
            manifest = adapter_loader.install_from_dir(str(root), install_mode="copy", replace_existing=False)
        except FileExistsError as exc:
            raise AgentInstallPolicyError(str(exc)) from exc
        return self._reconcile_installed_destination(provenance)

    def reconcile_install_provenance(
        self,
        session_id: str,
        artifact_ref: str,
        *,
        turn_id: str,
        review_id: str,
        tool_call_id: str | None = None,
    ) -> dict:
        provenance = self.store.get_author_install_provenance(str(artifact_ref or ""))
        if provenance is None:
            raise KeyError(artifact_ref)
        expected = {
            "session_id": str(session_id or ""),
            "turn_id": str(turn_id or ""),
            "review_id": str(review_id or ""),
        }
        for key, value in expected.items():
            if provenance[key] != value:
                raise PermissionError(f"author install provenance is not valid for this {key[:-3]}")
        if tool_call_id is not None and provenance["tool_call_id"] != str(tool_call_id or ""):
            raise PermissionError("author install provenance belongs to another tool call")
        return self._reconcile_installed_destination(provenance)

    def _installed_adapter_root(self, adapter_id: str) -> Path:
        base = adapter_loader._adapters_root().resolve()
        root = base / str(adapter_id or "")
        if not root.is_symlink():
            root.resolve().relative_to(base)
        return root

    def _reconcile_installed_destination(self, provenance: dict) -> dict:
        artifact_ref = str(provenance.get("artifact_ref") or "")
        if provenance.get("state") == "conflict":
            raise InstalledAdapterProvenanceMismatch(
                f"installed adapter provenance is in conflict: {artifact_ref}"
            )
        destination = self._installed_adapter_root(str(provenance.get("adapter_id") or ""))
        mismatch = ""
        report = None
        manifest = None
        if destination.is_symlink() or not destination.exists() or not destination.is_dir():
            mismatch = "installed adapter destination is missing or is not a copied directory"
        else:
            report = validate_adapter_dir(destination)
            manifest = adapter_loader._load_manifest(destination)
            if not report.valid:
                mismatch = "; ".join(report.errors) or "installed adapter validation failed"
            elif report.content_hash != provenance.get("content_hash"):
                mismatch = (
                    "installed adapter hash does not match provenance: "
                    f"{report.content_hash} != {provenance.get('content_hash')}"
                )
            elif manifest is None:
                mismatch = "installed adapter manifest is invalid"
            elif manifest.id != provenance.get("adapter_id") or manifest.version != provenance.get("version"):
                mismatch = "installed adapter manifest does not match provenance"
        if mismatch:
            self.store.transition_author_install_provenance(
                artifact_ref,
                expected_states={"prepared", "installed", "conflict"},
                state="conflict",
            )
            raise InstalledAdapterProvenanceMismatch(mismatch)
        adapter_loader.scan_all()
        self.store.transition_author_install_provenance(
            artifact_ref,
            expected_states={"prepared", "installed"},
            state="installed",
        )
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
