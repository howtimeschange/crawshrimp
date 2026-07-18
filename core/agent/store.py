from __future__ import annotations

import json
import sqlite3
import hashlib
import hmac
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from core.agent.models import AgentStateConflict, ApprovalStateConflict, ModelRef


ACTIVE_TURN_STATUSES = {"queued", "running"}


class AgentIdempotencyConflict(RuntimeError):
    retryable = False
    code = "idempotency_conflict"


class AgentToolCallInProgress(RuntimeError):
    retryable = True
    code = "tool_call_in_progress"


class CapabilityRefInProgress(RuntimeError):
    retryable = True
    code = "capability_ref_in_progress"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _worker_token_digest(token: str) -> str:
    return hashlib.sha256(f"agent-worker-token:{str(token or '')}".encode("utf-8")).hexdigest()


def _model_ref_dict(model_ref: ModelRef | dict) -> dict:
    if isinstance(model_ref, ModelRef):
        return model_ref.model_dump()
    return {
        "provider_id": str(model_ref.get("provider_id") or ""),
        "model_id": str(model_ref.get("model_id") or ""),
    }


def _json_loads(raw: str | None) -> dict:
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _json_loads_any(raw: str | None):
    if not raw:
        return {}
    return json.loads(raw)


def _json_list(raw: str | None) -> list:
    if not raw:
        return []
    data = json.loads(raw)
    return data if isinstance(data, list) else []


def _unique_list(values: list) -> list:
    return list(dict.fromkeys(item for item in values if item))


def _parse_iso(value: str) -> datetime:
    text = str(value or "")
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    return datetime.fromisoformat(text)


