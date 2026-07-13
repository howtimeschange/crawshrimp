from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile


MAX_ATTACHMENT_COUNT = 10
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
TEXT_PREVIEW_LIMIT = 1024 * 1024


class AttachmentValidationError(ValueError):
    pass


ALLOWED_EXTENSIONS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def sanitize_basename(name: str) -> str:
    raw = Path(str(name or "attachment")).name
    stem = Path(raw).stem
    suffix = Path(raw).suffix.lower()
    safe_stem = re.sub(r"[^A-Za-z0-9._~-]+", "-", stem).strip(".-")
    safe_stem = re.sub(r"-{2,}", "-", safe_stem)[:96] or "attachment"
    if suffix not in ALLOWED_EXTENSIONS:
        suffix = ""
    return f"{safe_stem}{suffix}"


def _read_head(fd: int, size: int = 4096) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    data = os.read(fd, size)
    os.lseek(fd, 0, os.SEEK_SET)
    return data


def _looks_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _detect_media_type(suffix: str, head: bytes) -> str:
    suffix = suffix.lower()
    if suffix == ".png" and head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if suffix in {".jpg", ".jpeg"} and head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if suffix == ".webp" and len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if suffix == ".pdf" and head.startswith(b"%PDF-"):
        return "application/pdf"
    if suffix == ".xlsx" and head.startswith(b"PK\x03\x04"):
        return ALLOWED_EXTENSIONS[suffix]
    if suffix in {".txt", ".md", ".csv"} and _looks_text(head):
        return ALLOWED_EXTENSIONS[suffix]
    return ""


def _public_attachment(record: dict) -> dict:
    return {
        "attachment_id": record["attachment_id"],
        "session_id": record["session_id"],
        "sanitized_name": record["sanitized_name"],
        "media_type": record["media_type"],
        "size": int(record["size"]),
        "sha256": record["sha256"],
        "state": record["state"],
    }


