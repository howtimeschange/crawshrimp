import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.models import AgentStateConflict, ModelRef
from core.agent.store import AgentStore


class AgentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agent-runtime.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_transition_and_event_are_atomic_and_reopenable(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = store.create_turn(session["session_id"], "导出 Temu 流量", "auto", session["model_ref"])
        store.transition_turn(turn["turn_id"], {"queued"}, "running", {"worker_generation": "w1"})
        store.close()

        reopened = AgentStore(self.db_path)
        self.assertEqual(reopened.get_turn(turn["turn_id"])["status"], "running")
        self.assertEqual([e["sequence"] for e in reopened.list_events(turn["turn_id"], 0)], [1, 2])

    def test_append_event_sequences_are_monotonic_per_turn_after_reopen(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        first = store.create_turn(session["session_id"], "first", "auto", session["model_ref"])
        second = store.create_turn(session["session_id"], "second", "auto", session["model_ref"])
        store.append_event(first["turn_id"], "agent_delta", {"text": "a"})
        store.close()

        reopened = AgentStore(self.db_path)
        event = reopened.append_event(first["turn_id"], "agent_delta", {"text": "b"})

        self.assertEqual(event["sequence"], 3)
        self.assertEqual([e["sequence"] for e in reopened.list_events(first["turn_id"], 1)], [2, 3])
        self.assertEqual([e["sequence"] for e in reopened.list_events(second["turn_id"], 0)], [1])

    def test_append_event_once_replays_the_same_lifecycle_event(self):
        store = AgentStore(self.db_path)
        self.addCleanup(store.close)
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = store.create_turn(session["session_id"], "这个页面以后要能自动导出", "auto", session["model_ref"])

        first = store.append_event_once(
            turn["turn_id"],
            "goal_identified",
            {"goal_id": f"goal:{turn['turn_id']}", "domain": "onboarding"},
            f"goal:{turn['turn_id']}",
        )
        second = store.append_event_once(
            turn["turn_id"],
            "goal_identified",
            {"goal_id": f"goal:{turn['turn_id']}", "domain": "onboarding"},
            f"goal:{turn['turn_id']}",
        )

        self.assertEqual(first["event_id"], second["event_id"])
        matching = [event for event in store.list_events(turn["turn_id"]) if event["type"] == "goal_identified"]
        self.assertEqual(len(matching), 1)
        self.assertEqual(store.get_latest_event(turn["turn_id"], "goal_identified")["event_id"], first["event_id"])

    def test_list_tool_calls_for_turn_is_sequence_ordered(self):
        store = AgentStore(self.db_path)
        self.addCleanup(store.close)
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = store.create_turn(session["session_id"], "inspect", "auto", session["model_ref"])
        store.begin_tool_call(turn["turn_id"], "call-b", "knowledge.search", {"query": "B"}, "idem-b")
        store.begin_tool_call(turn["turn_id"], "call-a", "browser.observe", {"run_uid": "run-a"}, "idem-a")

        rows = store.list_tool_calls_for_turn(turn["turn_id"])

        self.assertEqual([row["tool_call_id"] for row in rows], ["call-b", "call-a"])
        self.assertEqual([row["sequence"] for row in rows], [1, 2])

    def test_state_conflict_does_not_write_checkpoint_or_event(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = store.create_turn(session["session_id"], "conflict", "auto", session["model_ref"])

        with self.assertRaises(AgentStateConflict):
            store.transition_turn(turn["turn_id"], {"running"}, "completed", {"result": "done"})

        persisted = store.get_turn(turn["turn_id"])
        self.assertEqual(persisted["status"], "queued")
        self.assertEqual(persisted["checkpoint"], {})
        self.assertEqual([e["sequence"] for e in store.list_events(turn["turn_id"], 0)], [1])

    def test_recover_interrupted_turns_marks_active_turns_and_records_events(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        queued = store.create_turn(session["session_id"], "queued", "auto", session["model_ref"])
        running = store.create_turn(session["session_id"], "running", "auto", session["model_ref"])
        awaiting = store.create_turn(session["session_id"], "awaiting", "auto", session["model_ref"])
        completed = store.create_turn(session["session_id"], "completed", "auto", session["model_ref"])
        store.transition_turn(running["turn_id"], {"queued"}, "running", {"worker_generation": "w1"})
        store.transition_turn(awaiting["turn_id"], {"queued"}, "awaiting_approval", {"approval_id": "approval-old"})
        store.transition_turn(completed["turn_id"], {"queued"}, "completed", {"ok": True})
        store.save_worker_token("queued-token", session["session_id"], queued["turn_id"], "worker-queued")
        store.save_worker_token("running-token", session["session_id"], running["turn_id"], "worker-running")
        store.save_worker_token("awaiting-token", session["session_id"], awaiting["turn_id"], "worker-awaiting")
        store.close()

        reopened = AgentStore(self.db_path)
        recovered = reopened.recover_interrupted_turns()

        self.assertEqual({item["turn_id"] for item in recovered}, {queued["turn_id"], running["turn_id"], awaiting["turn_id"]})
        self.assertEqual(reopened.get_turn(queued["turn_id"])["status"], "interrupted")
        self.assertEqual(reopened.get_turn(running["turn_id"])["status"], "interrupted")
        self.assertEqual(reopened.get_turn(awaiting["turn_id"])["status"], "interrupted")
        self.assertEqual(reopened.get_turn(completed["turn_id"])["status"], "completed")
        self.assertEqual(reopened.list_events(queued["turn_id"], 1)[-1]["payload"]["status"], "interrupted")
        self.assertEqual(reopened.list_events(running["turn_id"], 2)[-1]["payload"]["status"], "interrupted")
        self.assertEqual(reopened.list_events(awaiting["turn_id"], 2)[-1]["payload"]["status"], "interrupted")
        self.assertEqual(reopened.list_active_turns(), [])
        for token, turn in [("queued-token", queued), ("running-token", running), ("awaiting-token", awaiting)]:
            with self.assertRaisesRegex(PermissionError, "revoked"):
                reopened.validate_worker_token(token, turn["turn_id"])
        self.assertEqual(reopened.recover_interrupted_turns(), [])

    def test_idempotency_key_is_dispatched_once_across_store_connections(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        turn = store.create_turn(session["session_id"], "race", "auto", session["model_ref"])
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def begin_from_connection(index: int) -> None:
            local_store = AgentStore(self.db_path)
            barrier.wait(timeout=5)
            try:
                call, should_dispatch = local_store.begin_tool_call(
                    turn_id=turn["turn_id"],
                    tool_call_id="call-race",
                    tool_name="chrome.health",
                    args={},
                    idempotency_key="idem-race",
                )
                outcome = ("dispatch" if should_dispatch else "replay", call["status"])
            except RuntimeError as exc:
                outcome = ("in_progress", getattr(exc, "retryable", False))
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=begin_from_connection, args=(idx,)) for idx in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        self.assertEqual(len(results), 2)
        self.assertEqual([item[0] for item in results].count("dispatch"), 1)
        self.assertIn(("in_progress", True), results)

    def test_capability_ref_can_only_be_claimed_once_across_store_connections(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        store.save_capability_ref(
            "cap-race",
            session_id=session["session_id"],
            kind="script_run",
            catalog_revision="rev-1",
            payload={"adapter_id": "temu", "task_id": "goods_data", "params_schema": []},
        )
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def claim_from_connection(index: int) -> None:
            local_store = AgentStore(self.db_path)
            barrier.wait(timeout=5)
            try:
                local_store.claim_capability_ref(
                    "cap-race",
                    session_id=session["session_id"],
                    kind="script_run",
                    claim_owner=f"call-{index}",
                )
                outcome = ("claimed", True)
            except RuntimeError as exc:
                outcome = ("in_progress", getattr(exc, "retryable", False))
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=claim_from_connection, args=(idx,)) for idx in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        self.assertEqual(len(results), 2)
        self.assertEqual([item[0] for item in results].count("claimed"), 1)
        self.assertIn(("in_progress", True), results)

    def test_egress_fields_migrate_and_round_trip_from_old_schema(self):
        import sqlite3

        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE agent_egress_providers (
                    turn_id TEXT PRIMARY KEY,
                    provider_id TEXT NOT NULL,
                    egress_level TEXT NOT NULL,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO agent_egress_providers(
                    turn_id, provider_id, egress_level, row_count, updated_at
                ) VALUES(?,?,?,?,?)
                """,
                ("turn-old", "1xm", "business_summary", 3, "2026-07-12T00:00:00+00:00"),
            )

        store = AgentStore(self.db_path)
        self.assertEqual(store.get_egress_provider("turn-old")["fields"], [])

        store.record_egress_provider(
            "turn-old",
            "1xm",
            "business_summary",
            2,
            fields=["sku", "sales", "sku"],
        )

        record = store.get_egress_provider("turn-old")
        self.assertEqual(record["fields"], ["sales", "sku"])

    def test_run_ref_reserve_and_attach_preserves_request_identity(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        turn = store.create_turn(session["session_id"], "run", "auto", session["model_ref"])
        store.begin_tool_call(
            turn_id=turn["turn_id"],
            tool_call_id="call-run",
            tool_name="scripts.run",
            args={"capability_ref": "cap-1", "params": {"time_range": "近7日"}},
            idempotency_key="idem-run",
            process_generation="gen-1",
            owner="pid:1",
        )

        reserved = store.reserve_run_ref(
            session_id=session["session_id"],
            turn_id=turn["turn_id"],
            tool_call_id="call-run",
            capability_ref="cap-1",
        )
        attached = store.attach_reserved_run_ref(reserved["run_ref"], {"run_id": "runtime-1"})

        self.assertEqual(reserved["state"], "allocating")
        self.assertEqual(attached["state"], "submitted")
        self.assertEqual(attached["capability_ref"], "cap-1")
        self.assertEqual(attached["idempotency_key"], "idem-run")
        self.assertEqual(attached["runtime_handle"], {"run_id": "runtime-1"})
        self.assertEqual(store.resolve_run_ref(attached["run_ref"], session["session_id"])["runtime_handle"]["run_id"], "runtime-1")

    def test_recover_stale_tool_calls_only_fails_previous_generation_pending(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        turn = store.create_turn(session["session_id"], "pending", "auto", session["model_ref"])
        store.begin_tool_call(
            turn_id=turn["turn_id"],
            tool_call_id="call-current",
            tool_name="chrome.health",
            args={},
            idempotency_key="idem-current",
            process_generation="gen-current",
            owner="pid:1",
        )
        store.begin_tool_call(
            turn_id=turn["turn_id"],
            tool_call_id="call-old",
            tool_name="chrome.list_tabs",
            args={},
            idempotency_key="idem-old",
            process_generation="gen-old",
            owner="pid:1",
        )

        recovered = store.recover_stale_tool_calls("gen-current")

        self.assertEqual([item["tool_call_id"] for item in recovered], ["call-old"])
        self.assertEqual(store.get_tool_call("call-old")["error"], "gateway_restarted_before_tool_completion")
        self.assertEqual(store.get_tool_call("call-current")["status"], "pending")


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agent-runtime.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def _api_request(self, method: str, path: str, json_body: dict | None = None):
        async def run_request():
            from core import api_server

            body = json.dumps(json_body or {}).encode("utf-8") if json_body is not None else b""
            messages = []
            request_sent = False

            async def receive():
                nonlocal request_sent
                if not request_sent:
                    request_sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            await api_server.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": method,
                    "scheme": "http",
                    "path": path,
                    "raw_path": path.encode("utf-8"),
                    "query_string": b"",
                    "headers": [
                        (api_server.API_TOKEN_HEADER.encode("latin-1"), b"test-token"),
                        (b"content-type", b"application/json"),
                    ],
                    "client": ("127.0.0.1", 12345),
                    "server": ("127.0.0.1", 18765),
                },
                receive,
                send,
            )
            status_code = next((item["status"] for item in messages if item["type"] == "http.response.start"), 500)
            response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            return status_code, json.loads(response_body.decode("utf-8") or "{}")

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "test-token"}, clear=False):
            return asyncio.run(run_request())

    def test_importing_api_server_does_not_create_agent_runtime_db(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            script = """
from pathlib import Path
from core import api_server
root = Path(__import__("os").environ["CRAWSHRIMP_DATA"])
print("db_exists", (root / "agent-runtime.db").exists())
print("db_files", sorted(p.name for p in root.glob("*agent*")))
"""
            env = dict(os.environ)
            env.update({
                "CRAWSHRIMP_DATA": temp_dir,
                "CRAWSHRIMP_API_TOKEN": "test-token",
                "PYTHONPATH": ".",
            })
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("db_exists False", result.stdout)
        self.assertIn("db_files []", result.stdout)

    def test_agent_session_and_event_routes_use_store_backed_service(self):
        from core import api_server
        from core.agent.service import AgentService

        original_service = api_server.agent_service
        api_server.agent_service = AgentService(AgentStore(self.db_path))
        try:
            session = api_server.create_agent_session(
                api_server.AgentSessionCreateRequest(
                    mode="auto",
                    model=ModelRef(provider_id="codex", model_id="gpt-5"),
                )
            )
            turn = api_server.create_agent_turn(
                api_server.AgentTurnCreateRequest(
                    session_id=session["session_id"],
                    content="inspect",
                    mode="auto",
                    model=session["model_ref"],
                )
            )
            events = api_server.list_agent_events(turn["turn_id"], after=0)
        finally:
            api_server.agent_service.close()
            api_server.agent_service = original_service

        self.assertEqual(session["model_ref"]["provider_id"], "codex")
        self.assertEqual(events["events"][0]["sequence"], 1)

    def test_missing_turn_events_route_returns_404(self):
        from core import api_server
        from core.agent.service import AgentService

        original_service = api_server.agent_service
        api_server.agent_service = AgentService(AgentStore(self.db_path))
        try:
            status_code, body = self._api_request("GET", "/agent/turns/turn-does-not-exist/events")
        finally:
            api_server.agent_service.close()
            api_server.agent_service = original_service

        self.assertEqual(status_code, 404)
        self.assertEqual(body["detail"], "agent turn not found")


if __name__ == "__main__":
    unittest.main()
