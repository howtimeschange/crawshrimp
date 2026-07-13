from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from datetime import datetime, timedelta, timezone


MAX_ATTACHMENT_COUNT = 10
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
STAGED_ATTACHMENT_TTL_SECONDS = 24 * 60 * 60
STAGED_ATTACHMENT_GC_LIMIT = 100
TEXT_PREVIEW_LIMIT = 1024 * 1024
IMAGE_PREVIEW_MAX_BYTES = 1024 * 1024
PDF_MAX_PAGES = 8
PDF_MAX_CHARS = 20000
PDF_MAX_SECONDS = 2.0
PDF_WORKER_TIMEOUT_SECONDS = PDF_MAX_SECONDS + 1.0
PDF_WORKER_MAX_STDOUT_BYTES = 1024 * 1024
PYMUPDF_SWIG_WARNING_MARKERS = (
    "builtin type SwigPyPacked has no __module__ attribute",
    "builtin type SwigPyObject has no __module__ attribute",
    "builtin type SwigPyIterator has no __module__ attribute",
    "builtin type swigvarlink has no __module__ attribute",
)
XLSX_MAX_ZIP_ENTRIES = 200
XLSX_MAX_UNCOMPRESSED_BYTES = 10 * 1024 * 1024
XLSX_MAX_SHEETS = 4
XLSX_MAX_ROWS_PER_SHEET = 50
XLSX_MAX_CELLS = 1000
XLSX_MAX_CHARS = 20000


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
    item = {
        "attachment_id": record["attachment_id"],
        "session_id": record["session_id"],
        "sanitized_name": record["sanitized_name"],
        "media_type": record["media_type"],
        "size": int(record["size"]),
        "sha256": record["sha256"],
        "state": record["state"],
    }
    preview = _safe_image_preview(record)
    if preview:
        item["preview"] = preview
    return item


def _safe_image_preview(record: dict) -> dict | None:
    media_type = str(record.get("media_type") or "")
    if not media_type.startswith("image/"):
        return None
    size = int(record.get("size") or 0)
    if size > IMAGE_PREVIEW_MAX_BYTES:
        return {"mime": media_type, "truncated": True}
    return {"mime": media_type, "max_bytes": IMAGE_PREVIEW_MAX_BYTES}


