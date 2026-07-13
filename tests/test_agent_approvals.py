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
    ApprovalStateConflict,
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

    def approved_invocation(self, ticket: dict, **overrides):
        payload = {
            "approval_scope": ticket["scope"],
            "approval_nonce": ticket["nonce"],
        }
        payload.update(overrides)
        return self.invocation(**payload)

    def _api_request(self, method: str, path: str, json_body: dict | None = None):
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
            api_server.agent_service = AgentService(self.store)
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
            return asyncio.run(run_request())

    def test_ticket_is_single_use_and_rejects_changed_args(self):
        ticket = self.approvals.issue(self.invocation(args={"path": "a.xlsx"}), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_once")

        consumed = self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, args={"path": "a.xlsx"}))

        self.assertEqual(consumed["state"], "consumed")
        with self.assertRaises(ApprovalAlreadyConsumed):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, args={"path": "a.xlsx"}))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, args={"path": "b.xlsx"}))

    def test_ticket_binds_artifact_scope_nonce_and_browser_generation(self):
        ticket = self.approvals.issue(self.invocation(), expires_in=60, scope="current_tab")

        self.assertEqual(ticket["scope"], "current_tab")
        self.assertRegex(ticket["nonce"], r"^[A-Za-z0-9_-]{32,}$")
        self.assertEqual(ticket["browser_generation"], "browser-gen-1")
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, artifact_hash="sha256:artifact-b"))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, browser_generation="browser-gen-2"))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.invocation(approval_scope=ticket["scope"]))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, approval_nonce="wrong-nonce"))
        with self.assertRaises(ApprovalBindingMismatch):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, approval_scope="other_scope"))

        self.approvals.decide(ticket["approval_id"], "allow_once")
        consumed = self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket))

        self.assertEqual(consumed["state"], "consumed")

    def test_rejected_and_expired_tickets_are_not_usable(self):
        rejected = self.approvals.issue(self.invocation(tool_call_id="call-rejected"), expires_in=60)
        self.approvals.decide(rejected["approval_id"], "reject")
        with self.assertRaises(ApprovalNotUsable):
            self.approvals.consume(rejected["approval_id"], self.approved_invocation(rejected, tool_call_id="call-rejected"))

        expired = self.approvals.issue(self.invocation(tool_call_id="call-expired"), expires_in=-1)
        with self.assertRaisesRegex(ApprovalExpired, "approval_expired"):
            self.approvals.decide(expired["approval_id"], "allow_once")
        with self.assertRaises(ApprovalExpired):
            self.approvals.consume(expired["approval_id"], self.approved_invocation(expired, tool_call_id="call-expired"))
        persisted = self.store.get_approval(expired["approval_id"])
        self.assertEqual(persisted["state"], "expired")
        self.assertIsNone(persisted["consumed_at"])

    def test_expired_pending_ticket_cannot_be_decided_or_granted(self):
        for decision in ("allow_once", "allow_session", "reject"):
            with self.subTest(decision=decision):
                ticket = self.approvals.issue(
                    self.invocation(tool_call_id=f"call-expired-{decision}"),
                    expires_in=-1,
                )

                with self.assertRaisesRegex(ApprovalExpired, "approval_expired"):
                    self.approvals.decide(ticket["approval_id"], decision)

                persisted = self.store.get_approval(ticket["approval_id"])
                self.assertEqual(persisted["state"], "expired")
                self.assertIsNone(persisted["consumed_at"])
                with self.store._connect() as conn:
                    grants = conn.execute(
                        "SELECT COUNT(*) AS count FROM agent_approval_grants WHERE approval_id=?",
                        (ticket["approval_id"],),
                    ).fetchone()["count"]
                self.assertEqual(grants, 0)

    def test_pending_ticket_pauses_until_allow_once_decision(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-pending"), expires_in=60)

        with self.assertRaises(ApprovalNotUsable) as raised:
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, tool_call_id="call-pending"))
        persisted = self.store.get_approval(ticket["approval_id"])

        self.assertEqual(str(raised.exception), "pending")
        self.assertEqual(persisted["state"], "pending")
        self.assertIsNone(persisted["consumed_at"])

        self.approvals.decide(ticket["approval_id"], "allow_once")
        consumed = self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, tool_call_id="call-pending"))

        self.assertEqual(consumed["state"], "consumed")

    def test_allow_session_reuses_only_same_invocation_identity_after_current_ticket_consumes(self):
        ticket = self.approvals.issue(
            self.invocation(
                tool_call_id="call-session-1",
                canonical_tool="scripts.run",
                tool_name="scripts.run",
                args={"capability_ref": "capability-a", "params": {"path": "a.xlsx"}},
                artifact_hash="sha256:evidence-a",
                browser_binding_id="binding-a",
                runtime_generation="runtime-a",
                target_generation=1,
            ),
            expires_in=60,
        )
        decided = self.approvals.decide(ticket["approval_id"], "allow_session")

        current = self.approvals.consume(
            ticket["approval_id"],
            self.approved_invocation(
                ticket,
                tool_call_id="call-session-1",
                canonical_tool="scripts.run",
                tool_name="scripts.run",
                args={"capability_ref": "capability-a", "params": {"path": "a.xlsx"}},
                artifact_hash="sha256:evidence-a",
                browser_binding_id="binding-a",
                runtime_generation="runtime-a",
                target_generation=1,
            ),
        )
        matching_ticket = self.approvals.issue(
            self.invocation(
                tool_call_id="call-session-2",
                canonical_tool="scripts.run",
                tool_name="scripts.run",
                args={"capability_ref": "capability-a", "params": {"path": "a.xlsx"}},
                artifact_hash="sha256:evidence-a",
                browser_binding_id="binding-a",
                runtime_generation="runtime-a",
                target_generation=1,
                approval_scope=None,
                approval_nonce=None,
            ),
            expires_in=60,
        )
        reused = self.approvals.consume(
            matching_ticket["approval_id"],
            self.approved_invocation(
                matching_ticket,
                tool_call_id="call-session-2",
                canonical_tool="scripts.run",
                tool_name="scripts.run",
                args={"capability_ref": "capability-a", "params": {"path": "a.xlsx"}},
                artifact_hash="sha256:evidence-a",
                browser_binding_id="binding-a",
                runtime_generation="runtime-a",
                target_generation=1,
            ),
        )
        changed_args = self.approvals.issue(
            self.invocation(
                tool_call_id="call-session-3",
                canonical_tool="scripts.run",
                tool_name="scripts.run",
                args={"capability_ref": "capability-b", "params": {"path": "a.xlsx"}},
                artifact_hash="sha256:evidence-a",
                browser_binding_id="binding-a",
                runtime_generation="runtime-a",
                target_generation=1,
                approval_scope=None,
                approval_nonce=None,
            ),
            expires_in=60,
        )
        changed_binding = self.approvals.issue(
            self.invocation(
                tool_call_id="call-session-4",
                canonical_tool="scripts.run",
                tool_name="scripts.run",
                args={"capability_ref": "capability-a", "params": {"path": "a.xlsx"}},
                artifact_hash="sha256:evidence-a",
                browser_binding_id="binding-b",
                runtime_generation="runtime-a",
                target_generation=1,
                approval_scope=None,
                approval_nonce=None,
            ),
            expires_in=60,
        )

        self.assertEqual(decided["state"], "approved")
        self.assertEqual(current["state"], "consumed")
        self.assertEqual(reused["state"], "consumed")
        with self.assertRaises(ApprovalNotUsable):
            self.approvals.consume(
                changed_args["approval_id"],
                self.approved_invocation(
                    changed_args,
                    tool_call_id="call-session-3",
                    canonical_tool="scripts.run",
                    tool_name="scripts.run",
                    args={"capability_ref": "capability-b", "params": {"path": "a.xlsx"}},
                    artifact_hash="sha256:evidence-a",
                    browser_binding_id="binding-a",
                    runtime_generation="runtime-a",
                    target_generation=1,
                ),
            )
        with self.assertRaises(ApprovalNotUsable):
            self.approvals.consume(
                changed_binding["approval_id"],
                self.approved_invocation(
                    changed_binding,
                    tool_call_id="call-session-4",
                    canonical_tool="scripts.run",
                    tool_name="scripts.run",
                    args={"capability_ref": "capability-a", "params": {"path": "a.xlsx"}},
                    artifact_hash="sha256:evidence-a",
                    browser_binding_id="binding-b",
                    runtime_generation="runtime-a",
                    target_generation=1,
                ),
            )

    def test_allow_session_grant_still_requires_full_pending_ticket_binding(self):
        grant_source = self.approvals.issue(self.invocation(tool_call_id="call-grant-source"), expires_in=60)
        self.approvals.decide(grant_source["approval_id"], "allow_session")

        cases = [
            ("wrong-ticket", lambda ticket: self.approved_invocation(
                self.approvals.issue(self.invocation(tool_call_id="call-other-ticket"), expires_in=60),
                tool_call_id="call-other-ticket",
            )),
            ("turn_id", lambda ticket: self.approved_invocation(ticket, turn_id="turn-other")),
            ("tool_call_id", lambda ticket: self.approved_invocation(ticket, tool_call_id="call-other")),
            ("schema_version", lambda ticket: self.approved_invocation(ticket, schema_version=2)),
            ("args", lambda ticket: self.approved_invocation(ticket, args={"path": "changed.xlsx"})),
            ("artifact_hash", lambda ticket: self.approved_invocation(ticket, artifact_hash="sha256:changed")),
            ("scope", lambda ticket: self.approved_invocation(ticket, approval_scope="other_scope")),
            ("nonce", lambda ticket: self.approved_invocation(ticket, approval_nonce="wrong-nonce")),
            ("browser_generation", lambda ticket: self.approved_invocation(ticket, browser_generation="browser-gen-2")),
        ]

        for label, invocation_factory in cases:
            with self.subTest(label=label):
                pending = self.approvals.issue(self.invocation(tool_call_id=f"call-pending-{label}"), expires_in=60)

                with self.assertRaises(ApprovalBindingMismatch):
                    self.approvals.consume(pending["approval_id"], invocation_factory(pending))

                persisted = self.store.get_approval(pending["approval_id"])
                self.assertEqual(persisted["state"], "pending")
                self.assertIsNone(persisted["consumed_at"])

        matching = self.approvals.issue(self.invocation(tool_call_id="call-matching"), expires_in=60)
        consumed = self.approvals.consume(
            matching["approval_id"],
            self.approved_invocation(matching, tool_call_id="call-matching"),
        )

        self.assertEqual(consumed["state"], "consumed")

    def test_allow_session_grant_persists_and_does_not_cross_binding_boundaries(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-grant-source"), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_session")

        persisted_service = ApprovalService(AgentStore(self.store.db_path))
        same_risk = persisted_service.issue(self.invocation(tool_call_id="call-grant-reuse"), expires_in=60)
        reused = persisted_service.consume(
            same_risk["approval_id"],
            self.approved_invocation(same_risk, tool_call_id="call-grant-reuse"),
        )
        different_tool = persisted_service.issue(
            self.invocation(tool_call_id="call-other-tool", canonical_tool="scripts.run", tool_name="scripts.run"),
            expires_in=60,
        )
        different_effect = persisted_service.issue(
            self.invocation(
                tool_call_id="call-other-effect",
                risk={"effect_level": "remote_mutate", "egress_level": "business_detail"},
            ),
            expires_in=60,
        )
        other_session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        other_turn = self.store.create_turn(other_session["session_id"], "inspect", "auto", other_session["model_ref"])
        different_session = persisted_service.issue(
            self.invocation(
                session_id=other_session["session_id"],
                turn_id=other_turn["turn_id"],
                tool_call_id="call-other-session",
            ),
            expires_in=60,
        )

        self.assertEqual(reused["state"], "consumed")
        with self.assertRaises(ApprovalNotUsable):
            persisted_service.consume(
                different_tool["approval_id"],
                self.approved_invocation(different_tool, tool_call_id="call-other-tool", canonical_tool="scripts.run", tool_name="scripts.run"),
            )
        with self.assertRaises(ApprovalNotUsable):
            persisted_service.consume(
                different_effect["approval_id"],
                self.approved_invocation(
                    different_effect,
                    tool_call_id="call-other-effect",
                    risk={"effect_level": "remote_mutate", "egress_level": "business_detail"},
                ),
            )
        with self.assertRaises(ApprovalNotUsable):
            persisted_service.consume(
                different_session["approval_id"],
                self.approved_invocation(
                    different_session,
                    session_id=other_session["session_id"],
                    turn_id=other_turn["turn_id"],
                    tool_call_id="call-other-session",
                ),
            )

    def test_allow_session_rejects_irreversible_risk_without_granting_reuse(self):
        irreversible = self.approvals.issue(
            self.invocation(
                tool_call_id="call-irreversible",
                risk={"effect_level": "irreversible", "egress_level": "business_detail"},
            ),
            expires_in=60,
        )

        with self.assertRaisesRegex(ValueError, "irreversible approvals can only be allowed once"):
            self.approvals.decide(irreversible["approval_id"], "allow_session")

        persisted = self.store.get_approval(irreversible["approval_id"])
        self.assertEqual(persisted["state"], "pending")

    def test_legacy_allow_session_grants_without_strict_columns_do_not_match_new_pending_tickets(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-legacy-source"), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_session")
        with self.store._connect() as conn:
            conn.execute(
                """
                UPDATE agent_approval_grants
                SET args_hash='', artifact_hash='', browser_generation='', browser_binding_id='',
                    runtime_generation='', target_generation=NULL
                """
            )

        pending = self.approvals.issue(self.invocation(tool_call_id="call-legacy-pending"), expires_in=60)

        with self.assertRaises(ApprovalNotUsable):
            self.approvals.consume(
                pending["approval_id"],
                self.approved_invocation(pending, tool_call_id="call-legacy-pending"),
            )
        self.assertEqual(self.store.get_approval(pending["approval_id"])["state"], "pending")

    def test_consumed_ticket_cannot_be_reapproved(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-resurrect"), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_once")
        self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, tool_call_id="call-resurrect"))

        with self.assertRaisesRegex(ApprovalStateConflict, "consumed"):
            self.approvals.decide(ticket["approval_id"], "allow_once")
        with self.assertRaises(ApprovalAlreadyConsumed):
            self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, tool_call_id="call-resurrect"))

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
                    self.approved_invocation(ticket, tool_call_id="call-race"),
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
            stored_ticket = self.store.get_approval(issued["approval_id"])
            decided = asyncio.run(api_server.decide_agent_approval(
                issued["approval_id"],
                api_server.AgentApprovalDecisionRequest(decision="allow_once"),
            ))
            consumed = api_server.consume_agent_approval(
                issued["approval_id"],
                api_server.AgentApprovalConsumeRequest(invocation=self.approved_invocation(stored_ticket)),
            )
        finally:
            api_server.agent_service = original_service

        self.assertNotIn("nonce", issued)
        self.assertNotIn("browser_generation", issued)
        self.assertEqual(decided["state"], "approved")
        self.assertEqual(consumed["state"], "consumed")

    def test_http_missing_approval_returns_404(self):
        status, body = self._api_request("POST", "/agent/approvals/missing/decision", {"decision": "allow_once"})

        self.assertEqual(status, 404)
        self.assertEqual(body["detail"], "agent approval not found")

    def test_http_decision_reports_invalid_input_and_state_conflict_separately(self):
        invalid = self.approvals.issue(self.invocation(tool_call_id="call-invalid-decision"), expires_in=60)

        invalid_status, invalid_body = self._api_request(
            "POST",
            f"/agent/approvals/{invalid['approval_id']}/decision",
            {"decision": "pause"},
        )

        self.assertEqual(invalid_status, 400)
        self.assertIn("allow_once, allow_session, or reject", invalid_body["detail"])

        consumed = self.approvals.issue(self.invocation(tool_call_id="call-conflict-consumed"), expires_in=60)
        self.approvals.decide(consumed["approval_id"], "allow_once")
        self.approvals.consume(
            consumed["approval_id"],
            self.approved_invocation(consumed, tool_call_id="call-conflict-consumed"),
        )

        consumed_status, consumed_body = self._api_request(
            "POST",
            f"/agent/approvals/{consumed['approval_id']}/decision",
            {"decision": "allow_once"},
        )

        self.assertEqual(consumed_status, 409)
        self.assertIn("state conflict", consumed_body["detail"])

        rejected = self.approvals.issue(self.invocation(tool_call_id="call-conflict-rejected"), expires_in=60)
        self.approvals.decide(rejected["approval_id"], "reject")

        rejected_status, rejected_body = self._api_request(
            "POST",
            f"/agent/approvals/{rejected['approval_id']}/decision",
            {"decision": "allow_once"},
        )

        self.assertEqual(rejected_status, 409)
        self.assertIn("state conflict", rejected_body["detail"])

    def test_http_decision_accepts_allow_session(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-http-session"), expires_in=60)

        status, body = self._api_request(
            "POST",
            f"/agent/approvals/{ticket['approval_id']}/decision",
            {"decision": "allow_session"},
        )

        self.assertEqual(status, 200)
        self.assertEqual(
            body,
            {
                "approval_id": ticket["approval_id"],
                "state": "approved",
                "decision": "allow_session",
                "turn_id": self.turn["turn_id"],
                "tool_call_id": "call-http-session",
                "canonical_tool": "browser.observe",
                "scope": "tool_call",
            },
        )
        for private_field in (
            "args_hash",
            "artifact_hash",
            "nonce",
            "browser_generation",
            "browser_binding_id",
            "runtime_generation",
            "target_generation",
        ):
            self.assertNotIn(private_field, body)

    def test_http_decision_terminalizes_expired_generic_ticket(self):
        ticket = self.approvals.issue(self.invocation(tool_call_id="call-http-expired"), expires_in=-1)

        status, body = self._api_request(
            "POST",
            f"/agent/approvals/{ticket['approval_id']}/decision",
            {"decision": "allow_once"},
        )

        persisted = self.store.get_approval(ticket["approval_id"])
        self.assertEqual(status, 410)
        self.assertEqual(body["detail"], "agent approval expired")
        self.assertEqual(persisted["state"], "expired")
        self.assertIsNone(persisted["consumed_at"])


if __name__ == "__main__":
    unittest.main()
