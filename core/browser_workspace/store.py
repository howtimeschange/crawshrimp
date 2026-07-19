from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from core import data_sink
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity


ACTIVE_STATES = ("allocating", "bound", "paused", "human_controlled")


class BrowserChildTargetConflict(RuntimeError):
    pass


class BrowserTargetOwnershipConflict(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class BrowserBindingStore:
    def _connect(self) -> sqlite3.Connection:
        return data_sink._get_conn()

    @staticmethod
    def _reap_expired_control_leases(
        conn: sqlite3.Connection,
        now: str,
        *,
        binding_id: str | None = None,
    ) -> None:
        """Expire stale leases and restore lease-less human-controlled bindings."""
        if binding_id:
            conn.execute(
                """
                UPDATE browser_control_leases
                SET state = 'expired', released_at = COALESCE(released_at, ?)
                WHERE binding_id = ? AND state = 'active' AND expires_at <= ?
                """,
                (now, binding_id, now),
            )
            conn.execute(
                """
                UPDATE browser_bindings
                SET state = 'paused'
                WHERE binding_id = ?
                  AND state = 'human_controlled'
                  AND NOT EXISTS (
                      SELECT 1 FROM browser_control_leases
                      WHERE browser_control_leases.binding_id = browser_bindings.binding_id
                        AND browser_control_leases.state = 'active'
                  )
                """,
                (binding_id,),
            )
            return

        conn.execute(
            """
            UPDATE browser_control_leases
            SET state = 'expired', released_at = COALESCE(released_at, ?)
            WHERE state = 'active' AND expires_at <= ?
            """,
            (now, now),
        )
        conn.execute(
            """
            UPDATE browser_bindings
            SET state = 'paused'
            WHERE state = 'human_controlled'
              AND NOT EXISTS (
                  SELECT 1 FROM browser_control_leases
                  WHERE browser_control_leases.binding_id = browser_bindings.binding_id
                    AND browser_control_leases.state = 'active'
              )
            """
        )

    def upsert_runtime(self, identity: ManagedRuntimeIdentity, identity_hash: str) -> dict[str, Any]:
        now = utc_now()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM browser_runtimes WHERE runtime_id = ?",
                (identity.runtime_id,),
            ).fetchone()
            if row and row["runtime_generation"] != identity.runtime_generation:
                conn.execute(
                    """
                    UPDATE browser_bindings
                    SET state = 'invalid', released_at = COALESCE(released_at, ?), lease_epoch = lease_epoch + 1
                    WHERE runtime_id = ?
                      AND runtime_generation = ?
                      AND state IN ('allocating','bound','paused','human_controlled')
                    """,
                    (now, identity.runtime_id, row["runtime_generation"]),
                )
            conn.execute(
                """
                INSERT INTO browser_runtimes (
                    runtime_id, profile_id, runtime_generation, status, identity_hash,
                    last_heartbeat_at, pid, profile_path, port, cdp_base_url, browser_ws_url, managed
                )
                VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(runtime_id) DO UPDATE SET
                    profile_id = excluded.profile_id,
                    runtime_generation = excluded.runtime_generation,
                    status = 'active',
                    identity_hash = excluded.identity_hash,
                    last_heartbeat_at = excluded.last_heartbeat_at,
                    pid = excluded.pid,
                    profile_path = excluded.profile_path,
                    port = excluded.port,
                    cdp_base_url = excluded.cdp_base_url,
                    browser_ws_url = excluded.browser_ws_url,
                    managed = excluded.managed
                """,
                (
                    identity.runtime_id,
                    identity.profile_id,
                    identity.runtime_generation,
                    identity_hash,
                    now,
                    identity.pid,
                    identity.profile_path,
                    identity.port,
                    identity.cdp_base_url,
                    identity.browser_ws_url,
                    1 if identity.managed else 0,
                ),
            )
            return dict(conn.execute("SELECT * FROM browser_runtimes WHERE runtime_id = ?", (identity.runtime_id,)).fetchone())

    def get_runtime(self, runtime_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM browser_runtimes WHERE runtime_id = ?", (runtime_id,)).fetchone()
            return dict(row) if row else None

    def get_active_runtime(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM browser_runtimes
                WHERE status = 'active'
                ORDER BY last_heartbeat_at DESC
                LIMIT 1
                """
            ).fetchone()
            return dict(row) if row else None

    def insert_binding(self, request: BrowserBindingRequest) -> dict[str, Any]:
        binding_id = f"bb_{uuid.uuid4().hex}"
        now = utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            primary_conflict = conn.execute(
                """
                SELECT binding_id
                FROM browser_bindings
                WHERE target_id = ?
                  AND state IN ('allocating','bound','paused','human_controlled')
                LIMIT 1
                """,
                (request.target_id,),
            ).fetchone()
            if primary_conflict:
                raise BrowserTargetOwnershipConflict(
                    f"browser target already owned by another binding: {request.target_id}"
                )
            child_conflict = conn.execute(
                """
                SELECT binding_id
                FROM browser_child_targets
                WHERE target_id = ?
                  AND state IN ('open','closing')
                LIMIT 1
                """,
                (request.target_id,),
            ).fetchone()
            if child_conflict:
                raise BrowserTargetOwnershipConflict(
                    f"browser target already owned by another binding: {request.target_id}"
                )
            conn.execute(
                """
                INSERT INTO browser_bindings (
                    binding_id, runtime_id, runtime_generation, target_id, target_generation,
                    run_uid, instance_uid, adapter_id, task_id, site_scope, state,
                    lease_epoch, created_at, released_at, url, title, is_main, owner
                )
                VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, 'bound', 1, ?, NULL, ?, ?, ?, ?)
                """,
                (
                    binding_id,
                    request.runtime_id,
                    request.runtime_generation,
                    request.target_id,
                    request.run_uid,
                    request.instance_uid,
                    request.adapter_id,
                    request.task_id,
                    request.site_scope,
                    now,
                    request.url,
                    request.title,
                    1 if request.main else 0,
                    request.owner,
                ),
            )
            return dict(conn.execute("SELECT * FROM browser_bindings WHERE binding_id = ?", (binding_id,)).fetchone())

    def get_binding(self, binding_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM browser_bindings WHERE binding_id = ?", (binding_id,)).fetchone()
            return dict(row) if row else None

    def get_binding_with_runtime(self, binding_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT b.*, r.pid, r.profile_path, r.port, r.cdp_base_url, r.browser_ws_url, r.identity_hash
                FROM browser_bindings b
                JOIN browser_runtimes r
                  ON r.runtime_id = b.runtime_id
                 AND r.runtime_generation = b.runtime_generation
                 AND r.status = 'active'
                WHERE b.binding_id = ?
                  AND b.state IN ('allocating','bound','paused','human_controlled')
                """,
                (binding_id,),
            ).fetchone()
            return dict(row) if row else None

    def active_main_for_run(self, run_uid: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM browser_bindings
                WHERE run_uid = ? AND is_main = 1 AND state IN ('allocating','bound','paused','human_controlled')
                LIMIT 1
                """,
                (run_uid,),
            ).fetchone()
            return dict(row) if row else None

    def list_active_bindings(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    b.binding_id,
                    b.run_uid,
                    b.instance_uid,
                    b.adapter_id,
                    b.task_id,
                    b.site_scope,
                    b.state,
                    b.created_at
                FROM browser_bindings b
                JOIN browser_runtimes r
                  ON r.runtime_id = b.runtime_id
                 AND r.runtime_generation = b.runtime_generation
                 AND r.status = 'active'
                WHERE b.state IN ('allocating','bound','paused','human_controlled')
                ORDER BY b.created_at ASC, b.binding_id ASC
                """
            ).fetchall()
            return [dict(row) for row in rows]

    def list_recent_page_urls(self, limit: int = 20) -> list[str]:
        safe_limit = max(1, min(int(limit or 20), 100))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT url
                FROM browser_bindings
                WHERE TRIM(url) != ''
                ORDER BY created_at DESC, binding_id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            return [str(row["url"] or "").strip() for row in rows if str(row["url"] or "").strip()]

    def release_binding(self, binding_id: str, owner: str) -> dict[str, Any] | None:
        now = utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM browser_bindings WHERE binding_id = ?", (binding_id,)).fetchone()
            if not row:
                return None
            if row["owner"] != owner:
                return {"owner_mismatch": True, **dict(row)}
            if row["state"] == "released":
                return dict(row)
            conn.execute(
                """
                UPDATE browser_bindings
                SET state = 'released', released_at = ?, lease_epoch = lease_epoch + 1
                WHERE binding_id = ? AND owner = ? AND state IN ('allocating','bound','paused','human_controlled')
                """,
                (now, binding_id, owner),
            )
            conn.execute(
                """
                UPDATE browser_control_leases
                SET state = 'revoked', released_at = COALESCE(released_at, ?)
                WHERE binding_id = ? AND state = 'active'
                """,
                (now, binding_id),
            )
            updated = conn.execute("SELECT * FROM browser_bindings WHERE binding_id = ?", (binding_id,)).fetchone()
            return dict(updated) if updated else None

    def invalidate_generation(self, runtime_id: str, old_generation: str) -> int:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            now = utc_now()
            cursor = conn.execute(
                """
                UPDATE browser_bindings
                SET state = 'invalid', released_at = COALESCE(released_at, ?), lease_epoch = lease_epoch + 1
                WHERE runtime_id = ? AND runtime_generation = ?
                  AND state IN ('allocating','bound','paused','human_controlled')
                """,
                (now, runtime_id, old_generation),
            )
            conn.execute(
                """
                UPDATE browser_control_leases
                SET state = 'revoked', released_at = COALESCE(released_at, ?)
                WHERE state = 'active'
                  AND binding_id IN (
                      SELECT binding_id FROM browser_bindings
                      WHERE runtime_id = ? AND runtime_generation = ?
                  )
                """,
                (now, runtime_id, old_generation),
            )
            return int(cursor.rowcount or 0)

    def issue_control_lease(
        self,
        *,
        binding_id: str,
        session_id: str,
        window_id: str,
        viewport_revision: int,
        issued_at: str,
        expires_at: str,
    ) -> dict[str, Any] | None:
        """Atomically create the sole live input lease for a bound target."""
        lease_id = f"bcl_{uuid.uuid4().hex}"
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._reap_expired_control_leases(conn, issued_at, binding_id=binding_id)
            existing = conn.execute(
                "SELECT lease_id FROM browser_control_leases WHERE binding_id = ? AND state = 'active' LIMIT 1",
                (binding_id,),
            ).fetchone()
            if existing:
                return None
            cursor = conn.execute(
                """
                UPDATE browser_bindings
                SET state = 'human_controlled'
                WHERE binding_id = ? AND state IN ('bound', 'paused')
                """,
                (binding_id,),
            )
            if cursor.rowcount != 1:
                return None
            conn.execute(
                """
                INSERT INTO browser_control_leases(
                    lease_id, binding_id, session_id, window_id, viewport_revision,
                    issued_at, expires_at, state, released_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', NULL)
                """,
                (lease_id, binding_id, session_id, window_id, int(viewport_revision), issued_at, expires_at),
            )
            row = conn.execute("SELECT * FROM browser_control_leases WHERE lease_id = ?", (lease_id,)).fetchone()
            return dict(row) if row else None

    def get_control_lease(self, lease_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM browser_control_leases WHERE lease_id = ?", (lease_id,)).fetchone()
            return dict(row) if row else None

    def get_current_control_lease(self, lease_id: str, now: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._reap_expired_control_leases(conn, now)
            row = conn.execute("SELECT * FROM browser_control_leases WHERE lease_id = ?", (lease_id,)).fetchone()
            return dict(row) if row else None

    def release_control_lease(
        self,
        lease_id: str,
        *,
        binding_id: str,
        session_id: str,
        window_id: str,
        now: str,
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM browser_control_leases WHERE lease_id = ?", (lease_id,)).fetchone()
            if not row:
                return None
            values = dict(row)
            if (
                values["binding_id"] != binding_id
                or values["session_id"] != session_id
                or values["window_id"] != window_id
            ):
                return {"owner_mismatch": True, **values}
            if values["state"] == "active":
                conn.execute(
                    "UPDATE browser_control_leases SET state = 'released', released_at = ? WHERE lease_id = ?",
                    (now, lease_id),
                )
                conn.execute(
                    "UPDATE browser_bindings SET state = 'paused' WHERE binding_id = ? AND state = 'human_controlled'",
                    (binding_id,),
                )
            updated = conn.execute("SELECT * FROM browser_control_leases WHERE lease_id = ?", (lease_id,)).fetchone()
            return dict(updated) if updated else None

    def validate_binding_target(self, binding_id: str, target_id: str, target_generation: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM browser_bindings b
                JOIN browser_runtimes r
                  ON r.runtime_id = b.runtime_id
                 AND r.runtime_generation = b.runtime_generation
                 AND r.status = 'active'
                WHERE b.binding_id = ?
                  AND b.target_id = ?
                  AND b.target_generation = ?
                  AND b.state IN ('allocating','bound','paused','human_controlled')
                LIMIT 1
                """,
                (binding_id, target_id, int(target_generation or 0)),
            ).fetchone()
            return bool(row)

    def validate_owned_target(self, binding_id: str, target_id: str, target_generation: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM browser_bindings b
                JOIN browser_runtimes r
                  ON r.runtime_id = b.runtime_id
                 AND r.runtime_generation = b.runtime_generation
                 AND r.status = 'active'
                LEFT JOIN browser_child_targets c
                  ON c.binding_id = b.binding_id
                 AND c.target_id = ?
                 AND c.state = 'open'
                WHERE b.binding_id = ?
                  AND b.target_generation = ?
                  AND b.state IN ('allocating','bound','paused','human_controlled')
                  AND (b.target_id = ? OR c.target_id IS NOT NULL)
                LIMIT 1
                """,
                (target_id, binding_id, int(target_generation or 0), target_id),
            ).fetchone()
            return bool(row)

    def register_child_target(self, binding_id: str, target_id: str, kind: str) -> dict[str, Any]:
        now = utc_now()
        safe_kind = str(kind or "page").strip() or "page"
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            primary_conflict = conn.execute(
                """
                SELECT binding_id
                FROM browser_bindings
                WHERE target_id = ?
                  AND state IN ('allocating','bound','paused','human_controlled')
                LIMIT 1
                """,
                (target_id,),
            ).fetchone()
            if primary_conflict:
                raise BrowserChildTargetConflict(
                    f"browser target already owned by another binding: {target_id}"
                )
            child_conflict = conn.execute(
                """
                SELECT binding_id
                FROM browser_child_targets
                WHERE target_id = ?
                  AND binding_id != ?
                  AND state IN ('open','closing')
                LIMIT 1
                """,
                (target_id, binding_id),
            ).fetchone()
            if child_conflict:
                raise BrowserChildTargetConflict(
                    f"browser child target already owned by another binding: {target_id}"
                )
            conn.execute(
                """
                INSERT INTO browser_child_targets (
                    binding_id, target_id, kind, state, created_at, claimed_at, closed_at
                )
                VALUES (?, ?, ?, 'open', ?, NULL, NULL)
                ON CONFLICT(binding_id, target_id) DO UPDATE SET
                    kind = excluded.kind,
                    state = CASE
                        WHEN browser_child_targets.state = 'closed' THEN browser_child_targets.state
                        ELSE 'open'
                    END
                """,
                (binding_id, target_id, safe_kind, now),
            )
            return dict(conn.execute(
                "SELECT * FROM browser_child_targets WHERE binding_id = ? AND target_id = ?",
                (binding_id, target_id),
            ).fetchone())

    def list_children(self, binding_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT *
                FROM browser_child_targets
                WHERE binding_id = ? AND state IN ('open','closing')
                ORDER BY created_at, target_id
                """,
                (binding_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def claim_for_close(self, binding_id: str, target_id: str) -> bool:
        now = utc_now()
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE browser_child_targets
                SET state = 'closing', claimed_at = COALESCE(claimed_at, ?)
                WHERE binding_id = ?
                  AND target_id = ?
                  AND state = 'open'
                """,
                (now, binding_id, target_id),
            )
            return int(cursor.rowcount or 0) == 1

    def mark_closed(self, binding_id: str, target_id: str) -> None:
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE browser_child_targets
                SET state = 'closed', closed_at = COALESCE(closed_at, ?)
                WHERE binding_id = ? AND target_id = ?
                """,
                (now, binding_id, target_id),
            )

    @staticmethod
    def row_to_public(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "browser_binding_id": row["binding_id"],
            "binding_id": row["binding_id"],
            "instance_uid": row["instance_uid"],
            "adapter_id": row["adapter_id"],
            "task_id": row["task_id"],
            "site_scope": row["site_scope"],
            "state": row["state"],
            "lease_epoch": row["lease_epoch"],
            "url": row["url"],
            "title": row["title"],
            "main": bool(row["is_main"]),
            "created_at": row["created_at"],
            "released_at": row["released_at"],
        }

    @staticmethod
    def row_to_private_bootstrap(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "browser_binding_id": row["binding_id"],
            "binding_id": row["binding_id"],
            "runtime_id": row["runtime_id"],
            "runtime_generation": row["runtime_generation"],
            "target_id": row["target_id"],
            "target_generation": row["target_generation"],
            "run_uid": row["run_uid"],
            "instance_uid": row["instance_uid"],
            "adapter_id": row["adapter_id"],
            "task_id": row["task_id"],
            "state": row["state"],
            "lease_epoch": row["lease_epoch"],
            "cdp_base_url": row["cdp_base_url"],
            "browser_ws_url": row["browser_ws_url"],
        }

    @staticmethod
    def as_json(value: dict[str, Any]) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
