from __future__ import annotations

import json
import sys
import time
import warnings
from pathlib import Path


SWIG_DEPRECATION_MESSAGE = (
    r".*builtin type (?:SwigPyPacked|SwigPyObject|SwigPyIterator|swigvarlink) "
    r"has no __module__ attribute.*"
)


def extract_pdf_text(path: Path, max_bytes: int, max_pages: int, max_chars: int, max_seconds: float) -> dict:
    warnings.filterwarnings("ignore", message=SWIG_DEPRECATION_MESSAGE, category=DeprecationWarning)
    import fitz

    started = time.monotonic()
    text_parts = []
    truncated = False
    with fitz.open(str(path)) as doc:
        page_count = int(doc.page_count)
        for index in range(min(page_count, max_pages)):
            if time.monotonic() - started > max_seconds:
                truncated = True
                break
            page_text = doc.load_page(index).get_text("text") or ""
            text_parts.append(page_text)
            if sum(len(part) for part in text_parts) >= max_chars:
                truncated = True
                break
        if page_count > max_pages:
            truncated = True
    text = "".join(text_parts)
    char_limit = max(0, min(int(max_bytes or 0), max_chars))
    if len(text) > char_limit:
        text = text[:char_limit]
        truncated = True
    return {"kind": "pdf_text", "text": text, "page_count": page_count, "truncated": truncated}


def main(argv: list[str]) -> int:
    try:
        path = Path(argv[1]).resolve(strict=True)
        max_bytes = int(argv[2])
        max_pages = int(argv[3])
        max_chars = int(argv[4])
        max_seconds = float(argv[5])
        payload = extract_pdf_text(path, max_bytes, max_pages, max_chars, max_seconds)
        print(json.dumps(payload, ensure_ascii=False), flush=True)
        return 0
    except Exception:
        print(json.dumps({"kind": "pdf_text", "text": "", "page_count": 0, "truncated": True, "error": "pdf extraction failed"}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
