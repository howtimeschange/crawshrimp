from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path

from core.agent.trust import is_denied_path


class WorkspaceDeniedPath(PermissionError):
    pass


class WorkspaceService:
    def __init__(self, store, session_id: str, workspace_root: str | Path):
        self.store = store
        self.session_id = str(session_id)
        self.root = Path(workspace_root).expanduser().resolve()
        self.profile = store.get_trust_profile(session_id)

    def _resolve(self, path: str | Path) -> Path:
        raw = Path(str(path or "."))
        target = raw if raw.is_absolute() else self.root / raw
        resolved = target.expanduser().resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise WorkspaceDeniedPath("path escapes workspace root") from exc
        if is_denied_path(resolved, self.profile):
            raise WorkspaceDeniedPath("path is denied by trust profile")
        return resolved

    def _relative(self, path: Path) -> str:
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

    def _hash(self, path: Path) -> str:
        if not path.exists():
            return ""
        return hashlib.sha256(path.read_bytes()).hexdigest()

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
            if is_denied_path(file_path, self.profile):
                continue
            text = file_path.read_text(encoding="utf-8", errors="ignore")
            for index, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    matches.append({"path": self._relative(file_path), "line": index, "text": line[:500]})
                    if len(matches) >= max(1, int(limit or 100)):
                        break
        return {"matches": matches, "truncated": len(matches) >= max(1, int(limit or 100))}

    def _record_checkpoint(self, files: list[dict], reason: str, tool_call_id: str = "") -> dict:
        diff_stat = {
            "files_changed": len(files),
            "lines_added": sum(int(item.get("lines_added") or 0) for item in files),
            "lines_removed": sum(int(item.get("lines_removed") or 0) for item in files),
        }
        return self.store.create_workspace_checkpoint(self.session_id, str(self.root), files, diff_stat, reason, tool_call_id)

    def write_file(self, path: str, content: str, overwrite: bool = False, tool_call_id: str = "") -> dict:
        target = self._resolve(path)
        self._ensure_writable(target)
        existed = target.exists()
        if existed and not overwrite:
            raise FileExistsError(self._relative(target))
        old_text = target.read_text(encoding="utf-8", errors="replace") if existed else ""
        target.parent.mkdir(parents=True, exist_ok=True)
        old_hash = self._hash(target)
        target.write_text(str(content or ""), encoding="utf-8")
        new_text = target.read_text(encoding="utf-8", errors="replace")
        new_hash = self._hash(target)
        lines_added, lines_removed = _line_delta(old_text, new_text)
        rel = self._relative(target)
        self._record_checkpoint([{
            "path": rel,
            "operation": "updated" if existed else "created",
            "old_hash": old_hash,
            "new_hash": new_hash,
            "lines_added": lines_added,
            "lines_removed": lines_removed,
        }], "workspace.write_file", tool_call_id)
        return {"path": rel, "operation": "updated" if existed else "created", "lines_added": lines_added, "lines_removed": lines_removed}

    def apply_patch(self, edits: list[dict], tool_call_id: str = "") -> dict:
        changed = []
        for edit in edits:
            target = self._resolve(edit.get("path", ""))
            self._ensure_writable(target)
            old = str(edit.get("old") or "")
            new = str(edit.get("new") or "")
            current = target.read_text(encoding="utf-8", errors="replace")
            if old not in current:
                raise ValueError(f"old text not found in {self._relative(target)}")
            old_hash = self._hash(target)
            updated = current.replace(old, new, 1)
            target.write_text(updated, encoding="utf-8")
            new_hash = self._hash(target)
            added, removed = _line_delta(current, updated)
            changed.append({
                "path": self._relative(target),
                "operation": "patched",
                "old_hash": old_hash,
                "new_hash": new_hash,
                "lines_added": added,
                "lines_removed": removed,
            })
        checkpoint = self._record_checkpoint(changed, "workspace.apply_patch", tool_call_id)
        return {"edits_applied": len(changed), "checkpoint_id": checkpoint["checkpoint_id"], "files": changed}

    def diff(self) -> dict:
        checkpoints = self.store.list_workspace_checkpoints(self.session_id)
        latest = checkpoints[-1] if checkpoints else None
        if not latest:
            return {"summary": "No workspace changes recorded.", "files": []}
        files = latest.get("files", [])
        names = ", ".join(item.get("path", "") for item in files)
        return {"checkpoint_id": latest["checkpoint_id"], "summary": f"{len(files)} file(s) changed: {names}", "files": files, "diff_stat": latest["diff_stat"]}


def _line_delta(old: str, new: str) -> tuple[int, int]:
    diff = list(difflib.ndiff(old.splitlines(), new.splitlines()))
    added = sum(1 for line in diff if line.startswith("+ "))
    removed = sum(1 for line in diff if line.startswith("- "))
    return added, removed
