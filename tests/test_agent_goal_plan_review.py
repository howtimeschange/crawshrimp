from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from core.agent.models import AgentStateConflict, ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class AgentGoalPlanReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

    def test_create_turn_persists_one_goal_plan_skill_set_and_bootstrap_reuses_it(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )
        events = self.store.list_events(turn["turn_id"])
        lifecycle = [event for event in events if event["type"] in {
            "goal_identified", "plan_created", "skill_selected", "reasoning_summary",
        }]

        self.assertEqual([event["type"] for event in lifecycle[:2]], ["goal_identified", "plan_created"])
        self.assertEqual(sum(event["type"] == "goal_identified" for event in lifecycle), 1)
        self.assertEqual(sum(event["type"] == "plan_created" for event in lifecycle), 1)
        self.assertEqual(
            [event["payload"]["name"] for event in lifecycle if event["type"] == "skill_selected"],
            ["general-agent-skill", "web-onboarding-skill", "crawshrimp-adapter-skill", "web-automation-skill"],
        )
        goal = next(event["payload"] for event in lifecycle if event["type"] == "goal_identified")
        plan = next(event["payload"] for event in lifecycle if event["type"] == "plan_created")
        self.assertEqual(goal["goal_id"], f"goal:{turn['turn_id']}")
        self.assertEqual(plan["goal_id"], goal["goal_id"])
        self.assertEqual(
            [step["canonical_tool"] for step in plan["steps"][:3]],
            ["browser.observe", "knowledge.search", "scripts.search"],
        )

        context = self.service._ensure_turn_product_context(turn["turn_id"])
        replayed = self.store.list_events(turn["turn_id"])
        self.assertEqual(context["goal"]["goal_id"], goal["goal_id"])
        self.assertEqual(sum(event["type"] == "goal_identified" for event in replayed), 1)
        self.assertEqual(sum(event["type"] == "plan_created" for event in replayed), 1)

    def test_onboarding_cannot_claim_completed_without_gateway_evidence(self):
        turn = self.service.create_turn(
            self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
        )

        with self.assertRaisesRegex(Exception, "evidence"):
            asyncio.run(self.service.settle_turn(turn["turn_id"], "completed"))

        self.assertNotEqual(self.store.get_turn(turn["turn_id"])["status"], "completed")

    def test_cancel_creates_exactly_one_ops_review_and_repeated_finish_replays_it(self):
        turn = self.service.create_turn(
            self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
        )
        asyncio.run(self.service.cancel_turn(turn["turn_id"]))
        asyncio.run(self.service.cancel_turn(turn["turn_id"]))

        reviews = [event for event in self.store.list_events(turn["turn_id"]) if event["type"] == "ops_review"]
        evidence = [event for event in self.store.list_events(turn["turn_id"]) if event["type"] == "evidence_chain"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(reviews[0]["payload"]["outcome"], "cancelled")
        self.assertEqual(reviews[0]["payload"]["goal_id"], f"goal:{turn['turn_id']}")

    def test_cancel_review_writes_low_risk_memory_once(self):
        turn = self.service.create_turn(
            self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
        )
        self.store.append_event_once(
            turn["turn_id"],
            "explore_findings",
            {
                "target_summary": "导出入口在页面右上角工具栏。",
                "site_summary": "Semir 云盘页面可以按款号搜索。/Users/alice/private.xlsx",
                "observed_constraints": ["失败时先刷新页面后重试。", "cookie=session"],
                "proposed_params": {
                    "adapter_id": "semir-cloud-drive",
                    "field_style_code": "款号",
                    "local_path": "/Users/alice/private.xlsx",
                    "field_secret": "token=secret",
                },
            },
            f"explore-findings:{turn['turn_id']}:test",
        )

        asyncio.run(self.service.cancel_turn(turn["turn_id"]))
        asyncio.run(self.service.cancel_turn(turn["turn_id"]))

        review = self.store.get_latest_event(turn["turn_id"], "ops_review")
        memories = self.store.list_memories(self.session["session_id"], include_deleted=True)

        self.assertEqual(len(review["payload"]["memory_writes"]), 4)
        self.assertEqual(len(memories), 4)
        self.assertEqual(len({item["memory_id"] for item in memories}), 4)
        self.assertTrue(all(item["source_review_id"] == f"review:{turn['turn_id']}" for item in memories))
        self.assertNotIn("/Users/alice", str(review))
        self.assertNotIn("cookie=session", str(review))
        self.assertNotIn("token=secret", str(review))
        self.assertNotIn("idempotency_key", str(review["payload"]["memory_writes"]))
        self.assertNotIn("provenance", str(review["payload"]["memory_writes"]))

    def test_review_memory_distillation_rejects_unsafe_param_keys_before_candidate_creation(self):
        turn = self.service.create_turn(
            self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
        )
        unsafe_keys = {
            "field_secret": "公开字段",
            "field_local_path": "公开字段",
            "field_api_key": "公开字段",
            "field_browser_binding_id": "公开字段",
        }
        self.store.append_event_once(
            turn["turn_id"],
            "explore_findings",
            {
                "proposed_params": {
                    **unsafe_keys,
                    "field_sku": "SKU 字段表示商品编码",
                },
            },
            f"explore-findings:{turn['turn_id']}:unsafe-param-keys",
        )

        asyncio.run(self.service.cancel_turn(turn["turn_id"]))

        memories = self.store.list_memories(self.session["session_id"], include_deleted=True)
        review = self.store.get_latest_event(turn["turn_id"], "ops_review")

        self.assertEqual([memory["content"] for memory in memories], ["SKU 字段表示商品编码"])
        self.assertEqual(len(review["payload"]["memory_writes"]), 1)
        for key in unsafe_keys:
            self.assertNotIn(key, str(memories))
            self.assertNotIn(key, str(review))

    def test_onboarding_with_gateway_evidence_can_complete_and_records_review(self):
        turn = self.service.create_turn(
            self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
        )
        self.store.append_event_once(
            turn["turn_id"],
            "explore_binding_acquired",
            {"browser_binding_id": "bb-complete", "run_uid": f"explore:{turn['turn_id']}", "state": "active"},
            f"explore-binding-acquired:{turn['turn_id']}:bb-complete",
        )
        for index, tool_name in enumerate(("browser.observe", "knowledge.search", "scripts.search"), start=1):
            tool_call_id = f"call-evidence-{index}"
            args = {
                "browser_binding_id": "bb-complete",
                "run_uid": f"explore:{turn['turn_id']}",
            } if tool_name == "browser.observe" else {}
            self.store.begin_tool_call(
                turn["turn_id"], tool_call_id, tool_name, args, f"idem-evidence-{index}",
            )
            self.store.complete_tool_call(tool_call_id, {"status": "completed"})
        self.store.append_event_once(
            turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "summary": "没有完整匹配",
                "confirmed_after_tool_call_id": "call-evidence-3",
            },
            f"capability-match:{turn['turn_id']}:test",
        )
        self.service.record_onboarding_progress(turn["turn_id"])
        review = self.store.get_explore_review_for_turn(turn["turn_id"])
        self.service.choose_explore_review(
            turn["turn_id"],
            self.session["session_id"],
            review["review_id"],
            "one_off",
        )

        result = asyncio.run(self.service.settle_turn(turn["turn_id"], "completed"))

        self.assertEqual(result["status"], "completed")
        review = self.store.get_latest_event(turn["turn_id"], "ops_review")
        self.assertIsNotNone(review)
        self.assertEqual(review["payload"]["outcome"], "one_off_completed")

    def test_full_match_cannot_complete_without_persisted_explore_review(self):
        turn = self.service.create_turn(
            self.session["session_id"], "这个页面以后要能自动导出", "auto", self.session["model_ref"],
        )
        self.store.append_event_once(
            turn["turn_id"],
            "explore_binding_acquired",
            {"browser_binding_id": "bb-reuse", "run_uid": f"explore:{turn['turn_id']}", "state": "active"},
            f"explore-binding-acquired:{turn['turn_id']}:bb-reuse",
        )
        search_call_id = "call-reuse-3"
        for index, tool_name in enumerate(("browser.observe", "knowledge.search", "scripts.search"), start=1):
            tool_call_id = f"call-reuse-{index}"
            self.store.begin_tool_call(turn["turn_id"], tool_call_id, tool_name, {}, f"idem-reuse-{index}")
            self.store.complete_tool_call(tool_call_id, {"status": "completed"})
        self.store.append_event_once(
            turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "fully_satisfies",
                "matches": [{"capability_id": "script:existing/export"}],
                "summary": "existing capability",
                "confirmed_after_tool_call_id": search_call_id,
            },
            f"capability-match:{turn['turn_id']}:reuse-without-review",
        )

        with self.assertRaises(AgentStateConflict):
            asyncio.run(self.service.settle_turn(turn["turn_id"], "completed"))

        self.assertIsNone(self.store.get_explore_review_for_turn(turn["turn_id"]))
        self.assertNotEqual(self.store.get_turn(turn["turn_id"])["status"], "completed")
