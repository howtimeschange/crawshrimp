import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import data_sink
from core.agent.capabilities.browser import BrowserBindingRequired, BrowserCapabilities
from core.agent.models import ModelRef, ToolInvocation
from core.agent.approvals import ApprovalBindingMismatch, ApprovalService
from core.agent.store import AgentStore
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.service import BrowserRuntimeService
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
            browser.observe(session_id=self.session["session_id"], focused_binding_id="bb-ui-focus")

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


if __name__ == "__main__":
    unittest.main()
