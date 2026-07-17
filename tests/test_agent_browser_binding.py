import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from core import data_sink
from core.agent.capabilities.browser import BrowserBindingRequired, BrowserCapabilities
from core.agent.models import AgentStateConflict, ModelRef, ToolInvocation
from core.agent.approvals import ApprovalBindingMismatch, ApprovalService
from core.agent.store import AgentStore
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.agent.service import AgentService
from core.browser_workspace.service import BindingNotActive, BrowserRuntimeService
from core.browser_workspace.store import BrowserBindingStore


class AgentBrowserBindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)
        self.runtime_patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        self.runtime_patcher.start()
        data_sink.init_db()
        self.binding_store = BrowserBindingStore()
        self.browser_workspace = BrowserRuntimeService(self.binding_store, process_verifier=lambda _identity: None)
        self.browser_workspace.ensure_runtime(self.identity("g1"))
        self.agent_store = AgentStore(self.root / "agent.db")
        self.session = self.agent_store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.agent_store.create_turn(self.session["session_id"], "run", "auto", self.session["model_ref"])
        self.other_turn = self.agent_store.create_turn(self.session["session_id"], "other", "auto", self.session["model_ref"])
        self.service = AgentService(
            self.agent_store,
            data_root=self.root,
            browser_workspace=self.browser_workspace,
        )
        self.approvals = ApprovalService(self.agent_store)

    def tearDown(self):
        self.runtime_patcher.stop()
        self.tmp.cleanup()

    def identity(self, runtime_generation):
        return ManagedRuntimeIdentity(
            runtime_id="managed-chrome-9222",
            profile_id="default",
            runtime_generation=runtime_generation,
            pid=4321,
            profile_path=str(self.profile),
            port=9222,
            cdp_base_url="http://127.0.0.1:9222",
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
            managed=True,
        )

    def bind(self, run_uid="run-a", target_id="target-a"):
        return self.browser_workspace.allocate_binding(BrowserBindingRequest(
            runtime_id="managed-chrome-9222",
            runtime_generation="g1",
            target_id=target_id,
            run_uid=run_uid,
            instance_uid="instance-1",
            adapter_id="tmall",
            task_id="write-task",
            site_scope="https://seller.example.test",
            url="https://seller.example.test/page",
            title="Seller",
            main=True,
            owner=run_uid,
        ))

    def invocation(self, binding, **overrides):
        payload = {
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "call-run",
            "tool_name": "scripts.run",
            "canonical_tool": "scripts.run",
            "schema_version": 1,
            "args": {"capability_ref": "cap-ref", "params": {"sku": "A1"}},
            "artifact_hash": "sha256:evidence-a",
            "evidence_hash": "sha256:evidence-a",
            "risk": {"effect_level": "remote_mutate", "egress_level": "business_detail"},
            "browser_binding_id": binding.binding_id,
            "runtime_generation": binding.runtime_generation,
            "target_generation": binding.target_generation,
            "approval_scope": "tool_call",
        }
        payload.update(overrides)
        return ToolInvocation(**payload)

    def approved_invocation(self, ticket, binding, **overrides):
        payload = {"approval_scope": ticket["scope"], "approval_nonce": ticket["nonce"]}
        payload.update(overrides)
        return self.invocation(binding, **payload)

    def test_approval_captured_on_a_cannot_execute_on_b_or_changed_generations(self):
        binding_a = self.bind(run_uid="run-a", target_id="target-a")
        binding_b = self.bind(run_uid="run-b", target_id="target-b")
        ticket = self.approvals.issue(self.invocation(binding_a), expires_in=60)
        self.approvals.decide(ticket["approval_id"], "allow_once")

        cases = [
            ("binding", self.approved_invocation(ticket, binding_b)),
            ("target_generation", self.approved_invocation(ticket, binding_a, target_generation=2)),
            ("runtime_generation", self.approved_invocation(ticket, binding_a, runtime_generation="g2")),
            ("args", self.approved_invocation(ticket, binding_a, args={"capability_ref": "cap-ref", "params": {"sku": "B2"}})),
            ("evidence_hash", self.approved_invocation(ticket, binding_a, evidence_hash="sha256:evidence-b", artifact_hash="sha256:evidence-b")),
        ]
        for label, invocation in cases:
            with self.subTest(label=label):
                with self.assertRaises(ApprovalBindingMismatch):
                    self.approvals.consume(ticket["approval_id"], invocation)
                persisted = self.agent_store.get_approval(ticket["approval_id"])
                self.assertEqual(persisted["state"], "approved")
                self.assertIsNone(persisted["consumed_at"])

        consumed = self.approvals.consume(ticket["approval_id"], self.approved_invocation(ticket, binding_a))
        self.assertEqual(consumed["state"], "consumed")

    def test_observe_requires_explicit_binding_and_never_uses_focused_fallback(self):
        runner = Mock()
        browser = BrowserCapabilities(observe_runner=runner, browser_workspace=self.browser_workspace)

        with self.assertRaises(BrowserBindingRequired):
            browser.observe(session_id=self.session["session_id"])

        binding = self.bind(run_uid="run-observe", target_id="target-observe")
        runner.observe.return_value = {"ok": True, "target_id": "target-observe"}

        result = browser.observe(session_id=self.session["session_id"], run_uid="run-observe")

        self.assertTrue(result["ok"])
        runner.observe.assert_called_once()
        self.assertEqual(runner.observe.call_args.kwargs["browser_binding_id"], binding.binding_id)
        self.assertEqual(runner.observe.call_args.kwargs["target_id"], "target-observe")

    def test_observe_strips_private_target_runtime_fields_from_runner_output(self):
        binding = self.bind(run_uid="run-observe", target_id="target-observe")
        runner = Mock()
        browser = BrowserCapabilities(observe_runner=runner, browser_workspace=self.browser_workspace)
        runner.observe.return_value = {
            "ok": True,
            "browser_binding_id": binding.binding_id,
            "run_uid": "run-observe",
            "target_id": "target-observe",
            "webSocketDebuggerUrl": "ws://private",
            "runtime_generation": "g1",
            "target_generation": 1,
            "profile_path": "/private/profile",
            "page": {"title": "Seller", "url": "https://seller.example.test"},
            "dom": {"title": "Seller"},
        }

        result = browser.observe(session_id=self.session["session_id"], browser_binding_id=binding.binding_id)

        self.assertEqual(result, {
            "ok": True,
            "browser_binding_id": binding.binding_id,
            "run_uid": "run-observe",
            "page": {"title": "Seller", "url": "https://seller.example.test"},
            "dom": {"title": "Seller"},
        })

    def test_public_binding_dto_excludes_private_runtime_and_target_fields(self):
        binding = self.bind()

        public = self.browser_workspace.get_public_binding(binding.binding_id)

        self.assertEqual(public["browser_binding_id"], binding.binding_id)
        for private_field in {"runtime_id", "runtime_generation", "target_id", "target_generation", "owner", "profile_path", "cdp_base_url"}:
            self.assertNotIn(private_field, public)

    def test_turn_acquires_one_idempotent_explore_binding(self):
        first = self.service.acquire_explore_binding(
            self.turn["turn_id"],
            "target-selected",
            url="https://seller.example.test/page",
            title="Seller",
        )
        second = self.service.acquire_explore_binding(
            self.turn["turn_id"],
            "target-selected",
            url="https://seller.example.test/page",
            title="Seller",
        )

        self.assertEqual(first["browser_binding_id"], second["browser_binding_id"])
        self.assertEqual(first["run_uid"], f"explore:{self.turn['turn_id']}")
        self.assertEqual(first["url"], "https://seller.example.test/page")
        for private_field in {"target_id", "owner", "runtime_generation", "target_generation", "cdp_base_url", "browser_ws_url"}:
            self.assertNotIn(private_field, first)

    def test_public_explore_binding_sanitizes_url_at_source(self):
        cases = [
            ("file:///Users/alice/private.html?token=x", ""),
            ("/Users/alice/private.html?token=x", ""),
            ("https://user:pass@example.test/a?token=x#cookie", "https://example.test/a"),
            ("ws://127.0.0.1/private", ""),
            ("https://seller.example.test/page", "https://seller.example.test/page"),
        ]
        for index, (raw_url, expected_url) in enumerate(cases, start=1):
            with self.subTest(raw_url=raw_url):
                turn = self.agent_store.create_turn(
                    self.session["session_id"],
                    f"url case {index}",
                    "auto",
                    self.session["model_ref"],
                )
                binding = self.service.acquire_explore_binding(
                    turn["turn_id"],
                    f"target-url-{index}",
                    url=raw_url,
                    title="Seller",
                )
                if expected_url:
                    self.assertEqual(binding["url"], expected_url)
                else:
                    self.assertEqual(binding["url"], "")
                rendered = json.dumps(binding)
                self.assertNotIn("token", rendered)
                self.assertNotIn("cookie", rendered)
                self.assertNotIn("/Users/alice", rendered)

    def test_turn_cannot_rebind_explore_binding_to_different_target(self):
        self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")

        with self.assertRaises(PermissionError):
            self.service.acquire_explore_binding(self.turn["turn_id"], "target-other")

    def test_other_turn_cannot_reuse_explore_binding(self):
        binding = self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")

        with self.assertRaises(PermissionError):
            self.service.assert_explore_binding_owner(
                self.other_turn["turn_id"],
                binding["browser_binding_id"],
            )

    def test_execute_observe_rejects_other_turn_binding_refs_before_observe(self):
        foreign = self.service.acquire_explore_binding(self.other_turn["turn_id"], "target-foreign")
        fake_browser = Mock()
        fake_browser.observe_async = AsyncMock(return_value={"ok": True})

        cases = [
            {"browser_binding_id": foreign["browser_binding_id"]},
            {"run_uid": f"explore:{self.other_turn['turn_id']}"},
        ]
        for index, args in enumerate(cases, start=1):
            with self.subTest(args=args):
                with patch("core.agent.service.BrowserCapabilities", return_value=fake_browser):
                    with self.assertRaises(PermissionError):
                        asyncio.run(self.service.execute_tool(
                            self.turn["turn_id"],
                            f"call-observe-foreign-{index}",
                            "browser_observe",
                            args,
                            f"idem-observe-foreign-{index}",
                        ))
                fake_browser.observe_async.assert_not_called()

    def test_execute_observe_accepts_current_turn_binding_id_and_run_uid(self):
        binding = self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        fake_browser = Mock()
        fake_browser.observe_async = AsyncMock(return_value={
            "ok": True,
            "browser_binding_id": binding["browser_binding_id"],
            "run_uid": binding["run_uid"],
            "page": {},
            "dom": {},
        })

        for label, args in (
            ("binding", {"browser_binding_id": binding["browser_binding_id"]}),
            ("run", {"run_uid": binding["run_uid"]}),
        ):
            with self.subTest(label=label):
                fake_browser.observe_async.reset_mock()
                with patch("core.agent.service.BrowserCapabilities", return_value=fake_browser):
                    result = asyncio.run(self.service.execute_tool(
                        self.turn["turn_id"],
                        f"call-observe-{label}",
                        "browser_observe",
                        args,
                        f"idem-observe-{label}",
                    ))
                self.assertEqual(result["status"], "completed")
                fake_browser.observe_async.assert_awaited_once_with(
                    self.session["session_id"],
                    run_uid="",
                    browser_binding_id=binding["browser_binding_id"],
                )

    def test_execute_observe_uses_injected_workspace_for_execution_layer(self):
        binding = self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        constructed_workspaces = []

        class CapturingBrowser:
            def __init__(self, browser_workspace=None):
                constructed_workspaces.append(browser_workspace)

            async def observe_async(self, session_id, run_uid="", browser_binding_id=""):
                return {
                    "ok": True,
                    "browser_binding_id": browser_binding_id,
                    "run_uid": binding["run_uid"],
                    "page": {},
                    "dom": {},
                }

        with patch("core.agent.service.BrowserCapabilities", CapturingBrowser):
            result = asyncio.run(self.service.execute_tool(
                self.turn["turn_id"],
                "call-observe-injected-workspace",
                "browser_observe",
                {"browser_binding_id": binding["browser_binding_id"]},
                "idem-observe-injected-workspace",
            ))

        self.assertEqual(result["status"], "completed")
        self.assertEqual(constructed_workspaces, [self.browser_workspace])

    def test_terminal_turn_cannot_acquire_explore_binding(self):
        asyncio.run(self.service.cancel_turn(self.turn["turn_id"]))

        with self.assertRaises(AgentStateConflict):
            self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")

    def test_terminal_turn_releases_owned_explore_binding(self):
        binding = self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")

        asyncio.run(self.service.cancel_turn(self.turn["turn_id"]))

        with self.assertRaises(BindingNotActive):
            self.browser_workspace.get_current(binding["browser_binding_id"])
        events = self.agent_store.list_events(self.turn["turn_id"])
        by_type = {event["type"]: event for event in events}
        self.assertIn("explore_binding_acquired", by_type)
        self.assertIn("explore_binding_released", by_type)
        released_payload = by_type["explore_binding_released"]["payload"]
        self.assertEqual(released_payload["browser_binding_id"], binding["browser_binding_id"])
        self.assertEqual(released_payload["run_uid"], f"explore:{self.turn['turn_id']}")
        self.assertNotIn("target_id", released_payload)
        self.assertNotIn("owner", released_payload)

    def test_terminal_release_owner_mismatch_blocks_binding_but_finishes_cleanup(self):
        binding = self.browser_workspace.allocate_binding_request(
            run_uid=f"explore:{self.turn['turn_id']}",
            target_id="target-mismatched-owner",
            adapter_id="agent-explore",
            task_id="browser.observe",
            owner=self.other_turn["turn_id"],
            url="https://seller.example.test/page",
            title="Seller",
            main=True,
        )

        result = asyncio.run(self.service.cancel_turn(self.turn["turn_id"]))

        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(self.browser_workspace.get_current(binding.binding_id).binding_id, binding.binding_id)
        events = self.agent_store.list_events(self.turn["turn_id"])
        by_type = {event["type"]: event for event in events}
        self.assertIn("explore_binding_release_blocked", by_type)
        self.assertIn("ops_review", by_type)
        payload = by_type["explore_binding_release_blocked"]["payload"]
        self.assertEqual(payload["browser_binding_id"], binding.binding_id)
        self.assertEqual(payload["run_uid"], f"explore:{self.turn['turn_id']}")
        self.assertEqual(payload["reason"], "ownership_mismatch")
        self.assertNotIn("target_id", payload)
        self.assertNotIn("owner", payload)

    def test_terminal_cleanup_does_not_release_ordinary_script_binding(self):
        ordinary = self.bind(run_uid=f"scripts:{self.turn['turn_id']}", target_id="target-script")
        self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")

        asyncio.run(self.service.cancel_turn(self.turn["turn_id"]))

        current = self.browser_workspace.get_current(ordinary.binding_id)
        self.assertEqual(current.binding_id, ordinary.binding_id)


if __name__ == "__main__":
    unittest.main()
