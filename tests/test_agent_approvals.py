import asyncio
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from core.agent.approvals import (
    ApprovalAlreadyConsumed,
    ApprovalBindingMismatch,
    ApprovalExpired,
    ApprovalNotUsable,
    ApprovalService,
)
from core.agent.models import ModelRef, ToolInvocation
from core.agent.service import AgentService
from core.agent.store import AgentStore


class AgentApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "inspect", "auto", self.session["model_ref"])
        self.approvals = ApprovalService(self.store)

    def tearDown(self):
        self.temp_dir.cleanup()

    def invocation(self, **overrides):
        payload = {
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "call-1",
            "tool_name": "browser.observe",
            "canonical_tool": "browser.observe",
            "schema_version": 1,
            "args": {"path": "a.xlsx"},
            "artifact_hash": "sha256:artifact-a",
            "risk": {"effect_level": "local_read", "egress_level": "business_detail"},
            "browser_generation": "browser-gen-1",
        }
        payload.update(overrides)
        return ToolInvocation(**payload)

    def test_ticket_is_single_use_and_rejects_changed_args(self):
        ticket = self.approvals.issue(self.invocation(args={"path": "a.xlsx"}), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_once")

        consumed = self.approvals.consume(ticket["approval_id"], self.invocation(args={"path": "a.xlsx"}))

        self.assertEqual(consumed["state"], "consumed")
        with self.assertRaises(ApprovalAlreadyConsumed):
            self.approvals.consume(ticket["approval_id"], self.invocation(args={"path": "a.xlsx"}))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.invocation(args={"path": "b.xlsx"}))

    def test_ticket_binds_artifact_scope_nonce_and_browser_generation(self):
        ticket = self.approvals.issue(self.invocation(), expires_in=60, scope="current_tab")

        self.assertEqual(ticket["scope"], "current_tab")
        self.assertRegex(ticket["nonce"], r"^[A-Za-z0-9_-]{32,}$")
        self.assertEqual(ticket["browser_generation"], "browser-gen-1")
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.invocation(artifact_hash="sha256:artifact-b"))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.invocation(browser_generation="browser-gen-2"))

    def test_rejected_and_expired_tickets_are_not_usable(self):
        rejected = self.approvals.issue(self.invocation(tool_call_id="call-rejected"), expires_in=60)
        self.approvals.decide(rejected["approval_id"], "reject")
        with self.assertRaises(ApprovalNotUsable):
            self.approvals.consume(rejected["approval_id"], self.invocation(tool_call_id="call-rejected"))

        expired = self.approvals.issue(self.invocation(tool_call_id="call-expired"), expires_in=-1)
        self.approvals.decide(expired["approval_id"], "allow_once")
        with self.assertRaises(ApprovalExpired):
            self.approvals.consume(expired["approval_id"], self.invocation(tool_call_id="call-expired"))

    def test_pending_ticket_pauses_until_allow_once_decision(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-pending"), expires_in=60)

        with self.assertRaises(ApprovalNotUsable) as raised:
            self.approvals.consume(ticket["approval_id"], self.invocation(tool_call_id="call-pending"))
        persisted = self.store.get_approval(ticket["approval_id"])

        self.assertEqual(str(raised.exception), "pending")
        self.assertEqual(persisted["state"], "pending")
        self.assertIsNone(persisted["consumed_at"])

        self.approvals.decide(ticket["approval_id"], "allow_once")
        consumed = self.approvals.consume(ticket["approval_id"], self.invocation(tool_call_id="call-pending"))

        self.assertEqual(consumed["state"], "consumed")

    def test_consumed_ticket_cannot_be_reapproved(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-resurrect"), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_once")
        self.approvals.consume(ticket["approval_id"], self.invocation(tool_call_id="call-resurrect"))

        with self.assertRaisesRegex(ValueError, "not pending"):
            self.approvals.decide(ticket["approval_id"], "allow_once")
        with self.assertRaises(ApprovalAlreadyConsumed):
            self.approvals.consume(ticket["approval_id"], self.invocation(tool_call_id="call-resurrect"))

    def test_concurrent_double_consume_succeeds_once(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-race"), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_once")
        barrier = threading.Barrier(2)
        results = []
        lock = threading.Lock()

        def consume_once():
            barrier.wait()
            try:
                result = ApprovalService(AgentStore(self.store.db_path)).consume(
                    ticket["approval_id"],
                    self.invocation(tool_call_id="call-race"),
                )
            except Exception as exc:
                result = exc
            with lock:
                results.append(result)

        first = threading.Thread(target=consume_once)
        second = threading.Thread(target=consume_once)
        first.start()
        second.start()
        first.join()
        second.join()

        self.assertEqual(sum(isinstance(item, dict) for item in results), 1)
        self.assertEqual(sum(isinstance(item, ApprovalAlreadyConsumed) for item in results), 1)

    def test_approval_api_issues_decides_and_consumes_ticket(self):
        from core import api_server

        original_service = api_server.agent_service
        api_server.agent_service = AgentService(self.store)
        try:
            issued = api_server.issue_agent_approval(
                api_server.AgentApprovalIssueRequest(
                    invocation=self.invocation(),
                    expires_in=60,
                    scope="current_tab",
                )
            )
            decided = api_server.decide_agent_approval(
                issued["approval_id"],
                api_server.AgentApprovalDecisionRequest(decision="allow_once"),
            )
            consumed = api_server.consume_agent_approval(
                issued["approval_id"],
                api_server.AgentApprovalConsumeRequest(invocation=self.invocation()),
            )
        finally:
            api_server.agent_service = original_service

        self.assertEqual(decided["state"], "approved")
        self.assertEqual(consumed["state"], "consumed")

    def test_http_missing_approval_returns_404(self):
        async def run_request():
            from core import api_server

            body = json.dumps({"decision": "allow_once"}).encode("utf-8")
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
            api_server.agent_service = AgentService(self.store)
            try:
                await api_server.app(
                    {
                        "type": "http",
                        "asgi": {"version": "3.0"},
                        "http_version": "1.1",
                        "method": "POST",
                        "scheme": "http",
                        "path": "/agent/approvals/missing/decision",
                        "raw_path": b"/agent/approvals/missing/decision",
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
            finally:
                api_server.agent_service = original_service

            status = next(item["status"] for item in messages if item["type"] == "http.response.start")
            response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            return status, json.loads(response_body.decode("utf-8") or "{}")

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "test-token"}, clear=False):
            status, body = asyncio.run(run_request())

        self.assertEqual(status, 404)
        self.assertEqual(body["detail"], "agent approval not found")


if __name__ == "__main__":
    unittest.main()