class AttachmentService:
    def __init__(self, store, data_root: str | Path):
        self.store = store
        self.data_root = Path(data_root)
        self.staging_root = self.data_root / "agent-attachments"
        self.staging_root.mkdir(parents=True, exist_ok=True)

    def stage_paths(self, session_id: str, paths: list[str | Path]) -> list[dict]:
        safe_paths = list(paths or [])
        if not safe_paths:
            return []
        if len(safe_paths) > MAX_ATTACHMENT_COUNT:
            raise AttachmentValidationError("at most 10 attachments are allowed")
        self.store.get_session(session_id)
        return [self._stage_one(session_id, Path(path).expanduser()) for path in safe_paths]

    def _stage_one(self, session_id: str, source: Path) -> dict:
        try:
            lst = source.lstat()
        except FileNotFoundError as exc:
            raise AttachmentValidationError("attachment file does not exist") from exc
        if stat.S_ISLNK(lst.st_mode):
            raise AttachmentValidationError("symlink attachments are not allowed")
        if not stat.S_ISREG(lst.st_mode):
            raise AttachmentValidationError("attachment must be a regular file")
        if int(lst.st_size) > MAX_ATTACHMENT_BYTES:
            raise AttachmentValidationError("attachment exceeds 20MiB")
        suffix = source.suffix.lower()
        if suffix not in ALLOWED_EXTENSIONS:
            raise AttachmentValidationError("attachment type is not allowed")
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(str(source), flags)
        except OSError as exc:
            raise AttachmentValidationError("attachment cannot be opened safely") from exc
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode):
                raise AttachmentValidationError("attachment must be a regular file")
            if int(opened.st_size) != int(lst.st_size) or int(opened.st_size) > MAX_ATTACHMENT_BYTES:
                raise AttachmentValidationError("attachment changed while staging")
            head = _read_head(fd)
            media_type = _detect_media_type(suffix, head)
            if media_type != ALLOWED_EXTENSIONS[suffix]:
                raise AttachmentValidationError("attachment content does not match its extension")
            attachment_id = self.store.new_attachment_id()
            extension = ".jpg" if suffix == ".jpeg" else suffix
            relative_path = f"{session_id}/{attachment_id}{extension}"
            destination = self._resolve_relative(relative_path)
            destination.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with NamedTemporaryFile("wb", delete=False, dir=str(destination.parent), prefix=f".{attachment_id}.") as tmp:
                tmp_path = Path(tmp.name)
                os.lseek(fd, 0, os.SEEK_SET)
                while True:
                    chunk = os.read(fd, 1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                    tmp.write(chunk)
            os.replace(tmp_path, destination)
            record = self.store.create_attachment(
                attachment_id=attachment_id,
                session_id=session_id,
                sanitized_name=sanitize_basename(source.name),
                media_type=media_type,
                size=int(opened.st_size),
                sha256=digest.hexdigest(),
                relative_path=relative_path,
            )
            return _public_attachment(record)
        finally:
            os.close(fd)

    def _resolve_relative(self, relative_path: str) -> Path:
        rel = Path(str(relative_path or ""))
        if rel.is_absolute() or ".." in rel.parts:
            raise AttachmentValidationError("invalid staged attachment path")
        root = self.staging_root.resolve()
        target = (root / rel).resolve(strict=False)
        if root != target and root not in target.parents:
            raise AttachmentValidationError("staged attachment path escapes root")
        return target

    def get_attachment(self, attachment_id: str) -> dict:
        return self.store.get_attachment(attachment_id)

    def list_session_attachments(self, session_id: str) -> list[dict]:
        return [_public_attachment(item) for item in self.store.list_session_attachments(session_id)]

    def bind_turn_attachments(
        self,
        session_id: str,
        turn_id: str,
        attachment_ids: list[str],
        worker_token_ref: str = "",
        allow_reuse: bool = False,
    ) -> list[dict]:
        try:
            refs = self.store.bind_turn_attachments(session_id, turn_id, attachment_ids, allow_reuse=allow_reuse)
        except (PermissionError, ValueError) as exc:
            raise AttachmentValidationError(str(exc)) from exc
        return [self._worker_ref(item, worker_token_ref=worker_token_ref) for item in refs]

    def validate_for_new_turn(self, session_id: str, attachment_ids: list[str]) -> None:
        try:
            self.store.validate_staged_attachments_for_session(session_id, attachment_ids)
        except (PermissionError, ValueError) as exc:
            raise AttachmentValidationError(str(exc)) from exc

    def list_turn_refs(self, turn_id: str, worker_token_ref: str = "") -> list[dict]:
        return [self._worker_ref(item, worker_token_ref=worker_token_ref) for item in self.store.list_turn_attachments(turn_id)]

    def _worker_ref(self, record: dict, worker_token_ref: str = "") -> dict:
        attachment_id = record["attachment_id"]
        turn_id = record.get("turn_id") or ""
        return {
            "attachment_id": attachment_id,
            "session_id": record["session_id"],
            "turn_id": turn_id,
            "sanitized_name": record["sanitized_name"],
            "media_type": record["media_type"],
            "size": int(record["size"]),
            "sha256": record["sha256"],
            "state": record["state"],
            "read": {
                "endpoint": f"/agent/worker/turns/{turn_id}/attachments/{attachment_id}/inspect",
                "max_bytes": self._max_read_bytes(record),
                "token_ref": str(worker_token_ref or "turn_worker_token"),
            },
        }

    def _max_read_bytes(self, record: dict) -> int:
        media = str(record.get("media_type") or "")
        if media.startswith("text/"):
            return min(int(record.get("size") or 0), TEXT_PREVIEW_LIMIT)
        if media in {"application/pdf", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}:
            return 0
        return min(int(record.get("size") or 0), MAX_ATTACHMENT_BYTES)

    def inspect_for_worker(self, attachment_id: str, turn_id: str, token: str, max_bytes: int = TEXT_PREVIEW_LIMIT) -> dict:
        self.store.validate_worker_token(token, turn_id)
        record = self.store.get_attachment_for_turn(attachment_id, turn_id)
        path = self._resolve_relative(record["relative_path"])
        if not path.is_file():
            raise FileNotFoundError(attachment_id)
        content = self._extract_content(record, path, max_bytes=max_bytes)
        return {
            **self._worker_ref(record),
            "content": content,
        }

    def _extract_content(self, record: dict, path: Path, max_bytes: int) -> dict:
        media_type = str(record.get("media_type") or "")
        limit = max(0, min(int(max_bytes or 0), TEXT_PREVIEW_LIMIT))
        if media_type.startswith("text/"):
            raw = path.read_bytes()[:limit]
            return {
                "kind": "text",
                "text": raw.decode("utf-8", errors="replace"),
                "truncated": int(record.get("size") or 0) > len(raw),
            }
        if media_type.startswith("image/"):
            return {
                "kind": "binary",
                "encoding": "base64",
                "data": base64.b64encode(path.read_bytes()[:MAX_ATTACHMENT_BYTES]).decode("ascii"),
                "truncated": False,
            }
        if media_type == "application/pdf":
            return {"kind": "metadata_only", "reason": "pdf_text_extraction_not_implemented"}
        if media_type.endswith("spreadsheetml.sheet"):
            return {"kind": "metadata_only", "reason": "xlsx_extraction_not_implemented"}
        return {"kind": "metadata_only", "reason": "unsupported_extraction"}

    def cleanup_session_staging(self, session_id: str, keep_turn_ids: list[str] | None = None) -> dict:
        removed = []
        keep = {str(item) for item in (keep_turn_ids or [])}
        for record in self.store.list_session_attachments(session_id):
            if record.get("turn_id") and record.get("turn_id") in keep:
                continue
            if record.get("state") == "deleted":
                continue
            self._delete_record_file(record)
            self.store.mark_attachment_deleted(record["attachment_id"])
            removed.append(record["attachment_id"])
        return {"removed": removed}

    def cleanup_terminal_turn(self, turn_id: str) -> dict:
        removed = []
        for record in self.store.list_turn_attachments(turn_id):
            if record.get("state") == "deleted":
                continue
            self._delete_record_file(record)
            self.store.mark_attachment_deleted(record["attachment_id"])
            removed.append(record["attachment_id"])
        return {"removed": removed}

    def _delete_record_file(self, record: dict) -> None:
        try:
            path = self._resolve_relative(record["relative_path"])
            if path.is_file():
                path.unlink()
            try:
                shutil.rmtree(path.parent, ignore_errors=True)
            except Exception:
                pass
        except Exception:
            pass
