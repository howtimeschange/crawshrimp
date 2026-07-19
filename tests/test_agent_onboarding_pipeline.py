import asyncio
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import data_sink
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.soul_policy import evaluate_completion
from core.agent.store import AgentStore
from core.agent.tool_harness import harness_for_tool, public_tool_definitions
from core.agent.trust import default_trust_profile
from core.browser_workspace.models import ManagedRuntimeIdentity
from core.browser_workspace.service import BrowserRuntimeService
from core.browser_workspace.store import BrowserBindingStore


class AgentOnboardingPipelineTests(unittest.TestCase):
    def test_browser_observe_schema_accepts_only_public_binding_refs(self):
        schema = harness_for_tool("browser.observe")["parameters"]

        self.assertEqual(
            set(schema["properties"]),
            {"browser_binding_id", "run_uid"},
        )
        self.assertFalse(schema.get("required"))

    def test_public_browser_observe_tool_does_not_expose_tab_fallbacks(self):
        tools = public_tool_definitions("auto", development_zone=False)
        observe = next(tool for tool in tools if tool["name"] == "browser_observe")

        properties = observe["parameters"]["properties"]
        self.assertIn("browser_binding_id", properties)
        self.assertIn("run_uid", properties)
        self.assertNotIn("current_tab_id", properties)
        self.assertNotIn("focused_binding_id", properties)


class AgentOnboardingCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)
        self.runtime_patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        self.runtime_patcher.start()
        self.addCleanup(self.runtime_patcher.stop)
        data_sink.init_db()
        self.browser_workspace = BrowserRuntimeService(BrowserBindingStore(), process_verifier=lambda _identity: None)
        self.browser_workspace.ensure_runtime(ManagedRuntimeIdentity(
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
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.service = AgentService(
            self.store,
            data_root=self.root,
            development_zone=True,
            browser_workspace=self.browser_workspace,
        )
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.store.upsert_trust_profile(self.session["session_id"], default_trust_profile("developer_workspace", self.root))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )

    def _complete_tool(self, tool_name: str, index: int, output: dict | None = None):
        tool_call_id = f"call-{index}-{tool_name.replace('.', '-')}"
        args = {}
        if tool_name == "browser.observe":
            acquired = self.store.get_latest_event(self.turn["turn_id"], "explore_binding_acquired")
            binding = (acquired or {}).get("payload") or {}
            args = {
                "browser_binding_id": binding.get("browser_binding_id", ""),
                "run_uid": binding.get("run_uid", ""),
            }
        self.store.begin_tool_call(
            self.turn["turn_id"],
            tool_call_id,
            tool_name,
            args,
            f"idem-{index}-{tool_name}",
        )
        self.store.complete_tool_call(tool_call_id, output or {"ok": True})
        self.service.record_onboarding_progress(self.turn["turn_id"])
        return tool_call_id

    def _complete_ordered_chain(self):
        self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        self._complete_tool("browser.observe", 1)
        self._complete_tool("knowledge.search", 2)
        return self._complete_tool("scripts.search", 3, {"result_count": 0})

    def test_chrome_ensure_open_allocates_a_private_target_to_the_current_onboarding_turn(self):
        self.service.explore_target_provider = AsyncMock(return_value={
            "id": "target-onboarding-live",
            "url": "https://seller.example.test/products",
            "title": "Example Seller Center",
        })

        with patch("core.agent.service.ChromeCapabilities.ensure_open", return_value={
            "ok": True,
            "available": True,
            "ui": {"expand_browser_panel": True, "launch_chrome_required": False},
        }):
            result = asyncio.run(self.service._dispatch_c1_tool(
                "chrome.ensure_open",
                self.session["session_id"],
                self.turn["turn_id"],
                "call-ensure-open",
                {},
            ))

        self.assertEqual(result["explore_binding"]["run_uid"], f"explore:{self.turn['turn_id']}")
        self.assertTrue(result["explore_binding"]["browser_binding_id"])
        self.assertNotIn("target-onboarding-live", json.dumps(result, ensure_ascii=False))
        self.assertIsNotNone(self.service.onboarding_snapshot(self.turn["turn_id"])["evidence"]["explore_binding"])

    def test_chrome_ensure_open_with_url_allocates_binding_for_general_browser_handoff(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "打开 Temu 商家中心登录页，只等待我操作",
            "auto",
            self.session["model_ref"],
        )
        self.service.explore_target_provider = AsyncMock(return_value={
            "id": "target-general-login",
            "url": "https://seller.example.test/login",
            "title": "Seller Login",
        })

        with patch("core.agent.service.ChromeCapabilities.ensure_open", return_value={
            "ok": True,
            "available": True,
            "ui": {"expand_browser_panel": True, "launch_chrome_required": False},
        }):
            result = asyncio.run(self.service._dispatch_c1_tool(
                "chrome.ensure_open",
                self.session["session_id"],
                turn["turn_id"],
                "call-general-ensure-open",
                {"url": "https://seller.example.test/login"},
            ))

        binding = result["explore_binding"]
        self.assertEqual(binding["run_uid"], f"explore:{turn['turn_id']}")
        request = self.store.get_latest_event(turn["turn_id"], "browser_workspace_request")
        self.assertEqual(request["payload"]["browser_binding_id"], binding["browser_binding_id"])

    def test_chrome_ensure_open_rewrites_retired_temu_host_to_current_login(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "打开 Temu 商家中心登录页，只等待我操作",
            "auto",
            self.session["model_ref"],
        )
        self.service.explore_target_provider = AsyncMock(return_value={
            "id": "target-current-temu-login",
            "url": "https://seller.kuajingmaihuo.com/mms/login",
            "title": "Temu Seller Login",
        })

        with patch("core.agent.service.ChromeCapabilities.ensure_open", return_value={
            "ok": True,
            "available": True,
            "ui": {"expand_browser_panel": True, "launch_chrome_required": False},
        }):
            asyncio.run(self.service._dispatch_c1_tool(
                "chrome.ensure_open",
                self.session["session_id"],
                turn["turn_id"],
                "call-retired-temu-host",
                {"url": "https://kuajing.pinduoduo.com/"},
            ))

        self.service.explore_target_provider.assert_awaited_once_with(
            "https://seller.kuajingmaihuo.com/mms/login",
        )

    def test_observe_alone_does_not_start_explore_review(self):
        self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        self._complete_tool("browser.observe", 1)

        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])

        self.assertFalse(snapshot["ready_for_review"])
        self.assertIn("knowledge.search", snapshot["missing_steps"])
        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_full_ordered_chain_without_gateway_match_does_not_start_review(self):
        self._complete_ordered_chain()

        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])

        self.assertFalse(snapshot["ready_for_review"])
        self.assertIn("post_search_capability_match_summary", snapshot["missing_steps"])
        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_no_match_starts_review_after_ordered_evidence_and_gateway_match(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "summary": "没有匹配能力",
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-no-match",
        )

        snapshot = self.service.record_onboarding_progress(self.turn["turn_id"])
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])

        self.assertTrue(snapshot["ready_for_review"])
        self.assertIsNotNone(review)
        self.assertEqual(snapshot["allowed_choices"], ["one_off", "solidify"])

    def test_review_persists_safe_observed_page_context_for_solidify(self):
        self.service.acquire_explore_binding(self.turn["turn_id"], "target-selected")
        self._complete_tool(
            "browser.observe",
            1,
            {
                "ok": True,
                "page": {
                    "title": "Example Seller Center",
                    "url": "https://seller.example.test/products?credential=hidden",
                },
                "dom": {
                    "inputs": [{"label": "日期范围"}],
                    "buttons": [{"text": "导出"}],
                },
            },
        )
        self._complete_tool("knowledge.search", 2)
        search_call_id = self._complete_tool("scripts.search", 3, {"result_count": 0})
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "summary": "没有匹配能力",
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-observed-context",
        )

        self.service.record_onboarding_progress(self.turn["turn_id"])
        review = self.service._public_explore_review(
            self.store.get_explore_review_for_turn(self.turn["turn_id"])
        )

        self.assertIn("Example Seller Center", review["site_summary"])
        self.assertIn("https://seller.example.test/products", review["site_summary"])
        self.assertNotIn("credential", review["site_summary"])
        self.assertTrue(any("日期范围" in item for item in review["observed_constraints"]))
        self.assertTrue(any("导出" in item for item in review["observed_constraints"]))

    def _assert_untrusted_review_choices(self, trust_mode: str) -> None:
        search_call_id = self._complete_ordered_chain()
        self.store.upsert_trust_profile(
            self.session["session_id"], default_trust_profile(trust_mode, self.root)
        )
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "summary": "没有匹配能力",
                "confirmed_after_tool_call_id": search_call_id,
            },
            f"capability-match:test-{trust_mode}",
        )

        self.service.record_onboarding_progress(self.turn["turn_id"])
        event = self.store.get_latest_event(self.turn["turn_id"], "explore_choice_required")

        self.assertEqual(event["payload"]["choices"], ["one_off"])
        self.assertFalse(event["payload"]["solidify_available"])

    def test_operator_safe_review_does_not_offer_solidify(self):
        self._assert_untrusted_review_choices("operator_safe")

    def test_restricted_prod_review_does_not_offer_solidify(self):
        self._assert_untrusted_review_choices("restricted_prod")

    def test_full_match_recommends_reuse_and_rejects_author_choices(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "fully_satisfies",
                "matches": [{"capability_id": "cap-existing", "label": "可复用脚本"}],
                "summary": "已有能力可复用",
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-full",
        )

        snapshot = self.service.record_onboarding_progress(self.turn["turn_id"])
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])

        self.assertEqual(snapshot["recommendation"], "reuse")
        self.assertEqual(snapshot["allowed_choices"], [])
        self.assertIsNotNone(review)
        with self.assertRaises(PermissionError):
            self.service.choose_explore_review(
                self.turn["turn_id"],
                self.session["session_id"],
                review["review_id"],
                "solidify",
            )

    def test_duplicate_one_off_choice_is_idempotent(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {"fit": "no_match", "matches": [], "confirmed_after_tool_call_id": search_call_id},
            "capability-match:test-idem",
        )
        self.service.record_onboarding_progress(self.turn["turn_id"])
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])

        first = self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "one_off",
        )
        second = self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "one_off",
        )

        self.assertEqual(second, first)
        completed_events = [
            event for event in self.store.list_events(self.turn["turn_id"])
            if event["type"] == "explore_one_off_completed"
        ]
        self.assertEqual(len(completed_events), 1)

    def test_duplicate_choice_revalidates_session_ownership_before_idempotent_return(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {"fit": "no_match", "matches": [], "confirmed_after_tool_call_id": search_call_id},
            "capability-match:test-cross-session",
        )
        self.service.record_onboarding_progress(self.turn["turn_id"])
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])
        self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "one_off",
        )
        other = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

        with self.assertRaises(PermissionError):
            self.service.choose_explore_review(
                self.turn["turn_id"], other["session_id"], review["review_id"], "one_off",
            )

    def test_direct_start_explore_review_cannot_bypass_onboarding_readiness(self):
        with self.assertRaises(PermissionError):
            self.service.start_explore_review(
                self.turn["turn_id"],
                "call-direct-bypass",
                {"target_summary": "manual bypass"},
            )

        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_forgeable_coordinator_ready_flag_is_not_accepted(self):
        with self.assertRaises(TypeError):
            self.service.start_explore_review(
                self.turn["turn_id"],
                "call-forged-ready",
                {"target_summary": "manual bypass"},
                _coordinator_ready=True,
            )

        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_ready_direct_start_validates_authoritative_snapshot_itself(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-direct-ready",
        )

        review = self.service.start_explore_review(
            self.turn["turn_id"],
            search_call_id,
            {"target_summary": "authoritative ready"},
        )

        self.assertEqual(review["state"], "exploring")

    def test_bootstrap_match_requires_post_search_gateway_confirmation(self):
        early = self.service.ensure_capability_match(self.turn["turn_id"])
        search_call_id = self._complete_ordered_chain()

        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])

        self.assertFalse(snapshot["ready_for_review"])
        self.assertIn("post_search_capability_match_summary", snapshot["missing_steps"])
        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

        confirmed = self.service.ensure_capability_match(
            self.turn["turn_id"],
            confirmed_after_tool_call_id=search_call_id,
        )
        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])

        self.assertGreater(confirmed["sequence"], early["sequence"])
        self.assertEqual(confirmed["payload"]["confirmed_after_tool_call_id"], search_call_id)
        self.assertTrue(snapshot["ready_for_review"])
        self.assertIsNotNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_late_capability_match_converges_onboarding_once(self):
        search_call_id = self._complete_ordered_chain()
        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

        self.service.ensure_capability_match(
            self.turn["turn_id"], confirmed_after_tool_call_id=search_call_id,
        )
        self.service.ensure_capability_match(
            self.turn["turn_id"], confirmed_after_tool_call_id=search_call_id,
        )

        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])
        choice_required = [
            event for event in self.store.list_events(self.turn["turn_id"])
            if event["type"] == "explore_choice_required"
        ]
        self.assertIsNotNone(review)
        self.assertEqual(len(choice_required), 1)

    def test_ready_review_transitions_the_turn_to_awaiting_input(self):
        search_call_id = self._complete_ordered_chain()

        self.service.ensure_capability_match(
            self.turn["turn_id"], confirmed_after_tool_call_id=search_call_id,
        )

        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_input")
        self.assertIsNotNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_latest_acquisition_after_release_is_active_for_readiness(self):
        self.store.append_event(
            self.turn["turn_id"],
            "explore_binding_acquired",
            {"browser_binding_id": "bb-reused", "run_uid": f"explore:{self.turn['turn_id']}", "state": "active"},
        )
        self.store.append_event(
            self.turn["turn_id"],
            "explore_binding_released",
            {"browser_binding_id": "bb-reused", "run_uid": f"explore:{self.turn['turn_id']}", "state": "released"},
        )
        self.store.append_event(
            self.turn["turn_id"],
            "explore_binding_acquired",
            {"browser_binding_id": "bb-reused", "run_uid": f"explore:{self.turn['turn_id']}", "state": "active"},
        )

        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])

        self.assertIsNotNone(snapshot["evidence"]["explore_binding"])
        self.assertNotIn("explore_binding", snapshot["missing_steps"])

    def test_reacquired_binding_requires_a_fresh_ordered_tool_chain(self):
        search_call_id = self._complete_ordered_chain()
        binding = self.store.get_latest_event(self.turn["turn_id"], "explore_binding_acquired")["payload"]
        self.store.append_event(
            self.turn["turn_id"],
            "explore_binding_released",
            {**binding, "state": "released"},
        )
        self.store.append_event(
            self.turn["turn_id"],
            "explore_binding_acquired",
            {**binding, "state": "active"},
        )
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-stale-binding-chain",
        )

        snapshot = self.service.record_onboarding_progress(self.turn["turn_id"])

        self.assertFalse(snapshot["ready_for_review"])
        self.assertIn("browser.observe", snapshot["missing_steps"])
        self.assertIsNone(self.store.get_explore_review_for_turn(self.turn["turn_id"]))

    def test_review_choices_are_frozen_when_match_changes_after_review_creation(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "fully_satisfies",
                "matches": [{"capability_id": "cap-existing"}],
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-frozen-full-match",
        )
        self.service.record_onboarding_progress(self.turn["turn_id"])
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-frozen-late-no-match",
        )

        with self.assertRaises(PermissionError):
            self.service.choose_explore_review(
                self.turn["turn_id"],
                self.session["session_id"],
                review["review_id"],
                "solidify",
            )

        self.assertEqual(
            self.store.get_explore_review_for_turn(self.turn["turn_id"])["state"],
            "exploring",
        )

    def test_late_full_match_cannot_bypass_the_review_frozen_terminal_choice(self):
        search_call_id = self._complete_ordered_chain()
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-frozen-no-match",
        )
        initial = self.service.record_onboarding_progress(self.turn["turn_id"])
        self.assertEqual(initial["recommendation"], "author_or_one_off")
        self.assertEqual(initial["allowed_choices"], ["one_off", "solidify"])

        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "fully_satisfies",
                "matches": [{"capability_id": "cap-late"}],
                "confirmed_after_tool_call_id": search_call_id,
            },
            "capability-match:test-late-full-match",
        )

        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])
        policy = evaluate_completion(
            {"domain": "onboarding"},
            self.store.list_events(self.turn["turn_id"]),
            self.store.list_tool_calls_for_turn(self.turn["turn_id"]),
            snapshot,
        )

        self.assertEqual(snapshot["recommendation"], "author_or_one_off")
        self.assertEqual(snapshot["allowed_choices"], ["one_off", "solidify"])
        self.assertEqual(snapshot["review_state"], "exploring")
        self.assertFalse(policy["can_claim_success"])
        self.assertIn("missing authoritative onboarding choice outcome", policy["violations"])


if __name__ == "__main__":
    unittest.main()
