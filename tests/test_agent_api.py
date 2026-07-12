import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        self.assertEqual(crashed[0], 409)
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "cancelled")
        terminal_events = [
            e for e in self.store.list_events(self.turn["turn_id"], 0)
            if e["type"] == "turn_status" and e["payload"].get("status") in {"cancelled", "interrupted"}
        ]
        self.assertEqual(len(terminal_events), 1)


if __name__ == "__main__":
    unittest.main()