@dataclass
class _ValidatedSource:
    source: Path
    fd: int
    size: int
    st_dev: int
    st_ino: int
    suffix: str
    media_type: str
    sanitized_name: str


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
        validated: list[_ValidatedSource] = []
        created_ids: list[str] = []
        created_files: list[Path] = []
        try:
            validated = [self._validate_source(Path(path).expanduser()) for path in safe_paths]
            result = []
            for item in validated:
                public, destination = self._copy_validated(session_id, item)
                created_ids.append(public["attachment_id"])
                created_files.append(destination)
                result.append(public)
            return result
        except Exception:
            for path in created_files:
                try:
                    if path.is_file():
                        path.unlink()
                    self._rmdir_empty_contained(path.parent)
                except Exception:
                    pass
            if created_ids and hasattr(self.store, "delete_attachments_for_rollback"):
                self.store.delete_attachments_for_rollback(created_ids)
            raise
        finally:
            for item in validated:
                try:
                    os.close(item.fd)
                except OSError:
                    pass

    def stage_paths_structured(self, session_id: str, paths: list[str | Path]) -> dict:
        safe_paths = list(paths or [])
        self.store.get_session(session_id)
        attachments: list[dict] = []
        errors: list[dict] = []
        for index, raw_path in enumerate(safe_paths):
            source = Path(raw_path).expanduser()
            if index >= MAX_ATTACHMENT_COUNT:
                errors.append(self._attachment_error(source, "too_many_attachments", f"最多 10 个附件，{source.name or '附件'} 未添加"))
                continue
            validated = None
            created_id = ""
            created_path = None
            try:
                validated = self._validate_source(source)
                public, destination = self._copy_validated(session_id, validated)
                created_id = public["attachment_id"]
                created_path = destination
                attachments.append(public)
            except Exception as exc:
                if created_path:
                    try:
                        if created_path.is_file():
                            created_path.unlink()
                        self._rmdir_empty_contained(created_path.parent)
                    except Exception:
                        pass
                if created_id and hasattr(self.store, "delete_attachments_for_rollback"):
                    self.store.delete_attachments_for_rollback([created_id])
                errors.append(self._attachment_error(source, self._error_code(exc), str(exc)))
            finally:
                if validated is not None:
                    try:
                        os.close(validated.fd)
                    except OSError:
                        pass
        return {"attachments": attachments, "errors": errors}

    def attach_preview_bytes(self, attachment: dict) -> dict:
        media_type = str(attachment.get("media_type") or "")
        if not media_type.startswith("image/"):
            return attachment
        record = self.store.get_attachment(attachment["attachment_id"])
        path = self._resolve_relative(record["relative_path"])
        if not path.is_file() or int(record.get("size") or 0) > IMAGE_PREVIEW_MAX_BYTES:
            return attachment
        return {
            **attachment,
            "preview": {
                "mime": media_type,
                "bytes": base64.b64encode(path.read_bytes()).decode("ascii"),
            },
        }

    def _attachment_error(self, source: Path, code: str, message: str) -> dict:
        return {
            "name": sanitize_basename(source.name or "attachment"),
            "code": code,
            "message": str(message or "attachment rejected"),
        }

    def _error_code(self, exc: Exception) -> str:
        message = str(exc)
        if "regular file" in message:
            return "not_regular_file"
        if "20MiB" in message or "20 MB" in message:
            return "too_large"
        if "type is not allowed" in message:
            return "unsupported_type"
        if "does not exist" in message:
            return "not_found"
        if "symlink" in message:
            return "symlink_not_allowed"
        if "content does not match" in message or "content changed" in message:
            return "content_mismatch"
        return "attachment_rejected"

    def _validate_source(self, source: Path) -> _ValidatedSource:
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
            return _ValidatedSource(
                source=source,
                fd=fd,
                size=int(opened.st_size),
                st_dev=int(opened.st_dev),
                st_ino=int(opened.st_ino),
                suffix=suffix,
                media_type=media_type,
                sanitized_name=sanitize_basename(source.name),
            )
        except Exception:
            os.close(fd)
            raise

    def _copy_validated(self, session_id: str, item: _ValidatedSource) -> tuple[dict, Path]:
        attachment_id = self.store.new_attachment_id()
        extension = ".jpg" if item.suffix == ".jpeg" else item.suffix
        relative_path = f"{session_id}/{attachment_id}{extension}"
        destination = self._resolve_relative(relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        tmp_path = None
        actual_bytes = 0
        actual_head = bytearray()
        try:
            with NamedTemporaryFile("wb", delete=False, dir=str(destination.parent), prefix=f".{attachment_id}.") as tmp:
                tmp_path = Path(tmp.name)
                os.lseek(item.fd, 0, os.SEEK_SET)
                while True:
                    chunk = os.read(item.fd, 1024 * 1024)
                    if not chunk:
                        break
                    next_size = actual_bytes + len(chunk)
                    if next_size > MAX_ATTACHMENT_BYTES:
                        raise AttachmentValidationError("attachment exceeds 20MiB while staging")
                    digest.update(chunk)
                    if len(actual_head) < 4096:
                        actual_head.extend(chunk[:4096 - len(actual_head)])
                    tmp.write(chunk)
                    actual_bytes = next_size
                tmp.flush()
                os.fsync(tmp.fileno())
            actual_media_type = _detect_media_type(item.suffix, bytes(actual_head))
            if actual_media_type != ALLOWED_EXTENSIONS[item.suffix]:
                raise AttachmentValidationError("attachment content changed while staging")
            post_source = os.fstat(item.fd)
            if int(post_source.st_dev) != item.st_dev or int(post_source.st_ino) != item.st_ino:
                raise AttachmentValidationError("attachment changed identity while staging")
            if int(post_source.st_size) > MAX_ATTACHMENT_BYTES:
                raise AttachmentValidationError("attachment exceeds 20MiB while staging")
            os.replace(tmp_path, destination)
            dest_stat = destination.stat()
            if int(dest_stat.st_size) != actual_bytes:
                raise AttachmentValidationError("staged attachment size mismatch")
            record = self.store.create_attachment(
                attachment_id=attachment_id,
                session_id=session_id,
                sanitized_name=item.sanitized_name,
                media_type=actual_media_type,
                size=actual_bytes,
                sha256=digest.hexdigest(),
                relative_path=relative_path,
            )
            return _public_attachment(record), destination
        except Exception:
            if tmp_path and tmp_path.is_file():
                tmp_path.unlink()
            if destination.is_file():
                destination.unlink()
            self._rmdir_empty_contained(destination.parent)
            raise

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

    def delete_staged_attachment(self, session_id: str, attachment_id: str) -> dict:
        try:
            record = self.store.claim_staged_attachment_delete(session_id, attachment_id)
        except (PermissionError, ValueError) as exc:
            raise AttachmentValidationError(str(exc)) from exc
        if record.get("state") == "staged" or (record.get("state") == "deleted" and not record.get("turn_id")):
            self._delete_record_file(record)
        return _public_attachment(self.store.get_attachment(attachment_id))

    def cleanup_old_staged_attachments(
        self,
        ttl_seconds: int = STAGED_ATTACHMENT_TTL_SECONDS,
        limit: int = STAGED_ATTACHMENT_GC_LIMIT,
    ) -> dict:
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max(0, int(ttl_seconds)))).isoformat()
        candidates = self.store.list_old_staged_attachments(cutoff, limit=max(0, int(limit)))
        removed = []
        for record in candidates:
            try:
                claimed = self.store.claim_staged_attachment_delete(record["session_id"], record["attachment_id"])
            except (KeyError, PermissionError, ValueError):
                continue
            if claimed.get("state") != "staged":
                continue
            self._delete_record_file(claimed)
            removed.append(claimed["attachment_id"])
        return {"removed": removed}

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
            return TEXT_PREVIEW_LIMIT
        if media.startswith("image/"):
            return min(int(record.get("size") or 0), IMAGE_PREVIEW_MAX_BYTES)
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
            image_limit = max(0, min(int(max_bytes or 0), IMAGE_PREVIEW_MAX_BYTES, int(record.get("size") or 0)))
            raw = path.read_bytes()[:image_limit]
            return {
                "kind": "binary",
                "encoding": "base64",
                "data": base64.b64encode(raw).decode("ascii"),
                "truncated": int(record.get("size") or 0) > len(raw),
            }
        if media_type == "application/pdf":
            return self._extract_pdf_text(path, max_bytes=max_bytes)
        if media_type.endswith("spreadsheetml.sheet"):
            return self._extract_xlsx_preview(path, max_bytes=max_bytes)
        return {"kind": "metadata_only", "reason": "unsupported_extraction"}

    def _extract_pdf_text(self, path: Path, max_bytes: int) -> dict:
        try:
            return self._run_pdf_extract_worker(path, max_bytes=max_bytes)
        except Exception:
            return self._pdf_extract_error()

    def _run_pdf_extract_worker(self, path: Path, max_bytes: int) -> dict:
        worker_path = Path(__file__).with_name("pdf_extract_worker.py").resolve(strict=True)
        pdf_path = path.resolve(strict=True)
        result = subprocess.run(
            [
                sys.executable,
                str(worker_path),
                str(pdf_path),
                str(max(0, min(int(max_bytes or 0), PDF_MAX_CHARS))),
                str(PDF_MAX_PAGES),
                str(PDF_MAX_CHARS),
                str(PDF_MAX_SECONDS),
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=PDF_WORKER_TIMEOUT_SECONDS,
            check=False,
        )
        stdout = result.stdout or ""
        stderr = result.stderr or ""
        if len(stdout.encode("utf-8", errors="replace")) > PDF_WORKER_MAX_STDOUT_BYTES:
            return self._pdf_extract_error()
        if self._unknown_pdf_worker_stderr(stderr):
            return self._pdf_extract_error()
        if result.returncode != 0:
            return self._pdf_extract_error()
        try:
            payload = json.loads(stdout)
        except (TypeError, json.JSONDecodeError):
            return self._pdf_extract_error()
        return self._normalize_pdf_worker_payload(payload)

    def _unknown_pdf_worker_stderr(self, stderr: str) -> bool:
        for line in str(stderr or "").splitlines():
            if not line.strip():
                continue
            if any(marker in line for marker in PYMUPDF_SWIG_WARNING_MARKERS):
                continue
            return True
        return False

    def _normalize_pdf_worker_payload(self, payload) -> dict:
        if not isinstance(payload, dict):
            return self._pdf_extract_error()
        if payload.get("kind") != "pdf_text":
            return self._pdf_extract_error()
        text = payload.get("text")
        page_count = payload.get("page_count")
        truncated = payload.get("truncated")
        if not isinstance(text, str) or not isinstance(page_count, int) or not isinstance(truncated, bool):
            return self._pdf_extract_error()
        return {
            "kind": "pdf_text",
            "text": text[:PDF_MAX_CHARS],
            "page_count": max(0, page_count),
            "truncated": bool(truncated or len(text) > PDF_MAX_CHARS),
        }

    def _pdf_extract_error(self) -> dict:
        return {"kind": "pdf_text", "text": "", "page_count": 0, "truncated": True, "error": "pdf extraction failed"}

    def _extract_xlsx_preview(self, path: Path, max_bytes: int) -> dict:
        zip_check = self._check_xlsx_zip_limits(path)
        if zip_check:
            return zip_check
        try:
            from openpyxl import load_workbook
            wb = load_workbook(filename=str(path), read_only=True, data_only=True, keep_links=False)
            sheets = []
            total_cells = 0
            total_chars = 0
            truncated = False
            char_limit = max(0, min(int(max_bytes or 0), XLSX_MAX_CHARS))
            try:
                for ws in wb.worksheets[:XLSX_MAX_SHEETS]:
                    rows = []
                    for row_index, row in enumerate(ws.iter_rows(values_only=True), start=1):
                        if row_index > XLSX_MAX_ROWS_PER_SHEET or total_cells >= XLSX_MAX_CELLS or total_chars >= char_limit:
                            truncated = True
                            break
                        values = []
                        for value in row:
                            if total_cells >= XLSX_MAX_CELLS:
                                truncated = True
                                break
                            safe_value = self._safe_cell_value(value)
                            total_cells += 1
                            total_chars += len(str(safe_value or ""))
                            values.append(safe_value)
                            if total_chars >= char_limit:
                                truncated = True
                                break
                        rows.append(values)
                        if truncated:
                            break
                    sheets.append({"name": str(ws.title or ""), "rows": rows})
                    if truncated:
                        break
                if len(wb.worksheets) > XLSX_MAX_SHEETS:
                    truncated = True
            finally:
                wb.close()
            return {"kind": "spreadsheet_preview", "sheets": sheets, "truncated": truncated}
        except Exception as exc:
            return {"kind": "spreadsheet_preview", "sheets": [], "truncated": True, "error": str(exc)}

    def _check_xlsx_zip_limits(self, path: Path) -> dict | None:
        try:
            with zipfile.ZipFile(path) as archive:
                infos = archive.infolist()
                total = sum(int(info.file_size or 0) for info in infos)
                if len(infos) > XLSX_MAX_ZIP_ENTRIES or total > XLSX_MAX_UNCOMPRESSED_BYTES:
                    return {
                        "kind": "spreadsheet_preview",
                        "sheets": [],
                        "truncated": True,
                        "reason": "xlsx zip limits exceeded",
                    }
        except zipfile.BadZipFile:
            return {"kind": "spreadsheet_preview", "sheets": [], "truncated": True, "reason": "invalid xlsx zip"}
        return None

    def _safe_cell_value(self, value):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return str(value)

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
            self._rmdir_empty_contained(path.parent)
        except Exception:
            pass

    def _rmdir_empty_contained(self, directory: Path) -> None:
        root = self.staging_root.resolve()
        current = directory.resolve(strict=False)
        while current != root and root in current.parents:
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent
