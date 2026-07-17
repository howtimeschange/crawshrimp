from __future__ import annotations

import re
from datetime import datetime, timezone

from core.agent.public_trace import redact_public

ALLOWED_MEMORY_SCOPES = {"user", "platform", "adapter", "task", "page", "field", "workflow"}
ALLOWED_MEMORY_TYPES = {"preference", "field_knowledge", "workflow", "page_pattern", "failure_pattern"}
LEGACY_KIND_ALIASES = {
    "field": "field_knowledge",
    "page": "page_pattern",
    "failure": "failure_pattern",
}
TRUSTED_CONFIDENCE_THRESHOLD = 0.8

_SENSITIVE_PATTERNS = (
    re.compile(r"\b(?:authorization|bearer|token|api[_ -]?key|password|cookie|set-cookie|secret)\b", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_-]+\b"),
    re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----", re.IGNORECASE),
    re.compile(r"(?:wss?|file|chrome-devtools)://\S+", re.IGNORECASE),
    re.compile(r"\b(?:output_ref|run_ref|capability_ref|artifact_ref|browser_binding_id|runtime_generation|target_generation)\b", re.IGNORECASE),
    re.compile(r"\b(?:target_id|runtime_generation|target_generation|browser_binding_id|run_uid)\s*[:=]\s*[A-Za-z0-9_.:-]+", re.IGNORECASE),
    re.compile(r"\btarget:[A-Za-z0-9_.:-]+\b", re.IGNORECASE),
    re.compile(r"\b(?:cdp|devtools|websocket)[-_:/A-Za-z0-9.]*\b", re.IGNORECASE),
    re.compile(r"http://(?:localhost|127\.0\.0\.1):9222/\S*", re.IGNORECASE),
    re.compile(r"(?<![\w/])/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\s,;]+)?", re.IGNORECASE),
    re.compile(r"(?<!\w)[A-Za-z]:\\[^\s,;]+", re.IGNORECASE),
    re.compile(r"\\\\[^\\\s]+\\[^\\\s]+(?:\\[^\s,;]+)?", re.IGNORECASE),
    re.compile(r"(?<!\S)~/[^\s,;]+", re.IGNORECASE),
    re.compile(r"\b[^\s,;]+?\.(?:xlsx|xls|csv|pdf)\b", re.IGNORECASE),
    re.compile(r"\[(?:redacted|workspace)\]", re.IGNORECASE),
)
_SENSITIVE_KEY_PATTERNS = (
    re.compile(
        r"(?:^|[_-])(?:local_)?path(?:$|[_-])|token|secret|credential|api[_-]?key|cookie|authorization|"
        r"runtime|cdp|target|binding|run_uid|output_ref|private",
        re.IGNORECASE,
    ),
)


class SensitiveMemoryRejected(ValueError):
    pass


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


def _normalize_memory_type(kind: str = "", memory_type: str = "") -> str:
    value = str(memory_type or kind or "workflow").strip()
    normalized = LEGACY_KIND_ALIASES.get(value, value)
    if normalized not in ALLOWED_MEMORY_TYPES:
        raise ValueError(f"unsupported memory_type: {value}")
    return normalized


def _normalize_scope(scope: str) -> str:
    value = str(scope or "").strip()
    if value not in ALLOWED_MEMORY_SCOPES:
        raise ValueError(f"unsupported memory scope: {value}")
    return value


