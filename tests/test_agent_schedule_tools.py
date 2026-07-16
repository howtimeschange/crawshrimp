import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core import runtime_paths
from core.agent.schedule_tools import AgentScheduleTools


class AgentScheduleToolsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        patcher = patch("core.runtime_paths.data_root", return_value=root)
        patcher.start()
        self.addCleanup(patcher.stop)
        data_sink.init_db()

    def test_create_and_list_schedule_uses_existing_data_sink(self):
        tools = AgentScheduleTools()
        created = tools.create(
            adapter_id="semir-cloud-drive",
            task_id="batch_image_download",
            title="每日森马云盘导出",
            frequency="daily",
            time_of_day="09:30",
            params={"output_dir": "/Users/example/private/export", "style_code": "208326102205"},
            notify_channel="none",
        )
        listed = tools.list(adapter_id="semir-cloud-drive")

        self.assertEqual(created["registered"], 0)
        self.assertEqual(listed["schedules"][0]["schedule_uid"], created["schedule"]["schedule_uid"])
        self.assertIn("[workspace]", str(listed))
        self.assertNotIn("/Users/example/private/export", str(listed))

    def test_create_schedule_validates_time_frequency_and_weekday(self):
        tools = AgentScheduleTools()

        with self.assertRaisesRegex(ValueError, "frequency"):
            tools.create(
                adapter_id="semir-cloud-drive",
                task_id="batch_image_download",
                title="bad frequency",
                frequency="hourly",
                time_of_day="09:30",
            )
        with self.assertRaisesRegex(ValueError, "time_of_day"):
            tools.create(
                adapter_id="semir-cloud-drive",
                task_id="batch_image_download",
                title="bad time",
                frequency="daily",
                time_of_day="25:30",
            )
        with self.assertRaisesRegex(ValueError, "weekday"):
            tools.create(
                adapter_id="semir-cloud-drive",
                task_id="batch_image_download",
                title="bad weekday",
                frequency="weekly",
                time_of_day="09:30",
                weekday=0,
            )
        with self.assertRaisesRegex(ValueError, "adapter_id"):
            tools.create(
                adapter_id="",
                task_id="batch_image_download",
                title="missing adapter",
                frequency="daily",
                time_of_day="09:30",
            )
        with self.assertRaisesRegex(ValueError, "task_id"):
            tools.create(
                adapter_id="semir-cloud-drive",
                task_id="",
                title="missing task",
                frequency="daily",
                time_of_day="09:30",
            )

    def test_review_reports_never_run_completed_and_stale(self):
        tools = AgentScheduleTools()
        created = tools.create(
            adapter_id="semir-cloud-drive",
            task_id="batch_image_download",
            title="每日森马云盘导出",
            frequency="daily",
            time_of_day="09:30",
        )
        uid = created["schedule"]["schedule_uid"]
        never = tools.review(uid)

        run_id = data_sink.begin_run("semir-cloud-drive", "batch_image_download", status="running")
        old = (datetime.now() - timedelta(seconds=3600)).isoformat()
        with data_sink._get_conn() as conn:
            conn.execute("UPDATE task_runs SET last_seen_at=?, phase=? WHERE id=?", (old, "downloading", run_id))
            conn.commit()
        data_sink.record_task_schedule_run(uid, run_id=run_id, status="running")
        stale = tools.review(uid, stale_after_seconds=60)

        data_sink.finish_run(run_id, records_count=3, output_files=["/Users/example/private/out.xlsx"])
        completed = tools.review(uid, stale_after_seconds=60)

        self.assertEqual(never["health"], "never_run")
        self.assertEqual(stale["health"], "stale")
        self.assertEqual(completed["health"], "completed")
        self.assertNotIn("/Users/example/private/out.xlsx", str(completed))

    async def test_run_now_uses_optional_callback(self):
        calls = []

        async def run_schedule(uid):
            calls.append(uid)
            return {"ok": True, "path": "/Users/example/private/out.xlsx"}

        tools = AgentScheduleTools(schedule_run_callback=run_schedule)
        created = tools.create(
            adapter_id="semir-cloud-drive",
            task_id="batch_image_download",
            title="立即运行",
            frequency="daily",
            time_of_day="09:30",
        )
        result = await tools.run_now(created["schedule"]["schedule_uid"])

        self.assertEqual(calls, [created["schedule"]["schedule_uid"]])
        self.assertEqual(result["status"], "submitted")
        self.assertNotIn("/Users/example/private/out.xlsx", str(result))

    async def test_run_now_does_not_hold_data_root_patch_while_callback_awaits(self):
        outer = Path(self.tmp.name)
        isolated_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(isolated_tmp.cleanup)
        isolated_root = Path(isolated_tmp.name)
        observations = []

        async def run_schedule(uid):
            observations.append((uid, runtime_paths.data_root().resolve()))
            import asyncio
            await asyncio.sleep(0)
            observations.append((uid, runtime_paths.data_root().resolve()))
            return {"ok": True}

        tools = AgentScheduleTools(schedule_run_callback=run_schedule, data_root=isolated_root)
        created = tools.create(
            adapter_id="semir-cloud-drive",
            task_id="batch_image_download",
            title="隔离运行",
            frequency="daily",
            time_of_day="09:30",
        )
        result = await tools.run_now(created["schedule"]["schedule_uid"])

        self.assertEqual(result["status"], "submitted")
        self.assertEqual(
            observations,
            [
                (created["schedule"]["schedule_uid"], outer.resolve()),
                (created["schedule"]["schedule_uid"], outer.resolve()),
            ],
        )


if __name__ == "__main__":
    unittest.main()
