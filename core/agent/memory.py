from __future__ import annotations

import re
from datetime import datetime, timezone

from core.agent.public_trace import redact_public


def _tokenize(text: str) -> set[str]:
    raw = str(text or "")
    tokens = {item.lower() for item in re.findall(r"[A-Za-z0-9_]{2,}", raw)}
    cjk = "".join(re.findall(r"[\u4e00-\u9fff]", raw))
    tokens.update(cjk[index:index + 2] for index in range(max(0, len(cjk) - 1)))
    return {item for item in tokens if len(item) >= 2}


def _is_expired(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc) <= datetime.now(timezone.utc)
    except Exception:
        return False


class OpsMemoryService:
    def __init__(self, store, session_id: str):
        self.store = store
        self.session_id = str(session_id or "")

    def remember(
        self,
        content: str,
        kind: str = "note",
        scope: str = "project",
        source_ref: str = "",
        confidence: float = 0.8,
        expires_at: str = "",
    ) -> dict:
        safe_content = str(redact_public(str(content or ""))).strip()
        if not safe_content:
            raise ValueError("memory content is required")
        safe_source = str(redact_public(str(source_ref or ""))).strip()
        memory = self.store.create_memory(self.session_id, {
            "content": safe_content,
            "summary": safe_content[:240],
            "kind": str(kind or "note"),
            "scope": str(scope or "project"),
            "source_ref": safe_source,
            "confidence": confidence,
            "expires_at": str(expires_at or ""),
        })
        return self._public_memory(memory)

    def search(self, query: str, limit: int = 5, kind: str = "") -> list[dict]:
        query_tokens = _tokenize(query)
        memories = []
        for memory in self.store.list_memories(self.session_id, kind=kind, limit=200):
            if _is_expired(memory.get("expires_at", "")):
                continue
            haystack = f"{memory.get('content', '')} {memory.get('summary', '')}"
            tokens = _tokenize(haystack)
            overlap = len(query_tokens & tokens) if query_tokens else 0
            if query_tokens and overlap == 0 and str(query or "").lower() not in haystack.lower():
                continue
            score = overlap + float(memory.get("confidence") or 0.0)
            public = self._public_memory(memory)
            public["score"] = round(score, 4)
            memories.append(public)
        memories.sort(key=lambda item: (item.get("score", 0), item.get("updated_at", "")), reverse=True)
        return memories[: max(1, min(int(limit or 5), 20))]

    def forget(self, memory_id: str) -> dict:
        return self._public_memory(self.store.forget_memory(self.session_id, memory_id))

    def _public_memory(self, memory: dict) -> dict:
        return {
            "memory_id": str(memory.get("memory_id") or ""),
            "scope": str(memory.get("scope") or "project"),
            "kind": str(memory.get("kind") or "note"),
            "content": str(redact_public(memory.get("content") or ""))[:1000],
            "summary": str(redact_public(memory.get("summary") or ""))[:240],
            "source_ref": str(redact_public(memory.get("source_ref") or ""))[:240],
            "confidence": max(0.0, min(1.0, float(memory.get("confidence") or 0.0))),
            "expires_at": str(memory.get("expires_at") or ""),
            "deleted_at": str(memory.get("deleted_at") or ""),
            "created_at": str(memory.get("created_at") or ""),
            "updated_at": str(memory.get("updated_at") or ""),
        }
