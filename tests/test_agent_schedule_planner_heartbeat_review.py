import asyncio
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core import scheduler as sched_module
from core.agent.approvals import ApprovalService
from core.agent.goals import classify_goal
from core.agent.models import ModelRef, OpsGoal, Risk, ToolInvocation
from core.agent.planner import build_goal, build_plan
from core.agent.schedules import ScheduleCapabilityRejected, ScheduleService
from core.agent.skills import select_skills
from core.agent.store import AgentStore
from core.agent.heartbeat import HeartbeatReviewConflictError, HeartbeatService
from core.agent.schedule_tools import AgentScheduleTools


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
        self.session = self.store.create_session("auto", ModelRef(provider_id="test", model_id="model"))
        self.turn_row = self.store.create_turn(
            self.session["session_id"],
            "以后每天 9 点导出这个页面",
            "auto",
            self.session["model_ref"],
        )
        self.schedules = ScheduleService(self.store, data_root=self.root)
        self.store.replace_capability_catalog([self.capability()])

    def tearDown(self):
        if sched_module._scheduler and sched_module._scheduler.running:
            sched_module._scheduler.shutdown(wait=False)
        sched_module._scheduler = None

    def turn(self, content: str) -> dict:
        return {"session_id": self.session["session_id"], "turn_id": self.turn_row["turn_id"], "content": content}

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
            "params": {"style_code": "208326102205", "destination": "workspace_export"},
            "frequency": "daily",
            "time_of_day": "09:00",
            "title": "每日导出页面",
            "notify_channel": "none",
            "heartbeat_policy": {"stale_after_seconds": 900},
        }
        args.update(overrides)
        return self.schedules.preview(**args)

    def approval_invocation(
        self,
        preview_id: str,
        *,
        canonical_tool: str = "schedules.create",
        schedule_uid: str | None = None,
    ) -> ToolInvocation:
        preview = self.store.get_schedule_preview(preview_id)
        payload = preview["payload"]
        args = {
            "preview_id": preview["preview_id"],
            "schedule_uid": schedule_uid or preview["schedule_uid"],
            "capability_id": preview["capability_id"],
            "adapter_id": payload["adapter_id"],
            "task_id": payload["task_id"],
            "capability_profile_hash": payload["capability_profile_hash"],
            "capability_node_hash": payload["capability_node_hash"],
            "task_execution_fingerprint": payload["task_execution_fingerprint"],
            "frequency": payload["frequency"],
            "time_of_day": payload["time_of_day"],
            "weekday": payload.get("weekday"),
            "title": payload["title"],
            "notify_channel": payload["notify_channel"],
            "params_hash": payload["params_hash"],
            "risk_summary": payload["risk_summary"],
            "prerequisites": payload["prerequisites"],
        }
        return ToolInvocation(
            session_id=preview["session_id"],
            turn_id=self.turn_row["turn_id"],
            tool_call_id=f"{canonical_tool}:{preview_id}",
            tool_name=canonical_tool,
            canonical_tool=canonical_tool,
            args=args,
            risk=Risk(effect_level="remote_mutate", egress_level="business_detail"),
            task_execution_fingerprint=payload["task_execution_fingerprint"],
            approval_scope="allow_once",
        )

    def approve_preview(
        self,
        preview: dict,
        *,
        canonical_tool: str = "schedules.create",
        expires_in: int = 600,
        schedule_uid: str | None = None,
    ) -> str:
        service = ApprovalService(self.store)
        ticket = service.issue(
            self.approval_invocation(preview["preview_id"], canonical_tool=canonical_tool, schedule_uid=schedule_uid),
            expires_in=expires_in,
            scope="allow_once",
        )
        service.decide(ticket["approval_id"], "allow_once")
        return ticket["approval_id"]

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
        self.assertEqual(preview["params_summary"]["keys"], ["destination", "style_code"])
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
        approval_id = self.approve_preview(preview)
        self.store.replace_capability_catalog([self.capability(profile_hash="profile-2")])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)

    def test_create_rejects_execution_fingerprint_drift(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        self.store.replace_capability_catalog([self.capability(execution_fingerprint="exec-2")])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)

    def test_create_rejects_risk_escalation_after_preview(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        self.store.replace_capability_catalog([self.capability(risk_profile={"effect": "delete", "egress": "business_detail"})])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)

    def test_create_rejects_missing_login_prerequisite_at_mutation_time(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        self.store.replace_capability_catalog([self.capability(prerequisites=["logged_in_browser_session"])])

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)

    def test_approved_create_persists_one_schedule_and_binding(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        created = self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)

        rows = data_sink.list_task_schedules()
        binding = self.store.get_schedule_binding(created["schedule"]["schedule_uid"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schedule_uid"], preview["schedule_uid"])
        self.assertEqual(binding["goal_id"], self.goal().goal_id)
        self.assertEqual(binding["capability_profile_hash"], "profile-1")
        self.assertEqual(binding["approval_id"], approval_id)
        self.assertNotIn("output_dir", binding["params_summary"])

    def test_repeated_create_for_same_preview_and_approval_is_rejected(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)

        first = self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)

        self.assertEqual(first["schedule"]["schedule_uid"], preview["schedule_uid"])
        self.assertEqual(len(data_sink.list_task_schedules()), 1)

    def test_fresh_schedule_service_confirms_persisted_preview_params(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        fresh = ScheduleService(self.store, data_root=self.root)

        created = fresh.create_from_approved_preview(preview["preview_id"], approval_id)
        detail = data_sink.get_task_schedule_detail(created["schedule"]["schedule_uid"])

        self.assertEqual(detail["params"]["style_code"], "208326102205")
        self.assertEqual(detail["params"]["destination"], "workspace_export")

    def test_patch_enable_disable_revalidate_binding_hashes_before_mutating(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        created = self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)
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
        approval_id = self.approve_preview(preview)
        created = self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)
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

    def test_create_requires_genuine_exact_allow_once_approval(self):
        preview = self.preview()

        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], "approval-not-real")

        mismatched = self.preview(time_of_day="10:00")
        mismatched_approval = self.approve_preview(mismatched)
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], mismatched_approval)

        approval_id = self.approve_preview(preview)
        self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)
        ticket = self.store.get_approval(approval_id)
        self.assertEqual(ticket["state"], "consumed")

    def test_schedule_create_approval_rejects_session_decision_and_replay(self):
        preview = self.preview()
        approval = self.schedules.issue_create_approval(preview["preview_id"])

        service = self.schedules
        agent_service = None
        try:
            from core.agent.service import AgentService

            agent_service = AgentService(self.store, data_root=self.root)
            with self.assertRaises(ValueError):
                asyncio.run(agent_service.decide_approval(approval["approval_id"], "allow_session"))
            with self.assertRaises(ScheduleCapabilityRejected):
                service.create_from_approved_preview(preview["preview_id"], approval["approval_id"])

            asyncio.run(agent_service.decide_approval(approval["approval_id"], "allow_once"))
            created = service.create_from_approved_preview(preview["preview_id"], approval["approval_id"])

            self.assertEqual(created["schedule"]["schedule_uid"], preview["schedule_uid"])
            self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")
            with self.assertRaises(ScheduleCapabilityRejected):
                service.create_from_approved_preview(preview["preview_id"], approval["approval_id"])
        finally:
            if agent_service is not None:
                agent_service.close()

    def test_expired_or_replayed_schedule_approval_is_rejected(self):
        preview = self.preview()
        expired = ApprovalService(self.store).issue(
            self.approval_invocation(preview["preview_id"]),
            expires_in=1,
            scope="allow_once",
        )
        with self.store.transaction(immediate=True) as conn:
            conn.execute(
                "UPDATE agent_approvals SET state='approved', expires_at=? WHERE approval_id=?",
                ((datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat(), expired["approval_id"]),
            )
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(preview["preview_id"], expired["approval_id"])

        replay_preview = self.preview(time_of_day="11:00")
        replay_approval = self.approve_preview(replay_preview)
        self.store.mark_approval_consumed(replay_approval)
        with self.assertRaises(ScheduleCapabilityRejected):
            self.schedules.create_from_approved_preview(replay_preview["preview_id"], replay_approval)

    def test_preview_rejects_path_secret_or_runtime_params_before_store(self):
        with self.assertRaises(ScheduleCapabilityRejected):
            self.preview(params={"style_code": "208326102205", "output_dir": "/Users/example/private/export"})
        with self.assertRaises(ScheduleCapabilityRejected):
            self.preview(params={"style_code": "208326102205", "api_key": "sk-secret"})
        with self.assertRaises(ScheduleCapabilityRejected):
            self.preview(params={"style_code": "208326102205", "browser_ws_url": "ws://127.0.0.1:9222/devtools"})

        with self.store._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM agent_schedule_previews").fetchone()[0]
        self.assertEqual(count, 0)

    def test_registration_failure_disables_schedule_and_marks_binding_failed(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        schedules = ScheduleService(self.store, data_root=self.root, schedule_run_callback=lambda uid: None)

        with patch.object(sched_module, "register_task_schedule", side_effect=RuntimeError("register boom")):
            with self.assertRaises(RuntimeError):
                schedules.create_from_approved_preview(preview["preview_id"], approval_id)

        schedule = data_sink.get_task_schedule(preview["schedule_uid"])
        binding = self.store.get_schedule_binding(preview["schedule_uid"])
        self.assertEqual(schedule["enabled"], 0)
        self.assertEqual(binding["state"], "registration_failed")

    def test_patch_accepts_changed_preview_with_new_exact_approval_and_updates_binding(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        created = self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)
        schedule_uid = created["schedule"]["schedule_uid"]

        changed = self.preview(time_of_day="10:30", params={"style_code": "208326102205", "destination": "second_export"})
        patch_approval = self.approve_preview(changed, canonical_tool="schedules.patch", schedule_uid=schedule_uid)
        patched = self.schedules.patch_from_approved_preview(changed["preview_id"], patch_approval, schedule_uid)
        binding = self.store.get_schedule_binding(schedule_uid)

        self.assertEqual(patched["schedule"]["time_of_day"], "10:30")
        self.assertEqual(binding["preview_id"], changed["preview_id"])
        self.assertEqual(binding["approval_id"], patch_approval)
        self.assertEqual(data_sink.get_task_schedule_detail(schedule_uid)["params"]["destination"], "second_export")

    def test_issue_patch_approval_binds_existing_schedule_uid_and_changed_preview(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)
        created = self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)
        schedule_uid = created["schedule"]["schedule_uid"]
        changed = self.preview(time_of_day="10:30", params={"style_code": "208326102205", "destination": "second_export"})

        approval = self.schedules.issue_patch_approval(changed["preview_id"], schedule_uid)
        ApprovalService(self.store).decide(approval["approval_id"], "allow_once")
        patched = self.schedules.patch_from_approved_preview(changed["preview_id"], approval["approval_id"], schedule_uid)

        self.assertEqual(approval["canonical_tool"], "schedules.patch")
        self.assertEqual(approval["schedule_uid"], schedule_uid)
        self.assertEqual(patched["schedule"]["time_of_day"], "10:30")
        self.assertEqual(data_sink.get_task_schedule_detail(schedule_uid)["params"]["destination"], "second_export")

    def test_mutation_fails_closed_when_capability_refresh_is_unavailable(self):
        preview = self.preview()
        approval_id = self.approve_preview(preview)

        with patch.object(self.schedules, "_refresh_installed_capability", return_value=None):
            with self.assertRaises(ScheduleCapabilityRejected):
                self.schedules.create_from_approved_preview(preview["preview_id"], approval_id)


class HeartbeatReviewPersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        data_sink.init_db()

    def _schedule(self):
        return data_sink.create_task_schedule(
            adapter_id="tmall-ops-assistant",
            task_id="daily-export",
            title="每日导出",
            frequency="daily",
            time_of_day="09:00",
            weekday=None,
            params={"output_dir": "/Users/example/private", "mode": "daily"},
            notify_channel="dingtalk",
        )

    def _age_run(self, run_id, seconds):
        stale_at = (datetime.now() - timedelta(seconds=seconds)).isoformat()
        with data_sink._get_conn() as conn:
            conn.execute("UPDATE task_runs SET last_seen_at=? WHERE id=?", (stale_at, run_id))
            conn.commit()

    def test_stale_run_persists_blocked_review_without_mutating_task_run(self):
        schedule = self._schedule()
        run_id = data_sink.begin_run(schedule["adapter_id"], schedule["task_id"], run_uid="run-stale")
        data_sink.record_task_schedule_run(schedule["schedule_uid"], run_id=run_id, instance_uid="inst-stale", status="running")
        self._age_run(run_id, 901)

        result = HeartbeatService().review_run(run_id=run_id, schedule_uid=schedule["schedule_uid"], stale_after_seconds=900)

        self.assertEqual(result["heartbeat_summary"]["classification"], "stale")
        self.assertEqual(result["heartbeat_summary"]["action"], "blocked")
        self.assertEqual(data_sink.get_run(run_id)["status"], "running")
        rows = data_sink.list_agent_heartbeat_reviews(run_id=run_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["review_id"], result["review_id"])
        self.assertEqual(rows[0]["classification"], "stale")

    def test_same_task_conflict_records_skipped_review_and_no_second_run(self):
        schedule = self._schedule()
        conflict_run_id = data_sink.begin_run(schedule["adapter_id"], schedule["task_id"], run_uid="run-active")
        before = data_sink.list_runs(schedule["adapter_id"], schedule["task_id"])

        review = HeartbeatService().record_skipped_schedule(
            schedule_uid=schedule["schedule_uid"],
            instance_uid="inst-skip",
            adapter_id=schedule["adapter_id"],
            task_id=schedule["task_id"],
            conflict=data_sink.find_active_task_run_conflict(schedule["adapter_id"], schedule["task_id"]),
            reason="same task already running",
        )

        after = data_sink.list_runs(schedule["adapter_id"], schedule["task_id"])
        self.assertEqual([row["id"] for row in before], [row["id"] for row in after])
        self.assertEqual(review["heartbeat_summary"]["classification"], "skipped")
        self.assertEqual(review["heartbeat_summary"]["action"], "skipped")
        self.assertEqual(review["heartbeat_summary"]["conflict_run_id"], conflict_run_id)

    def test_login_or_captcha_phase_classifies_require_login_without_private_fields(self):
        run_id = data_sink.begin_run("tmall-ops-assistant", "daily-export", run_uid="run-login")
        data_sink.heartbeat_run(run_id, phase="captcha_required", current_row=2)

        result = HeartbeatService().review_run(run_id=run_id)
        serialized = str(result)

        self.assertEqual(result["heartbeat_summary"]["classification"], "require_login")
        self.assertEqual(result["heartbeat_summary"]["action"], "login_required")
        self.assertNotIn("browser_binding_id", serialized)
        self.assertNotIn("/Users/", serialized)

    def test_orphaned_run_review_links_recovered_run(self):
        run_id = data_sink.begin_run("tmall-ops-assistant", "daily-export", run_uid="run-orphan")
        snapshot = data_sink.get_run(run_id)
        data_sink.stop_orphaned_active_runs()

        result = HeartbeatService().record_orphaned_run(snapshot, reason="backend_restart")

        self.assertEqual(result["heartbeat_summary"]["classification"], "orphaned")
        self.assertEqual(result["heartbeat_summary"]["run_id"], run_id)
        self.assertEqual(data_sink.get_run(run_id)["status"], "stopped")

    def test_completed_run_review_exposes_output_ref_not_local_path(self):
        schedule = self._schedule()
        run_id = data_sink.begin_run(schedule["adapter_id"], schedule["task_id"], run_uid="run-done")
        data_sink.finish_run(run_id, 7, ["/Users/example/private/export.xlsx", "outref-public-12345678"])
        data_sink.record_task_schedule_run(schedule["schedule_uid"], run_id=run_id, instance_uid="inst-done", status="completed")

        result = HeartbeatService().review_run(run_id=run_id, schedule_uid=schedule["schedule_uid"])

        self.assertEqual(result["heartbeat_summary"]["classification"], "completed")
        self.assertEqual(result["heartbeat_summary"]["output_ref"], "outref-public-12345678")
        self.assertEqual(result["task_run_summary"]["output_files"], ["outref-public-12345678"])
        self.assertNotIn("/Users/", str(result))

    def test_idempotency_replay_returns_same_row_and_conflict_raises(self):
        first = data_sink.record_agent_heartbeat_review({
            "review_id": "review-fixed",
            "run_id": 1,
            "status": "running",
            "classification": "healthy",
            "severity": "info",
            "idempotency_key": "heartbeat-review:test:1",
        })
        replay = data_sink.record_agent_heartbeat_review({
            "review_id": "review-other",
            "run_id": 1,
            "status": "running",
            "classification": "healthy",
            "severity": "info",
            "idempotency_key": "heartbeat-review:test:1",
        })

        self.assertEqual(replay["review_id"], first["review_id"])
        with self.assertRaises(HeartbeatReviewConflictError):
            data_sink.record_agent_heartbeat_review({
                "review_id": "review-conflict",
                "run_id": 1,
                "status": "running",
                "classification": "stale",
                "severity": "warning",
                "idempotency_key": "heartbeat-review:test:1",
            })

    def test_idempotency_conflicts_on_changed_reason_age_threshold_or_output_refs(self):
        data_sink.record_agent_heartbeat_review({
            "review_id": "review-fixed",
            "run_id": 2,
            "status": "running",
            "classification": "stale",
            "severity": "warning",
            "action": "blocked",
            "reason": "first reason",
            "heartbeat_age_seconds": 901,
            "stale_after_seconds": 900,
            "output_ref": "outref-public-12345678",
            "output_files": ["outref-public-12345678"],
            "idempotency_key": "heartbeat-review:test:semantic",
        })

        for field, value in [
            ("reason", "changed reason"),
            ("heartbeat_age_seconds", 902),
            ("stale_after_seconds", 1200),
            ("output_ref", "outref-public-87654321"),
            ("output_files", ["outref-public-87654321"]),
        ]:
            payload = {
                "review_id": "review-fixed",
                "run_id": 2,
                "status": "running",
                "classification": "stale",
                "severity": "warning",
                "action": "blocked",
                "reason": "first reason",
                "heartbeat_age_seconds": 901,
                "stale_after_seconds": 900,
                "output_ref": "outref-public-12345678",
                "output_files": ["outref-public-12345678"],
                "idempotency_key": "heartbeat-review:test:semantic",
            }
            payload[field] = value
            with self.subTest(field=field):
                with self.assertRaises(HeartbeatReviewConflictError):
                    data_sink.record_agent_heartbeat_review(payload)

    def test_manual_or_site_blocked_markers_classify_blocked_without_terminal_mutation(self):
        for phase in ("site_blocked", "manual_intervention_required"):
            with self.subTest(phase=phase):
                run_id = data_sink.begin_run("tmall-ops-assistant", "daily-export", run_uid=f"run-{phase}")
                data_sink.heartbeat_run(run_id, phase=phase, current_row=1)

                result = HeartbeatService().review_run(run_id=run_id)

                self.assertEqual(result["heartbeat_summary"]["classification"], "blocked")
                self.assertEqual(result["heartbeat_summary"]["action"], "blocked")
                self.assertEqual(data_sink.get_run(run_id)["status"], "running")

    def test_schedule_summary_uses_apscheduler_next_run_projection_when_available(self):
        schedule = self._schedule()
        next_run = "2026-07-18T09:00:00+08:00"

        with patch("core.agent.heartbeat.sched_module.list_jobs", return_value=[{
            "kind": "task_schedule",
            "schedule_uid": schedule["schedule_uid"],
            "next_run": next_run,
        }]):
            result = AgentScheduleTools().review(schedule["schedule_uid"])

        self.assertEqual(result["schedule_summary"]["next_run"], next_run)
        self.assertEqual(result["schedule_summary"]["next_run_source"], "apscheduler")

    def test_schedule_and_heartbeat_tools_return_same_persisted_public_summary(self):
        schedule = self._schedule()
        run_id = data_sink.begin_run(schedule["adapter_id"], schedule["task_id"], run_uid="run-tool")
        data_sink.record_task_schedule_run(schedule["schedule_uid"], run_id=run_id, instance_uid="inst-tool", status="running")

        with patch("core.agent.heartbeat.sched_module.list_jobs", return_value=[]):
            review = AgentScheduleTools().review(schedule["schedule_uid"])
        heartbeat = AgentScheduleTools().heartbeat_check(adapter_id=schedule["adapter_id"], task_id=schedule["task_id"])

        self.assertEqual(review["heartbeat_summary"]["review_id"], heartbeat["heartbeat_summary"]["review_id"])
        self.assertEqual(review["schedule_summary"]["schedule_uid"], schedule["schedule_uid"])
        self.assertEqual(review["schedule_summary"]["next_run_source"], "scheduler_projection_unavailable")
        self.assertEqual(heartbeat["task_run_summary"]["run_id"], run_id)


if __name__ == "__main__":
    unittest.main()
