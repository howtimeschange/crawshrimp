import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class AgentWorkerApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "inspect",
            "auto",
            self.session["model_ref"],
        )

    def tearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    def _api_request(self, method: str, path: str, json_body: dict | None = None, headers: list[tuple[bytes, bytes]] | None = None):
        async def run_request():
            from core import api_server

            body = json.dumps(json_body or {}).encode("utf-8") if json_body is not None else b""
            messages = []
            sent = False

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            original_service = api_server.agent_service
            api_server.agent_service = self.service
            try:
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
                        "headers": headers or [
                            (api_server.API_TOKEN_HEADER.encode("latin-1"), b"public-token"),
                            (b"content-type", b"application/json"),
                        ],
                        "client": ("127.0.0.1", 12345),
                        "server": ("127.0.0.1", 18765),
                    },
                    receive,
                    send,
                )
            finally:
                api_server.agent_service = original_service

            status = next(item["status"] for item in messages if item["type"] == "http.response.start")
            response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            return status, json.loads(response_body.decode("utf-8") or "{}")

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "public-token"}, clear=False):
            return asyncio.run(run_request())

    def test_duplicate_worker_event_is_idempotent(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        event = {
            "event_id": "evt-1",
            "idempotency_key": "idem-event-1",
            "type": "agent_delta",
            "payload": {"text": "hello"},
        }
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]

        first = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        second = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 200)
        self.assertEqual(first[1]["sequence"], second[1]["sequence"])
        self.assertEqual(len([e for e in self.store.list_events(self.turn["turn_id"], 0) if e["event_id"] == "evt-1"]), 1)

    def test_worker_token_cannot_call_public_agent_api_and_api_token_cannot_call_worker_api(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]

        public_with_worker = self._api_request(
            "GET",
            f"/agent/turns/{self.turn['turn_id']}",
            headers=[(b"x-crawshrimp-worker-token", token.encode("utf-8"))],
        )
        worker_with_public = self._api_request(
            "POST",
            f"/agent/worker/turns/{self.turn['turn_id']}/events",
            {"event_id": "evt-public", "type": "agent_delta", "payload": {}},
        )

        self.assertEqual(public_with_worker[0], 401)
        self.assertEqual(worker_with_public[0], 401)

    def test_worker_token_is_stored_as_digest_and_rejects_expired_or_wrong_scope(self):
        issued = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")
        token = issued["token"]
        db_bytes = (self.root / "agent-runtime.db").read_bytes()

        self.assertNotIn(token.encode("utf-8"), db_bytes)
        with sqlite3.connect(self.root / "agent-runtime.db") as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM agent_worker_tokens").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertIn("token_digest", rows[0].keys())
        self.assertNotEqual(rows[0]["token_digest"], token)
        self.assertEqual(rows[0]["scope"], "agent_worker")

        expired = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-expired", expires_in=-1)["token"]
        expired_headers = [(b"x-crawshrimp-worker-token", expired.encode("utf-8")), (b"content-type", b"application/json")]
        expired_result = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", {
            "event_id": "evt-expired",
            "type": "agent_delta",
            "payload": {},
        }, headers=expired_headers)
        self.assertEqual(expired_result[0], 401)

        with sqlite3.connect(self.root / "agent-runtime.db") as conn:
            conn.execute("UPDATE agent_worker_tokens SET scope='wrong_scope' WHERE token_digest=?", (rows[0]["token_digest"],))
        wrong_scope_headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        wrong_scope = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", {
            "event_id": "evt-scope",
            "type": "agent_delta",
            "payload": {},
        }, headers=wrong_scope_headers)
        self.assertEqual(wrong_scope[0], 401)

    def test_bootstrap_token_is_single_use_and_returns_bounded_turn_context_without_secret(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]

        first = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/bootstrap", {}, headers=headers)
        second = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/bootstrap", {}, headers=headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 401)
        self.assertEqual(first[1]["turn"]["turn_id"], self.turn["turn_id"])
        self.assertLessEqual(len(first[1]["tools"]), 15)
        self.assertNotIn("secret", json.dumps(first[1], ensure_ascii=False).lower())

    def test_abort_and_worker_crash_terminal_transitions_are_single_winner(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/bootstrap", {}, headers=headers)

        canceled = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/cancel", {})
        crashed = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/interrupted", {"reason": "worker_exit_23"})

        self.assertEqual(canceled[0], 200)
        self.assertEqual(crashed[0], 200)
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "cancelled")
        terminal_events = [
            e for e in self.store.list_events(self.turn["turn_id"], 0)
            if e["type"] == "turn_status" and e["payload"].get("status") in {"cancelled", "interrupted"}
        ]
        self.assertEqual(len(terminal_events), 1)

    def test_worker_tool_call_replays_persisted_result_after_interruption(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        headers = [(b"authorization", f"Bearer {token}".encode("utf-8")), (b"content-type", b"application/json")]
        payload = {
            "toolCall": {
                "id": "tool-call-1",
                "name": "scripts_search",
                "arguments": {"query": "temu"},
                "idempotencyKey": "idem-tool-1",
            },
        }
        new_payload = {
            "toolCall": {
                "id": "tool-call-2",
                "name": "scripts_search",
                "arguments": {"query": "temu"},
                "idempotencyKey": "idem-tool-2",
            },
        }
        event = {
            "event_id": "evt-after-terminal",
            "type": "agent_delta",
            "payload": {"text": "late"},
        }

        async def dispatch_once(canonical, session_id, turn_id, tool_call_id, args):
            return {"search_token": "search-token-1", "items": []}

        with patch.object(self.service, "_dispatch_c1_tool", new=AsyncMock(side_effect=dispatch_once)) as dispatch:
            first = self._api_request("POST", "/agent-worker/tools/call", payload, headers=headers)
            interrupted = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/interrupted", {"reason": "worker_exit_23"})
            second = self._api_request("POST", "/agent-worker/tools/call", payload, headers=headers)
            new_call = self._api_request("POST", "/agent-worker/tools/call", new_payload, headers=headers)
            late_event = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(interrupted[0], 200)
        self.assertEqual(second[0], 200)
        self.assertIn(new_call[0], {403, 409})
        self.assertEqual(late_event[0], 401)
        self.assertEqual(first[1], second[1])
        self.assertEqual(dispatch.await_count, 1)

    def test_terminal_turn_rejects_bootstrap_and_worker_token_issue(self):
        self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/settle", {"status": "completed", "checkpoint": {}})

        issued = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/worker-token", {"process_id": "late"})
        self.assertIn(issued[0], {403, 409})

    def test_worker_event_idempotency_is_bound_to_turn(self):
        token_one = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        other = self.service.create_turn(
            self.session["session_id"],
            "inspect other",
            "auto",
            self.session["model_ref"],
        )
        token_two = self.service.issue_worker_token(other["turn_id"], process_id="worker-2")["token"]
        first_headers = [(b"x-crawshrimp-worker-token", token_one.encode("utf-8")), (b"content-type", b"application/json")]
        second_headers = [(b"x-crawshrimp-worker-token", token_two.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "evt-cross",
            "idempotency_key": "idem-cross",
            "type": "agent_delta",
            "payload": {"secret": "turn-one"},
        }

        first = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=first_headers)
        second = self._api_request("POST", f"/agent/worker/turns/{other['turn_id']}/events", event, headers=second_headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 409)
        self.assertNotIn("turn-one", json.dumps(second[1], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
