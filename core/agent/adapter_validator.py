from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from core import adapter_loader


FORBIDDEN_JS_PATTERNS = (
    ("require", re.compile(r"\brequire\b")),
    ("process", re.compile(r"\bprocess\b")),
    ("import", re.compile(r"\bimport\b")),
    ("node-module", re.compile(r"node\s*:")),
    ("child_process", re.compile(r"child_process")),
    ("node-fs", re.compile(r"(^|[^a-zA-Z0-9_$])fs([^a-zA-Z0-9_$]|$)")),
    ("eval", re.compile(r"\beval\s*\(")),
    ("Function", re.compile(r"\bFunction\s*\(")),
    ("exec", re.compile(r"\bexec(?:Sync)?\s*\(")),
    ("spawn", re.compile(r"\bspawn(?:Sync)?\s*\(")),
)


@dataclass(frozen=True)
class ValidationReport:
    root: Path
    valid: bool
    errors: list[str]
    content_hash: str
    files: list[str]

    def as_dict(self) -> dict:
        return {
            "valid": self.valid,
            "errors": list(self.errors),
            "content_hash": self.content_hash,
            "files": list(self.files),
        }


def list_adapter_files(root: Path) -> list[Path]:
    base = Path(root).resolve()
    files: list[Path] = []
    for path in sorted(base.rglob("*"), key=lambda item: item.relative_to(base).as_posix()):
        if path.is_symlink():
            raise ValueError(f"adapter artifact contains symlink: {path.relative_to(base).as_posix()}")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError(f"adapter artifact contains non-regular file: {path.relative_to(base).as_posix()}")
        try:
            if path.stat().st_nlink > 1:
                raise ValueError(f"adapter artifact contains hardlink: {path.relative_to(base).as_posix()}")
        except AttributeError:
            pass
        files.append(path)
    return files


def hash_tree(root: Path) -> tuple[str, list[str]]:
    base = Path(root).resolve()
    digest = hashlib.sha256()
    relative_files: list[str] = []
    for path in list_adapter_files(base):
        rel = path.relative_to(base).as_posix()
        relative_files.append(rel)
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest(), relative_files


def validate_adapter(artifact_dir: Path) -> ValidationReport:
    root = Path(artifact_dir).resolve()
    errors: list[str] = []
    manifest_path = root / "manifest.yaml"
    try:
        adapter_loader.read_manifest_for_validation(manifest_path)
    except Exception as exc:
        errors.append(f"manifest invalid: {exc}")

    files: list[str] = []
    content_hash = hashlib.sha256(b"").hexdigest()
    try:
        content_hash, files = hash_tree(root)
    except Exception as exc:
        errors.append(str(exc))

    for relative in files:
        if Path(relative).suffix.lower() != ".js":
            continue
        source = (root / relative).read_text(encoding="utf-8", errors="replace")
        for rule, pattern in FORBIDDEN_JS_PATTERNS:
            if pattern.search(source):
                errors.append(f"{relative}: forbidden JavaScript rule {rule}")
    return ValidationReport(root=root, valid=not errors, errors=errors, content_hash=content_hash, files=files)
