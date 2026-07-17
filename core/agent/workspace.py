from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from core.agent.trust import is_denied_path


class WorkspaceDeniedPath(PermissionError):
    pass


@dataclass
class _PreparedChange:
    target: Path
    relative_path: str
    existed: bool
    original_bytes: bytes
    final_bytes: bytes
    old_hash: str
    new_hash: str
    operation: str
    mode: int | None
    mtime_ns: int | None
    lines_added: int
    lines_removed: int
    missing_parent_dirs: list[str]

    def public(self, disposition: str = "") -> dict:
        row = {
            "path": self.relative_path,
            "operation": self.operation,
            "old_hash": self.old_hash,
            "new_hash": self.new_hash,
            "lines_added": self.lines_added,
            "lines_removed": self.lines_removed,
        }
        if disposition:
            row["rollback_disposition"] = disposition
        return row


class WorkspaceService:
    def __init__(self, store, session_id: str, workspace_root: str | Path, data_root: str | Path | None = None):
        self.store = store
        self.session_id = str(session_id)
        self.root = Path(workspace_root).expanduser().resolve()
        fallback_root = getattr(store, "db_path", self.root / "agent-runtime.db")
        self.data_root = Path(data_root or Path(fallback_root).parent).expanduser().resolve()
        self.profile = store.get_trust_profile(session_id)

    def _private_root(self) -> Path:
        return self.data_root / "agent-workspace-checkpoints"

    def _resolve(self, path: str | Path) -> Path:
        raw_text = str(path or ".")
        raw = Path(raw_text)
        target = raw if raw.is_absolute() else self.root / raw
        target = target.expanduser()
        resolved = target.resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceDeniedPath("path escapes workspace root") from exc
        self._deny_private_tree(resolved)
        if is_denied_path(resolved, self.profile):
            raise WorkspaceDeniedPath("path is denied by trust profile")
        return target

    def _deny_private_tree(self, path: Path) -> None:
        checkpoint_root = self._private_root().resolve()
        try:
            path.resolve().relative_to(checkpoint_root)
            raise WorkspaceDeniedPath("path is internal agent checkpoint data")
        except ValueError:
            pass
        if any(part == "agent-workspace-checkpoints" for part in path.parts):
            raise WorkspaceDeniedPath("path is internal agent checkpoint data")

    def _relative(self, path: Path) -> str:
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return path.resolve().relative_to(self.root).as_posix()

    def _ensure_writable(self, path: Path) -> None:
        if str(self.profile.get("mode") or "") in {"operator_safe", "restricted_prod"}:
            raise WorkspaceDeniedPath("workspace write is denied by trust profile")
        writable_roots = []
        for item in self.profile.get("writable_roots") or []:
            try:
                writable_root = Path(str(item or "")).expanduser().resolve()
                writable_root.relative_to(self.root)
                writable_roots.append(writable_root)
            except Exception:
                continue
        if not writable_roots:
            raise WorkspaceDeniedPath("workspace has no writable roots")
        for writable_root in writable_roots:
            try:
                path.resolve().relative_to(writable_root)
                return
            except ValueError:
                continue
        raise WorkspaceDeniedPath("path is outside writable roots")

    def _hash_bytes(self, value: bytes) -> str:
        return hashlib.sha256(value).hexdigest()

    def _hash(self, path: Path) -> str:
        if not path.exists():
            return ""
        if not path.is_file() or path.is_symlink():
            raise WorkspaceDeniedPath("path is not a regular file")
        return self._hash_bytes(path.read_bytes())

    def _validate_lexical_path(self, path: Path, must_exist: bool = False) -> None:
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceDeniedPath("path escapes workspace root") from exc
        self._deny_private_tree(path)
        self._ensure_writable(path)
        rel_parts = path.relative_to(self.root).parts
        cursor = self.root
        for index, part in enumerate(rel_parts):
            cursor = cursor / part
            try:
                st = cursor.lstat()
            except FileNotFoundError:
                if must_exist:
                    raise
                parent = cursor.parent
                if parent.exists() and not parent.is_dir():
                    raise WorkspaceDeniedPath("parent is not a directory")
                break
            if stat.S_ISLNK(st.st_mode):
                raise WorkspaceDeniedPath("symlink paths are not allowed")
            is_target = index == len(rel_parts) - 1
            if is_target:
                if not stat.S_ISREG(st.st_mode):
                    raise WorkspaceDeniedPath("target is not a regular file")
            elif not stat.S_ISDIR(st.st_mode):
                raise WorkspaceDeniedPath("parent is not a directory")

    def read_file(self, path: str, max_bytes: int = 65536) -> dict:
        target = self._resolve(path)
        data = target.read_bytes()[: max(1, int(max_bytes or 65536))]
        return {
            "path": self._relative(target),
            "text": data.decode("utf-8", errors="replace"),
            "truncated": target.stat().st_size > len(data),
            "size_bytes": target.stat().st_size,
        }

    def list_dir(self, path: str = ".", limit: int = 200) -> dict:
        target = self._resolve(path)
        entries = []
        for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[: max(1, int(limit or 200))]:
            try:
                self._deny_private_tree(item)
            except WorkspaceDeniedPath:
                continue
            if is_denied_path(item, self.profile):
                continue
            entries.append({"name": item.name, "path": self._relative(item), "type": "dir" if item.is_dir() else "file"})
        return {"path": self._relative(target) if target != self.root else ".", "entries": entries}

    def grep(self, pattern: str, path: str = ".", limit: int = 100) -> dict:
        regex = re.compile(str(pattern or ""))
        root = self._resolve(path)
        matches = []
        files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
        for file_path in files:
            if len(matches) >= max(1, int(limit or 100)):
                break
            try:
                self._deny_private_tree(file_path)
            except WorkspaceDeniedPath:
                continue
            if is_denied_path(file_path, self.profile):
                continue
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for index, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append({"path": self._relative(file_path), "line": index, "text": line[:500]})
                    if len(matches) >= max(1, int(limit or 100)):
                        break
        return {"matches": matches, "truncated": len(matches) >= max(1, int(limit or 100))}

    def write_file(self, path: str, content: str, overwrite: bool = False, tool_call_id: str = "") -> dict:
        target = self._resolve(path)
        self._ensure_writable(target)
        self._validate_lexical_path(target)
        existed = target.exists()
        if existed and not overwrite:
            raise FileExistsError(self._relative(target))
        original = target.read_bytes() if existed else b""
        text_before = original.decode("utf-8", errors="replace") if existed else ""
        final = str(content or "").encode("utf-8")
        text_after = final.decode("utf-8")
        st = target.stat() if existed else None
        added, removed = _line_delta(text_before, text_after)
        change = _PreparedChange(
            target=target,
            relative_path=self._relative(target),
            existed=existed,
            original_bytes=original,
            final_bytes=final,
            old_hash=self._hash_bytes(original) if existed else "",
            new_hash=self._hash_bytes(final),
            operation="updated" if existed else "created",
            mode=stat.S_IMODE(st.st_mode) if st else None,
            mtime_ns=int(st.st_mtime_ns) if st else None,
            lines_added=added,
            lines_removed=removed,
            missing_parent_dirs=self._missing_parent_dirs(target),
        )
        result = self._commit_changes([change], "workspace.write_file", tool_call_id)
        result.update({"path": change.relative_path, "operation": change.operation, "lines_added": added, "lines_removed": removed})
        return result

    def apply_patch(self, edits: list[dict], tool_call_id: str = "") -> dict:
        if not edits:
            raise ValueError("edits must not be empty")
        order: list[Path] = []
        states: dict[Path, tuple[bytes, str, os.stat_result | None]] = {}
        for edit in edits:
            target = self._resolve(edit.get("path", ""))
            self._ensure_writable(target)
            self._validate_lexical_path(target, must_exist=True)
            if not target.exists():
                raise FileNotFoundError(self._relative(target))
            if target not in states:
                original = target.read_bytes()
                try:
                    current_text = original.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise ValueError(f"file is not valid UTF-8: {self._relative(target)}") from exc
                if "\x00" in current_text:
                    raise ValueError(f"file contains NUL bytes: {self._relative(target)}")
                states[target] = (original, current_text, target.stat())
                order.append(target)
            original, current_text, st = states[target]
            old = str(edit.get("old") or "")
            new = str(edit.get("new") or "")
            if old not in current_text:
                raise ValueError(f"old text not found in {self._relative(target)}")
            states[target] = (original, current_text.replace(old, new, 1), st)
        changes: list[_PreparedChange] = []
        for target in order:
            original, final_text, st = states[target]
            final = final_text.encode("utf-8")
            original_text = original.decode("utf-8")
            added, removed = _line_delta(original_text, final_text)
            changes.append(_PreparedChange(
                target=target,
                relative_path=self._relative(target),
                existed=True,
                original_bytes=original,
                final_bytes=final,
                old_hash=self._hash_bytes(original),
                new_hash=self._hash_bytes(final),
                operation="patched",
                mode=stat.S_IMODE(st.st_mode) if st else None,
                mtime_ns=int(st.st_mtime_ns) if st else None,
                lines_added=added,
                lines_removed=removed,
                missing_parent_dirs=[],
            ))
        result = self._commit_changes(changes, "workspace.apply_patch", tool_call_id)
        result["edits_applied"] = len(edits)
        return result

    def diff(self) -> dict:
        checkpoints = self.store.list_workspace_checkpoints(self.session_id)
        latest = checkpoints[-1] if checkpoints else None
        if not latest:
            return {"summary": "No workspace changes recorded.", "files": []}
        files = latest.get("files", [])
        names = ", ".join(item.get("path", "") for item in files)
        return {
            "checkpoint_id": latest["checkpoint_id"],
            "summary": f"{len(files)} file(s) changed: {names}",
            "files": files,
            "diff_stat": latest["diff_stat"],
            "rollback_available": latest.get("rollback_available", False),
            "rollback_status": latest.get("rollback_status", "unavailable"),
        }

    def rollback(self, checkpoint_id: str, tool_call_id: str = "") -> dict:
        claimed = self.store.claim_workspace_rollback(checkpoint_id, self.session_id, tool_call_id)
        checkpoint = claimed["checkpoint"]
        if not claimed.get("should_execute"):
            result = dict(claimed.get("result") or {})
            if result.get("rollback_status") in {"restored", "partial_refused", "blocked", "unavailable"}:
                result["idempotent_replay"] = True
            return result
        try:
            result = self._execute_rollback(checkpoint)
        except WorkspaceDeniedPath as exc:
            if str(exc).startswith("checkpoint belongs"):
                self.store.finish_workspace_rollback(checkpoint_id, self.session_id, tool_call_id, "available", {}, "")
                raise
            result = self._rollback_result(checkpoint, "blocked", [], checkpoint.get("files", []), "rollback blocked by workspace safety policy")
        except Exception as exc:
            result = self._rollback_result(checkpoint, "blocked", [], checkpoint.get("files", []), f"rollback blocked: {type(exc).__name__}")
        return self.store.finish_workspace_rollback(
            checkpoint_id,
            self.session_id,
            tool_call_id,
            result["rollback_status"],
            result,
            "",
        )

    def _execute_rollback(self, checkpoint: dict) -> dict:
        if checkpoint.get("rollback_status") == "unavailable" or int(checkpoint.get("snapshot_version") or 0) < 1:
            return self._rollback_result(checkpoint, "unavailable", [], checkpoint.get("files", []), "checkpoint is not rollbackable")
        if checkpoint.get("session_id") != self.session_id:
            raise WorkspaceDeniedPath("checkpoint belongs to another session")
        if Path(checkpoint.get("root") or "").expanduser().resolve() != self.root:
            raise WorkspaceDeniedPath("checkpoint belongs to another workspace root")
        manifest = self._load_manifest(checkpoint)
        restored: list[dict] = []
        refused: list[dict] = []
        staged: list[tuple[_PreparedChange, bytes | None, Path | None]] = []
        by_path = {item["path"]: item for item in manifest["files"]}
        for public in checkpoint.get("files", []):
            rel = public.get("path") or ""
            entry = by_path.get(rel)
            if not entry:
                raise ValueError("manifest file set mismatch")
            target = self._resolve(rel)
            self._validate_lexical_path(target, must_exist=bool(entry.get("existed")))
            current_hash = self._hash(target) if target.exists() else ""
            if current_hash != public.get("new_hash"):
                refused.append({**public, "rollback_disposition": "refused_diverged"})
                continue
            preimage = None
            if entry.get("existed"):
                blob = self._snapshot_dir(checkpoint) / str(entry.get("preimage_blob") or "")
                self._validate_private_parent(blob.parent)
                if not self._is_private_regular_file(blob):
                    raise ValueError("snapshot blob missing")
                preimage = blob.read_bytes()
                if self._hash_bytes(preimage) != public.get("old_hash"):
                    raise ValueError("snapshot blob hash mismatch")
            staged.append((
                _PreparedChange(
                    target=target,
                    relative_path=rel,
                    existed=bool(entry.get("existed")),
                    original_bytes=target.read_bytes() if target.exists() else b"",
                    final_bytes=preimage or b"",
                    old_hash=public.get("new_hash") or "",
                    new_hash=public.get("old_hash") or "",
                    operation=public.get("operation") or "",
                    mode=entry.get("mode"),
                    mtime_ns=entry.get("mtime_ns"),
                    lines_added=public.get("lines_added", 0),
                    lines_removed=public.get("lines_removed", 0),
                    missing_parent_dirs=[],
                ),
                preimage,
                None,
            ))
        installed: list[_PreparedChange] = []
        try:
            for change, preimage, _ in staged:
                if self._hash(change.target) != change.old_hash:
                    refused.append({**change.public(), "rollback_disposition": "refused_diverged"})
                    continue
                if change.existed:
                    temp = self._write_temp(change.target, preimage or b"", change.mode)
                    if self._hash(change.target) != change.old_hash:
                        temp.unlink(missing_ok=True)
                        refused.append({**change.public(), "rollback_disposition": "refused_diverged"})
                        continue
                    os.replace(temp, change.target)
                    if change.mtime_ns is not None:
                        try:
                            os.utime(change.target, ns=(change.mtime_ns, change.mtime_ns))
                        except OSError:
                            pass
                    _fsync_dir(change.target.parent)
                else:
                    if change.target.exists() and change.target.is_file() and not change.target.is_symlink():
                        change.target.unlink()
                    self._remove_empty_dirs(manifest.get("created_dirs", []))
                installed.append(change)
                restored.append({**change.public("restored"), "rollback_disposition": "restored"})
        except Exception:
            for change in reversed(installed):
                if change.target.exists() and self._hash(change.target) == change.new_hash:
                    temp = self._write_temp(change.target, change.original_bytes, None)
                    os.replace(temp, change.target)
            raise
        if refused:
            return self._rollback_result(checkpoint, "partial_refused", restored, refused, "Some files changed after checkpoint.")
        return self._rollback_result(checkpoint, "restored", restored, refused, "Rollback restored all unchanged files.")

    def _rollback_result(self, checkpoint: dict, status_value: str, restored: list[dict], refused: list[dict], summary: str) -> dict:
        files = restored + refused
        return {
            "checkpoint_id": checkpoint.get("checkpoint_id", ""),
            "summary": summary,
            "files": files,
            "diff_stat": {"files_changed": len(files), "lines_added": 0, "lines_removed": 0},
            "rollback_available": False,
            "rollback_status": status_value,
            "restored_count": len(restored),
            "refused_count": len(refused),
        }

    def _commit_changes(self, changes: list[_PreparedChange], reason: str, tool_call_id: str) -> dict:
        if not changes:
            raise ValueError("no workspace changes prepared")
        checkpoint_id = self.store.new_workspace_checkpoint_id()
        git_head = _git_head(self.root)
        snapshot_dir = self._write_snapshot(checkpoint_id, changes, reason, git_head)
        installed: list[_PreparedChange] = []
        try:
            for change in changes:
                for rel_dir in change.missing_parent_dirs:
                    (self.root / rel_dir).mkdir(exist_ok=True)
                self._validate_lexical_path(change.target)
                if change.existed:
                    if self._hash(change.target) != change.old_hash:
                        raise RuntimeError(f"workspace file changed before write: {change.relative_path}")
                elif change.target.exists():
                    raise RuntimeError(f"workspace file appeared before write: {change.relative_path}")
                change.target.parent.mkdir(parents=True, exist_ok=True)
                temp = self._write_temp(change.target, change.final_bytes, change.mode)
                if change.existed and self._hash(change.target) != change.old_hash:
                    temp.unlink(missing_ok=True)
                    raise RuntimeError(f"workspace file changed before write: {change.relative_path}")
                if not change.existed and change.target.exists():
                    temp.unlink(missing_ok=True)
                    raise RuntimeError(f"workspace file appeared before write: {change.relative_path}")
                os.replace(temp, change.target)
                _fsync_dir(change.target.parent)
                installed.append(change)
            files = [item.public() for item in changes]
            diff_stat = _diff_stat(files)
            checkpoint = self.store.create_workspace_checkpoint(
                self.session_id,
                str(self.root),
                files,
                diff_stat,
                reason,
                tool_call_id,
                checkpoint_id=checkpoint_id,
                git_head=git_head,
                snapshot_version=1,
                rollback_status="available",
            )
        except Exception:
            self._compensate(installed)
            shutil.rmtree(snapshot_dir, ignore_errors=True)
            self._cleanup_empty_snapshot_parents(snapshot_dir)
            raise
        names = ", ".join(item["path"] for item in files)
        return {
            "checkpoint_id": checkpoint["checkpoint_id"],
            "summary": f"{len(files)} file(s) changed: {names}",
            "files": files,
            "diff_stat": diff_stat,
            "rollback_available": True,
            "rollback_status": "available",
        }

    def _write_snapshot(self, checkpoint_id: str, changes: list[_PreparedChange], reason: str, git_head: str) -> Path:
        data_root = self._ensure_private_data_root()
        private_root = self._ensure_private_dir(data_root / "agent-workspace-checkpoints", parent=data_root)
        session_dir = self._ensure_private_dir(private_root / self.session_id, parent=private_root)
        tmp_dir = session_dir / f".{checkpoint_id}.tmp-{uuid4().hex}"
        files_dir = tmp_dir / "files"
        if tmp_dir.exists() or tmp_dir.is_symlink():
            raise WorkspaceDeniedPath("private checkpoint temp path already exists")
        os.mkdir(tmp_dir, 0o700)
        self._validate_private_dir(tmp_dir)
        os.mkdir(files_dir, 0o700)
        self._validate_private_dir(files_dir)
        manifest_files = []
        created_dirs: list[str] = []
        for index, change in enumerate(changes):
            blob_ref = None
            if change.existed:
                blob_ref = f"files/{index:04d}.bin"
                blob_path = tmp_dir / blob_ref
                _write_fsynced(blob_path, change.original_bytes, 0o600)
            created_dirs.extend(change.missing_parent_dirs)
            manifest_files.append({
                "path": change.relative_path,
                "operation": change.operation,
                "existed": change.existed,
                "mode": change.mode,
                "mtime_ns": change.mtime_ns,
                "old_hash": change.old_hash,
                "new_hash": change.new_hash,
                "preimage_blob": blob_ref,
            })
        manifest = {
            "schema_version": 1,
            "session_id": self.session_id,
            "checkpoint_id": checkpoint_id,
            "root": str(self.root),
            "git_head": git_head,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
            "created_dirs": sorted(set(created_dirs), key=lambda value: (value.count("/"), value), reverse=True),
            "files": manifest_files,
        }
        _write_fsynced(tmp_dir / "manifest.json", json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode("utf-8"), 0o600)
        _fsync_dir(files_dir)
        _fsync_dir(tmp_dir)
        final_dir = session_dir / checkpoint_id
        if final_dir.exists() or final_dir.is_symlink():
            raise WorkspaceDeniedPath("private checkpoint path already exists")
        self._validate_private_dir(session_dir)
        os.replace(tmp_dir, final_dir)
        self._validate_private_dir(final_dir)
        _fsync_dir(session_dir)
        return final_dir

    def _snapshot_dir(self, checkpoint: dict) -> Path:
        checkpoint_id = str(checkpoint.get("checkpoint_id") or "")
        if not re.fullmatch(r"wcp-[0-9a-f]{32}", checkpoint_id):
            raise ValueError("invalid checkpoint id")
        return self._private_root() / self.session_id / checkpoint_id

    def _load_manifest(self, checkpoint: dict) -> dict:
        snapshot_dir = self._snapshot_dir(checkpoint)
        self._validate_private_checkpoint_dir(snapshot_dir)
        manifest_path = snapshot_dir / "manifest.json"
        self._validate_private_parent(manifest_path.parent)
        if not self._is_private_regular_file(manifest_path):
            raise ValueError("snapshot manifest missing")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("schema_version") != 1:
            raise ValueError("unsupported snapshot manifest")
        if manifest.get("session_id") != checkpoint.get("session_id") or manifest.get("checkpoint_id") != checkpoint.get("checkpoint_id"):
            raise ValueError("snapshot manifest ownership mismatch")
        if Path(manifest.get("root") or "").expanduser().resolve() != self.root:
            raise ValueError("snapshot manifest root mismatch")
        public_files = checkpoint.get("files") or []
        manifest_files = manifest.get("files") or []
        if [item.get("path") for item in manifest_files] != [item.get("path") for item in public_files]:
            raise ValueError("snapshot manifest files mismatch")
        for manifest_file, public in zip(manifest_files, public_files):
            for key in ("operation", "old_hash", "new_hash"):
                if manifest_file.get(key) != public.get(key):
                    raise ValueError("snapshot manifest public hash mismatch")
        return manifest

    def _write_temp(self, target: Path, data: bytes, mode: int | None) -> Path:
        temp = target.parent / f".{target.name}.tmp-{uuid4().hex}"
        _write_fsynced(temp, data, mode or 0o600)
        return temp

    def _missing_parent_dirs(self, target: Path) -> list[str]:
        missing = []
        cursor = target.parent
        while cursor != self.root and not cursor.exists():
            missing.append(cursor.relative_to(self.root).as_posix())
            cursor = cursor.parent
        return list(reversed(missing))

    def _remove_empty_dirs(self, dirs: list[str]) -> None:
        for rel in dirs:
            try:
                (self.root / rel).rmdir()
            except OSError:
                pass

    def _cleanup_empty_snapshot_parents(self, snapshot_dir: Path) -> None:
        for path in [snapshot_dir.parent, snapshot_dir.parent.parent, snapshot_dir.parent.parent.parent]:
            try:
                if path == self.data_root:
                    break
                path.rmdir()
            except OSError:
                pass

    def _ensure_private_dir(self, path: Path, parent: Path | None = None) -> Path:
        if parent is not None:
            self._validate_private_dir(parent)
        if path.exists() or path.is_symlink():
            self._validate_private_dir(path)
            return path
        if parent is None:
            self._validate_private_parent(path.parent)
        os.mkdir(path, 0o700)
        self._validate_private_dir(path)
        return path

    def _ensure_private_data_root(self) -> Path:
        if self.data_root.exists() or self.data_root.is_symlink():
            self._validate_private_dir(self.data_root)
            return self.data_root
        self._validate_private_parent(self.data_root.parent)
        os.mkdir(self.data_root, 0o700)
        self._validate_private_dir(self.data_root)
        return self.data_root

    def _validate_private_checkpoint_dir(self, checkpoint_dir: Path) -> None:
        self._validate_private_dir(self.data_root)
        private_root = self._private_root()
        self._validate_private_dir(private_root)
        session_dir = private_root / self.session_id
        self._validate_private_dir(session_dir)
        self._validate_private_dir(checkpoint_dir)

    def _validate_private_parent(self, path: Path) -> None:
        if path.exists() or path.is_symlink():
            self._validate_private_dir(path)

    def _validate_private_dir(self, path: Path) -> None:
        try:
            st = path.lstat()
        except FileNotFoundError as exc:
            raise WorkspaceDeniedPath("private checkpoint directory missing") from exc
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise WorkspaceDeniedPath("private checkpoint directory is not a real directory")

    def _is_private_regular_file(self, path: Path) -> bool:
        try:
            st = path.lstat()
        except FileNotFoundError:
            return False
        return stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode)

    def _compensate(self, installed: list[_PreparedChange]) -> None:
        created_dirs: list[str] = []
        for change in reversed(installed):
            try:
                if change.existed:
                    if change.target.exists() and self._hash(change.target) == change.new_hash:
                        temp = self._write_temp(change.target, change.original_bytes, change.mode)
                        os.replace(temp, change.target)
                        _fsync_dir(change.target.parent)
                else:
                    if change.target.exists() and self._hash(change.target) == change.new_hash:
                        change.target.unlink()
                    created_dirs.extend(change.missing_parent_dirs)
            except Exception:
                continue
        self._remove_empty_dirs(sorted(set(created_dirs), key=lambda value: (value.count("/"), value), reverse=True))


def _line_delta(old: str, new: str) -> tuple[int, int]:
    diff = list(difflib.ndiff(old.splitlines(), new.splitlines()))
    added = sum(1 for line in diff if line.startswith("+ "))
    removed = sum(1 for line in diff if line.startswith("- "))
    return added, removed


def _diff_stat(files: list[dict]) -> dict:
    return {
        "files_changed": len(files),
        "lines_added": sum(int(item.get("lines_added") or 0) for item in files),
        "lines_removed": sum(int(item.get("lines_removed") or 0) for item in files),
    }


def _write_fsynced(path: Path, data: bytes, mode: int) -> None:
    with open(path, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.chmod(path, mode)
    except OSError:
        pass


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _git_head(root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--verify", "HEAD"],
            check=False,
            text=True,
            capture_output=True,
            timeout=2,
        )
        if result.returncode == 0:
            return result.stdout.strip()[:80]
    except Exception:
        pass
    return ""