def _canonical_request_hash(tool_name: str, schema_version: int, args: dict) -> str:
    body = json.dumps(
        {
            "tool": str(tool_name or ""),
            "schema_version": int(schema_version or 1),
            "args": args or {},
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _canonical_memory_payload(session_id: str, memory: dict) -> str:
    provenance = memory.get("provenance") if isinstance(memory.get("provenance"), dict) else {}
    body = json.dumps(
        {
            "session_id": str(session_id or ""),
            "scope": str(memory.get("scope") or "workflow")[:40],
            "kind": str(memory.get("kind") or "workflow")[:80],
            "content": str(memory.get("content") or "")[:4000],
            "summary": str(memory.get("summary") or "")[:1000],
            "source_ref": str(memory.get("source_ref") or "")[:240],
            "confidence": max(0.0, min(1.0, float(memory.get("confidence") if memory.get("confidence") is not None else 0.8))),
            "source_goal_id": str(memory.get("source_goal_id") or "")[:160],
            "source_review_id": str(memory.get("source_review_id") or "")[:160],
            "provenance": provenance,
            "expires_at": str(memory.get("expires_at") or ""),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def file_object_fingerprint(path: str | Path, block_size: int = 65536) -> dict:
    target = Path(path)
    stat = target.stat()
    digest = hashlib.sha256()
    digest.update(str(stat.st_size).encode("ascii"))
    with target.open("rb") as handle:
        digest.update(handle.read(block_size))
        if stat.st_size > block_size:
            handle.seek(max(0, stat.st_size - block_size))
            digest.update(handle.read(block_size))
    return {
        "st_dev": int(stat.st_dev),
        "st_ino": int(stat.st_ino),
        "st_size": int(stat.st_size),
        "st_mtime_ns": int(stat.st_mtime_ns),
        "content_sha256": digest.hexdigest(),
    }


class AgentStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def close(self) -> None:
        return None

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_sessions (
                    session_id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    idempotency_key TEXT UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_turns (
                    turn_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    content TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    checkpoint_json TEXT NOT NULL DEFAULT '{}',
                    idempotency_key TEXT UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_turns_session ON agent_turns(session_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_agent_turns_status ON agent_turns(status);

                CREATE TABLE IF NOT EXISTS agent_events (
                    event_id TEXT PRIMARY KEY,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    created_at TEXT NOT NULL,
                    UNIQUE(turn_id, sequence)
                );
                CREATE INDEX IF NOT EXISTS idx_agent_events_turn_sequence
                    ON agent_events(turn_id, sequence);

                CREATE TABLE IF NOT EXISTS agent_tool_calls (
                    tool_call_id TEXT PRIMARY KEY,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    tool_name TEXT NOT NULL,
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    request_hash TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    input_json TEXT NOT NULL DEFAULT '{}',
                    output_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT NOT NULL DEFAULT '',
                    idempotency_key TEXT UNIQUE,
                    process_generation TEXT NOT NULL DEFAULT '',
                    owner TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(turn_id, sequence)
                );

                CREATE TABLE IF NOT EXISTS agent_audit (
                    audit_id TEXT PRIMARY KEY,
                    session_id TEXT REFERENCES agent_sessions(session_id) ON DELETE SET NULL,
                    turn_id TEXT REFERENCES agent_turns(turn_id) ON DELETE SET NULL,
                    action TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_provider_configs (
                    provider_id TEXT PRIMARY KEY,
                    config_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_credentials (
                    provider_id TEXT PRIMARY KEY,
                    origin TEXT NOT NULL,
                    encrypted_blob BLOB NOT NULL,
                    mask TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_egress_providers (
                    turn_id TEXT PRIMARY KEY,
                    provider_id TEXT NOT NULL,
                    egress_level TEXT NOT NULL,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    fields_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_approvals (
                    approval_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    tool_call_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    canonical_tool TEXT NOT NULL,
                    schema_version INTEGER NOT NULL,
                    args_hash TEXT NOT NULL,
                    artifact_hash TEXT NOT NULL,
                    risk_effect_level TEXT NOT NULL,
                    risk_egress_level TEXT NOT NULL,
                    scope TEXT NOT NULL,
                    state TEXT NOT NULL,
                    decision TEXT NOT NULL DEFAULT 'pending',
                    expires_at TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    browser_generation TEXT,
                    browser_binding_id TEXT NOT NULL DEFAULT '',
                    runtime_generation TEXT NOT NULL DEFAULT '',
                    target_generation INTEGER,
                    task_execution_fingerprint TEXT NOT NULL DEFAULT '',
                    evidence_hash TEXT NOT NULL DEFAULT '',
                    consumed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_approvals_turn
                    ON agent_approvals(turn_id, created_at);

                CREATE TABLE IF NOT EXISTS agent_trust_profiles (
                    trust_profile_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    mode TEXT NOT NULL,
                    workspace_root TEXT NOT NULL,
                    writable_roots_json TEXT NOT NULL DEFAULT '[]',
                    denied_paths_json TEXT NOT NULL DEFAULT '[]',
                    allowed_hosts_json TEXT NOT NULL DEFAULT '[]',
                    hooks_json TEXT NOT NULL DEFAULT '{}',
                    shell_policy TEXT NOT NULL,
                    network_policy TEXT NOT NULL,
                    destructive_policy TEXT NOT NULL,
                    max_runtime_seconds INTEGER NOT NULL DEFAULT 120,
                    max_output_bytes INTEGER NOT NULL DEFAULT 20000,
                    checkpoint_policy TEXT NOT NULL DEFAULT 'before_write',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(session_id)
                );

                CREATE TABLE IF NOT EXISTS agent_permissions (
                    permission_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    tool_call_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    input_summary_json TEXT NOT NULL DEFAULT '{}',
                    destructive INTEGER NOT NULL DEFAULT 0,
                    decision TEXT NOT NULL DEFAULT 'pending',
                    scope TEXT NOT NULL DEFAULT 'once',
                    decided_by TEXT NOT NULL DEFAULT '',
                    expires_at TEXT NOT NULL DEFAULT '',
                    consumed_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_permissions_lookup
                    ON agent_permissions(session_id, tool_name, input_hash, decision, scope);

                CREATE TABLE IF NOT EXISTS agent_workspace_checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    goal_id TEXT NOT NULL DEFAULT '',
                    root TEXT NOT NULL,
                    git_head TEXT NOT NULL DEFAULT '',
                    diff_stat_json TEXT NOT NULL DEFAULT '{}',
                    files_json TEXT NOT NULL DEFAULT '[]',
                    reason TEXT NOT NULL DEFAULT '',
                    snapshot_version INTEGER NOT NULL DEFAULT 0,
                    rollback_status TEXT NOT NULL DEFAULT 'unavailable',
                    rollback_result_json TEXT NOT NULL DEFAULT '{}',
                    rollback_tool_call_id TEXT NOT NULL DEFAULT '',
                    rollback_claimed_at TEXT NOT NULL DEFAULT '',
                    rolled_back_at TEXT NOT NULL DEFAULT '',
                    rollback_event_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_workspace_changes (
                    change_id TEXT PRIMARY KEY,
                    checkpoint_id TEXT NOT NULL REFERENCES agent_workspace_checkpoints(checkpoint_id) ON DELETE CASCADE,
                    tool_call_id TEXT NOT NULL DEFAULT '',
                    path TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    old_hash TEXT NOT NULL DEFAULT '',
                    new_hash TEXT NOT NULL DEFAULT '',
                    lines_added INTEGER NOT NULL DEFAULT 0,
                    lines_removed INTEGER NOT NULL DEFAULT 0,
                    diff_ref TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_shell_tasks (
                    shell_task_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL DEFAULT '',
                    tool_call_id TEXT NOT NULL DEFAULT '',
                    cwd TEXT NOT NULL,
                    command_summary TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL DEFAULT '',
                    exit_code INTEGER NOT NULL DEFAULT 0,
                    output_ref TEXT NOT NULL DEFAULT '',
                    output_json TEXT NOT NULL DEFAULT '{}',
                    truncated INTEGER NOT NULL DEFAULT 0,
                    process_id INTEGER NOT NULL DEFAULT 0,
                    process_generation TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_agent_shell_tasks_session
                    ON agent_shell_tasks(session_id, started_at);

                CREATE TABLE IF NOT EXISTS agent_approval_grants (
                    grant_id TEXT PRIMARY KEY,
                    approval_id TEXT NOT NULL REFERENCES agent_approvals(approval_id) ON DELETE CASCADE,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    canonical_tool TEXT NOT NULL,
                    schema_version INTEGER NOT NULL DEFAULT 1,
                    adapter_id TEXT NOT NULL DEFAULT '',
                    task_id TEXT NOT NULL DEFAULT '',
                    stable_invocation_hash TEXT NOT NULL DEFAULT '',
                    args_hash TEXT NOT NULL DEFAULT '',
                    artifact_hash TEXT NOT NULL DEFAULT '',
                    risk_effect_level TEXT NOT NULL,
                    risk_egress_level TEXT NOT NULL,
                    browser_generation TEXT,
                    browser_binding_id TEXT NOT NULL DEFAULT '',
                    runtime_generation TEXT NOT NULL DEFAULT '',
                    target_generation INTEGER,
                    task_execution_fingerprint TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_approval_grants_lookup
                    ON agent_approval_grants(session_id, canonical_tool, risk_effect_level, risk_egress_level, state);

                CREATE TABLE IF NOT EXISTS agent_capability_tokens (
                    token TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    kind TEXT NOT NULL,
                    catalog_revision TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    consumed_at TEXT,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_capability_refs (
                    capability_ref TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    kind TEXT NOT NULL,
                    catalog_revision TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    claimed_at TEXT,
                    claim_owner TEXT,
                    consumed_at TEXT,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_capabilities (
                    capability_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    adapter_id TEXT NOT NULL DEFAULT '',
                    task_id TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    platform TEXT NOT NULL DEFAULT '',
                    platform_aliases_json TEXT NOT NULL DEFAULT '[]',
                    domains_json TEXT NOT NULL DEFAULT '[]',
                    object_types_json TEXT NOT NULL DEFAULT '[]',
                    actions_json TEXT NOT NULL DEFAULT '[]',
                    input_schema_json TEXT NOT NULL DEFAULT '{}',
                    output_schema_json TEXT NOT NULL DEFAULT '{}',
                    browser_required INTEGER NOT NULL DEFAULT 0,
                    risk_json TEXT NOT NULL DEFAULT '{}',
                    prerequisites_json TEXT NOT NULL DEFAULT '[]',
                    evidence_examples_json TEXT NOT NULL DEFAULT '[]',
                    profile_hash TEXT NOT NULL,
                    node_hash TEXT NOT NULL DEFAULT '',
                    execution_fingerprint TEXT NOT NULL DEFAULT '',
                    available INTEGER NOT NULL DEFAULT 1,
                    availability_reason TEXT NOT NULL DEFAULT '',
                    reliability_score REAL NOT NULL DEFAULT 0.5,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_capabilities_source
                    ON agent_capabilities(source, capability_id);

                CREATE TABLE IF NOT EXISTS agent_schedule_previews (
                    preview_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    goal_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    schedule_uid TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    params_json TEXT NOT NULL DEFAULT '{}',
                    params_summary_json TEXT NOT NULL DEFAULT '{}',
                    state TEXT NOT NULL DEFAULT 'previewed',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_schedule_previews_goal
                    ON agent_schedule_previews(goal_id, created_at);

                CREATE TABLE IF NOT EXISTS agent_schedule_bindings (
                    schedule_uid TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    goal_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    skill_id TEXT NOT NULL DEFAULT '',
                    adapter_id TEXT NOT NULL DEFAULT '',
                    task_id TEXT NOT NULL DEFAULT '',
                    capability_profile_hash TEXT NOT NULL,
                    capability_node_hash TEXT NOT NULL DEFAULT '',
                    task_execution_fingerprint TEXT NOT NULL DEFAULT '',
                    approval_id TEXT NOT NULL,
                    preview_id TEXT NOT NULL,
                    params_summary_json TEXT NOT NULL DEFAULT '{}',
                    heartbeat_policy_json TEXT NOT NULL DEFAULT '{}',
                    state TEXT NOT NULL DEFAULT 'active',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_schedule_bindings_goal
                    ON agent_schedule_bindings(goal_id);
                CREATE INDEX IF NOT EXISTS idx_agent_schedule_bindings_capability
                    ON agent_schedule_bindings(capability_id);
                CREATE INDEX IF NOT EXISTS idx_agent_schedule_bindings_approval
                    ON agent_schedule_bindings(approval_id);

                CREATE TABLE IF NOT EXISTS agent_worker_tokens (
                    token_digest TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    process_id TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'agent_worker',
                    bootstrap_consumed_at TEXT,
                    revoked_at TEXT,
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_attachments (
                    attachment_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT REFERENCES agent_turns(turn_id) ON DELETE SET NULL,
                    sanitized_name TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    relative_path TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'staged',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_attachments_session
                    ON agent_attachments(session_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_agent_attachments_turn
                    ON agent_attachments(turn_id, created_at);
                CREATE TABLE IF NOT EXISTS agent_run_refs (
                    run_ref TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    tool_call_id TEXT NOT NULL,
                    capability_ref TEXT NOT NULL DEFAULT '',
                    idempotency_key TEXT,
                    request_hash TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'submitted',
                    runtime_handle_json TEXT NOT NULL DEFAULT '{}',
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS agent_prepared_intents (
                    intent_id TEXT PRIMARY KEY,
                    process_generation TEXT NOT NULL,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    tool_call_id TEXT NOT NULL,
                    run_ref TEXT NOT NULL REFERENCES agent_run_refs(run_ref) ON DELETE CASCADE,
                    capability_ref TEXT NOT NULL,
                    adapter_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    task_execution_fingerprint TEXT NOT NULL DEFAULT '',
                    canonical_args_json TEXT NOT NULL DEFAULT '{}',
                    input_schema_json TEXT NOT NULL DEFAULT '[]',
                    input_schema_hash TEXT NOT NULL DEFAULT '',
                    permitted_attachment_ids_json TEXT NOT NULL DEFAULT '[]',
                    args_hash TEXT NOT NULL,
                    prepared_id TEXT NOT NULL,
                    run_uid TEXT NOT NULL DEFAULT '',
                    task_run_id TEXT NOT NULL DEFAULT '',
                    browser_binding_id TEXT NOT NULL DEFAULT '',
                    runtime_generation TEXT NOT NULL DEFAULT '',
                    target_generation INTEGER,
                    approval_id TEXT NOT NULL REFERENCES agent_approvals(approval_id) ON DELETE CASCADE,
                    evidence_hash TEXT NOT NULL DEFAULT '',
                    evidence_url TEXT NOT NULL DEFAULT '',
                    runtime_handle_json TEXT NOT NULL DEFAULT '{}',
                    state TEXT NOT NULL,
                    terminal_reason TEXT NOT NULL DEFAULT '',
                    cleanup_target TEXT NOT NULL DEFAULT '',
                    cleanup_reason TEXT NOT NULL DEFAULT '',
                    cleanup_previous_state TEXT NOT NULL DEFAULT '',
                    expires_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_prepared_intents_approval
                    ON agent_prepared_intents(approval_id);
                CREATE INDEX IF NOT EXISTS idx_agent_prepared_intents_turn
                    ON agent_prepared_intents(turn_id, state, created_at);
                CREATE TABLE IF NOT EXISTS agent_explore_reviews (
                    review_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    turn_id TEXT NOT NULL UNIQUE REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
                    tool_call_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    choice TEXT NOT NULL DEFAULT '',
                    findings_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_explore_reviews_session
                    ON agent_explore_reviews(session_id, updated_at);

                CREATE TABLE IF NOT EXISTS agent_author_installs (
                    artifact_ref TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    review_id TEXT NOT NULL,
                    tool_call_id TEXT NOT NULL UNIQUE,
                    approval_id TEXT NOT NULL UNIQUE,
                    adapter_id TEXT NOT NULL,
                    version TEXT NOT NULL DEFAULT '',
                    content_hash TEXT NOT NULL,
                    state TEXT NOT NULL,
                    installed_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_author_installs_turn
                    ON agent_author_installs(turn_id, state, created_at);

                CREATE TABLE IF NOT EXISTS agent_memories (
                    memory_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    scope TEXT NOT NULL DEFAULT 'workflow',
                    kind TEXT NOT NULL DEFAULT 'workflow',
                    content TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    source_ref TEXT NOT NULL DEFAULT '',
                    confidence REAL NOT NULL DEFAULT 0.8,
                    source_goal_id TEXT NOT NULL DEFAULT '',
                    source_review_id TEXT NOT NULL DEFAULT '',
                    provenance_json TEXT NOT NULL DEFAULT '{}',
                    idempotency_key TEXT,
                    expires_at TEXT NOT NULL DEFAULT '',
                    deleted_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_agent_memories_session_kind
                    ON agent_memories(session_id, kind, deleted_at, updated_at);

                CREATE TABLE IF NOT EXISTS agent_personas (
                    session_id TEXT PRIMARY KEY REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    display_name TEXT NOT NULL,
                    tone TEXT NOT NULL,
                    interaction_rules_json TEXT NOT NULL DEFAULT '[]',
                    user_preferences_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS agent_soul_policies (
                    session_id TEXT PRIMARY KEY REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
                    principles_json TEXT NOT NULL DEFAULT '[]',
                    refusal_rules_json TEXT NOT NULL DEFAULT '[]',
                    escalation_rules_json TEXT NOT NULL DEFAULT '[]',
                    review_rules_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._ensure_column(conn, "agent_tool_calls", "error", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_tool_calls", "idempotency_key", "TEXT")
            self._ensure_column(conn, "agent_tool_calls", "schema_version", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "agent_tool_calls", "request_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_tool_calls", "process_generation", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_tool_calls", "owner", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_tool_calls", "started_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_worker_tokens", "token_digest", "TEXT")
            self._ensure_column(conn, "agent_worker_tokens", "scope", "TEXT NOT NULL DEFAULT 'agent_worker'")
            self._ensure_column(conn, "agent_worker_tokens", "revoked_at", "TEXT")
            self._ensure_column(conn, "agent_attachments", "turn_id", "TEXT")
            self._ensure_column(conn, "agent_attachments", "state", "TEXT NOT NULL DEFAULT 'staged'")
            self._ensure_column(conn, "agent_capability_refs", "claimed_at", "TEXT")
            self._ensure_column(conn, "agent_capability_refs", "claim_owner", "TEXT")
            self._ensure_column(conn, "agent_egress_providers", "fields_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "agent_trust_profiles", "allowed_hosts_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "agent_trust_profiles", "hooks_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "agent_shell_tasks", "process_id", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "agent_shell_tasks", "process_generation", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_run_refs", "capability_ref", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_run_refs", "idempotency_key", "TEXT")
            self._ensure_column(conn, "agent_run_refs", "request_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_run_refs", "state", "TEXT NOT NULL DEFAULT 'submitted'")
            self._ensure_column(conn, "agent_run_refs", "updated_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approvals", "browser_binding_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approvals", "runtime_generation", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approvals", "target_generation", "INTEGER")
            self._ensure_column(conn, "agent_approvals", "task_execution_fingerprint", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approvals", "evidence_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approvals", "decision", "TEXT NOT NULL DEFAULT 'pending'")
            self._ensure_column(conn, "agent_permissions", "consumed_at", "TEXT")
            self._ensure_column(conn, "agent_workspace_checkpoints", "snapshot_version", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "agent_workspace_checkpoints", "rollback_status", "TEXT NOT NULL DEFAULT 'unavailable'")
            self._ensure_column(conn, "agent_workspace_checkpoints", "rollback_result_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "agent_workspace_checkpoints", "rollback_tool_call_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_workspace_checkpoints", "rollback_claimed_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_workspace_checkpoints", "rolled_back_at", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_workspace_checkpoints", "rollback_event_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "schema_version", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "agent_approval_grants", "adapter_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "task_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "stable_invocation_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "args_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "artifact_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "browser_generation", "TEXT")
            self._ensure_column(conn, "agent_approval_grants", "browser_binding_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "runtime_generation", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_approval_grants", "target_generation", "INTEGER")
            self._ensure_column(conn, "agent_approval_grants", "task_execution_fingerprint", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_prepared_intents", "task_execution_fingerprint", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_prepared_intents", "runtime_handle_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "agent_prepared_intents", "cleanup_target", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_prepared_intents", "cleanup_reason", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_prepared_intents", "cleanup_previous_state", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_prepared_intents", "input_schema_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "agent_prepared_intents", "input_schema_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_prepared_intents", "permitted_attachment_ids_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "agent_capabilities", "platform_aliases_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "agent_capabilities", "node_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_capabilities", "execution_fingerprint", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_capabilities", "available", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "agent_capabilities", "availability_reason", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_schedule_bindings", "skill_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_schedule_bindings", "adapter_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_schedule_bindings", "task_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_schedule_bindings", "capability_node_hash", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_schedule_bindings", "task_execution_fingerprint", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_memories", "source_goal_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_memories", "source_review_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "agent_memories", "provenance_json", "TEXT NOT NULL DEFAULT '{}'")
            self._ensure_column(conn, "agent_memories", "idempotency_key", "TEXT")
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_tool_calls_idempotency
                ON agent_tool_calls(idempotency_key)
                WHERE idempotency_key IS NOT NULL
                """
            )
            conn.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_memories_idempotency
                ON agent_memories(idempotency_key)
                WHERE idempotency_key IS NOT NULL AND idempotency_key != ''
                """
            )

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        existing = {
            str(row["name"])
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    @contextmanager
    def transaction(self, immediate: bool = False):
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def create_session(self, mode: str, model_ref: ModelRef | dict) -> dict:
        model = _model_ref_dict(model_ref)
        session_id = f"session-{uuid4().hex}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_sessions(
                    session_id, mode, provider_id, model_id, status, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (session_id, mode, model["provider_id"], model["model_id"], "active", now, now),
            )
        return self.get_session(session_id)

    def get_session(self, session_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_sessions WHERE session_id=?",
                (session_id,),
            ).fetchone()
        if row is None:
            raise KeyError(session_id)
        return self._session_from_row(row)

    def create_turn(self, session_id: str, content: str, mode: str, model_ref: ModelRef | dict) -> dict:
        model = _model_ref_dict(model_ref)
        turn_id = f"turn-{uuid4().hex}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_turns(
                    turn_id, session_id, content, mode, provider_id, model_id,
                    status, checkpoint_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    turn_id,
                    session_id,
                    content,
                    mode,
                    model["provider_id"],
                    model["model_id"],
                    "queued",
                    "{}",
                    now,
                    now,
                ),
            )
            self.append_event(turn_id, "turn_created", {"status": "queued"}, conn=conn)
        return self.get_turn(turn_id)

    def create_turn_with_attachments(
        self,
        session_id: str,
        content: str,
        mode: str,
        model_ref: ModelRef | dict,
        attachment_ids: list[str],
    ) -> tuple[dict, list[dict]]:
        model = _model_ref_dict(model_ref)
        ids = [str(item or "").strip() for item in (attachment_ids or []) if str(item or "").strip()]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate attachment ids are not allowed")
        if len(ids) > 10:
            raise ValueError("at most 10 attachments are allowed")
        turn_id = f"turn-{uuid4().hex}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            session = conn.execute("SELECT * FROM agent_sessions WHERE session_id=?", (session_id,)).fetchone()
            if session is None:
                raise KeyError(session_id)
            if ids:
                rows = conn.execute(
                    f"SELECT * FROM agent_attachments WHERE attachment_id IN ({','.join('?' for _ in ids)})",
                    ids,
                ).fetchall()
                by_id = {row["attachment_id"]: row for row in rows}
                for attachment_id in ids:
                    row = by_id.get(attachment_id)
                    if row is None:
                        raise KeyError(attachment_id)
                    if row["session_id"] != session_id:
                        raise PermissionError("attachment session mismatch")
                    if row["state"] == "deleted":
                        raise PermissionError("attachment has been deleted")
                    if row["turn_id"]:
                        raise PermissionError("attachment already bound to a turn")
            conn.execute(
                """
                INSERT INTO agent_turns(
                    turn_id, session_id, content, mode, provider_id, model_id,
                    status, checkpoint_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    turn_id,
                    session_id,
                    content,
                    mode,
                    model["provider_id"],
                    model["model_id"],
                    "queued",
                    "{}",
                    now,
                    now,
                ),
            )
            self.append_event(turn_id, "turn_created", {"status": "queued"}, conn=conn)
            if ids:
                for attachment_id in ids:
                    conn.execute(
                        """
                        UPDATE agent_attachments
                        SET turn_id=?, state='bound', updated_at=?
                        WHERE attachment_id=? AND session_id=? AND turn_id IS NULL AND state='staged'
                        """,
                        (turn_id, now, attachment_id, session_id),
                    )
                rows = conn.execute(
                    f"SELECT * FROM agent_attachments WHERE attachment_id IN ({','.join('?' for _ in ids)})",
                    ids,
                ).fetchall()
            else:
                rows = []
        return self.get_turn(turn_id), [self._attachment_from_row(row) for row in rows]

    def new_attachment_id(self) -> str:
        return f"att_{uuid4().hex}{uuid4().hex[:8]}"

    def create_attachment(
        self,
        attachment_id: str,
        session_id: str,
        sanitized_name: str,
        media_type: str,
        size: int,
        sha256: str,
        relative_path: str,
    ) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_attachments(
                    attachment_id, session_id, turn_id, sanitized_name, media_type,
                    size, sha256, relative_path, state, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    attachment_id,
                    session_id,
                    None,
                    sanitized_name,
                    media_type,
                    int(size),
                    sha256,
                    relative_path,
                    "staged",
                    now,
                    now,
                ),
            )
        return self.get_attachment(attachment_id)

    def get_attachment(self, attachment_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_attachments WHERE attachment_id=?",
                (attachment_id,),
            ).fetchone()
        if row is None:
            raise KeyError(attachment_id)
        return self._attachment_from_row(row)

    def list_session_attachments(self, session_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_attachments
                WHERE session_id=?
                ORDER BY created_at ASC
                """,
                (session_id,),
            ).fetchall()
        return [self._attachment_from_row(row) for row in rows]

    def list_turn_attachments(self, turn_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_attachments
                WHERE turn_id=?
                ORDER BY created_at ASC
                """,
                (turn_id,),
            ).fetchall()
        return [self._attachment_from_row(row) for row in rows]

    def bind_turn_attachments(
        self,
        session_id: str,
        turn_id: str,
        attachment_ids: list[str],
        allow_reuse: bool = False,
    ) -> list[dict]:
        ids = [str(item or "").strip() for item in (attachment_ids or []) if str(item or "").strip()]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate attachment ids are not allowed")
        if len(ids) > 10:
            raise ValueError("at most 10 attachments are allowed")
        if not ids:
            return []
        now = _now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            turn = conn.execute("SELECT * FROM agent_turns WHERE turn_id=?", (turn_id,)).fetchone()
            if turn is None:
                raise KeyError(turn_id)
            if turn["session_id"] != session_id:
                raise PermissionError("turn session mismatch")
            rows = conn.execute(
                f"SELECT * FROM agent_attachments WHERE attachment_id IN ({','.join('?' for _ in ids)})",
                ids,
            ).fetchall()
            by_id = {row["attachment_id"]: row for row in rows}
            for attachment_id in ids:
                row = by_id.get(attachment_id)
                if row is None:
                    raise KeyError(attachment_id)
                if row["session_id"] != session_id:
                    raise PermissionError("attachment session mismatch")
                if row["state"] == "deleted":
                    raise PermissionError("attachment has been deleted")
                existing_turn = str(row["turn_id"] or "")
                if existing_turn and existing_turn != turn_id and not allow_reuse:
                    raise PermissionError("attachment already bound to a turn")
                conn.execute(
                    """
                    UPDATE agent_attachments
                    SET turn_id=?, state='bound', updated_at=?
                    WHERE attachment_id=?
                    """,
                    (turn_id, now, attachment_id),
                )
            result_rows = conn.execute(
                f"SELECT * FROM agent_attachments WHERE attachment_id IN ({','.join('?' for _ in ids)})",
                ids,
            ).fetchall()
        by_id = {row["attachment_id"]: self._attachment_from_row(row) for row in result_rows}
        return [by_id[attachment_id] for attachment_id in ids]

    def validate_staged_attachments_for_session(self, session_id: str, attachment_ids: list[str]) -> None:
        ids = [str(item or "").strip() for item in (attachment_ids or []) if str(item or "").strip()]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate attachment ids are not allowed")
        if len(ids) > 10:
            raise ValueError("at most 10 attachments are allowed")
        if not ids:
            return
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM agent_attachments WHERE attachment_id IN ({','.join('?' for _ in ids)})",
                ids,
            ).fetchall()
        by_id = {row["attachment_id"]: row for row in rows}
        for attachment_id in ids:
            row = by_id.get(attachment_id)
            if row is None:
                raise KeyError(attachment_id)
            if row["session_id"] != session_id:
                raise PermissionError("attachment session mismatch")
            if row["state"] == "deleted":
                raise PermissionError("attachment has been deleted")
            if row["turn_id"]:
                raise PermissionError("attachment already bound to a turn")

    def get_attachment_for_turn(self, attachment_id: str, turn_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM agent_attachments
                WHERE attachment_id=? AND turn_id=? AND state='bound'
                """,
                (attachment_id, turn_id),
            ).fetchone()
        if row is None:
            raise PermissionError("attachment turn binding mismatch")
        return self._attachment_from_row(row)

    def mark_attachment_deleted(self, attachment_id: str) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_attachments
                SET state='deleted', updated_at=?
                WHERE attachment_id=?
                """,
                (now, attachment_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(attachment_id)
        return self.get_attachment(attachment_id)

    def claim_staged_attachment_delete(self, session_id: str, attachment_id: str) -> dict:
        safe_session_id = str(session_id or "").strip()
        safe_attachment_id = str(attachment_id or "").strip()
        if not safe_session_id or not safe_attachment_id:
            raise ValueError("session id and attachment id are required")
        now = _now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_attachments WHERE attachment_id=?",
                (safe_attachment_id,),
            ).fetchone()
            if row is None:
                raise KeyError(safe_attachment_id)
            if row["session_id"] != safe_session_id:
                raise PermissionError("attachment session mismatch")
            if row["state"] == "deleted":
                if row["turn_id"]:
                    raise PermissionError("attachment is not staged")
                return self._attachment_from_row(row)
            if row["state"] != "staged" or row["turn_id"]:
                raise PermissionError("attachment is not staged")
            conn.execute(
                """
                UPDATE agent_attachments
                SET state='deleted', updated_at=?
                WHERE attachment_id=? AND session_id=? AND state='staged' AND turn_id IS NULL
                """,
                (now, safe_attachment_id, safe_session_id),
            )
        return self._attachment_from_row(row)

    def list_old_staged_attachments(self, cutoff_iso: str, limit: int = 100) -> list[dict]:
        safe_limit = max(0, min(int(limit or 0), 1000))
        if safe_limit <= 0:
            return []
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_attachments
                WHERE state='staged' AND turn_id IS NULL AND created_at < ?
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (str(cutoff_iso or ""), safe_limit),
            ).fetchall()
        return [self._attachment_from_row(row) for row in rows]

    def delete_attachments_for_rollback(self, attachment_ids: list[str]) -> None:
        ids = [str(item or "").strip() for item in (attachment_ids or []) if str(item or "").strip()]
        if not ids:
            return
        with self._connect() as conn:
            conn.execute(
                f"DELETE FROM agent_attachments WHERE attachment_id IN ({','.join('?' for _ in ids)})",
                ids,
            )

    def get_turn(self, turn_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_turns WHERE turn_id=?",
                (turn_id,),
            ).fetchone()
        if row is None:
            raise KeyError(turn_id)
        return self._turn_from_row(row)

    def append_event(
        self,
        turn_id: str,
        event_type: str,
        payload: dict,
        conn: sqlite3.Connection | None = None,
    ) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        try:
            if owned:
                conn.execute("BEGIN IMMEDIATE")
            sequence = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM agent_events WHERE turn_id=?",
                (turn_id,),
            ).fetchone()[0]
            event_id = f"event-{uuid4().hex}"
            created_at = _now_iso()
            conn.execute(
                """
                INSERT INTO agent_events(
                    event_id, turn_id, sequence, event_type, payload_json, created_at
                ) VALUES(?,?,?,?,?,?)
                """,
                (
                    event_id,
                    turn_id,
                    sequence,
                    event_type,
                    json.dumps(payload or {}, ensure_ascii=False),
                    created_at,
                ),
            )
            if owned:
                conn.commit()
            return {
                "event_id": event_id,
                "turn_id": turn_id,
                "sequence": sequence,
                "type": event_type,
                "payload": payload or {},
                "created_at": created_at,
            }
        finally:
            if owned:
                conn.close()

    def append_event_once(self, turn_id: str, event_type: str, payload: dict, idempotency_key: str) -> dict:
        key = str(idempotency_key or "").strip()
        if not key:
            raise ValueError("event idempotency_key is required")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM agent_events WHERE idempotency_key=?",
                (key,),
            ).fetchone()
            if existing is not None:
                if existing["turn_id"] != turn_id or existing["event_type"] != event_type:
                    raise AgentIdempotencyConflict("event idempotency key belongs to another lifecycle event")
                return self._event_from_row(existing)
            turn_exists = conn.execute("SELECT 1 FROM agent_turns WHERE turn_id=?", (turn_id,)).fetchone()
            if turn_exists is None:
                raise KeyError(turn_id)
            sequence = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM agent_events WHERE turn_id=?",
                (turn_id,),
            ).fetchone()[0]
            event_id = f"event-{uuid4().hex}"
            created_at = _now_iso()
            conn.execute(
                """
                INSERT INTO agent_events(event_id, turn_id, sequence, event_type, payload_json, idempotency_key, created_at)
                VALUES(?,?,?,?,?,?,?)
                """,
                (event_id, turn_id, sequence, event_type, json.dumps(payload or {}, ensure_ascii=False), key, created_at),
            )
            row = conn.execute("SELECT * FROM agent_events WHERE event_id=?", (event_id,)).fetchone()
        return self._event_from_row(row)

    def transition_turn(self, turn_id: str, expected: set[str], target: str, checkpoint: dict, revoke_worker_tokens: bool = False) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT status FROM agent_turns WHERE turn_id=?",
                (turn_id,),
            ).fetchone()
            current = row["status"] if row else "missing"
            if row is None or current not in expected:
                raise AgentStateConflict(turn_id, current, expected)
            now = _now_iso()
            conn.execute(
                """
                UPDATE agent_turns
                SET status=?, checkpoint_json=?, updated_at=?
                WHERE turn_id=?
                """,
                (target, json.dumps(checkpoint or {}, ensure_ascii=False), now, turn_id),
            )
            self.append_event(turn_id, "turn_status", {"status": target}, conn=conn)
            if revoke_worker_tokens:
                self.revoke_worker_tokens_for_turn(turn_id, conn=conn)
        return self.get_turn(turn_id)

    def save_worker_token(self, token: str, session_id: str, turn_id: str, process_id: str, expires_in: int = 300) -> dict:
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(seconds=int(expires_in or 0))).isoformat()
        digest = _worker_token_digest(token)
        with self._connect() as conn:
            self._cleanup_expired_worker_tokens(conn)
            columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(agent_worker_tokens)").fetchall()}
            insert_columns = ["session_id", "turn_id", "process_id", "scope", "bootstrap_consumed_at", "revoked_at", "expires_at", "created_at"]
            values = [session_id, turn_id, str(process_id or ""), "agent_worker", None, None, expires_at, now]
            if "token_digest" in columns:
                insert_columns.insert(0, "token_digest")
                values.insert(0, digest)
            if "token" in columns:
                insert_columns.insert(0, "token")
                values.insert(0, digest)
            placeholders = ",".join("?" for _ in insert_columns)
            conn.execute(
                f"INSERT INTO agent_worker_tokens({','.join(insert_columns)}) VALUES({placeholders})",
                values,
            )
        return {
            "token": token,
            "session_id": session_id,
            "turn_id": turn_id,
            "process_id": str(process_id or ""),
            "expires_at": expires_at,
        }

    def _cleanup_expired_worker_tokens(self, conn: sqlite3.Connection) -> None:
        conn.execute("DELETE FROM agent_worker_tokens WHERE expires_at < ?", (_now_iso(),))

    def _worker_token_row(self, conn: sqlite3.Connection, token: str) -> tuple[sqlite3.Row, str]:
        digest = _worker_token_digest(token)
        self._cleanup_expired_worker_tokens(conn)
        columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info(agent_worker_tokens)").fetchall()}
        row = None
        if "token_digest" in columns:
            row = conn.execute(
                "SELECT * FROM agent_worker_tokens WHERE token_digest=?",
                (digest,),
            ).fetchone()
        if row is None and "token" in columns:
            row = conn.execute(
                "SELECT * FROM agent_worker_tokens WHERE token=?",
                (digest,),
            ).fetchone()
        if row is None:
            raise PermissionError("worker token not found")
        stored_digest = row["token_digest"] if "token_digest" in row.keys() and row["token_digest"] else row["token"]
        if not hmac.compare_digest(str(stored_digest or ""), digest):
            raise PermissionError("worker token not found")
        return row, digest

    def _worker_binding_from_row(self, row: sqlite3.Row, allow_revoked: bool = False) -> dict:
        if row["scope"] != "agent_worker":
            raise PermissionError("worker token scope mismatch")
        if row["revoked_at"] and not allow_revoked:
            raise PermissionError("worker token revoked")
        if _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
            raise TimeoutError("worker token expired")
        return {
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "process_id": row["process_id"],
            "bootstrap_consumed_at": row["bootstrap_consumed_at"],
            "expires_at": row["expires_at"],
            "scope": row["scope"],
            "revoked": bool(row["revoked_at"]),
        }

    def validate_worker_token(self, token: str, turn_id: str) -> dict:
        with self._connect() as conn:
            row, _digest = self._worker_token_row(conn, token)
        if row["turn_id"] != turn_id:
            raise PermissionError("worker token binding mismatch")
        return self._worker_binding_from_row(row)

    def resolve_worker_token(self, token: str, allow_revoked: bool = False) -> dict:
        with self._connect() as conn:
            row, _digest = self._worker_token_row(conn, token)
        return self._worker_binding_from_row(row, allow_revoked=allow_revoked)

    def consume_worker_bootstrap(self, token: str, turn_id: str) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row, digest = self._worker_token_row(conn, token)
            if row["turn_id"] != turn_id:
                raise PermissionError("worker token binding mismatch")
            if row["bootstrap_consumed_at"]:
                raise PermissionError("worker bootstrap token already consumed")
            binding = self._worker_binding_from_row(row)
            now = _now_iso()
            columns = {str(info["name"]) for info in conn.execute("PRAGMA table_info(agent_worker_tokens)").fetchall()}
            if "token_digest" in columns:
                conn.execute(
                    "UPDATE agent_worker_tokens SET bootstrap_consumed_at=? WHERE token_digest=? AND bootstrap_consumed_at IS NULL",
                    (now, digest),
                )
            else:
                conn.execute(
                    "UPDATE agent_worker_tokens SET bootstrap_consumed_at=? WHERE token=? AND bootstrap_consumed_at IS NULL",
                    (now, digest),
                )
            return binding

    def append_worker_event(
        self,
        turn_id: str,
        event_id: str,
        event_type: str,
        payload: dict,
        idempotency_key: str = "",
    ) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = None
            if event_id:
                existing = conn.execute("SELECT * FROM agent_events WHERE event_id=?", (event_id,)).fetchone()
            if existing is None and idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM agent_events WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
            if existing is not None:
                if existing["turn_id"] != turn_id:
                    raise AgentIdempotencyConflict("worker event idempotency key belongs to a different turn")
                return self._event_from_row(existing)
            turn_exists = conn.execute("SELECT 1 FROM agent_turns WHERE turn_id=?", (turn_id,)).fetchone()
            if turn_exists is None:
                raise KeyError(turn_id)
            sequence = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM agent_events WHERE turn_id=?",
                (turn_id,),
            ).fetchone()[0]
            created_at = _now_iso()
            final_event_id = str(event_id or f"event-{uuid4().hex}")
            conn.execute(
                """
                INSERT INTO agent_events(
                    event_id, turn_id, sequence, event_type, payload_json, idempotency_key, created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    final_event_id,
                    turn_id,
                    sequence,
                    event_type,
                    json.dumps(payload or {}, ensure_ascii=False),
                    str(idempotency_key or "") or None,
                    created_at,
                ),
            )
            row = conn.execute("SELECT * FROM agent_events WHERE event_id=?", (final_event_id,)).fetchone()
        return self._event_from_row(row)

    def revoke_worker_tokens_for_turn(self, turn_id: str, conn: sqlite3.Connection | None = None) -> int:
        owned = conn is None
        if owned:
            conn = self._connect()
        try:
            now = _now_iso()
            cursor = conn.execute(
                """
                UPDATE agent_worker_tokens
                SET revoked_at=COALESCE(revoked_at, ?)
                WHERE turn_id=?
                """,
                (now, turn_id),
            )
            if owned:
                conn.commit()
            return int(cursor.rowcount or 0)
        finally:
            if owned:
                conn.close()

    def list_events(self, turn_id: str, after_sequence: int = 0) -> list[dict]:
        with self._connect() as conn:
            turn_exists = conn.execute(
                "SELECT 1 FROM agent_turns WHERE turn_id=?",
                (turn_id,),
            ).fetchone()
            if turn_exists is None:
                raise KeyError(turn_id)
            rows = conn.execute(
                """
                SELECT * FROM agent_events
                WHERE turn_id=? AND sequence>?
                ORDER BY sequence ASC
                """,
                (turn_id, int(after_sequence or 0)),
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def get_latest_event(self, turn_id: str, event_type: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM agent_events
                WHERE turn_id=? AND event_type=?
                ORDER BY sequence DESC
                LIMIT 1
                """,
                (turn_id, event_type),
            ).fetchone()
        return self._event_from_row(row) if row is not None else None

    def reduce_plan_steps(self, turn_id: str) -> dict[str, dict]:
        status_rank = {
            "planned": 0,
            "awaiting_approval": 1,
            "running": 2,
            "blocked": 3,
            "failed": 3,
            "skipped": 3,
            "completed": 4,
        }
        reduced: dict[str, dict] = {}
        plan_event = self.get_latest_event(turn_id, "plan_created")
        plan = dict((plan_event or {}).get("payload") or {})
        for step in plan.get("steps") or []:
            if not isinstance(step, dict):
                continue
            step_id = str(step.get("step_id") or step.get("canonical_tool") or "").strip()
            if not step_id:
                continue
            reduced[step_id] = {
                "step_id": step_id,
                "canonical_tool": str(step.get("canonical_tool") or ""),
                "status": str(step.get("status") or "planned"),
                "evidence_refs": list(step.get("evidence_refs") or []),
                "output_refs": list(step.get("output_refs") or []),
                "tool_call_id": str(step.get("tool_call_id") or ""),
            }
        for event in self.list_events(turn_id):
            if event["type"] != "plan_step_updated":
                continue
            payload = dict(event.get("payload") or {})
            step_id = str(payload.get("step_id") or payload.get("canonical_tool") or "").strip()
            if not step_id:
                continue
            current = reduced.get(step_id, {
                "step_id": step_id,
                "canonical_tool": str(payload.get("canonical_tool") or ""),
                "status": "planned",
                "evidence_refs": [],
                "output_refs": [],
                "tool_call_id": "",
            })
            current_status = str(current.get("status") or "planned")
            next_status = str(payload.get("to_status") or payload.get("status") or "planned")
            if status_rank.get(next_status, 0) >= status_rank.get(current_status, 0):
                current["status"] = next_status
                current["canonical_tool"] = str(payload.get("canonical_tool") or current.get("canonical_tool") or "")
                current["tool_call_id"] = str(payload.get("tool_call_id") or current.get("tool_call_id") or "")
            current["evidence_refs"] = _unique_list([
                *(current.get("evidence_refs") or []),
                *(payload.get("evidence_refs") or []),
            ])
            current["output_refs"] = _unique_list([
                *(current.get("output_refs") or []),
                *(payload.get("output_refs") or []),
            ])
            reduced[step_id] = current
        return reduced

    def upsert_trust_profile(self, session_id: str, profile: dict) -> dict:
        now = _now_iso()
        trust_profile_id = f"trust-{uuid4().hex}"
        writable_roots = profile.get("writable_roots") if isinstance(profile.get("writable_roots"), list) else []
        denied_paths = profile.get("denied_paths") if isinstance(profile.get("denied_paths"), list) else []
        allowed_hosts = profile.get("allowed_hosts") if isinstance(profile.get("allowed_hosts"), list) else []
        hooks = profile.get("hooks") if isinstance(profile.get("hooks"), dict) else {}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_trust_profiles(
                    trust_profile_id, session_id, mode, workspace_root, writable_roots_json,
                    denied_paths_json, allowed_hosts_json, hooks_json, shell_policy, network_policy, destructive_policy,
                    max_runtime_seconds, max_output_bytes, checkpoint_policy,
                    created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(session_id) DO UPDATE SET
                    mode=excluded.mode,
                    workspace_root=excluded.workspace_root,
                    writable_roots_json=excluded.writable_roots_json,
                    denied_paths_json=excluded.denied_paths_json,
                    allowed_hosts_json=excluded.allowed_hosts_json,
                    hooks_json=excluded.hooks_json,
                    shell_policy=excluded.shell_policy,
                    network_policy=excluded.network_policy,
                    destructive_policy=excluded.destructive_policy,
                    max_runtime_seconds=excluded.max_runtime_seconds,
                    max_output_bytes=excluded.max_output_bytes,
                    checkpoint_policy=excluded.checkpoint_policy,
                    updated_at=excluded.updated_at
                """,
                (
                    trust_profile_id,
                    str(session_id or ""),
                    str(profile.get("mode") or "operator_safe"),
                    str(profile.get("workspace_root") or ""),
                    json.dumps(writable_roots, ensure_ascii=False, sort_keys=True),
                    json.dumps(denied_paths, ensure_ascii=False, sort_keys=True),
                    json.dumps(allowed_hosts, ensure_ascii=False, sort_keys=True),
                    json.dumps(hooks, ensure_ascii=False, sort_keys=True),
                    str(profile.get("shell_policy") or "deny"),
                    str(profile.get("network_policy") or "deny"),
                    str(profile.get("destructive_policy") or "approval_required"),
                    int(profile.get("max_runtime_seconds") or 120),
                    int(profile.get("max_output_bytes") or 20000),
                    str(profile.get("checkpoint_policy") or "before_write"),
                    now,
                    now,
                ),
            )
        return self.get_trust_profile(session_id)

    def append_audit(self, session_id: str, turn_id: str, action: str, payload: dict) -> dict:
        now = _now_iso()
        audit_id = f"audit-{uuid4().hex}"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_audit(audit_id, session_id, turn_id, action, payload_json, created_at)
                VALUES(?,?,?,?,?,?)
                """,
                (
                    audit_id,
                    str(session_id or ""),
                    str(turn_id or ""),
                    str(action or ""),
                    json.dumps(payload if isinstance(payload, dict) else {}, ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
        return {
            "audit_id": audit_id,
            "session_id": str(session_id or ""),
            "turn_id": str(turn_id or ""),
            "action": str(action or ""),
            "payload": payload if isinstance(payload, dict) else {},
            "created_at": now,
        }

    def get_trust_profile(self, session_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_trust_profiles WHERE session_id=?",
                (str(session_id or ""),),
            ).fetchone()
        if row is None:
            raise KeyError(session_id)
        return self._trust_profile_from_row(row)

    def create_permission_request(self, ticket: dict) -> dict:
        permission_id = str(ticket.get("permission_id") or f"perm-{uuid4().hex}")
        now = _now_iso()
        input_summary = ticket.get("input_summary") if isinstance(ticket.get("input_summary"), dict) else {}
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_permissions(
                    permission_id, session_id, turn_id, tool_call_id, tool_name,
                    summary, input_hash, input_summary_json, destructive, decision,
                    scope, decided_by, expires_at, consumed_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    permission_id,
                    str(ticket.get("session_id") or ""),
                    str(ticket.get("turn_id") or ""),
                    str(ticket.get("tool_call_id") or ""),
                    str(ticket.get("tool_name") or ""),
                    str(ticket.get("summary") or ""),
                    str(ticket.get("input_hash") or ""),
                    json.dumps(input_summary, ensure_ascii=False, sort_keys=True),
                    1 if ticket.get("destructive") else 0,
                    "pending",
                    str(ticket.get("scope") or "once"),
                    "",
                    str(ticket.get("expires_at") or ""),
                    str(ticket.get("consumed_at") or ""),
                    now,
                    now,
                ),
            )
        return self.get_permission_request(permission_id)

    def get_permission_request(self, permission_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_permissions WHERE permission_id=?",
                (str(permission_id or ""),),
            ).fetchone()
        if row is None:
            raise KeyError(permission_id)
        return self._permission_from_row(row)

    def decide_permission(self, permission_id: str, decision: str, scope: str = "once", decided_by: str = "user") -> dict:
        safe_decision = str(decision or "").strip()
        if safe_decision not in {"allow_once", "allow_session", "allow_project", "deny"}:
            raise ValueError("permission decision must be allow_once, allow_session, allow_project, or deny")
        safe_scope = str(scope or "once").strip()
        if safe_scope not in {"once", "session", "project", "none"}:
            raise ValueError("permission scope must be once, session, project, or none")
        if safe_decision == "deny" and safe_scope == "once":
            safe_scope = "none"
        now = _now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_permissions
                SET decision=?, scope=?, decided_by=?, updated_at=?
                WHERE permission_id=?
                """,
                (
                    safe_decision,
                    safe_scope,
                    str(decided_by or "user"),
                    now,
                    str(permission_id or ""),
                ),
            )
            if cursor.rowcount == 0:
                raise KeyError(permission_id)
        return self.get_permission_request(permission_id)

    def find_permission_grant(self, session_id: str, tool_name: str, input_hash: str, tool_call_id: str = "") -> dict | None:
        with self.transaction(immediate=True) as conn:
            row = conn.execute(
                """
                SELECT *
                FROM agent_permissions
                WHERE session_id=?
                  AND tool_name=?
                  AND input_hash=?
                  AND decision IN ('allow_once', 'allow_session', 'allow_project')
                  AND (
                    scope IN ('session', 'project')
                    OR (scope='once' AND (consumed_at IS NULL OR consumed_at=''))
                  )
                ORDER BY
                  CASE scope
                    WHEN 'project' THEN 3
                    WHEN 'session' THEN 2
                    ELSE 1
                  END DESC,
                  updated_at DESC
                LIMIT 1
                """,
                (str(session_id or ""), str(tool_name or ""), str(input_hash or "")),
            ).fetchone()
            if row is not None and row["scope"] == "once":
                consumed_at = _now_iso()
                cursor = conn.execute(
                    """
                    UPDATE agent_permissions
                    SET consumed_at=?, updated_at=?
                    WHERE permission_id=? AND (consumed_at IS NULL OR consumed_at='')
                    """,
                    (consumed_at, consumed_at, row["permission_id"]),
                )
                if cursor.rowcount == 0:
                    return None
        return None if row is None else self._permission_from_row(row)

    def find_permission_request(self, session_id: str, turn_id: str, tool_name: str, input_hash: str, tool_call_id: str = "") -> dict | None:
        params = [str(session_id or ""), str(turn_id or ""), str(tool_name or ""), str(input_hash or ""), str(tool_call_id or "")]
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM agent_permissions
                WHERE session_id=?
                  AND turn_id=?
                  AND tool_name=?
                  AND input_hash=?
                  AND decision='pending'
                ORDER BY CASE WHEN tool_call_id=? THEN 0 ELSE 1 END, created_at DESC
                LIMIT 1
                """,
                tuple(params),
            ).fetchone()
        return None if row is None else self._permission_from_row(row)

    def find_permission_denial(self, session_id: str, turn_id: str, tool_name: str, input_hash: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT *
                FROM agent_permissions
                WHERE session_id=?
                  AND turn_id=?
                  AND tool_name=?
                  AND input_hash=?
                  AND decision='deny'
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (str(session_id or ""), str(turn_id or ""), str(tool_name or ""), str(input_hash or "")),
            ).fetchone()
        return None if row is None else self._permission_from_row(row)

    def create_workspace_checkpoint(
        self,
        session_id: str,
        root: str,
        files: list[dict],
        diff_stat: dict,
        reason: str = "",
        tool_call_id: str = "",
        checkpoint_id: str = "",
        git_head: str = "",
        snapshot_version: int = 0,
        rollback_status: str = "unavailable",
    ) -> dict:
        checkpoint_id = str(checkpoint_id or self.new_workspace_checkpoint_id())
        now = _now_iso()
        safe_files = files if isinstance(files, list) else []
        safe_diff_stat = diff_stat if isinstance(diff_stat, dict) else {}
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO agent_workspace_checkpoints(
                    checkpoint_id, session_id, goal_id, root, git_head, diff_stat_json,
                    files_json, reason, snapshot_version, rollback_status, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    checkpoint_id,
                    str(session_id or ""),
                    "",
                    str(root or ""),
                    str(git_head or ""),
                    json.dumps(safe_diff_stat, ensure_ascii=False, sort_keys=True),
                    json.dumps(safe_files, ensure_ascii=False, sort_keys=True),
                    str(reason or ""),
                    int(snapshot_version or 0),
                    str(rollback_status or "unavailable"),
                    now,
                ),
            )
            for item in safe_files:
                if not isinstance(item, dict):
                    continue
                conn.execute(
                    """
                    INSERT INTO agent_workspace_changes(
                        change_id, checkpoint_id, tool_call_id, path, operation,
                        old_hash, new_hash, lines_added, lines_removed, diff_ref, created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        f"wchg-{uuid4().hex}",
                        checkpoint_id,
                        str(tool_call_id or ""),
                        str(item.get("path") or ""),
                        str(item.get("operation") or ""),
                        str(item.get("old_hash") or ""),
                        str(item.get("new_hash") or ""),
                        int(item.get("lines_added") or 0),
                        int(item.get("lines_removed") or 0),
                        str(item.get("diff_ref") or ""),
                        now,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                (checkpoint_id,),
            ).fetchone()
        return self._workspace_checkpoint_from_row(row)

    def new_workspace_checkpoint_id(self) -> str:
        return f"wcp-{uuid4().hex}"

    def get_workspace_checkpoint(self, checkpoint_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                (str(checkpoint_id or ""),),
            ).fetchone()
        if row is None:
            raise KeyError(checkpoint_id)
        return self._workspace_checkpoint_from_row(row)

    def claim_workspace_rollback(self, checkpoint_id: str, session_id: str, tool_call_id: str) -> dict:
        now = _now_iso()
        with self.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                (str(checkpoint_id or ""),),
            ).fetchone()
            if row is None:
                raise KeyError(checkpoint_id)
            checkpoint = self._workspace_checkpoint_from_row(row)
            if checkpoint["session_id"] != str(session_id or ""):
                return {"checkpoint": checkpoint, "should_execute": True, "result": {}}
            status = checkpoint.get("rollback_status") or "unavailable"
            if status == "rolling_back":
                return {"checkpoint": checkpoint, "should_execute": False, "result": self._workspace_rollback_in_progress_result(checkpoint)}
            if status in {"restored", "partial_refused", "blocked", "unavailable"}:
                return {"checkpoint": checkpoint, "should_execute": False, "result": checkpoint.get("rollback_result") or {
                    "checkpoint_id": checkpoint["checkpoint_id"],
                    "summary": "Checkpoint rollback is unavailable.",
                    "files": checkpoint.get("files", []),
                    "diff_stat": checkpoint.get("diff_stat", {}),
                    "rollback_available": False,
                    "rollback_status": status,
                    "restored_count": 0,
                    "refused_count": len(checkpoint.get("files", [])) if status == "unavailable" else 0,
                }}
            cursor = conn.execute(
                """
                UPDATE agent_workspace_checkpoints
                SET rollback_status='rolling_back', rollback_tool_call_id=?, rollback_claimed_at=?
                WHERE checkpoint_id=? AND session_id=? AND rollback_status='available'
                """,
                (str(tool_call_id or ""), now, str(checkpoint_id or ""), str(session_id or "")),
            )
            if cursor.rowcount == 0:
                row = conn.execute(
                    "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                    (str(checkpoint_id or ""),),
                ).fetchone()
                checkpoint = self._workspace_checkpoint_from_row(row)
                if checkpoint.get("rollback_status") == "rolling_back":
                    return {"checkpoint": checkpoint, "should_execute": False, "result": self._workspace_rollback_in_progress_result(checkpoint)}
                return {"checkpoint": checkpoint, "should_execute": False, "result": checkpoint.get("rollback_result") or {}}
            row = conn.execute(
                "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                (str(checkpoint_id or ""),),
            ).fetchone()
            return {"checkpoint": self._workspace_checkpoint_from_row(row), "should_execute": True, "result": {}}

    def finish_workspace_rollback(
        self,
        checkpoint_id: str,
        session_id: str,
        tool_call_id: str,
        status: str,
        result: dict,
        audit_turn_id: str = "",
    ) -> dict:
        now = _now_iso()
        safe_status = str(status or "blocked")
        safe_result = result if isinstance(result, dict) else {}
        with self.transaction(immediate=True) as conn:
            cursor = conn.execute(
                """
                UPDATE agent_workspace_checkpoints
                SET rollback_status=?, rollback_result_json=?, rollback_tool_call_id=?, rolled_back_at=?
                WHERE checkpoint_id=? AND session_id=? AND rollback_status='rolling_back'
                """,
                (
                    safe_status,
                    json.dumps(safe_result, ensure_ascii=False, sort_keys=True),
                    str(tool_call_id or ""),
                    now,
                    str(checkpoint_id or ""),
                    str(session_id or ""),
                ),
            )
            if cursor.rowcount:
                try:
                    conn.execute(
                        """
                        INSERT INTO agent_audit(audit_id, session_id, turn_id, action, payload_json, created_at)
                        VALUES(?,?,?,?,?,?)
                        """,
                        (
                            f"audit-{uuid4().hex}",
                            str(session_id or ""),
                            str(audit_turn_id or ""),
                            "workspace.rollback",
                            json.dumps({
                                "checkpoint_id": str(checkpoint_id or ""),
                                "status": safe_status,
                                "restored_count": int(safe_result.get("restored_count") or 0),
                                "refused_count": int(safe_result.get("refused_count") or 0),
                                "files": [
                                    {
                                        "path": item.get("path", ""),
                                        "old_hash": item.get("old_hash", ""),
                                        "new_hash": item.get("new_hash", ""),
                                        "rollback_disposition": item.get("rollback_disposition", ""),
                                    }
                                    for item in safe_result.get("files", [])
                                    if isinstance(item, dict)
                                ],
                            }, ensure_ascii=False, sort_keys=True),
                            now,
                        ),
                    )
                except sqlite3.IntegrityError:
                    pass
            row = conn.execute(
                "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                (str(checkpoint_id or ""),),
            ).fetchone()
        checkpoint = self._workspace_checkpoint_from_row(row)
        return checkpoint.get("rollback_result") or safe_result

    def bind_workspace_rollback_event(self, checkpoint_id: str, event_id: str) -> dict:
        with self.transaction(immediate=True) as conn:
            conn.execute(
                """
                UPDATE agent_workspace_checkpoints
                SET rollback_event_id=CASE WHEN rollback_event_id='' THEN ? ELSE rollback_event_id END
                WHERE checkpoint_id=?
                """,
                (str(event_id or ""), str(checkpoint_id or "")),
            )
            row = conn.execute(
                "SELECT * FROM agent_workspace_checkpoints WHERE checkpoint_id=?",
                (str(checkpoint_id or ""),),
            ).fetchone()
        if row is None:
            raise KeyError(checkpoint_id)
        return self._workspace_checkpoint_from_row(row)

    def _workspace_rollback_in_progress_result(self, checkpoint: dict) -> dict:
        return {
            "checkpoint_id": checkpoint.get("checkpoint_id", ""),
            "summary": "Workspace rollback is already in progress.",
            "files": [],
            "diff_stat": {"files_changed": 0, "lines_added": 0, "lines_removed": 0},
            "rollback_available": False,
            "rollback_status": "rolling_back",
            "restored_count": 0,
            "refused_count": 0,
        }

    def list_workspace_checkpoints(self, session_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM agent_workspace_checkpoints
                WHERE session_id=?
                ORDER BY created_at ASC
                """,
                (str(session_id or ""),),
            ).fetchall()
        return [self._workspace_checkpoint_from_row(row) for row in rows]

    def create_shell_task(
        self,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        cwd: str,
        command_summary: str,
        process_id: int = 0,
        process_generation: str = "",
    ) -> dict:
        shell_task_id = f"sh-{uuid4().hex}"
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_shell_tasks(
                    shell_task_id, session_id, turn_id, tool_call_id, cwd,
                    command_summary, status, started_at, completed_at, exit_code,
                    output_ref, output_json, truncated, process_id, process_generation
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    shell_task_id,
                    str(session_id or ""),
                    str(turn_id or ""),
                    str(tool_call_id or ""),
                    str(cwd or "."),
                    str(command_summary or "")[:500],
                    "running",
                    now,
                    "",
                    0,
                    "",
                    "{}",
                    0,
                    int(process_id or 0),
                    str(process_generation or ""),
                ),
            )
        return self.get_shell_task(shell_task_id)

    def set_shell_task_process(self, shell_task_id: str, process_id: int, process_generation: str) -> dict:
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_shell_tasks
                SET process_id=?, process_generation=?
                WHERE shell_task_id=?
                """,
                (int(process_id or 0), str(process_generation or ""), str(shell_task_id or "")),
            )
            if cursor.rowcount == 0:
                raise KeyError(shell_task_id)
        return self.get_shell_task(shell_task_id)

    def update_shell_task_output(self, shell_task_id: str, output: str, truncated: bool, status: str = "", exit_code: int | None = None) -> dict:
        safe_status = str(status or "").strip()
        if safe_status and safe_status not in {"running", "completed", "failed", "timeout", "killed", "orphaned"}:
            raise ValueError("shell task status is invalid")
        output_payload = {"output": str(output or "")}
        assignments = ["output_json=?", "truncated=?"]
        values: list = [json.dumps(output_payload, ensure_ascii=False), 1 if truncated else 0]
        if safe_status:
            assignments.append("status=?")
            values.append(safe_status)
        if exit_code is not None:
            assignments.append("exit_code=?")
            values.append(int(exit_code or 0))
        values.append(str(shell_task_id or ""))
        with self._connect() as conn:
            cursor = conn.execute(
                f"""
                UPDATE agent_shell_tasks
                SET {", ".join(assignments)}
                WHERE shell_task_id=?
                """,
                values,
            )
            if cursor.rowcount == 0:
                raise KeyError(shell_task_id)
        return self.get_shell_task(shell_task_id)

    def finish_shell_task(self, shell_task_id: str, status: str, exit_code: int, output: str, truncated: bool) -> dict:
        safe_status = str(status or "")
        if safe_status not in {"completed", "failed", "timeout", "killed", "orphaned"}:
            raise ValueError("shell task status must be completed, failed, timeout, killed, or orphaned")
        now = _now_iso()
        output_payload = {"output": str(output or "")}
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_shell_tasks
                SET status=?, completed_at=?, exit_code=?, output_json=?, truncated=?
                WHERE shell_task_id=?
                """,
                (
                    safe_status,
                    now,
                    int(exit_code or 0),
                    json.dumps(output_payload, ensure_ascii=False),
                    1 if truncated else 0,
                    str(shell_task_id or ""),
                ),
            )
            if cursor.rowcount == 0:
                raise KeyError(shell_task_id)
        return self.get_shell_task(shell_task_id)

    def get_shell_task(self, shell_task_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_shell_tasks WHERE shell_task_id=?",
                (str(shell_task_id or ""),),
            ).fetchone()
        if row is None:
            raise KeyError(shell_task_id)
        return self._shell_task_from_row(row)

    def list_shell_tasks(self, session_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM agent_shell_tasks
                WHERE session_id=?
                ORDER BY started_at ASC
                """,
                (str(session_id or ""),),
            ).fetchall()
        return [self._shell_task_from_row(row) for row in rows]

    def recover_running_shell_tasks(self, current_generation: str) -> list[dict]:
        now = _now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM agent_shell_tasks
                WHERE status='running'
                  AND COALESCE(process_generation, '') != ?
                ORDER BY started_at ASC
                """,
                (str(current_generation or ""),),
            ).fetchall()
            for row in rows:
                output = _json_loads(row["output_json"])
                text = str(output.get("output") or "")
                if text:
                    text = f"{text}\n[process orphaned after gateway restart]"
                else:
                    text = "[process orphaned after gateway restart]"
                conn.execute(
                    """
                    UPDATE agent_shell_tasks
                    SET status='orphaned', completed_at=?, exit_code=-1, output_json=?, truncated=?
                    WHERE shell_task_id=?
                    """,
                    (
                        now,
                        json.dumps({"output": text}, ensure_ascii=False),
                        int(row["truncated"] or 0),
                        row["shell_task_id"],
                    ),
                )
        return [self.get_shell_task(row["shell_task_id"]) for row in rows]

    def create_memory(self, session_id: str, memory: dict) -> dict:
        memory_id = str(memory.get("memory_id") or f"mem-{uuid4().hex}")
        now = _now_iso()
        confidence = float(memory.get("confidence") if memory.get("confidence") is not None else 0.8)
        confidence = max(0.0, min(1.0, confidence))
        idempotency_key = str(memory.get("idempotency_key") or "").strip()
        provenance = memory.get("provenance") if isinstance(memory.get("provenance"), dict) else {}
        with self._connect() as conn:
            if idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM agent_memories WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
                if existing is not None:
                    if existing["session_id"] != str(session_id or ""):
                        raise AgentIdempotencyConflict("memory idempotency key belongs to another session")
                    existing_payload = self._memory_from_row(existing)
                    if _canonical_memory_payload(session_id, existing_payload) != _canonical_memory_payload(session_id, memory):
                        raise AgentIdempotencyConflict("memory idempotency key reused with different payload")
                    return self._memory_from_row(existing)
            conn.execute(
                """
                INSERT INTO agent_memories(
                    memory_id, session_id, scope, kind, content, summary, source_ref,
                    confidence, source_goal_id, source_review_id, provenance_json, idempotency_key,
                    expires_at, deleted_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    memory_id,
                    str(session_id or ""),
                    str(memory.get("scope") or "workflow")[:40],
                    str(memory.get("kind") or "workflow")[:80],
                    str(memory.get("content") or "")[:4000],
                    str(memory.get("summary") or "")[:1000],
                    str(memory.get("source_ref") or "")[:240],
                    confidence,
                    str(memory.get("source_goal_id") or "")[:160],
                    str(memory.get("source_review_id") or "")[:160],
                    json.dumps(provenance, ensure_ascii=False, sort_keys=True),
                    idempotency_key or None,
                    str(memory.get("expires_at") or ""),
                    "",
                    now,
                    now,
                ),
            )
        return self.get_memory(memory_id)

    def get_memory(self, memory_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_memories WHERE memory_id=?",
                (str(memory_id or ""),),
            ).fetchone()
        if row is None:
            raise KeyError(memory_id)
        return self._memory_from_row(row)

    def list_memories(self, session_id: str, kind: str = "", include_deleted: bool = False, limit: int = 100) -> list[dict]:
        clauses = ["session_id=?"]
        params: list = [str(session_id or "")]
        if kind:
            clauses.append("kind=?")
            params.append(str(kind or ""))
        if not include_deleted:
            clauses.append("(deleted_at IS NULL OR deleted_at='')")
        params.append(max(1, min(int(limit or 100), 500)))
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT *
                FROM agent_memories
                WHERE {" AND ".join(clauses)}
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [self._memory_from_row(row) for row in rows]

    def forget_memory(self, session_id: str, memory_id: str) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_memories
                SET deleted_at=?, updated_at=?
                WHERE session_id=? AND memory_id=? AND (deleted_at IS NULL OR deleted_at='')
                """,
                (now, now, str(session_id or ""), str(memory_id or "")),
            )
            if cursor.rowcount == 0:
                raise KeyError(memory_id)
        return self.get_memory(memory_id)

    def upsert_persona(self, session_id: str, persona: dict) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_personas(
                    session_id, display_name, tone, interaction_rules_json, user_preferences_json, updated_at
                ) VALUES(?,?,?,?,?,?)
                ON CONFLICT(session_id) DO UPDATE SET
                    display_name=excluded.display_name,
                    tone=excluded.tone,
                    interaction_rules_json=excluded.interaction_rules_json,
                    user_preferences_json=excluded.user_preferences_json,
                    updated_at=excluded.updated_at
                """,
                (
                    str(session_id or ""),
                    str(persona.get("display_name") or "抓虾运营智能体")[:120],
                    str(persona.get("tone") or "pragmatic")[:80],
                    json.dumps(list(persona.get("interaction_rules") or []), ensure_ascii=False),
                    json.dumps(list(persona.get("user_preferences") or []), ensure_ascii=False),
                    now,
                ),
            )
        return self.get_persona(session_id)

    def get_persona(self, session_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_personas WHERE session_id=?",
                (str(session_id or ""),),
            ).fetchone()
        return None if row is None else self._persona_from_row(row)

    def upsert_soul_policy(self, session_id: str, policy: dict) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_soul_policies(
                    session_id, principles_json, refusal_rules_json, escalation_rules_json, review_rules_json, updated_at
                ) VALUES(?,?,?,?,?,?)
                ON CONFLICT(session_id) DO UPDATE SET
                    principles_json=excluded.principles_json,
                    refusal_rules_json=excluded.refusal_rules_json,
                    escalation_rules_json=excluded.escalation_rules_json,
                    review_rules_json=excluded.review_rules_json,
                    updated_at=excluded.updated_at
                """,
                (
                    str(session_id or ""),
                    json.dumps(list(policy.get("principles") or []), ensure_ascii=False),
                    json.dumps(list(policy.get("refusal_rules") or []), ensure_ascii=False),
                    json.dumps(list(policy.get("escalation_rules") or []), ensure_ascii=False),
                    json.dumps(list(policy.get("review_rules") or []), ensure_ascii=False),
                    now,
                ),
            )
        return self.get_soul_policy(session_id)

    def get_soul_policy(self, session_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_soul_policies WHERE session_id=?",
                (str(session_id or ""),),
            ).fetchone()
        return None if row is None else self._soul_policy_from_row(row)

    def recover_interrupted_turns(self) -> list[dict]:
        recovered = []
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """
                SELECT *
                FROM agent_turns
                WHERE status IN ('queued', 'running', 'awaiting_input', 'awaiting_approval')
                ORDER BY created_at ASC
                """
            ).fetchall()
            for row in rows:
                checkpoint = _json_loads(row["checkpoint_json"])
                checkpoint["recovered_from_status"] = row["status"]
                checkpoint["recovery_reason"] = "backend_restarted"
                now = _now_iso()
                conn.execute(
                    """
                    UPDATE agent_turns
                    SET status='interrupted', checkpoint_json=?, updated_at=?
                    WHERE turn_id=?
                    """,
                    (json.dumps(checkpoint, ensure_ascii=False), now, row["turn_id"]),
                )
                self.revoke_worker_tokens_for_turn(row["turn_id"], conn=conn)
                self.append_event(
                    row["turn_id"],
                    "turn_status",
                    {"status": "interrupted", "recovered_from_status": row["status"]},
                    conn=conn,
                )
                recovered.append(self._turn_from_row({**dict(row), "status": "interrupted", "checkpoint_json": json.dumps(checkpoint)}))
        return recovered

    def list_active_turns(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM agent_turns
                WHERE status IN ('queued', 'running', 'awaiting_input', 'awaiting_approval')
                ORDER BY created_at ASC
                """
            ).fetchall()
        return [self._turn_from_row(row) for row in rows]

    def replace_capability_catalog(self, nodes: list[dict]) -> list[dict]:
        now = _now_iso()
        prepared: list[dict] = []
        seen: set[str] = set()
        for raw_node in nodes or []:
            node = raw_node.model_dump(mode="json") if hasattr(raw_node, "model_dump") else dict(raw_node)
            capability_id = str(node.get("capability_id") or "").strip()
            if not capability_id:
                raise ValueError("capability_id is required")
            if capability_id in seen:
                raise ValueError(f"duplicate capability_id: {capability_id}")
            seen.add(capability_id)
            node["capability_id"] = capability_id
            node["updated_at"] = now
            prepared.append(node)

        with self.transaction(immediate=True) as conn:
            conn.execute(
                "CREATE TEMP TABLE capability_refresh_ids(capability_id TEXT PRIMARY KEY)"
            )
            conn.executemany(
                "INSERT INTO capability_refresh_ids(capability_id) VALUES(?)",
                [(node["capability_id"],) for node in prepared],
            )
            conn.executemany(
                """
                INSERT INTO agent_capabilities(
                    capability_id, source, adapter_id, task_id, title, platform,
                    platform_aliases_json, domains_json, object_types_json, actions_json,
                    input_schema_json, output_schema_json, browser_required,
                    risk_json, prerequisites_json, evidence_examples_json,
                    profile_hash, node_hash, execution_fingerprint,
                    available, availability_reason, reliability_score, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(capability_id) DO UPDATE SET
                    source=excluded.source,
                    adapter_id=excluded.adapter_id,
                    task_id=excluded.task_id,
                    title=excluded.title,
                    platform=excluded.platform,
                    platform_aliases_json=excluded.platform_aliases_json,
                    domains_json=excluded.domains_json,
                    object_types_json=excluded.object_types_json,
                    actions_json=excluded.actions_json,
                    input_schema_json=excluded.input_schema_json,
                    output_schema_json=excluded.output_schema_json,
                    browser_required=excluded.browser_required,
                    risk_json=excluded.risk_json,
                    prerequisites_json=excluded.prerequisites_json,
                    evidence_examples_json=excluded.evidence_examples_json,
                    profile_hash=excluded.profile_hash,
                    node_hash=excluded.node_hash,
                    execution_fingerprint=excluded.execution_fingerprint,
                    available=excluded.available,
                    availability_reason=excluded.availability_reason,
                    reliability_score=CASE
                        WHEN agent_capabilities.profile_hash=excluded.profile_hash
                        THEN agent_capabilities.reliability_score
                        ELSE excluded.reliability_score
                    END,
                    updated_at=CASE
                        WHEN agent_capabilities.profile_hash=excluded.profile_hash
                         AND agent_capabilities.node_hash=excluded.node_hash
                        THEN agent_capabilities.updated_at
                        ELSE excluded.updated_at
                    END
                """,
                [
                    (
                        node["capability_id"],
                        str(node.get("source") or ""),
                        str(node.get("adapter_id") or ""),
                        str(node.get("task_id") or ""),
                        str(node.get("title") or node["capability_id"]),
                        str(node.get("platform") or ""),
                        json.dumps(node.get("platform_aliases") or [], ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("domains") or [], ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("object_types") or [], ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("actions") or [], ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("input_schema") or {}, ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("output_schema") or {}, ensure_ascii=False, sort_keys=True),
                        int(bool(node.get("browser_required"))),
                        json.dumps(node.get("risk_profile") or {}, ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("prerequisites") or [], ensure_ascii=False, sort_keys=True),
                        json.dumps(node.get("evidence_examples") or [], ensure_ascii=False, sort_keys=True),
                        str(node.get("profile_hash") or ""),
                        str(node.get("node_hash") or ""),
                        str(node.get("execution_fingerprint") or ""),
                        int(bool(node.get("available", True))),
                        str(node.get("availability_reason") or ""),
                        float(node.get("reliability_score") if node.get("reliability_score") is not None else 0.5),
                        now,
                    )
                    for node in prepared
                ],
            )
            conn.execute(
                """
                DELETE FROM agent_capabilities
                WHERE capability_id NOT IN (
                    SELECT capability_id FROM capability_refresh_ids
                )
                """
            )
        return self.list_capabilities(limit=max(1, len(prepared))) if prepared else []

    def list_capabilities(self, source: str = "", limit: int = 500) -> list[dict]:
        bounded_limit = max(1, min(int(limit or 500), 5000))
        source_filter = str(source or "").strip()
        sql = "SELECT * FROM agent_capabilities"
        params: list[object] = []
        if source_filter:
            sql += " WHERE source=?"
            params.append(source_filter)
        sql += " ORDER BY capability_id ASC LIMIT ?"
        params.append(bounded_limit)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._capability_from_row(row) for row in rows]

    def get_capability(self, capability_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_capabilities WHERE capability_id=?",
                (str(capability_id or ""),),
            ).fetchone()
        return self._capability_from_row(row) if row is not None else None

    def create_schedule_preview(self, preview: dict) -> dict:
        now = _now_iso()
        payload = dict(preview or {})
        preview_id = str(payload.get("preview_id") or "").strip()
        if not preview_id:
            raise ValueError("preview_id is required")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_schedule_previews(
                    preview_id, session_id, goal_id, plan_id, schedule_uid,
                    capability_id, payload_json, params_json, params_summary_json,
                    state, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(preview_id) DO UPDATE SET
                    payload_json=excluded.payload_json,
                    params_json=excluded.params_json,
                    params_summary_json=excluded.params_summary_json,
                    updated_at=excluded.updated_at
                """,
                (
                    preview_id,
                    str(payload.get("session_id") or ""),
                    str(payload.get("goal_id") or ""),
                    str(payload.get("plan_id") or ""),
                    str(payload.get("schedule_uid") or ""),
                    str(payload.get("capability_id") or ""),
                    json.dumps(payload.get("payload") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(payload.get("params") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(payload.get("params_summary") or {}, ensure_ascii=False, sort_keys=True),
                    str(payload.get("state") or "previewed"),
                    now,
                    now,
                ),
            )
        row = self.get_schedule_preview(preview_id)
        if row is None:
            raise KeyError(preview_id)
        return row

    def get_schedule_preview(self, preview_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_schedule_previews WHERE preview_id=?",
                (str(preview_id or "").strip(),),
            ).fetchone()
        if row is None:
            return None
        return {
            "preview_id": row["preview_id"],
            "session_id": row["session_id"],
            "goal_id": row["goal_id"],
            "plan_id": row["plan_id"],
            "schedule_uid": row["schedule_uid"],
            "capability_id": row["capability_id"],
            "payload": _json_loads(row["payload_json"]),
            "params": _json_loads(row["params_json"]),
            "params_summary": _json_loads(row["params_summary_json"]),
            "state": row["state"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def find_schedule_binding_by_preview(self, preview_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_schedule_bindings WHERE preview_id=? ORDER BY created_at ASC LIMIT 1",
                (str(preview_id or "").strip(),),
            ).fetchone()
        return self._schedule_binding_from_row(row) if row is not None else None

    def get_schedule_binding(self, schedule_uid: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_schedule_bindings WHERE schedule_uid=?",
                (str(schedule_uid or "").strip(),),
            ).fetchone()
        return self._schedule_binding_from_row(row) if row is not None else None

    def create_schedule_binding(self, binding: dict) -> dict:
        payload = dict(binding or {})
        schedule_uid = str(payload.get("schedule_uid") or "").strip()
        if not schedule_uid:
            raise ValueError("schedule_uid is required")
        existing = self.get_schedule_binding(schedule_uid)
        if existing:
            conflict_fields = [
                "preview_id",
                "approval_id",
                "capability_id",
                "capability_profile_hash",
                "capability_node_hash",
                "task_execution_fingerprint",
            ]
            for field in conflict_fields:
                if str(existing.get(field) or "") != str(payload.get(field) or ""):
                    raise ValueError(f"schedule binding conflict: {field}")
            return existing
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_schedule_bindings(
                    schedule_uid, session_id, goal_id, plan_id, capability_id,
                    skill_id, adapter_id, task_id, capability_profile_hash,
                    capability_node_hash, task_execution_fingerprint, approval_id,
                    preview_id, params_summary_json, heartbeat_policy_json,
                    state, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    schedule_uid,
                    str(payload.get("session_id") or ""),
                    str(payload.get("goal_id") or ""),
                    str(payload.get("plan_id") or ""),
                    str(payload.get("capability_id") or ""),
                    str(payload.get("skill_id") or ""),
                    str(payload.get("adapter_id") or ""),
                    str(payload.get("task_id") or ""),
                    str(payload.get("capability_profile_hash") or ""),
                    str(payload.get("capability_node_hash") or ""),
                    str(payload.get("task_execution_fingerprint") or ""),
                    str(payload.get("approval_id") or ""),
                    str(payload.get("preview_id") or ""),
                    json.dumps(payload.get("params_summary") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(payload.get("heartbeat_policy") or {}, ensure_ascii=False, sort_keys=True),
                    str(payload.get("state") or "active"),
                    now,
                    now,
                ),
            )
        row = self.get_schedule_binding(schedule_uid)
        if row is None:
            raise KeyError(schedule_uid)
        return row

    def update_schedule_binding_state(self, schedule_uid: str, state: str) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE agent_schedule_bindings SET state=?, updated_at=? WHERE schedule_uid=?",
                (str(state or ""), now, str(schedule_uid or "").strip()),
            )
        if cursor.rowcount == 0:
            raise KeyError(schedule_uid)
        row = self.get_schedule_binding(schedule_uid)
        if row is None:
            raise KeyError(schedule_uid)
        return row

    def update_schedule_binding(self, schedule_uid: str, binding: dict) -> dict:
        payload = dict(binding or {})
        now = _now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_schedule_bindings
                SET goal_id=?, plan_id=?, capability_id=?, skill_id=?, adapter_id=?, task_id=?,
                    capability_profile_hash=?, capability_node_hash=?, task_execution_fingerprint=?,
                    approval_id=?, preview_id=?, params_summary_json=?, heartbeat_policy_json=?,
                    state=?, updated_at=?
                WHERE schedule_uid=?
                """,
                (
                    str(payload.get("goal_id") or ""),
                    str(payload.get("plan_id") or ""),
                    str(payload.get("capability_id") or ""),
                    str(payload.get("skill_id") or ""),
                    str(payload.get("adapter_id") or ""),
                    str(payload.get("task_id") or ""),
                    str(payload.get("capability_profile_hash") or ""),
                    str(payload.get("capability_node_hash") or ""),
                    str(payload.get("task_execution_fingerprint") or ""),
                    str(payload.get("approval_id") or ""),
                    str(payload.get("preview_id") or ""),
                    json.dumps(payload.get("params_summary") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(payload.get("heartbeat_policy") or {}, ensure_ascii=False, sort_keys=True),
                    str(payload.get("state") or "active"),
                    now,
                    str(schedule_uid or "").strip(),
                ),
            )
        if cursor.rowcount == 0:
            raise KeyError(schedule_uid)
        row = self.get_schedule_binding(schedule_uid)
        if row is None:
            raise KeyError(schedule_uid)
        return row

    def update_capability_reliability(self, capability_id: str, reliability_score: float) -> dict:
        score = float(reliability_score)
        if not 0.0 <= score <= 1.0:
            raise ValueError("reliability_score must be between 0 and 1")
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE agent_capabilities SET reliability_score=? WHERE capability_id=?",
                (score, str(capability_id or "")),
            )
        if cursor.rowcount == 0:
            raise KeyError(capability_id)
        row = self.get_capability(capability_id)
        if row is None:
            raise KeyError(capability_id)
        return row

    def save_capability_token(
        self,
        token: str,
        session_id: str,
        kind: str,
        catalog_revision: str,
        payload: dict,
        expires_in: int = 600,
    ) -> dict:
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(seconds=int(expires_in or 0))).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_capability_tokens(
                    token, session_id, kind, catalog_revision, payload_json,
                    consumed_at, expires_at, created_at
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    token,
                    session_id,
                    kind,
                    catalog_revision,
                    json.dumps(payload or {}, ensure_ascii=False),
                    None,
                    expires_at,
                    now,
                ),
            )
        return {
            "token": token,
            "session_id": session_id,
            "kind": kind,
            "catalog_revision": catalog_revision,
            "payload": payload or {},
            "expires_at": expires_at,
        }

    def consume_capability_token(self, token: str, session_id: str, kind: str) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_capability_tokens WHERE token=?",
                (token,),
            ).fetchone()
            if row is None:
                raise KeyError(token)
            if row["session_id"] != session_id or row["kind"] != kind:
                raise PermissionError("capability token binding mismatch")
            if row["consumed_at"]:
                raise PermissionError("capability token already consumed")
            if _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
                raise TimeoutError("capability token expired")
            now = _now_iso()
            conn.execute(
                "UPDATE agent_capability_tokens SET consumed_at=? WHERE token=? AND consumed_at IS NULL",
                (now, token),
            )
            return {
                "token": row["token"],
                "session_id": row["session_id"],
                "kind": row["kind"],
                "catalog_revision": row["catalog_revision"],
                "payload": _json_loads(row["payload_json"]),
                "expires_at": row["expires_at"],
            }

    def save_capability_ref(
        self,
        capability_ref: str,
        session_id: str,
        kind: str,
        catalog_revision: str,
        payload: dict,
        expires_in: int = 600,
    ) -> dict:
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(seconds=int(expires_in or 0))).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_capability_refs(
                    capability_ref, session_id, kind, catalog_revision, payload_json,
                    consumed_at, expires_at, created_at
                ) VALUES(?,?,?,?,?,?,?,?)
                """,
                (
                    capability_ref,
                    session_id,
                    kind,
                    catalog_revision,
                    json.dumps(payload or {}, ensure_ascii=False),
                    None,
                    expires_at,
                    now,
                ),
            )
        return {
            "capability_ref": capability_ref,
            "session_id": session_id,
            "kind": kind,
            "catalog_revision": catalog_revision,
            "payload": payload or {},
            "expires_at": expires_at,
        }

    def consume_capability_ref(self, capability_ref: str, session_id: str, kind: str) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_capability_refs WHERE capability_ref=?",
                (capability_ref,),
            ).fetchone()
            if row is None:
                raise KeyError(capability_ref)
            if row["session_id"] != session_id or row["kind"] != kind:
                raise PermissionError("capability ref binding mismatch")
            if row["consumed_at"]:
                raise PermissionError("capability ref already consumed")
            if _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
                raise TimeoutError("capability ref expired")
            now = _now_iso()
            conn.execute(
                "UPDATE agent_capability_refs SET consumed_at=? WHERE capability_ref=? AND consumed_at IS NULL",
                (now, capability_ref),
            )
            return {
                "capability_ref": row["capability_ref"],
                "session_id": row["session_id"],
                "kind": row["kind"],
                "catalog_revision": row["catalog_revision"],
                "payload": _json_loads(row["payload_json"]),
                "expires_at": row["expires_at"],
            }

    def claim_capability_ref(self, capability_ref: str, session_id: str, kind: str, claim_owner: str) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_capability_refs WHERE capability_ref=?",
                (capability_ref,),
            ).fetchone()
            if row is None:
                raise KeyError(capability_ref)
            if row["session_id"] != session_id or row["kind"] != kind:
                raise PermissionError("capability ref binding mismatch")
            if row["consumed_at"]:
                raise PermissionError("capability ref already consumed")
            if row["claimed_at"] and row["claim_owner"] != claim_owner:
                raise CapabilityRefInProgress("capability ref is already claimed")
            if _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
                raise TimeoutError("capability ref expired")
            now = _now_iso()
            conn.execute(
                """
                UPDATE agent_capability_refs
                SET claimed_at=?, claim_owner=?
                WHERE capability_ref=? AND consumed_at IS NULL
                """,
                (now, claim_owner, capability_ref),
            )
            return {
                "capability_ref": row["capability_ref"],
                "session_id": row["session_id"],
                "kind": row["kind"],
                "catalog_revision": row["catalog_revision"],
                "payload": _json_loads(row["payload_json"]),
                "expires_at": row["expires_at"],
            }

    def release_capability_ref_claim(self, capability_ref: str, claim_owner: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_capability_refs
                SET claimed_at=NULL, claim_owner=NULL
                WHERE capability_ref=? AND claim_owner=? AND consumed_at IS NULL
                """,
                (capability_ref, claim_owner),
            )

    def consume_claimed_capability_ref(self, capability_ref: str, claim_owner: str) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.execute(
                """
                UPDATE agent_capability_refs
                SET consumed_at=?, claimed_at=NULL, claim_owner=NULL
                WHERE capability_ref=? AND claim_owner=? AND consumed_at IS NULL
                """,
                (now, capability_ref, claim_owner),
            )
            if cursor.rowcount == 0:
                raise PermissionError("capability ref claim not active")
            row = conn.execute(
                "SELECT * FROM agent_capability_refs WHERE capability_ref=?",
                (capability_ref,),
            ).fetchone()
            return {
                "capability_ref": row["capability_ref"],
                "session_id": row["session_id"],
                "kind": row["kind"],
                "catalog_revision": row["catalog_revision"],
                "payload": _json_loads(row["payload_json"]),
                "expires_at": row["expires_at"],
            }

    def resolve_capability_ref(
        self,
        capability_ref: str,
        session_id: str,
        kind: str | None = None,
        *,
        allow_expired: bool = False,
    ) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_capability_refs WHERE capability_ref=?",
                (capability_ref,),
            ).fetchone()
        if row is None:
            raise KeyError(capability_ref)
        if row["session_id"] != session_id:
            raise PermissionError("capability ref binding mismatch")
        if kind is not None and row["kind"] != kind:
            raise PermissionError("capability ref binding mismatch")
        if row["consumed_at"]:
            raise PermissionError("capability ref already consumed")
        if not allow_expired and _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
            raise TimeoutError("capability ref expired")
        return {
            "capability_ref": row["capability_ref"],
            "session_id": row["session_id"],
            "kind": row["kind"],
            "catalog_revision": row["catalog_revision"],
            "payload": _json_loads(row["payload_json"]),
            "expires_at": row["expires_at"],
        }

    def list_capability_refs(self, session_id: str, *, kind: str | None = None) -> list[dict]:
        query = "SELECT * FROM agent_capability_refs WHERE session_id=?"
        params: list[str] = [str(session_id or "")]
        if kind is not None:
            query += " AND kind=?"
            params.append(str(kind or ""))
        query += " ORDER BY created_at, capability_ref"
        with self._connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [
            {
                "capability_ref": row["capability_ref"],
                "session_id": row["session_id"],
                "kind": row["kind"],
                "catalog_revision": row["catalog_revision"],
                "payload": _json_loads(row["payload_json"]),
                "consumed_at": row["consumed_at"],
                "expires_at": row["expires_at"],
            }
            for row in rows
        ]

    def save_output_ref(
        self,
        session_id: str,
        canonical_path: str,
        artifact: dict,
        expires_in: int = 3600,
    ) -> dict:
        output_ref = f"outref-{uuid4().hex}"
        fingerprint = file_object_fingerprint(canonical_path)
        saved = self.save_capability_ref(
            output_ref,
            session_id=session_id,
            kind="data_output",
            catalog_revision="",
            payload={
                "canonical_path": str(canonical_path or ""),
                "artifact": artifact or {},
                "fingerprint": fingerprint,
            },
            expires_in=expires_in,
        )
        return {
            "output_ref": saved["capability_ref"],
            "session_id": saved["session_id"],
            "canonical_path": str(canonical_path or ""),
            "artifact": artifact or {},
            "fingerprint": fingerprint,
            "expires_at": saved["expires_at"],
        }

    def resolve_output_ref(self, output_ref: str, session_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_capability_refs WHERE capability_ref=?",
                (output_ref,),
            ).fetchone()
        if row is None:
            raise KeyError(output_ref)
        if row["session_id"] != session_id or row["kind"] != "data_output":
            raise PermissionError("output ref binding mismatch")
        if _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
            raise TimeoutError("output ref expired")
        payload = _json_loads(row["payload_json"])
        artifact = payload.get("artifact") if isinstance(payload.get("artifact"), dict) else {}
        return {
            "output_ref": row["capability_ref"],
            "session_id": row["session_id"],
            "canonical_path": str(payload.get("canonical_path") or ""),
            "artifact": artifact,
            "fingerprint": payload.get("fingerprint") if isinstance(payload.get("fingerprint"), dict) else {},
            "expires_at": row["expires_at"],
        }

    def begin_tool_call(
        self,
        turn_id: str,
        tool_call_id: str,
        tool_name: str,
        args: dict,
        idempotency_key: str,
        schema_version: int = 1,
        process_generation: str = "",
        owner: str = "",
    ) -> tuple[dict, bool]:
        now = _now_iso()
        request_hash = _canonical_request_hash(tool_name, schema_version, args or {})
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                row = conn.execute(
                    "SELECT * FROM agent_tool_calls WHERE idempotency_key=?",
                    (idempotency_key,),
                ).fetchone()
                if row is not None:
                    if (
                        row["turn_id"] != turn_id
                        or row["tool_call_id"] != tool_call_id
                        or row["tool_name"] != tool_name
                        or int(row["schema_version"] or 1) != int(schema_version or 1)
                        or str(row["request_hash"] or "") != request_hash
                    ):
                        raise AgentIdempotencyConflict("same idempotency key was used for a different request")
                    if row["status"] in {"pending", "running"}:
                        raise AgentToolCallInProgress("tool call is still in progress")
                    return self._tool_call_from_row(row), False
            sequence = conn.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM agent_tool_calls WHERE turn_id=?",
                (turn_id,),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO agent_tool_calls(
                    tool_call_id, turn_id, sequence, tool_name, schema_version, request_hash, status,
                    input_json, output_json, error, idempotency_key, process_generation, owner, started_at,
                    created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    tool_call_id,
                    turn_id,
                    sequence,
                    tool_name,
                    int(schema_version or 1),
                    request_hash,
                    "pending",
                    json.dumps(args or {}, ensure_ascii=False),
                    "{}",
                    "",
                    idempotency_key or None,
                    str(process_generation or ""),
                    str(owner or ""),
                    now,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM agent_tool_calls WHERE tool_call_id=?",
                (tool_call_id,),
            ).fetchone()
        return self._tool_call_from_row(row), True

    def replay_completed_tool_call(
        self,
        turn_id: str,
        tool_call_id: str,
        tool_name: str,
        args: dict,
        idempotency_key: str,
        schema_version: int = 1,
    ) -> dict | None:
        if not idempotency_key:
            return None
        request_hash = _canonical_request_hash(tool_name, schema_version, args or {})
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_tool_calls WHERE idempotency_key=?",
                (idempotency_key,),
            ).fetchone()
        if row is None:
            return None
        if (
            row["turn_id"] != turn_id
            or row["tool_call_id"] != tool_call_id
            or row["tool_name"] != tool_name
            or int(row["schema_version"] or 1) != int(schema_version or 1)
            or str(row["request_hash"] or "") != request_hash
        ):
            raise AgentIdempotencyConflict("same idempotency key was used for a different request")
        if row["status"] in {"pending", "running"}:
            raise AgentToolCallInProgress("tool call is still in progress")
        return self._tool_call_from_row(row)

    def recover_stale_tool_calls(self, current_generation: str) -> list[dict]:
        now = _now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM agent_tool_calls
                WHERE status IN ('pending', 'running')
                  AND COALESCE(process_generation, '') != ?
                """,
                (str(current_generation or ""),),
            ).fetchall()
            for row in rows:
                conn.execute(
                    """
                    UPDATE agent_tool_calls
                    SET status='failed', error=?, output_json='{}', updated_at=?
                    WHERE tool_call_id=?
                    """,
                    ("gateway_restarted_before_tool_completion", now, row["tool_call_id"]),
                )
        return [self.get_tool_call(row["tool_call_id"]) for row in rows]

    def complete_tool_call(self, tool_call_id: str, output: dict) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_tool_calls
                SET status='completed', output_json=?, error='', updated_at=?
                WHERE tool_call_id=?
                """,
                (json.dumps(output or {}, ensure_ascii=False), now, tool_call_id),
            )
        return self.get_tool_call(tool_call_id)

    def fail_tool_call(self, tool_call_id: str, error: str) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE agent_tool_calls
                SET status='failed', error=?, updated_at=?
                WHERE tool_call_id=? AND status IN ('pending', 'running')
                """,
                (str(error or ""), now, tool_call_id),
            )
        return self.get_tool_call(tool_call_id)

    def prepare_author_install_provenance(
        self,
        *,
        artifact_ref: str,
        session_id: str,
        turn_id: str,
        review_id: str,
        tool_call_id: str,
        approval_id: str,
        adapter_id: str,
        version: str,
        content_hash: str,
    ) -> tuple[dict, bool]:
        values = {
            "artifact_ref": str(artifact_ref or ""),
            "session_id": str(session_id or ""),
            "turn_id": str(turn_id or ""),
            "review_id": str(review_id or ""),
            "tool_call_id": str(tool_call_id or ""),
            "approval_id": str(approval_id or ""),
            "adapter_id": str(adapter_id or ""),
            "version": str(version or ""),
            "content_hash": str(content_hash or ""),
        }
        if not all(values.values()):
            raise ValueError("author install provenance requires complete identity")
        now = _now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM agent_author_installs WHERE artifact_ref=?",
                (values["artifact_ref"],),
            ).fetchone()
            if existing is not None:
                for key in ("session_id", "turn_id", "review_id", "adapter_id", "version", "content_hash"):
                    if str(existing[key] or "") != values[key]:
                        raise AgentIdempotencyConflict(
                            f"author install artifact ref has conflicting {key} provenance"
                        )
                return self._author_install_from_row(existing), False
            conn.execute(
                """
                INSERT INTO agent_author_installs(
                    artifact_ref, session_id, turn_id, review_id, tool_call_id,
                    approval_id, adapter_id, version, content_hash, state,
                    installed_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,'prepared','',?,?)
                """,
                (
                    values["artifact_ref"],
                    values["session_id"],
                    values["turn_id"],
                    values["review_id"],
                    values["tool_call_id"],
                    values["approval_id"],
                    values["adapter_id"],
                    values["version"],
                    values["content_hash"],
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM agent_author_installs WHERE artifact_ref=?",
                (values["artifact_ref"],),
            ).fetchone()
        return self._author_install_from_row(row), True

    def get_author_install_provenance(self, artifact_ref: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_author_installs WHERE artifact_ref=?",
                (str(artifact_ref or ""),),
            ).fetchone()
        return self._author_install_from_row(row) if row is not None else None

    def list_author_install_provenance_for_turn(self, turn_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_author_installs WHERE turn_id=? ORDER BY created_at, artifact_ref",
                (str(turn_id or ""),),
            ).fetchall()
        return [self._author_install_from_row(row) for row in rows]

    def transition_author_install_provenance(
        self,
        artifact_ref: str,
        *,
        expected_states: set[str],
        state: str,
    ) -> dict:
        allowed_states = {"prepared", "installed", "conflict"}
        target = str(state or "")
        expected = {str(item or "") for item in expected_states}
        if not expected or target not in allowed_states or not expected.issubset(allowed_states):
            raise ValueError("invalid author install provenance transition")
        now = _now_iso()
        placeholders = ",".join("?" for _ in expected)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_author_installs WHERE artifact_ref=?",
                (str(artifact_ref or ""),),
            ).fetchone()
            if row is None:
                raise KeyError(artifact_ref)
            if str(row["state"] or "") == target:
                return self._author_install_from_row(row)
            installed_at = now if target == "installed" else str(row["installed_at"] or "")
            cursor = conn.execute(
                f"""
                UPDATE agent_author_installs
                SET state=?, installed_at=?, updated_at=?
                WHERE artifact_ref=? AND state IN ({placeholders})
                """,
                (
                    target,
                    installed_at,
                    now,
                    str(artifact_ref or ""),
                    *sorted(expected),
                ),
            )
            if cursor.rowcount != 1:
                raise AgentStateConflict(str(artifact_ref or ""), str(row["state"] or ""), expected)
            updated = conn.execute(
                "SELECT * FROM agent_author_installs WHERE artifact_ref=?",
                (str(artifact_ref or ""),),
            ).fetchone()
        return self._author_install_from_row(updated)

    def get_tool_call(self, tool_call_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_tool_calls WHERE tool_call_id=?",
                (tool_call_id,),
            ).fetchone()
        if row is None:
            raise KeyError(tool_call_id)
        return self._tool_call_from_row(row)

    def list_tool_calls_for_turn(self, turn_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_tool_calls WHERE turn_id=? ORDER BY sequence ASC",
                (turn_id,),
            ).fetchall()
        return [self._tool_call_from_row(row) for row in rows]

    def upsert_agent_provider_config(self, provider_id: str, config: dict) -> dict:
        now = _now_iso()
        payload = json.dumps(config or {}, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_provider_configs(provider_id, config_json, created_at, updated_at)
                VALUES(?,?,?,?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    config_json=excluded.config_json,
                    updated_at=excluded.updated_at
                """,
                (provider_id, payload, now, now),
            )
        return self.get_agent_provider_config(provider_id)

    def get_agent_provider_config(self, provider_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_provider_configs WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "provider_id": row["provider_id"],
            "config": _json_loads(row["config_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_agent_provider_configs(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM agent_provider_configs ORDER BY provider_id ASC").fetchall()
        return [
            {
                "provider_id": row["provider_id"],
                "config": _json_loads(row["config_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    def upsert_agent_credential(self, provider_id: str, origin: str, encrypted_blob: bytes, mask: str) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_credentials(provider_id, origin, encrypted_blob, mask, created_at, updated_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(provider_id) DO UPDATE SET
                    origin=excluded.origin,
                    encrypted_blob=excluded.encrypted_blob,
                    mask=excluded.mask,
                    updated_at=excluded.updated_at
                """,
                (provider_id, origin, sqlite3.Binary(encrypted_blob), mask, now, now),
            )
        return self.get_agent_credential(provider_id)

    def get_agent_credential(self, provider_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_credentials WHERE provider_id=?",
                (provider_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "provider_id": row["provider_id"],
            "origin": row["origin"],
            "encrypted_blob": bytes(row["encrypted_blob"]),
            "mask": row["mask"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def record_egress_provider(self, turn_id: str, provider_id: str, egress_level: str, row_count: int, fields: list[str] | None = None) -> dict:
        now = _now_iso()
        normalized_fields = sorted({str(field) for field in (fields or [])})
        fields_json = json.dumps(normalized_fields, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_egress_providers(turn_id, provider_id, egress_level, row_count, fields_json, updated_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(turn_id) DO UPDATE SET
                    provider_id=excluded.provider_id,
                    egress_level=excluded.egress_level,
                    row_count=excluded.row_count,
                    fields_json=excluded.fields_json,
                    updated_at=excluded.updated_at
                """,
                (turn_id, provider_id, egress_level, int(row_count or 0), fields_json, now),
            )
        return {
            "turn_id": turn_id,
            "provider_id": provider_id,
            "egress_level": egress_level,
            "row_count": int(row_count or 0),
            "fields": normalized_fields,
            "updated_at": now,
        }

    def last_egress_provider(self, turn_id: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT provider_id FROM agent_egress_providers WHERE turn_id=?",
                (turn_id,),
            ).fetchone()
        return None if row is None else str(row["provider_id"])

    def get_egress_provider(self, turn_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_egress_providers WHERE turn_id=?",
                (turn_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "turn_id": row["turn_id"],
            "provider_id": row["provider_id"],
            "egress_level": row["egress_level"],
            "row_count": int(row["row_count"] or 0),
            "fields": list(_json_loads_any(row["fields_json"]) or []),
            "updated_at": row["updated_at"],
        }

    def save_run_ref(
        self,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        runtime_handle: dict,
        expires_in: int = 86400,
    ) -> dict:
        reserved = self.reserve_run_ref(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            capability_ref="",
            expires_in=expires_in,
        )
        return self.attach_reserved_run_ref(reserved["run_ref"], runtime_handle)

    def reserve_run_ref(
        self,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        capability_ref: str,
        expires_in: int = 86400,
    ) -> dict:
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(seconds=int(expires_in or 0))).isoformat()
        run_ref = f"runref-{uuid4().hex}"
        try:
            call = self.get_tool_call(tool_call_id)
            idempotency_key = call.get("idempotency_key")
            request_hash = call.get("request_hash", "")
        except KeyError:
            idempotency_key = None
            request_hash = ""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_run_refs(
                    run_ref, session_id, turn_id, tool_call_id, capability_ref,
                    idempotency_key, request_hash, state, runtime_handle_json,
                    expires_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    run_ref,
                    session_id,
                    turn_id,
                    tool_call_id,
                    str(capability_ref or ""),
                    idempotency_key,
                    request_hash,
                    "allocating",
                    "{}",
                    expires_at,
                    now,
                    now,
                ),
            )
        return {
            "run_ref": run_ref,
            "session_id": session_id,
            "turn_id": turn_id,
            "tool_call_id": tool_call_id,
            "capability_ref": str(capability_ref or ""),
            "idempotency_key": idempotency_key,
            "request_hash": request_hash,
            "state": "allocating",
            "runtime_handle": {},
            "expires_at": expires_at,
            "created_at": now,
            "updated_at": now,
        }

    def attach_reserved_run_ref(self, run_ref: str, runtime_handle: dict) -> dict:
        now = _now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_run_refs
                SET runtime_handle_json=?, state='submitted', updated_at=?
                WHERE run_ref=? AND state='allocating'
                """,
                (json.dumps(runtime_handle or {}, ensure_ascii=False), now, run_ref),
            )
            if cursor.rowcount == 0:
                raise KeyError(run_ref)
        return self.get_run_ref(run_ref)

    def mark_run_ref_failed(self, run_ref: str, state: str = "failed") -> dict:
        now = _now_iso()
        if state not in {"failed", "orphaned"}:
            raise ValueError("run ref failure state must be failed or orphaned")
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE agent_run_refs
                SET state=?, updated_at=?
                WHERE run_ref=?
                """,
                (state, now, run_ref),
            )
            if cursor.rowcount == 0:
                raise KeyError(run_ref)
        return self.get_run_ref(run_ref)

    def get_run_ref(self, run_ref: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_run_refs WHERE run_ref=?",
                (run_ref,),
            ).fetchone()
        if row is None:
            raise KeyError(run_ref)
        return self._run_ref_from_row(row)

    def get_run_ref_by_tool_call(self, tool_call_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_run_refs WHERE tool_call_id=? ORDER BY created_at DESC LIMIT 1",
                (tool_call_id,),
            ).fetchone()
        if row is None:
            raise KeyError(tool_call_id)
        return self._run_ref_from_row(row)

    def list_run_refs_for_turn(self, turn_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM agent_run_refs
                WHERE turn_id=?
                  AND state='submitted'
                ORDER BY created_at ASC
                """,
                (turn_id,),
            ).fetchall()
        return [self._run_ref_from_row(row) for row in rows]

    def resolve_run_ref(self, run_ref: str, session_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_run_refs WHERE run_ref=?",
                (run_ref,),
            ).fetchone()
        if row is None:
            raise KeyError(run_ref)
        if row["session_id"] != session_id:
            raise PermissionError("run ref binding mismatch")
        if row["state"] != "submitted":
            raise PermissionError("run ref is not submitted")
        if _parse_iso(row["expires_at"]) < datetime.now(timezone.utc):
            raise TimeoutError("run ref expired")
        return self._run_ref_from_row(row)

    def create_approval(self, ticket: dict, conn: sqlite3.Connection | None = None) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        approval_id = f"approval-{uuid4().hex}"
        try:
            conn.execute(
                """
                INSERT INTO agent_approvals(
                    approval_id, session_id, turn_id, tool_call_id, tool_name,
                    canonical_tool, schema_version, args_hash, artifact_hash,
                    risk_effect_level, risk_egress_level, scope, state,
                    decision, expires_at, nonce, browser_generation, browser_binding_id,
                    runtime_generation, target_generation, task_execution_fingerprint, evidence_hash, consumed_at,
                    created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    approval_id,
                    ticket["session_id"],
                    ticket["turn_id"],
                    ticket["tool_call_id"],
                    ticket["tool_name"],
                    ticket["canonical_tool"],
                    int(ticket["schema_version"]),
                    ticket["args_hash"],
                    ticket["artifact_hash"],
                    ticket["risk_effect_level"],
                    ticket["risk_egress_level"],
                    ticket["scope"],
                    ticket["state"],
                    ticket.get("decision") or "pending",
                    ticket["expires_at"],
                    ticket["nonce"],
                    ticket.get("browser_generation"),
                    ticket.get("browser_binding_id") or "",
                    ticket.get("runtime_generation") or "",
                    ticket.get("target_generation"),
                    ticket.get("task_execution_fingerprint") or "",
                    ticket.get("evidence_hash") or ticket.get("artifact_hash") or "",
                    ticket.get("consumed_at"),
                    ticket["created_at"],
                    ticket["updated_at"],
                ),
            )
            if owned:
                conn.commit()
            return self.get_approval(approval_id, conn=conn)
        finally:
            if owned:
                conn.close()

    def create_prepared_intent(self, intent: dict, conn: sqlite3.Connection | None = None) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        intent_id = str(intent.get("intent_id") or f"intent-{uuid4().hex}")
        try:
            conn.execute(
                """
                INSERT INTO agent_prepared_intents(
                    intent_id, process_generation, session_id, turn_id, tool_call_id,
                    run_ref, capability_ref, adapter_id, task_id, task_execution_fingerprint, canonical_args_json,
                    input_schema_json, input_schema_hash, permitted_attachment_ids_json,
                    args_hash, prepared_id, run_uid, task_run_id, browser_binding_id,
                    runtime_generation, target_generation, approval_id, evidence_hash,
                    evidence_url, runtime_handle_json, state, terminal_reason, expires_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    intent_id,
                    str(intent["process_generation"]),
                    intent["session_id"],
                    intent["turn_id"],
                    intent["tool_call_id"],
                    intent["run_ref"],
                    intent["capability_ref"],
                    intent["adapter_id"],
                    intent["task_id"],
                    str(intent.get("task_execution_fingerprint") or ""),
                    json.dumps(intent.get("canonical_args") or {}, ensure_ascii=False, sort_keys=True),
                    json.dumps(intent.get("input_schema") or [], ensure_ascii=False, sort_keys=True),
                    str(intent.get("input_schema_hash") or ""),
                    json.dumps(intent.get("permitted_attachment_ids") or [], ensure_ascii=False, sort_keys=True),
                    intent["args_hash"],
                    intent["prepared_id"],
                    str(intent.get("run_uid") or ""),
                    str(intent.get("task_run_id") or ""),
                    str(intent.get("browser_binding_id") or ""),
                    str(intent.get("runtime_generation") or ""),
                    intent.get("target_generation"),
                    intent["approval_id"],
                    str(intent.get("evidence_hash") or ""),
                    str(intent.get("evidence_url") or ""),
                    json.dumps(intent.get("runtime_handle") or {}, ensure_ascii=False, sort_keys=True),
                    str(intent.get("state") or "awaiting_approval"),
                    str(intent.get("terminal_reason") or ""),
                    intent["expires_at"],
                    intent.get("created_at") or now,
                    intent.get("updated_at") or now,
                ),
            )
            if owned:
                conn.commit()
            return self.get_prepared_intent(intent_id, conn=conn)
        finally:
            if owned:
                conn.close()

    def rebind_pending_input_intent(
        self,
        intent_id: str,
        *,
        canonical_args: dict,
        args_hash: str,
        prepared: dict,
        evidence_hash: str,
        evidence_url: str,
        input_schema: list[dict],
        input_schema_hash: str,
        permitted_attachment_ids: list[str],
        conn: sqlite3.Connection | None = None,
    ) -> dict:
        """Atomically replace an unconsumed input pause with its re-approved run binding."""
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        try:
            cursor = conn.execute(
                """
                UPDATE agent_prepared_intents
                SET canonical_args_json=?, args_hash=?, prepared_id=?, run_uid=?, task_run_id=?,
                    browser_binding_id=?, runtime_generation=?, target_generation=?, evidence_hash=?, evidence_url=?,
                    input_schema_json=?, input_schema_hash=?, permitted_attachment_ids_json=?,
                    state='awaiting_approval', terminal_reason='', updated_at=?
                WHERE intent_id=? AND state IN ('awaiting_input', 'reconfiguring')
                """,
                (
                    json.dumps(canonical_args or {}, ensure_ascii=False, sort_keys=True),
                    str(args_hash or ""),
                    str(prepared.get("prepared_id") or ""),
                    str(prepared.get("run_uid") or ""),
                    str(prepared.get("task_run_id") or ""),
                    str(prepared.get("browser_binding_id") or ""),
                    str(prepared.get("runtime_generation") or ""),
                    prepared.get("target_generation"),
                    str(evidence_hash or ""),
                    str(evidence_url or ""),
                    json.dumps(input_schema or [], ensure_ascii=False, sort_keys=True),
                    str(input_schema_hash or ""),
                    json.dumps(permitted_attachment_ids or [], ensure_ascii=False, sort_keys=True),
                    now,
                    intent_id,
                ),
            )
            if cursor.rowcount == 0:
                row = conn.execute("SELECT state FROM agent_prepared_intents WHERE intent_id=?", (intent_id,)).fetchone()
                if row is None:
                    raise KeyError(intent_id)
                raise ApprovalStateConflict(intent_id, row["state"], {"awaiting_input", "reconfiguring"})
            result = self.get_prepared_intent(intent_id, conn=conn)
            if owned:
                conn.commit()
            return result
        finally:
            if owned:
                conn.close()

    def rebind_pending_approval(
        self,
        approval_id: str,
        *,
        args_hash: str,
        artifact_hash: str,
        evidence_hash: str,
        nonce: str,
        browser_generation: str | None,
        browser_binding_id: str,
        runtime_generation: str,
        target_generation: int | None,
        task_execution_fingerprint: str,
        conn: sqlite3.Connection | None = None,
    ) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        try:
            cursor = conn.execute(
                """
                UPDATE agent_approvals
                SET args_hash=?, artifact_hash=?, evidence_hash=?, nonce=?, browser_generation=?,
                    browser_binding_id=?, runtime_generation=?, target_generation=?,
                    task_execution_fingerprint=?, updated_at=?
                WHERE approval_id=? AND state='pending'
                """,
                (
                    str(args_hash or ""),
                    str(artifact_hash or ""),
                    str(evidence_hash or ""),
                    str(nonce or ""),
                    browser_generation,
                    str(browser_binding_id or ""),
                    str(runtime_generation or ""),
                    target_generation,
                    str(task_execution_fingerprint or ""),
                    now,
                    approval_id,
                ),
            )
            if cursor.rowcount == 0:
                row = conn.execute("SELECT state FROM agent_approvals WHERE approval_id=?", (approval_id,)).fetchone()
                if row is None:
                    raise KeyError(approval_id)
                raise ApprovalStateConflict(approval_id, row["state"], {"pending"})
            result = self.get_approval(approval_id, conn=conn)
            if owned:
                conn.commit()
            return result
        finally:
            if owned:
                conn.close()

    def get_prepared_intent(self, intent_id: str, conn: sqlite3.Connection | None = None) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM agent_prepared_intents WHERE intent_id=?",
                (intent_id,),
            ).fetchone()
            if row is None:
                raise KeyError(intent_id)
            return self._prepared_intent_from_row(row)
        finally:
            if owned:
                conn.close()

    def get_prepared_intent_by_approval(self, approval_id: str, conn: sqlite3.Connection | None = None) -> dict | None:
        owned = conn is None
        conn = conn or self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM agent_prepared_intents WHERE approval_id=?",
                (approval_id,),
            ).fetchone()
            return self._prepared_intent_from_row(row) if row else None
        finally:
            if owned:
                conn.close()

    def get_active_prepared_intent_for_binding_session(
        self,
        browser_binding_id: str,
        session_id: str,
        conn: sqlite3.Connection | None = None,
    ) -> dict | None:
        """Return the nonterminal Agent intent that owns a public browser binding."""
        owned = conn is None
        conn = conn or self._connect()
        try:
            row = conn.execute(
                """
                SELECT * FROM agent_prepared_intents
                WHERE browser_binding_id=? AND session_id=?
                  AND state IN ('awaiting_approval', 'dispatching', 'dispatched')
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1
                """,
                (str(browser_binding_id or ""), str(session_id or "")),
            ).fetchone()
            return self._prepared_intent_from_row(row) if row else None
        finally:
            if owned:
                conn.close()

    def create_explore_review(self, review: dict) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE turn_id=?",
                (str(review.get("turn_id") or ""),),
            ).fetchone()
            if existing is not None:
                return self._explore_review_from_row(existing)
            conn.execute(
                """
                INSERT INTO agent_explore_reviews(
                    review_id, session_id, turn_id, tool_call_id, state, choice,
                    findings_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    str(review.get("review_id") or ""),
                    str(review.get("session_id") or ""),
                    str(review.get("turn_id") or ""),
                    str(review.get("tool_call_id") or ""),
                    str(review.get("state") or "exploring"),
                    str(review.get("choice") or ""),
                    json.dumps(review.get("findings") or {}, ensure_ascii=False),
                    str(review.get("created_at") or _now_iso()),
                    str(review.get("updated_at") or review.get("created_at") or _now_iso()),
                ),
            )
            row = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE review_id=?",
                (str(review.get("review_id") or ""),),
            ).fetchone()
            return self._explore_review_from_row(row)

    def get_explore_review_for_turn(self, turn_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE turn_id=?",
                (str(turn_id or ""),),
            ).fetchone()
            return self._explore_review_from_row(row) if row else None

    def update_explore_review_findings(self, review_id: str, findings: dict) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE review_id=?",
                (str(review_id or ""),),
            ).fetchone()
            if row is None:
                raise KeyError(review_id)
            current = self._explore_review_from_row(row)
            merged = {**current["findings"], **(findings or {})}
            now = _now_iso()
            conn.execute(
                "UPDATE agent_explore_reviews SET findings_json=?, updated_at=? WHERE review_id=?",
                (json.dumps(merged, ensure_ascii=False), now, str(review_id or "")),
            )
            updated = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE review_id=?",
                (str(review_id or ""),),
            ).fetchone()
            return self._explore_review_from_row(updated)

    def transition_explore_review(
        self,
        review_id: str,
        *,
        session_id: str,
        turn_id: str,
        expected_states: set[str],
        state: str,
        choice: str = "",
    ) -> dict:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE review_id=?",
                (str(review_id or ""),),
            ).fetchone()
            if row is None:
                raise KeyError(review_id)
            current = self._explore_review_from_row(row)
            if current["session_id"] != str(session_id or "") or current["turn_id"] != str(turn_id or ""):
                raise PermissionError("explore review does not belong to this session and turn")
            if current["state"] not in expected_states:
                raise ValueError("explore review is not awaiting this choice")
            now = _now_iso()
            conn.execute(
                "UPDATE agent_explore_reviews SET state=?, choice=?, updated_at=? WHERE review_id=?",
                (str(state or ""), str(choice or ""), now, str(review_id or "")),
            )
            updated = conn.execute(
                "SELECT * FROM agent_explore_reviews WHERE review_id=?",
                (str(review_id or ""),),
            ).fetchone()
            return self._explore_review_from_row(updated)

    def reject_pending_prepared_approval(self, approval_id: str, reason: str = "approval_rejected") -> dict:
        with self.transaction(immediate=True) as conn:
            approval = self.get_approval(approval_id, conn=conn)
            if approval["state"] != "pending":
                raise ApprovalStateConflict(approval_id, approval["state"], {"pending"})
            intent = self.get_prepared_intent_by_approval(approval_id, conn=conn)
            if intent is None:
                raise KeyError(approval_id)
            if intent["state"] not in {"awaiting_input", "awaiting_approval"}:
                raise ApprovalStateConflict(approval_id, intent["state"], {"awaiting_input", "awaiting_approval"})
            previous_state = intent["state"]
            claimed = self.update_prepared_intent_state(
                intent["intent_id"],
                {previous_state},
                "terminal_cleanup",
                reason,
                cleanup_target="rejected",
                cleanup_reason=reason,
                cleanup_previous_state=previous_state,
                conn=conn,
            )
            rejected = self.update_approval_state(approval_id, "rejected", conn=conn)
            return {"approval": rejected, "intent": claimed}

    def update_prepared_intent_state(
        self,
        intent_id: str,
        expected: set[str],
        target: str,
        terminal_reason: str = "",
        runtime_handle: dict | None = None,
        cleanup_target: str | None = None,
        cleanup_reason: str | None = None,
        cleanup_previous_state: str | None = None,
        clear_cleanup: bool = False,
        conn: sqlite3.Connection | None = None,
    ) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        try:
            placeholders = ",".join("?" for _ in expected)
            runtime_update = ""
            params = [target, str(terminal_reason or ""), now]
            if runtime_handle is not None:
                runtime_update = ", runtime_handle_json=?"
                params.append(json.dumps(runtime_handle or {}, ensure_ascii=False, sort_keys=True))
            cleanup_update = ""
            if clear_cleanup:
                cleanup_update = ", cleanup_target='', cleanup_reason='', cleanup_previous_state=''"
            elif cleanup_target is not None or cleanup_reason is not None or cleanup_previous_state is not None:
                cleanup_update_parts = []
                if cleanup_target is not None:
                    cleanup_update_parts.append("cleanup_target=?")
                    params.append(str(cleanup_target or ""))
                if cleanup_reason is not None:
                    cleanup_update_parts.append("cleanup_reason=?")
                    params.append(str(cleanup_reason or ""))
                if cleanup_previous_state is not None:
                    cleanup_update_parts.append("cleanup_previous_state=?")
                    params.append(str(cleanup_previous_state or ""))
                cleanup_update = ", " + ", ".join(cleanup_update_parts)
            params.extend([intent_id, *sorted(expected)])
            cursor = conn.execute(
                f"""
                UPDATE agent_prepared_intents
                SET state=?, terminal_reason=?, updated_at=?{runtime_update}{cleanup_update}
                WHERE intent_id=? AND state IN ({placeholders})
                """,
                params,
            )
            if cursor.rowcount == 0:
                row = conn.execute(
                    "SELECT state FROM agent_prepared_intents WHERE intent_id=?",
                    (intent_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(intent_id)
                raise ApprovalStateConflict(intent_id, row["state"], expected)
            result = self.get_prepared_intent(intent_id, conn=conn)
            if owned:
                conn.commit()
            return result
        finally:
            if owned:
                conn.close()

    def list_prepared_intents_for_turn(self, turn_id: str, states: set[str] | None = None) -> list[dict]:
        with self._connect() as conn:
            if states:
                placeholders = ",".join("?" for _ in states)
                rows = conn.execute(
                    f"""
                    SELECT * FROM agent_prepared_intents
                    WHERE turn_id=? AND state IN ({placeholders})
                    ORDER BY created_at ASC
                    """,
                    (turn_id, *sorted(states)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM agent_prepared_intents WHERE turn_id=? ORDER BY created_at ASC",
                    (turn_id,),
                ).fetchall()
        return [self._prepared_intent_from_row(row) for row in rows]

    def list_nonterminal_prepared_intents(self, exclude_process_generation: str | None = None) -> list[dict]:
        terminal = {"completed", "failed", "rejected", "cancelled", "interrupted", "expired"}
        placeholders = ",".join("?" for _ in terminal)
        with self._connect() as conn:
            params: list[str] = sorted(terminal)
            generation_clause = ""
            if exclude_process_generation is not None:
                generation_clause = " AND COALESCE(process_generation, '') != ?"
                params.append(str(exclude_process_generation or ""))
            rows = conn.execute(
                f"""
                SELECT * FROM agent_prepared_intents
                WHERE state NOT IN ({placeholders}){generation_clause}
                ORDER BY created_at ASC
                """,
                params,
            ).fetchall()
        return [self._prepared_intent_from_row(row) for row in rows]

    def set_approval_terminal_state(self, approval_id: str, state: str, conn: sqlite3.Connection | None = None) -> dict:
        return self._set_approval_state(approval_id, state, conn=conn)

    def list_approvals_for_turn(self, turn_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_approvals WHERE turn_id=? ORDER BY created_at ASC",
                (turn_id,),
            ).fetchall()
        return [self._approval_from_row(row) for row in rows]

    def get_approval(self, approval_id: str, conn: sqlite3.Connection | None = None) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM agent_approvals WHERE approval_id=?",
                (approval_id,),
            ).fetchone()
            if row is None:
                raise KeyError(approval_id)
            return self._approval_from_row(row)
        finally:
            if owned:
                conn.close()

    def update_approval_state(
        self,
        approval_id: str,
        state: str,
        conn: sqlite3.Connection | None = None,
        decision: str | None = None,
    ) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        try:
            cursor = conn.execute(
                """
                UPDATE agent_approvals
                SET state=?, decision=COALESCE(?, decision), updated_at=?
                WHERE approval_id=? AND state='pending'
                """,
                (state, decision, now, approval_id),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    "SELECT state FROM agent_approvals WHERE approval_id=?",
                    (approval_id,),
                ).fetchone()
                if existing is None:
                    raise KeyError(approval_id)
                raise ApprovalStateConflict(approval_id, existing["state"], {"pending"})
            result = self.get_approval(approval_id, conn=conn)
            if owned:
                conn.commit()
            return result
        finally:
            if owned:
                conn.close()

    def create_approval_grant(
        self,
        ticket: dict,
        conn: sqlite3.Connection | None = None,
        identity: dict | None = None,
    ) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        grant_id = f"approval-grant-{uuid4().hex}"
        identity = identity or {}
        try:
            conn.execute(
                """
                INSERT INTO agent_approval_grants(
                    grant_id, approval_id, session_id, canonical_tool,
                    schema_version, adapter_id, task_id, stable_invocation_hash,
                    args_hash, artifact_hash,
                    risk_effect_level, risk_egress_level,
                    browser_generation, browser_binding_id, runtime_generation, target_generation,
                    task_execution_fingerprint, state,
                    expires_at, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    grant_id,
                    ticket["approval_id"],
                    ticket["session_id"],
                    ticket["canonical_tool"],
                    int(ticket.get("schema_version") or 1),
                    identity.get("adapter_id") or "",
                    identity.get("task_id") or "",
                    identity.get("stable_invocation_hash") or "",
                    ticket.get("args_hash") or "",
                    ticket.get("artifact_hash") or "",
                    ticket["risk_effect_level"],
                    ticket["risk_egress_level"],
                    ticket.get("browser_generation"),
                    ticket.get("browser_binding_id") or "",
                    ticket.get("runtime_generation") or "",
                    ticket.get("target_generation"),
                    identity.get("task_execution_fingerprint") or ticket.get("task_execution_fingerprint") or "",
                    "active",
                    ticket["expires_at"],
                    now,
                    now,
                ),
            )
            result = conn.execute(
                "SELECT * FROM agent_approval_grants WHERE grant_id=?",
                (grant_id,),
            ).fetchone()
            if owned:
                conn.commit()
            return dict(result)
        finally:
            if owned:
                conn.close()

    def find_active_approval_grant(
        self,
        ticket: dict,
        conn: sqlite3.Connection | None = None,
        identity: dict | None = None,
    ) -> dict | None:
        owned = conn is None
        conn = conn or self._connect()
        identity = identity or {}
        try:
            row = conn.execute(
                """
                SELECT * FROM agent_approval_grants
                WHERE session_id=?
                  AND canonical_tool=?
                  AND schema_version=?
                  AND adapter_id=?
                  AND task_id=?
                  AND stable_invocation_hash=?
                  AND (
                    stable_invocation_hash != ''
                    OR (args_hash=? AND artifact_hash=?)
                  )
                  AND risk_effect_level=?
                  AND risk_egress_level=?
                  AND COALESCE(browser_generation, '')=COALESCE(?, '')
                  AND browser_binding_id=?
                  AND runtime_generation=?
                  AND task_execution_fingerprint=?
                  AND (
                    (target_generation IS NULL AND ? IS NULL)
                    OR target_generation=?
                  )
                  AND state='active'
                  AND expires_at>?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (
                    ticket["session_id"],
                    ticket["canonical_tool"],
                    int(ticket.get("schema_version") or 1),
                    identity.get("adapter_id") or "",
                    identity.get("task_id") or "",
                    identity.get("stable_invocation_hash") or "",
                    ticket.get("args_hash") or "",
                    ticket.get("artifact_hash") or "",
                    ticket["risk_effect_level"],
                    ticket["risk_egress_level"],
                    ticket.get("browser_generation"),
                    ticket.get("browser_binding_id") or "",
                    ticket.get("runtime_generation") or "",
                    identity.get("task_execution_fingerprint") or ticket.get("task_execution_fingerprint") or "",
                    ticket.get("target_generation"),
                    ticket.get("target_generation"),
                    _now_iso(),
                ),
            ).fetchone()
            return dict(row) if row else None
        finally:
            if owned:
                conn.close()

    def expire_approval(self, approval_id: str, conn: sqlite3.Connection | None = None) -> dict:
        return self._set_approval_state(approval_id, "expired", conn=conn)

    def mark_approval_consumed(self, approval_id: str, conn: sqlite3.Connection | None = None) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        try:
            cursor = conn.execute(
                """
                UPDATE agent_approvals
                SET state='consumed', consumed_at=?, updated_at=?
                WHERE approval_id=? AND state='approved'
                """,
                (now, now, approval_id),
            )
            if cursor.rowcount == 0:
                raise KeyError(approval_id)
            result = self.get_approval(approval_id, conn=conn)
            if owned:
                conn.commit()
            return result
        finally:
            if owned:
                conn.close()

    def _set_approval_state(
        self,
        approval_id: str,
        state: str,
        conn: sqlite3.Connection | None = None,
    ) -> dict:
        owned = conn is None
        conn = conn or self._connect()
        now = _now_iso()
        try:
            cursor = conn.execute(
                """
                UPDATE agent_approvals
                SET state=?, updated_at=?
                WHERE approval_id=? AND state IN ('pending', 'approved')
                """,
                (state, now, approval_id),
            )
            if cursor.rowcount == 0:
                existing = conn.execute(
                    "SELECT * FROM agent_approvals WHERE approval_id=?",
                    (approval_id,),
                ).fetchone()
                if existing is None:
                    raise KeyError(approval_id)
                return self._approval_from_row(existing)
            result = self.get_approval(approval_id, conn=conn)
            if owned:
                conn.commit()
            return result
        finally:
            if owned:
                conn.close()

    def _capability_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "capability_id": row["capability_id"],
            "source": row["source"],
            "adapter_id": row["adapter_id"],
            "task_id": row["task_id"],
            "title": row["title"],
            "platform": row["platform"],
            "platform_aliases": _json_list(row["platform_aliases_json"]),
            "domains": _json_list(row["domains_json"]),
            "object_types": _json_list(row["object_types_json"]),
            "actions": _json_list(row["actions_json"]),
            "input_schema": _json_loads(row["input_schema_json"]),
            "output_schema": _json_loads(row["output_schema_json"]),
            "browser_required": bool(row["browser_required"]),
            "risk_profile": _json_loads(row["risk_json"]),
            "prerequisites": _json_list(row["prerequisites_json"]),
            "evidence_examples": _json_list(row["evidence_examples_json"]),
            "profile_hash": row["profile_hash"],
            "node_hash": row["node_hash"],
            "execution_fingerprint": row["execution_fingerprint"],
            "available": bool(row["available"]),
            "availability_reason": row["availability_reason"],
            "reliability_score": float(row["reliability_score"]),
            "updated_at": row["updated_at"],
        }

    def _schedule_binding_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "schedule_uid": row["schedule_uid"],
            "session_id": row["session_id"],
            "goal_id": row["goal_id"],
            "plan_id": row["plan_id"],
            "capability_id": row["capability_id"],
            "skill_id": row["skill_id"],
            "adapter_id": row["adapter_id"],
            "task_id": row["task_id"],
            "capability_profile_hash": row["capability_profile_hash"],
            "capability_node_hash": row["capability_node_hash"],
            "task_execution_fingerprint": row["task_execution_fingerprint"],
            "approval_id": row["approval_id"],
            "preview_id": row["preview_id"],
            "params_summary": _json_loads(row["params_summary_json"]),
            "heartbeat_policy": _json_loads(row["heartbeat_policy_json"]),
            "state": row["state"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _trust_profile_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "trust_profile_id": row["trust_profile_id"],
            "session_id": row["session_id"],
            "mode": row["mode"],
            "workspace_root": row["workspace_root"],
            "writable_roots": _json_list(row["writable_roots_json"]),
            "denied_paths": _json_list(row["denied_paths_json"]),
            "allowed_hosts": _json_list(row["allowed_hosts_json"]) if "allowed_hosts_json" in row.keys() else [],
            "hooks": _json_loads(row["hooks_json"]) if "hooks_json" in row.keys() else {},
            "shell_policy": row["shell_policy"],
            "network_policy": row["network_policy"],
            "destructive_policy": row["destructive_policy"],
            "max_runtime_seconds": int(row["max_runtime_seconds"] or 120),
            "max_output_bytes": int(row["max_output_bytes"] or 20000),
            "checkpoint_policy": row["checkpoint_policy"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _permission_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "permission_id": row["permission_id"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "tool_call_id": row["tool_call_id"],
            "tool_name": row["tool_name"],
            "summary": row["summary"],
            "input_hash": row["input_hash"],
            "input_summary": _json_loads(row["input_summary_json"]),
            "destructive": bool(row["destructive"]),
            "decision": row["decision"],
            "scope": row["scope"],
            "decided_by": row["decided_by"],
            "expires_at": row["expires_at"],
            "consumed_at": row["consumed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _workspace_checkpoint_from_row(self, row: sqlite3.Row) -> dict:
        rollback_status = row["rollback_status"] if "rollback_status" in row.keys() else "unavailable"
        rollback_result = _json_loads(row["rollback_result_json"]) if "rollback_result_json" in row.keys() else {}
        return {
            "checkpoint_id": row["checkpoint_id"],
            "session_id": row["session_id"],
            "goal_id": row["goal_id"],
            "root": row["root"],
            "git_head": row["git_head"],
            "diff_stat": _json_loads(row["diff_stat_json"]),
            "files": _json_list(row["files_json"]),
            "reason": row["reason"],
            "snapshot_version": int(row["snapshot_version"] or 0) if "snapshot_version" in row.keys() else 0,
            "rollback_status": rollback_status,
            "rollback_available": rollback_status == "available",
            "rollback_result": rollback_result,
            "rollback_tool_call_id": row["rollback_tool_call_id"] if "rollback_tool_call_id" in row.keys() else "",
            "rollback_event_id": row["rollback_event_id"] if "rollback_event_id" in row.keys() else "",
            "created_at": row["created_at"],
        }

    def _shell_task_from_row(self, row: sqlite3.Row) -> dict:
        output = _json_loads(row["output_json"])
        return {
            "shell_task_id": row["shell_task_id"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "tool_call_id": row["tool_call_id"],
            "cwd": row["cwd"],
            "command_summary": row["command_summary"],
            "status": row["status"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
            "exit_code": int(row["exit_code"] or 0),
            "output_ref": row["output_ref"],
            "output": str(output.get("output") or ""),
            "truncated": bool(row["truncated"]),
            "process_id": int(row["process_id"] or 0) if "process_id" in row.keys() else 0,
            "process_generation": row["process_generation"] if "process_generation" in row.keys() else "",
        }

    def _memory_from_row(self, row: sqlite3.Row) -> dict:
        keys = set(row.keys())
        return {
            "memory_id": row["memory_id"],
            "session_id": row["session_id"],
            "scope": row["scope"],
            "kind": row["kind"],
            "content": row["content"],
            "summary": row["summary"],
            "source_ref": row["source_ref"],
            "confidence": float(row["confidence"] if row["confidence"] is not None else 0.8),
            "source_goal_id": row["source_goal_id"] if "source_goal_id" in keys else "",
            "source_review_id": row["source_review_id"] if "source_review_id" in keys else "",
            "provenance": _json_loads(row["provenance_json"]) if "provenance_json" in keys else {},
            "idempotency_key": (row["idempotency_key"] or "") if "idempotency_key" in keys else "",
            "expires_at": row["expires_at"],
            "deleted_at": row["deleted_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _persona_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "session_id": row["session_id"],
            "display_name": row["display_name"],
            "tone": row["tone"],
            "interaction_rules": _json_list(row["interaction_rules_json"]),
            "user_preferences": _json_list(row["user_preferences_json"]),
            "updated_at": row["updated_at"],
        }

    def _soul_policy_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "session_id": row["session_id"],
            "principles": _json_list(row["principles_json"]),
            "refusal_rules": _json_list(row["refusal_rules_json"]),
            "escalation_rules": _json_list(row["escalation_rules_json"]),
            "review_rules": _json_list(row["review_rules_json"]),
            "updated_at": row["updated_at"],
        }

    def _session_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "session_id": row["session_id"],
            "mode": row["mode"],
            "model_ref": {"provider_id": row["provider_id"], "model_id": row["model_id"]},
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _turn_from_row(self, row: sqlite3.Row | dict) -> dict:
        return {
            "turn_id": row["turn_id"],
            "session_id": row["session_id"],
            "content": row["content"],
            "mode": row["mode"],
            "model_ref": {"provider_id": row["provider_id"], "model_id": row["model_id"]},
            "status": row["status"],
            "checkpoint": _json_loads(row["checkpoint_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _event_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "event_id": row["event_id"],
            "turn_id": row["turn_id"],
            "sequence": row["sequence"],
            "type": row["event_type"],
            "payload": _json_loads(row["payload_json"]),
            "created_at": row["created_at"],
        }

    def _attachment_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "attachment_id": row["attachment_id"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"] or "",
            "sanitized_name": row["sanitized_name"],
            "media_type": row["media_type"],
            "size": int(row["size"] or 0),
            "sha256": row["sha256"],
            "relative_path": row["relative_path"],
            "state": row["state"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _tool_call_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "tool_call_id": row["tool_call_id"],
            "turn_id": row["turn_id"],
            "sequence": row["sequence"],
            "tool_name": row["tool_name"],
            "schema_version": row["schema_version"] if "schema_version" in row.keys() else 1,
            "request_hash": row["request_hash"] if "request_hash" in row.keys() else "",
            "status": row["status"],
            "input": _json_loads(row["input_json"]),
            "output": _json_loads_any(row["output_json"]),
            "error": row["error"] if "error" in row.keys() else "",
            "idempotency_key": row["idempotency_key"] if "idempotency_key" in row.keys() else None,
            "process_generation": row["process_generation"] if "process_generation" in row.keys() else "",
            "owner": row["owner"] if "owner" in row.keys() else "",
            "started_at": row["started_at"] if "started_at" in row.keys() else "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _run_ref_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "run_ref": row["run_ref"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "tool_call_id": row["tool_call_id"],
            "capability_ref": row["capability_ref"] if "capability_ref" in row.keys() else "",
            "idempotency_key": row["idempotency_key"] if "idempotency_key" in row.keys() else None,
            "request_hash": row["request_hash"] if "request_hash" in row.keys() else "",
            "state": row["state"] if "state" in row.keys() else "submitted",
            "runtime_handle": _json_loads(row["runtime_handle_json"]),
            "expires_at": row["expires_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"] if "updated_at" in row.keys() else row["created_at"],
        }

    def _approval_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "approval_id": row["approval_id"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "tool_call_id": row["tool_call_id"],
            "tool_name": row["tool_name"],
            "canonical_tool": row["canonical_tool"],
            "schema_version": row["schema_version"],
            "args_hash": row["args_hash"],
            "artifact_hash": row["artifact_hash"],
            "risk_effect_level": row["risk_effect_level"],
            "risk_egress_level": row["risk_egress_level"],
            "scope": row["scope"],
            "state": row["state"],
            "decision": row["decision"] if "decision" in row.keys() else "pending",
            "expires_at": row["expires_at"],
            "nonce": row["nonce"],
            "browser_generation": row["browser_generation"],
            "browser_binding_id": row["browser_binding_id"] if "browser_binding_id" in row.keys() else "",
            "runtime_generation": row["runtime_generation"] if "runtime_generation" in row.keys() else "",
            "target_generation": row["target_generation"] if "target_generation" in row.keys() else None,
            "task_execution_fingerprint": row["task_execution_fingerprint"] if "task_execution_fingerprint" in row.keys() else "",
            "evidence_hash": row["evidence_hash"] if "evidence_hash" in row.keys() else row["artifact_hash"],
            "consumed_at": row["consumed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _prepared_intent_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "intent_id": row["intent_id"],
            "process_generation": row["process_generation"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "tool_call_id": row["tool_call_id"],
            "run_ref": row["run_ref"],
            "capability_ref": row["capability_ref"],
            "adapter_id": row["adapter_id"],
            "task_id": row["task_id"],
            "task_execution_fingerprint": row["task_execution_fingerprint"] if "task_execution_fingerprint" in row.keys() else "",
            "canonical_args": _json_loads(row["canonical_args_json"]),
            "input_schema": _json_list(row["input_schema_json"] if "input_schema_json" in row.keys() else "[]"),
            "input_schema_hash": row["input_schema_hash"] if "input_schema_hash" in row.keys() else "",
            "permitted_attachment_ids": _json_list(row["permitted_attachment_ids_json"] if "permitted_attachment_ids_json" in row.keys() else "[]"),
            "args_hash": row["args_hash"],
            "prepared_id": row["prepared_id"],
            "run_uid": row["run_uid"],
            "task_run_id": row["task_run_id"],
            "browser_binding_id": row["browser_binding_id"],
            "runtime_generation": row["runtime_generation"],
            "target_generation": row["target_generation"],
            "approval_id": row["approval_id"],
            "evidence_hash": row["evidence_hash"],
            "evidence_url": row["evidence_url"],
            "runtime_handle": _json_loads(row["runtime_handle_json"] if "runtime_handle_json" in row.keys() else "{}"),
            "state": row["state"],
            "terminal_reason": row["terminal_reason"],
            "cleanup_target": row["cleanup_target"] if "cleanup_target" in row.keys() else "",
            "cleanup_reason": row["cleanup_reason"] if "cleanup_reason" in row.keys() else "",
            "cleanup_previous_state": row["cleanup_previous_state"] if "cleanup_previous_state" in row.keys() else "",
            "expires_at": row["expires_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _explore_review_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "review_id": row["review_id"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "tool_call_id": row["tool_call_id"],
            "state": row["state"],
            "choice": row["choice"],
            "findings": _json_loads(row["findings_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _author_install_from_row(self, row: sqlite3.Row) -> dict:
        return {
            "artifact_ref": row["artifact_ref"],
            "session_id": row["session_id"],
            "turn_id": row["turn_id"],
            "review_id": row["review_id"],
            "tool_call_id": row["tool_call_id"],
            "approval_id": row["approval_id"],
            "adapter_id": row["adapter_id"],
            "version": row["version"],
            "content_hash": row["content_hash"],
            "state": row["state"],
            "installed_at": row["installed_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
