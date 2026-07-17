import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core import scheduler as sched_module
from core.agent.goals import classify_goal
from core.agent.models import OpsGoal
from core.agent.planner import build_goal, build_plan
from core.agent.schedules import ScheduleCapabilityRejected, ScheduleService
from core.agent.skills import select_skills
from core.agent.store import AgentStore


class AgentSchedulePlannerHeartbeatReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        data_sink.init_db()
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.schedules = ScheduleService(self.store, data_root=self.root)
        self.store.replace_capability_catalog([self.capability()])

    def tearDown(self):
        if sched_module._scheduler and sched_module._scheduler.running:
            sched_module._scheduler.shutdown(wait=False)
        sched_module._scheduler = None

    def turn(self, content: str) -> dict:
        return {"session_id": "session-1", "turn_id": "turn-1", "content": content}

    def goal(self) -> OpsGoal:
        return build_goal(self.turn("以后每天 9 点导出这个页面"))

    def plan(self):
        goal = self.goal()
        return build_plan(goal, select_skills(goal.model_dump()))

    def capability(self, **overrides) -> dict:
        node = {
            "capability_id": "script:semir-cloud-drive/batch_image_download",
            "source": "adapter_task",
            "adapter_id": "semir-cloud-drive",
            "task_id": "batch_image_download",
            "title": "Semir cloud drive export",
            "platform": "semir",
            "domains": ["export"],
            "actions": ["export", "read"],
            "input_schema": {"type": "object", "properties": {"style_code": {"type": "string"}}},
            "output_schema": {},
            "browser_required": False,
            "risk_profile": {"effect": "read", "egress": "business_summary"},
            "prerequisites": [],
            "profile_hash": "profile-1",
            "node_hash": "node-1",
            "execution_fingerprint": "exec-1",
            "available": True,
            "reliability_score": 0.9,
        }
        node.update(overrides)
        return node

    def preview(self, **overrides) -> dict:
        goal = self.goal()
        plan = build_plan(goal, select_skills(goal.model_dump()))
        args = {
            "session_id": goal.session_id,
            "goal": goal,
            "plan": plan,
            "capability_id": "script:semir-cloud-drive/batch_image_download",
            "params": {"style_code": "208326102205", "output_dir": "/Users/example/private/export"},
            "frequency": "daily",
            "time_of_day": "09:00",
            "title": "每日导出页面",
            "notify_channel": "none",
            "heartbeat_policy": {"stale_after_seconds": 900},
        }
        args.update(overrides)
        return self.schedules.preview(**args)

    def test_daily_export_language_builds_schedule_plan(self):
        goal = build_goal(self.turn("以后每天 9 点导出这个页面"))
        self.assertEqual(goal.domain, "schedule")

        plan = build_plan(goal, select_skills(goal.model_dump()))

        self.assertEqual(
            [step.step_id for step in plan.steps],
            ["match_stable_capability", "preview_schedule", "approve_schedule", "persist_schedule", "review_schedule"],
        )

    def test_weekly_language_maps_weekday_and_selects_schedule_skill(self):
        classified = classify_goal("每周一 9 点自动导出这个页面")
        skills = select_skills(classified)

        self.assertEqual(classified["domain"], "schedule")
        self.assertEqual(classified["schedule"]["frequency"], "weekly")
        self.assertEqual(classified["schedule"]["weekday"], 1)
        self.assertIn("scheduled-data-crawl-skill", [skill["skill_id"] for skill in skills])

    def test_preview_returns_confirmation_identity_summary_and_asia_shanghai(self):
        preview = self.preview()

        self.assertTrue(preview["requires_confirmation"])
        self.assertEqual(preview["type"], "schedule_preview")
        self.assertTrue(preview["preview_id"])
        self.assertTrue(preview["schedule_uid"].startswith("agent-sched-"))
        self.assertEqual(preview["time_zone"], "Asia/Shanghai")
        self.assertEqual(preview["params_summary"]["keys"], ["output_dir", "style_code"])
        self.assertNotIn("/Users/example/private/export", str(preview))
        self.assertNotIn("execution_fingerprint", str(preview))
        self.assertNotIn("node_hash", str(preview))

    def test_preview_does_not_mutate_scheduler(self):
        with patch.object(sched_module, "register_task_schedule", wraps=sched_module.register_task_schedule) as register:
            preview = self.preview()

        self.assertTrue(preview["requires_confirmation"])
        self.assertEqual(data_sink.list_task_schedules(), [])
        self.assertEqual(sched_module.list_jobs(), [])
        register.assert_not_called()

    def test_preview_rejects_platform_tool_capability(self):
        with self.assertRaises(ScheduleCapabilityRejected):
            self.preview(capability_id="tool:schedules.create")

    def test_preview_rejects_unavailable_capability(self):
        self.store.replace_capability_catalog([self.capability(available=False, availability_reason="adapter disabled")])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.preview()

    def test_one_off_or_missing_installed_adapter_identity_cannot_be_scheduled(self):
        self.store.replace_capability_catalog(
            [self.capability(capability_id="script:semir-cloud-drive/one_off_review", task_id="")]
        )

        with self.assertRaises(ScheduleCapabilityRejected):
            self.preview(capability_id="script:semir-cloud-drive/one_off_review")

    def test_create_rejects_profile_hash_drift(self):
        preview = self.preview()
        self.store.replace_capability_catalog([self.capability(profile_hash="profile-2")])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")

    def test_create_rejects_execution_fingerprint_drift(self):
        preview = self.preview()
        self.store.replace_capability_catalog([self.capability(execution_fingerprint="exec-2")])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")

    def test_create_rejects_risk_escalation_after_preview(self):
        preview = self.preview()
        self.store.replace_capability_catalog([self.capability(risk_profile={"effect": "delete", "egress": "business_detail"})])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")

    def test_create_rejects_missing_login_prerequisite_at_mutation_time(self):
        preview = self.preview()
        self.store.replace_capability_catalog([self.capability(prerequisites=["logged_in_browser_session"])])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")

    def test_approved_create_persists_one_schedule_and_binding(self):
        preview = self.preview()
        created = self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")

        rows = data_sink.list_task_schedules()
        binding = self.store.get_schedule_binding(created["schedule"]["schedule_uid"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schedule_uid"], preview["schedule_uid"])
        self.assertEqual(binding["goal_id"], self.goal().goal_id)
        self.assertEqual(binding["capability_profile_hash"], "profile-1")
        self.assertEqual(binding["approval_id"], "approval-1")
        self.assertNotIn("output_dir", binding["params_summary"])

    def test_repeated_create_for_same_preview_and_approval_is_idempotent(self):
        preview = self.preview()

        first = self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")
        second = self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")

        self.assertEqual(first["schedule"]["schedule_uid"], second["schedule"]["schedule_uid"])
        self.assertEqual(len(data_sink.list_task_schedules()), 1)

    def test_patch_enable_disable_revalidate_binding_hashes_before_mutating(self):
        preview = self.preview()
        created = self.schedules.create_from_approved_preview(preview["preview_id"], "approval-1")
        schedule_uid = created["schedule"]["schedule_uid"]
        self.store.replace_capability_catalog([self.capability(node_hash="node-2")])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.disable(schedule_uid, approval_id="approval-2")
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.enable(schedule_uid, approval_id="approval-3")
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.patch_from_approved_preview(preview["preview_id"], "approval-4", schedule_uid)

        self.assertEqual(data_sink.get_task_schedule(schedule_uid)["enabled"], 1)

    def test_run_now_revalidates_binding_before_runner(self):
        calls = []

        async def runner(uid):
            calls.append(uid)
            return {"ok": True}

        schedules = ScheduleService(self.store, data_root=self.root, schedule_run_callback=runner)
        preview = self.preview()
        created = schedules.create_from_approved_preview(preview["preview_id"], "approval-1")
        self.store.replace_capability_catalog([self.capability(execution_fingerprint="exec-2")])

        with self.assertRaises(ScheduleCapabilityRejected):
            asyncio.run(schedules.run_now(created["schedule"]["schedule_uid"], approval_id="approval-2"))

        self.assertEqual(calls, [])

    def test_public_schedule_events_do_not_expose_sensitive_identity_or_params(self):
        preview = self.preview()
        event = self.schedules.public_preview_event(preview["preview_id"])
        payload_text = str(event)

        self.assertEqual(event["type"], "schedule_preview")
        self.assertNotIn("/Users/example/private/export", payload_text)
        self.assertNotIn("args_hash", payload_text)
        self.assertNotIn("execution_fingerprint", payload_text)
        self.assertNotIn("node_hash", payload_text)
        self.assertNotIn("browser_binding", payload_text)
        self.assertNotIn("websocket", payload_text)
        self.assertNotIn("credential", payload_text)


if __name__ == "__main__":
    unittest.main()