def _reject_sensitive(value: str, *, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if is_sensitive_memory_material(text):
        raise SensitiveMemoryRejected(f"memory {field} contains private runtime material")
    return text


def is_sensitive_memory_material(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    return any(pattern.search(text) for pattern in _SENSITIVE_PATTERNS)


def is_sensitive_memory_key(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    return any(pattern.search(text) for pattern in _SENSITIVE_KEY_PATTERNS) or is_sensitive_memory_material(text)


def _assert_review_source_owned(store, session_id: str, source_goal_id: str, source_review_id: str) -> None:
    if not source_review_id.startswith("review:"):
        return
    turn_id = source_review_id.removeprefix("review:")
    try:
        turn = store.get_turn(turn_id)
    except KeyError as exc:
        raise ValueError("source_review_id does not belong to this session") from exc
    if turn.get("session_id") != session_id:
        raise ValueError("source_review_id does not belong to this session")
    goal_event = store.get_latest_event(turn_id, "goal_identified")
    expected_goal_id = str(((goal_event or {}).get("payload") or {}).get("goal_id") or f"goal:{turn_id}")
    if source_goal_id != expected_goal_id:
        raise ValueError("source_goal_id does not match source_review_id")


class OpsMemoryService:
    def __init__(self, store, session_id: str):
        self.store = store
        self.session_id = str(session_id or "")

    def remember(
        self,
        content: str,
        kind: str = "workflow",
        scope: str = "workflow",
        source_ref: str = "",
        confidence: float = 0.8,
        expires_at: str = "",
        memory_type: str = "",
        source_goal_id: str = "",
        source_review_id: str = "",
        provenance: dict | None = None,
        idempotency_key: str = "",
    ) -> dict:
        normalized_type = _normalize_memory_type(kind=kind, memory_type=memory_type)
        normalized_scope = _normalize_scope(scope)
        source_goal_id = str(source_goal_id or "").strip()
        source_review_id = str(source_review_id or "").strip()
        provenance = dict(provenance or {})
        if provenance.get("source") == "ops_review" and (not source_goal_id or not source_review_id):
            raise ValueError("review-created memories require source_goal_id and source_review_id")
        if source_review_id:
            _assert_review_source_owned(self.store, self.session_id, source_goal_id, source_review_id)
        safe_content = _reject_sensitive(str(content or ""), field="content")
        if not safe_content:
            raise ValueError("memory content is required")
        safe_source = _reject_sensitive(str(source_ref or ""), field="source_ref")
        memory = self.store.create_memory(self.session_id, {
            "content": safe_content,
            "summary": safe_content[:240],
            "kind": normalized_type,
            "scope": normalized_scope,
            "source_ref": safe_source,
            "confidence": confidence,
            "expires_at": str(expires_at or ""),
            "source_goal_id": source_goal_id,
            "source_review_id": source_review_id,
            "provenance": provenance,
            "idempotency_key": str(idempotency_key or "").strip(),
        })
        return self._public_memory(memory)

    def search(self, query: str, limit: int = 5, kind: str = "", memory_type: str = "") -> list[dict]:
        query_tokens = _tokenize(query)
        normalized_type = _normalize_memory_type(kind=kind, memory_type=memory_type) if (kind or memory_type) else ""
        memories = []
        for memory in self.store.list_memories(self.session_id, kind=normalized_type, limit=200):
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
            "scope": str(memory.get("scope") or "workflow"),
            "kind": str(memory.get("kind") or "workflow"),
            "memory_type": str(memory.get("kind") or "workflow"),
            "content": str(redact_public(memory.get("content") or ""))[:1000],
            "summary": str(redact_public(memory.get("summary") or ""))[:240],
            "source_ref": str(redact_public(memory.get("source_ref") or ""))[:240],
            "confidence": max(0.0, min(1.0, float(memory.get("confidence") or 0.0))),
            "trusted_for_side_effects": max(0.0, min(1.0, float(memory.get("confidence") or 0.0))) >= TRUSTED_CONFIDENCE_THRESHOLD,
            "expires_at": str(memory.get("expires_at") or ""),
            "source_goal_id": str(memory.get("source_goal_id") or ""),
            "source_review_id": str(memory.get("source_review_id") or ""),
            "deleted_at": str(memory.get("deleted_at") or ""),
            "created_at": str(memory.get("created_at") or ""),
            "updated_at": str(memory.get("updated_at") or ""),
        }
