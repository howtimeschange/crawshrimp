from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from core.agent.models import AgentStateConflict, ModelRef


ACTIVE_TURN_STATUSES = {"queued", "running"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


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
                    status TEXT NOT NULL,
                    input_json TEXT NOT NULL DEFAULT '{}',
                    output_json TEXT NOT NULL DEFAULT '{}',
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
                """
            )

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

    def transition_turn(self, turn_id: str, expected: set[str], target: str, checkpoint: dict) -> dict:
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
        return self.get_turn(turn_id)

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

    def recover_interrupted_turns(self) -> list[dict]:
        recovered = []
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute(
                """
                SELECT *
                FROM agent_turns
                WHERE status IN ('queued', 'running')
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
                self.append_event(
                    row["turn_id"],
                    "turn_status",
                    {"status": "interrupted", "recovered_from_status": row["status"]},
                    conn=conn,
                )
                recovered.append(self._turn_from_row({**dict(row), "status": "interrupted", "checkpoint_json": json.dumps(checkpoint)}))
        return recovered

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
