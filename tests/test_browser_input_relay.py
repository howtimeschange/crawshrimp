import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.service import (
    BrowserControlInputRejected,
    BrowserControlLeaseConflict,
    BrowserControlLeaseDenied,
    BrowserControlLeaseExpired,
    BrowserRuntimeService,
)
from core.browser_workspace.store import BrowserBindingStore


class BrowserInputRelayLeaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)
        self.now = datetime(2026, 7, 14, tzinfo=timezone.utc)
        self.runtime_patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        self.runtime_patcher.start()
        data_sink.init_db()
        self.store = BrowserBindingStore()
        self.service = BrowserRuntimeService(
            self.store,
            process_verifier=lambda _identity: None,
            now=lambda: self.now,
            control_session_authorizer=lambda binding, session_id: (
                binding.run_uid == "run-owner" and session_id == "session-owner"
            ),
        )
        self.service.ensure_runtime(ManagedRuntimeIdentity(
            runtime_id="managed-chrome-9222",
            profile_id="default",
            runtime_generation="g1",
            pid=4321,
            profile_path=str(self.profile),
            port=9222,
            cdp_base_url="http://127.0.0.1:9222",
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
            managed=True,
        ))
        self.binding = self.service.allocate_binding(BrowserBindingRequest(
            runtime_id="managed-chrome-9222",
            runtime_generation="g1",
            target_id="target-owner",
            run_uid="run-owner",
            instance_uid="instance-owner",
            adapter_id="temu",
            task_id="goods_data",
            site_scope="temu-seller",
            url="https://agentseller.temu.com/newon/goods-data",
            title="Goods data",
            main=True,
            owner="run-owner",
        ))

    def tearDown(self):
        self.runtime_patcher.stop()
        self.tmp.cleanup()

    def request_lease(self):
        return self.service.request_control(
            self.binding.binding_id,
            session_id="session-owner",
            window_id="window-owner",
            viewport_revision=7,
            lease_seconds=30,
        )

    def validate_mouse(self, lease, **overrides):
        values = {
            "binding_id": self.binding.binding_id,
            "session_id": "session-owner",
            "window_id": "window-owner",
            "viewport_revision": 7,
            "method": "Input.dispatchMouseEvent",
            "params": {"type": "mousePressed", "x": 32, "y": 24},
            "viewport": {"width": 640, "height": 480},
        }
        values.update(overrides)
        return self.service.validate_control_input(lease["lease_id"], **values)

    def test_rejects_wrong_agent_session_and_window_owner(self):
        with self.assertRaises(BrowserControlLeaseDenied):
            self.service.request_control(
                self.binding.binding_id,
                session_id="session-other",
                window_id="window-owner",
                viewport_revision=7,
            )

        lease = self.request_lease()
        with self.assertRaises(BrowserControlLeaseDenied):
            self.validate_mouse(lease, window_id="window-other")
        with self.assertRaises(BrowserControlLeaseDenied):
            self.validate_mouse(lease, session_id="session-other")

    def test_rejects_expired_lease(self):
        lease = self.request_lease()
        self.now += timedelta(seconds=31)

        with self.assertRaises(BrowserControlLeaseExpired):
            self.validate_mouse(lease)

        self.assertEqual(self.service.get(self.binding.binding_id).state, "paused")

    def test_expired_lease_is_reaped_before_a_new_lease_is_issued(self):
        first = self.request_lease()
        self.now += timedelta(seconds=31)

        second = self.request_lease()

        self.assertEqual(self.store.get_control_lease(first["lease_id"])["state"], "expired")
        self.assertNotEqual(second["lease_id"], first["lease_id"])
        self.assertEqual(self.service.get(self.binding.binding_id).state, "human_controlled")

    def test_rejects_stale_viewport_revision_and_wrong_binding(self):
        lease = self.request_lease()

        with self.assertRaises(BrowserControlLeaseDenied):
            self.validate_mouse(lease, viewport_revision=8)
        with self.assertRaises(BrowserControlLeaseDenied):
            self.validate_mouse(lease, binding_id="bb_wrong_binding")

    def test_rejects_out_of_bounds_coordinates(self):
        lease = self.request_lease()

        with self.assertRaises(BrowserControlInputRejected):
            self.validate_mouse(lease, params={"type": "mousePressed", "x": 641, "y": 24})
        with self.assertRaises(BrowserControlInputRejected):
            self.validate_mouse(lease, params={"type": "mousePressed", "x": -1, "y": 24})

    def test_rejects_cdp_methods_outside_input_allowlist(self):
        lease = self.request_lease()

        with self.assertRaises(BrowserControlInputRejected):
            self.validate_mouse(
                lease,
                method="Runtime.evaluate",
                params={"expression": "location.href = 'https://evil.example'"},
            )

    def test_wheel_uses_dispatch_mouse_event_and_rejects_nonexistent_wheel_method(self):
        lease = self.request_lease()
        authorized = self.validate_mouse(
            lease,
            method="Input.dispatchMouseEvent",
            params={"type": "mouseWheel", "x": 32, "y": 24, "deltaX": 0, "deltaY": 120},
        )
        self.assertEqual(authorized["state"], "active")

        with self.assertRaises(BrowserControlInputRejected):
            self.validate_mouse(
                lease,
                method="Input.dispatchWheelEvent",
                params={"type": "mouseWheel", "x": 32, "y": 24, "deltaX": 0, "deltaY": 120},
            )

    def test_terminal_binding_release_revokes_the_control_lease(self):
        lease = self.request_lease()

        released = self.service.release_binding(self.binding.binding_id, "run-owner")

        self.assertEqual(released.state, "released")
        self.assertEqual(self.store.get_control_lease(lease["lease_id"])["state"], "revoked")
        with self.assertRaises(BrowserControlLeaseDenied):
            self.validate_mouse(lease)

    def test_only_one_active_lease_can_exist_per_binding(self):
        first = self.request_lease()

        with self.assertRaises(BrowserControlLeaseConflict):
            self.request_lease()

        released = self.service.release_control(
            first["lease_id"],
            self.binding.binding_id,
            session_id="session-owner",
            window_id="window-owner",
        )
        self.assertEqual(released["state"], "released")
        second = self.request_lease()
        self.assertNotEqual(second["lease_id"], first["lease_id"])

    def test_main_only_gateway_routes_bind_control_to_the_agent_session(self):
        from fastapi import HTTPException
        from core import api_server

        agent_store = AgentStore(self.root / "agent-runtime.db")
        session = agent_store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = agent_store.create_turn(session["session_id"], "control", "auto", session["model_ref"])
        run_ref = agent_store.reserve_run_ref(session["session_id"], turn["turn_id"], "call-control", "cap-control")
        expiry = (self.now + timedelta(minutes=5)).isoformat()
        approval = agent_store.create_approval({
            "session_id": session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-control",
            "tool_name": "scripts.run",
            "canonical_tool": "scripts.run",
            "schema_version": 1,
            "args_hash": "sha256:control",
            "artifact_hash": "sha256:control",
            "risk_effect_level": "remote_mutate",
            "risk_egress_level": "business_detail",
            "scope": "tool_call",
            "state": "pending",
            "expires_at": expiry,
            "nonce": "nonce-control",
            "created_at": self.now.isoformat(),
            "updated_at": self.now.isoformat(),
        })
        agent_store.create_prepared_intent({
            "process_generation": "gateway-control",
            "session_id": session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-control",
            "run_ref": run_ref["run_ref"],
            "capability_ref": "cap-control",
            "adapter_id": "temu",
            "task_id": "goods_data",
            "canonical_args": {},
            "args_hash": "sha256:control",
            "prepared_id": "prepared-control",
            "run_uid": "run-owner",
            "task_run_id": "task-control",
            "browser_binding_id": self.binding.binding_id,
            "runtime_generation": "g1",
            "target_generation": 1,
            "approval_id": approval["approval_id"],
            "state": "dispatched",
            "expires_at": expiry,
        })
        original_workspace = api_server.browser_workspace
        original_agent_service = api_server.agent_service
        api_server.browser_workspace = BrowserRuntimeService(self.store, process_verifier=lambda _identity: None, now=lambda: self.now)
        api_server.agent_service = AgentService(agent_store)
        try:
            with patch("core.api_server._pause_run_jid", return_value={"status": "paused"}):
                lease = api_server.request_browser_control_lease(
                    self.binding.binding_id,
                    api_server.BrowserControlLeaseRequest(
                        session_id=session["session_id"], window_id="window-owner", viewport_revision=7,
                    ),
                )
            self.assertEqual(lease["browser_binding_id"], self.binding.binding_id)
            authorized = api_server.authorize_browser_control_input(
                lease["lease_id"],
                api_server.BrowserControlInputRequest(
                    binding_id=self.binding.binding_id,
                    session_id=session["session_id"],
                    window_id="window-owner",
                    viewport_revision=7,
                    method="Input.insertText",
                    params={"text": "登录"},
                    viewport={},
                ),
            )
            self.assertEqual(authorized["state"], "active")
            with self.assertRaises(HTTPException) as denied:
                api_server.authorize_browser_control_input(
                    lease["lease_id"],
                    api_server.BrowserControlInputRequest(
                        binding_id=self.binding.binding_id,
                        session_id="session-other",
                        window_id="window-owner",
                        viewport_revision=7,
                        method="Input.insertText",
                        params={"text": "bad"},
                        viewport={},
                    ),
                )
            self.assertEqual(denied.exception.status_code, 400)
            released = api_server.release_browser_control_lease(
                lease["lease_id"],
                api_server.BrowserControlReleaseRequest(
                    binding_id=self.binding.binding_id,
                    session_id=session["session_id"],
                    window_id="window-owner",
                ),
            )
            self.assertTrue(released["resume_required"])

            with patch("core.api_server._pause_run_jid", return_value={"status": "paused"}):
                terminal_lease = api_server.request_browser_control_lease(
                    self.binding.binding_id,
                    api_server.BrowserControlLeaseRequest(
                        session_id=session["session_id"], window_id="window-owner", viewport_revision=7,
                    ),
                )
            intent = agent_store.get_prepared_intent_by_approval(approval["approval_id"])
            agent_store.update_prepared_intent_state(
                intent["intent_id"], {"dispatched"}, "failed", "worker_transport_failed",
            )
            api_server.browser_workspace.release_binding(self.binding.binding_id, "run-owner")

            terminal_released = api_server.release_browser_control_lease(
                terminal_lease["lease_id"],
                api_server.BrowserControlReleaseRequest(
                    binding_id=self.binding.binding_id,
                    session_id=session["session_id"],
                    window_id="window-owner",
                ),
            )
            self.assertEqual(terminal_released["state"], "revoked")
            self.assertFalse(terminal_released["resume_required"])
        finally:
            api_server.browser_workspace = original_workspace
            api_server.agent_service = original_agent_service

    def test_awaiting_approval_binding_control_lease_does_not_pause_missing_run(self):
        from core import api_server

        agent_store = AgentStore(self.root / "agent-runtime.db")
        session = agent_store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = agent_store.create_turn(session["session_id"], "control", "auto", session["model_ref"])
        run_ref = agent_store.reserve_run_ref(session["session_id"], turn["turn_id"], "call-control", "cap-control")
        expiry = (self.now + timedelta(minutes=5)).isoformat()
        approval = agent_store.create_approval({
            "session_id": session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-control",
            "tool_name": "scripts.run",
            "canonical_tool": "scripts.run",
            "schema_version": 1,
            "args_hash": "sha256:control",
            "artifact_hash": "sha256:control",
            "risk_effect_level": "remote_mutate",
            "risk_egress_level": "business_detail",
            "scope": "tool_call",
            "state": "pending",
            "expires_at": expiry,
            "nonce": "nonce-control",
            "created_at": self.now.isoformat(),
            "updated_at": self.now.isoformat(),
        })
        agent_store.create_prepared_intent({
            "process_generation": "gateway-control",
            "session_id": session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-control",
            "run_ref": run_ref["run_ref"],
            "capability_ref": "cap-control",
            "adapter_id": "temu",
            "task_id": "goods_data",
            "canonical_args": {},
            "args_hash": "sha256:control",
            "prepared_id": "prepared-control",
            "run_uid": "run-owner",
            "task_run_id": "task-control",
            "browser_binding_id": self.binding.binding_id,
            "runtime_generation": "g1",
            "target_generation": 1,
            "approval_id": approval["approval_id"],
            "state": "awaiting_approval",
            "expires_at": expiry,
        })
        original_workspace = api_server.browser_workspace
        original_agent_service = api_server.agent_service
        api_server.browser_workspace = BrowserRuntimeService(self.store, process_verifier=lambda _identity: None, now=lambda: self.now)
        api_server.agent_service = AgentService(agent_store)
        try:
            with patch("core.api_server._pause_run_jid", side_effect=AssertionError("awaiting approval has no run to pause")):
                lease = api_server.request_browser_control_lease(
                    self.binding.binding_id,
                    api_server.BrowserControlLeaseRequest(
                        session_id=session["session_id"], window_id="window-owner", viewport_revision=7,
                    ),
                )
            self.assertEqual(lease["browser_binding_id"], self.binding.binding_id)
            self.assertEqual(lease["state"], "active")
        finally:
            api_server.browser_workspace = original_workspace
            api_server.agent_service = original_agent_service

    def test_explore_binding_control_lease_uses_turn_session_ownership_without_pausing_a_run(self):
        from fastapi import HTTPException
        from core import api_server

        agent_store = AgentStore(self.root / "agent-runtime.db")
        session = agent_store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        foreign_session = agent_store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = agent_store.create_turn(session["session_id"], "这个页面以后要能自动导出", "auto", session["model_ref"])
        workspace = BrowserRuntimeService(self.store, process_verifier=lambda _identity: None, now=lambda: self.now)
        service = AgentService(agent_store, browser_workspace=workspace)
        binding = service.acquire_explore_binding(
            turn["turn_id"],
            "target-explore-control",
            url="https://seller.example.test/page",
            title="Seller",
        )
        binding_id = binding["browser_binding_id"]
        original_workspace = api_server.browser_workspace
        original_agent_service = api_server.agent_service
        api_server.browser_workspace = workspace
        api_server.agent_service = service
        try:
            with patch("core.api_server._pause_run_jid", side_effect=AssertionError("Explore has no task run to pause")):
                lease = api_server.request_browser_control_lease(
                    binding_id,
                    api_server.BrowserControlLeaseRequest(
                        session_id=session["session_id"], window_id="window-owner", viewport_revision=7,
                    ),
                )
            self.assertEqual(lease["browser_binding_id"], binding_id)
            self.assertEqual(lease["state"], "active")

            authorized = api_server.authorize_browser_control_input(
                lease["lease_id"],
                api_server.BrowserControlInputRequest(
                    binding_id=binding_id,
                    session_id=session["session_id"],
                    window_id="window-owner",
                    viewport_revision=7,
                    method="Input.insertText",
                    params={"text": "登录"},
                    viewport={},
                ),
            )
            self.assertEqual(authorized["state"], "active")

            with self.assertRaises(HTTPException) as denied_input:
                api_server.authorize_browser_control_input(
                    lease["lease_id"],
                    api_server.BrowserControlInputRequest(
                        binding_id=binding_id,
                        session_id=foreign_session["session_id"],
                        window_id="window-owner",
                        viewport_revision=7,
                        method="Input.insertText",
                        params={"text": "bad"},
                        viewport={},
                    ),
                )
            self.assertEqual(denied_input.exception.status_code, 400)

            with self.assertRaises(HTTPException) as denied_release:
                api_server.release_browser_control_lease(
                    lease["lease_id"],
                    api_server.BrowserControlReleaseRequest(
                        binding_id=binding_id,
                        session_id=foreign_session["session_id"],
                        window_id="window-owner",
                    ),
                )
            self.assertEqual(denied_release.exception.status_code, 400)

            released = api_server.release_browser_control_lease(
                lease["lease_id"],
                api_server.BrowserControlReleaseRequest(
                    binding_id=binding_id,
                    session_id=session["session_id"],
                    window_id="window-owner",
                ),
            )
            self.assertFalse(released["resume_required"])
        finally:
            api_server.browser_workspace = original_workspace
            api_server.agent_service = original_agent_service


if __name__ == "__main__":
    unittest.main()
