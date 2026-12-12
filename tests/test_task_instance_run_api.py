import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import api_server, data_sink


class TaskInstanceRunApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        patcher = patch("core.runtime_paths.data_root", return_value=root)
        patcher.start()
        self.addCleanup(patcher.stop)
        data_sink.init_db()
        api_server._run_logs.clear()
        api_server._run_status.clear()
        api_server._run_controls.clear()
        api_server._task_locks.clear()
        original_guard = api_server.runtime_install_guard
        api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
        self.addCleanup(lambda: setattr(api_server, "runtime_install_guard", original_guard))

    async def test_persisted_disable_blocks_manual_instance_and_both_scheduler_paths(self):
        from core import adapter_loader

        adapter_id, task_id = "review-local-adapter", "demo-task"
        source = Path(self.tmp.name) / "fixture"
        source.mkdir()
        (source / "manifest.yaml").write_text(
            "id: review-local-adapter\nname: Review fixture\nversion: 1.0.0\nentry_url: https://example.test/\n"
            "tasks:\n  - id: demo-task\n    name: Demo task\n    script: demo.js\n    trigger:\n      type: manual\n",
            encoding="utf-8",
        )
        (source / "demo.js").write_text("{}", encoding="utf-8")
        with (patch.multiple(adapter_loader, _adapters={}, _adapter_dirs={}, _enabled={}, _install_meta={}),
              patch.object(api_server.sched_module, "register_adapter"),
              patch.object(api_server.sched_module, "unregister_adapter"),
              patch.object(api_server, "_run_task_background", new_callable=AsyncMock) as run):
            adapter_loader.install_from_dir(str(source))
            instance = data_sink.create_task_instance(adapter_id, task_id, "Test instance", {})
            schedule = data_sink.create_task_schedule(adapter_id, task_id, "Test schedule", "daily", "10:00")
            api_server.enable_adapter(adapter_id, api_server.EnableRequest(enabled=False))
            adapter_loader._adapters.clear()
            adapter_loader._adapter_dirs.clear()
            adapter_loader._enabled.clear()
            adapter_loader._install_meta.clear()
            adapter_loader.scan_all()
            adapter_loader.install_from_dir(str(source))
            self.assertFalse(adapter_loader.is_enabled(adapter_id))

            for start in (
                lambda: api_server.run_task(adapter_id, task_id),
                lambda: api_server.run_task_instance(instance["instance_uid"]),
                lambda: api_server.run_task_schedule_now_endpoint(schedule["schedule_uid"]),
            ):
                with self.assertRaises(api_server.HTTPException) as denied:
                    await start()
                self.assertEqual(denied.exception.status_code, 409)
            await api_server._run_scheduled_task(adapter_id, task_id)
            await api_server._run_task_schedule(schedule["schedule_uid"])
            self.assertEqual(data_sink.get_task_instance(instance["instance_uid"])["status"], "draft")
            run.assert_not_awaited()

            api_server.enable_adapter(adapter_id, api_server.EnableRequest(enabled=True))
            self.assertTrue((await api_server.run_task(adapter_id, task_id))["ok"])
            await asyncio.sleep(0)
            run.assert_awaited_once()

    async def test_run_instance_injects_instance_uid(self):
        created = api_server.create_task_instance_endpoint(api_server.TaskInstanceCreateRequest(
            adapter_id="tmall-ops-assistant",
            task_id="tmall_ai_image_test_chain",
            title="AI测图任务",
            params={"execute_mode": "approval_then_create"},
        ))

        fake_adapter = type("FakeAdapter", (), {
            "tasks": [type("FakeTask", (), {"id": "tmall_ai_image_test_chain"})()],
        })()

        with patch("core.api_server.adapter_loader.scan_all"):
            with patch("core.api_server.adapter_loader.get_adapter", return_value=fake_adapter):
                with patch("core.api_server._run_task_background", new_callable=AsyncMock) as bg:
                    result = await api_server.run_task_instance(
                        created["instance_uid"],
                        api_server.RunTaskRequest(
                            params={"mode": "current"},
                            current_tab_id="tab-123",
                        ),
                    )
                    await asyncio.sleep(0)

        self.assertTrue(result["ok"])
        args = bg.call_args.args
        self.assertEqual(args[0], "tmall-ops-assistant")
        self.assertEqual(args[1], "tmall_ai_image_test_chain")
        self.assertEqual(args[2]["__task_instance_uid"], created["instance_uid"])
        self.assertEqual(args[2]["mode"], "current")
        self.assertEqual(args[3]["current_tab_id"], "tab-123")

    async def test_run_instance_conflict_does_not_mark_instance_failed(self):
        created = api_server.create_task_instance_endpoint(api_server.TaskInstanceCreateRequest(
            adapter_id="tmall-ops-assistant",
            task_id="tmall_ai_image_test_chain",
            title="AI测图任务",
            params={"execute_mode": "approval_then_create"},
        ))

        with patch(
            "core.api_server._start_task_run",
            new=AsyncMock(side_effect=api_server.HTTPException(409, "任务正在运行中")),
        ):
            with self.assertRaises(api_server.HTTPException):
                await api_server.run_task_instance(created["instance_uid"])

        detail = api_server.get_task_instance_endpoint(created["instance_uid"])
        self.assertEqual(detail["status"], "draft")
        self.assertIn("任务正在运行中", detail["summary"]["error"])

    async def test_two_instances_of_same_task_cannot_run_concurrently(self):
        first = api_server.create_task_instance_endpoint(api_server.TaskInstanceCreateRequest(
            adapter_id="tmall-ops-assistant",
            task_id="tmall_ai_image_test_chain",
            title="AI测图任务 1",
            params={},
        ))
        second = api_server.create_task_instance_endpoint(api_server.TaskInstanceCreateRequest(
            adapter_id="tmall-ops-assistant",
            task_id="tmall_ai_image_test_chain",
            title="AI测图任务 2",
            params={},
        ))
        fake_adapter = type("FakeAdapter", (), {
            "tasks": [type("FakeTask", (), {"id": "tmall_ai_image_test_chain"})()],
        })()
        release = asyncio.Event()

        async def hold_background_run(*_args, **_kwargs):
            await release.wait()

        try:
            with patch("core.api_server.adapter_loader.scan_all"):
                with patch("core.api_server.adapter_loader.get_adapter", return_value=fake_adapter):
                    with patch("core.api_server._run_task_background", side_effect=hold_background_run):
                        first_result = await api_server.run_task_instance(first["instance_uid"])
                        self.assertTrue(first_result["ok"])

                        with self.assertRaises(api_server.HTTPException) as raised:
                            await api_server.run_task_instance(second["instance_uid"])

            self.assertEqual(raised.exception.status_code, 409)
            second_detail = api_server.get_task_instance_endpoint(second["instance_uid"])
            self.assertEqual(second_detail["status"], "draft")
            self.assertIn("任务正在运行中", second_detail["summary"]["error"])
        finally:
            release.set()
            await asyncio.sleep(0)
            for control in list(api_server._run_controls.values()):
                task = control.get("task") if isinstance(control, dict) else None
                if task and not task.done():
                    task.cancel()
            api_server._run_controls.clear()
            api_server._run_status.clear()
            api_server._run_logs.clear()

    async def test_restart_resumes_only_unstarted_requests_with_original_ids_and_order(self):
        adapter, task = api_server.BALA_AI_VIDEO_ADAPTER_ID, api_server.BALA_QN_VIDEO_TASK_ID
        jid = api_server._task_jid(adapter, task)
        instances = [data_sink.create_task_instance(adapter, task, name)["instance_uid"] for name in ("A", "B", "C")]
        receipts = [api_server._enqueue_task_run(adapter, task, {"__task_instance_uid": uid}, {"current_tab_id": uid})
                    for uid in instances]
        started = data_sink.begin_run(adapter, task, queued_request_id=receipts[0]["queued_request_id"])

        data_sink.init_db()
        data_sink.stop_orphaned_active_runs()
        data_sink.recover_queued_instances(adapter, (task, api_server.BALA_AI_FACE_BACKGROUND_TASK_ID))
        self.assertEqual(data_sink.get_task_instance(instances[0])["status"], "stopped")
        self.assertEqual(data_sink.get_task_instance_detail(instances[0])["runs"][0]["queued_request_id"],
                         receipts[0]["queued_request_id"])
        for position, uid in enumerate(instances[1:], 1):
            status = api_server.task_instance_run_status(uid)
            self.assertEqual(data_sink.get_task_instance(uid)["status"], "queued")
            self.assertEqual((status["queue"][0]["position"], status["queue"][0]["request_id"]),
                             (position, receipts[position]["queued_request_id"]))

        processed = []
        finished = asyncio.Event()
        async def execute(_adapter, _task, params, options, run_control):
            processed.append((params["__task_queue_request_id"], options["current_tab_id"]))
            data_sink.finish_run(run_control["queued_run_id"], 1, [])
            if len(processed) == 2:
                finished.set()

        with patch.object(api_server, "_execute_task", side_effect=execute):
            for group in data_sink.queued_task_groups():
                self.assertTrue(api_server._start_next_queued_task(api_server._task_jid(*group)))
            await asyncio.wait_for(finished.wait(), timeout=2)
        self.assertEqual(processed, [(receipt["queued_request_id"], uid)
                                     for receipt, uid in zip(receipts[1:], instances[1:])])
        self.assertFalse(api_server._start_next_queued_task(jid))
        self.assertEqual(data_sink.get_task_instance(instances[0])["last_run_id"], started)

    def test_legacy_queued_instance_with_a_previous_receipt_is_stopped_for_reconciliation(self):
        adapter, task = api_server.BALA_AI_VIDEO_ADAPTER_ID, api_server.BALA_QN_VIDEO_TASK_ID
        uid = data_sink.create_task_instance(adapter, task, "历史实例")["instance_uid"]
        old = data_sink.begin_run(adapter, task)
        data_sink.link_task_instance_run(uid, old)
        data_sink.finish_run(old, 8, [])
        data_sink.update_task_instance(uid, status="running")
        data_sink.recover_queued_instances(adapter, (task, api_server.BALA_AI_FACE_BACKGROUND_TASK_ID))
        detail = data_sink.get_task_instance_detail(uid)
        self.assertEqual((detail["status"], detail["last_run_id"], detail["runs"][0]["status"]), ("stopped", old, "done"))
        self.assertIn("核对原任务", detail["summary"]["interruption_reason"])

    def test_queued_status_ignores_old_completion_and_reads_the_exact_persisted_run(self):
        adapter, task = api_server.BALA_AI_VIDEO_ADAPTER_ID, api_server.BALA_AI_FACE_BACKGROUND_TASK_ID
        uid = data_sink.create_task_instance(adapter, task, "复用实例")["instance_uid"]
        previous = data_sink.begin_run(adapter, task)
        data_sink.link_task_instance_run(uid, previous)
        data_sink.finish_run(previous, 12, [])
        jid = api_server._instance_jid(uid)
        api_server._run_status[jid] = {"status": "done", "run_id": previous, "records": 12}
        params = {"__task_instance_uid": uid}
        receipt = api_server._enqueue_task_run(adapter, task, params, {})
        request_id = receipt["queued_request_id"]

        queued = api_server.task_instance_run_status(uid, request_id)
        self.assertIsNone(queued["live"])
        self.assertIsNone(queued["last_run"])
        self.assertEqual(queued["queue"][0]["request_id"], request_id)

        started = data_sink.begin_run(adapter, task, queued_request_id=request_id)
        self.assertEqual(api_server.task_instance_run_status(uid, request_id)["last_run"]["id"], started)
        self.assertEqual(api_server.task_instance_run_status(uid, request_id)["last_run"]["status"], "running")
        data_sink.finish_run(started, 3, [])
        next_receipt = api_server._enqueue_task_run(adapter, task, params, {})
        next_id = data_sink.begin_run(adapter, task, queued_request_id=next_receipt["queued_request_id"])
        api_server._run_status[jid] = {"status": "running", "run_id": next_id,
                                       "queued_request_id": next_receipt["queued_request_id"]}

        finished = api_server.task_instance_run_status(uid, request_id)
        self.assertIsNone(finished["live"])
        self.assertEqual((finished["last_run"]["id"], finished["last_run"]["records_count"]), (started, 3))
        other = data_sink.create_task_instance(adapter, task, "其他实例")["instance_uid"]
        self.assertIsNone(api_server.task_instance_run_status(other, request_id)["last_run"])

    async def test_bala_qn_video_task_queues_while_previous_run_is_active(self):
        fake_adapter = type("FakeAdapter", (), {
            "tasks": [type("FakeTask", (), {"id": api_server.BALA_QN_VIDEO_TASK_ID})()],
        })()
        first_can_finish = asyncio.Event()
        second_started = asyncio.Event()
        seen_params = []

        async def fake_execute(_adapter_id, _task_id, params, *_args, **_kwargs):
            seen_params.append(dict(params or {}))
            if len(seen_params) == 1:
                await first_can_finish.wait()
            else:
                second_started.set()

        with patch("core.api_server.adapter_loader.scan_all"):
            with patch("core.api_server.adapter_loader.get_adapter", return_value=fake_adapter):
                with patch("core.api_server._execute_task", side_effect=fake_execute):
                    first = await api_server._start_task_run(
                        api_server.BALA_AI_VIDEO_ADAPTER_ID,
                        api_server.BALA_QN_VIDEO_TASK_ID,
                        {"style_code": "208326100001"},
                        {},
                    )
                    self.assertTrue(first["ok"])
                    await asyncio.sleep(0)

                    queued = await api_server._start_task_run(
                        api_server.BALA_AI_VIDEO_ADAPTER_ID,
                        api_server.BALA_QN_VIDEO_TASK_ID,
                        {"style_code": "208326100002"},
                        {},
                    )
                    self.assertTrue(queued["ok"])
                    self.assertTrue(queued["queued"])
                    self.assertEqual(queued["status"], "queued")
                    self.assertEqual(queued["queue_position"], 1)
                    self.assertEqual(len(api_server._task_queue_snapshot(api_server._task_jid(
                        api_server.BALA_AI_VIDEO_ADAPTER_ID,
                        api_server.BALA_QN_VIDEO_TASK_ID,
                    ))), 1)

                    first_can_finish.set()
                    await asyncio.wait_for(second_started.wait(), timeout=1)
                    await asyncio.sleep(0)

        self.assertEqual([item.get("style_code") for item in seen_params], [
            "208326100001",
            "208326100002",
        ])
        self.assertEqual(seen_params[1].get("__task_queue_request_id"), queued["queued_request_id"])
        self.assertEqual(api_server.task_status(
            api_server.BALA_AI_VIDEO_ADAPTER_ID,
            api_server.BALA_QN_VIDEO_TASK_ID,
        )["queue"], [])

    async def test_bala_ai_image_task_queues_while_previous_run_is_active(self):
        fake_adapter = type("FakeAdapter", (), {
            "tasks": [type("FakeTask", (), {"id": api_server.BALA_AI_FACE_BACKGROUND_TASK_ID})()],
        })()
        first_can_finish = asyncio.Event()
        second_started = asyncio.Event()
        seen_params = []

        async def fake_execute(_adapter_id, _task_id, params, *_args, **_kwargs):
            seen_params.append(dict(params or {}))
            if len(seen_params) == 1:
                await first_can_finish.wait()
            else:
                second_started.set()

        with patch("core.api_server.adapter_loader.scan_all"):
            with patch("core.api_server.adapter_loader.get_adapter", return_value=fake_adapter):
                with patch("core.api_server._execute_task", side_effect=fake_execute):
                    first = await api_server._start_task_run(
                        api_server.BALA_AI_VIDEO_ADAPTER_ID,
                        api_server.BALA_AI_FACE_BACKGROUND_TASK_ID,
                        {"source_limit": 1},
                        {},
                    )
                    self.assertTrue(first["ok"])
                    await asyncio.sleep(0)

                    queued = await api_server._start_task_run(
                        api_server.BALA_AI_VIDEO_ADAPTER_ID,
                        api_server.BALA_AI_FACE_BACKGROUND_TASK_ID,
                        {"source_limit": 1, "style_code": "208326100002"},
                        {},
                    )
                    self.assertTrue(queued["ok"])
                    self.assertTrue(queued["queued"])
                    self.assertEqual(queued["status"], "queued")
                    self.assertEqual(queued["queue_position"], 1)

                    first_can_finish.set()
                    await asyncio.wait_for(second_started.wait(), timeout=1)
                    await asyncio.sleep(0)

        self.assertEqual([item.get("style_code") for item in seen_params], [
            None,
            "208326100002",
        ])
        self.assertEqual(seen_params[1].get("__task_queue_request_id"), queued["queued_request_id"])
        self.assertEqual(api_server.task_status(
            api_server.BALA_AI_VIDEO_ADAPTER_ID,
            api_server.BALA_AI_FACE_BACKGROUND_TASK_ID,
        )["queue"], [])

    async def test_active_tasks_deduplicates_task_and_instance_control_aliases(self):
        task = asyncio.create_task(asyncio.sleep(60))
        control = {"task": task}
        task_jid = api_server._task_jid("tmall-ops-assistant", "tmall_ai_image_test_chain")
        instance_jid = api_server._instance_jid("instance-1")
        live = {
            "status": "running",
            "adapter_id": "tmall-ops-assistant",
            "task_id": "tmall_ai_image_test_chain",
            "instance_uid": "instance-1",
            "run_id": 123,
            "records": 0,
        }
        try:
            api_server._run_controls[task_jid] = control
            api_server._run_controls[instance_jid] = control
            api_server._run_status[task_jid] = dict(live)
            api_server._run_status[instance_jid] = dict(live)

            active = api_server.active_tasks()

            self.assertTrue(active["active"])
            self.assertEqual(len(active["tasks"]), 1)
            self.assertEqual(active["tasks"][0]["jid"], task_jid)
            self.assertEqual(active["tasks"][0]["instance_uid"], "instance-1")
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            api_server._run_controls.clear()
            api_server._run_status.clear()
            api_server._run_logs.clear()


if __name__ == "__main__":
    unittest.main()
