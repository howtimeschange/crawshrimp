import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import data_sink
from core.browser_workspace.models import ManagedRuntimeIdentity
from core.browser_workspace.service import BindingAllocationError, BrowserRuntimeService
from core.browser_workspace.store import BrowserBindingStore


class BrowserRunBindingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)
        self.runtime_patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        self.runtime_patcher.start()
        data_sink.init_db()
        self.store = BrowserBindingStore()
        self.service = BrowserRuntimeService(self.store, process_verifier=lambda identity: None)
        self.service.ensure_runtime(self.identity())

    def tearDown(self):
        self.runtime_patcher.stop()
        self.tmp.cleanup()

    def identity(self):
        return ManagedRuntimeIdentity(
            runtime_id="managed-chrome-9222",
            profile_id="default",
            runtime_generation="g1",
            pid=4321,
            profile_path=str(self.profile),
            port=9222,
            cdp_base_url="http://127.0.0.1:9222",
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
            managed=True,
        )

    async def test_allocate_for_run_returns_bound_binding_without_latest_run_polling(self):
        run_id = data_sink.begin_run("temu", "goods_data", run_uid="run_test", status="allocating")

        binding = await self.service.allocate_for_run(
            run_uid="run_test",
            run_id=run_id,
            adapter_id="temu",
            task_id="goods_data",
            entry_url="https://agentseller.temu.com/newon/goods-data",
            site_scope="temu-seller",
            create_target=AsyncMock(return_value={"id": "target-owned", "url": "https://agentseller.temu.com/newon/goods-data", "title": "Goods"}),
        )

        self.assertRegex(binding.binding_id, r"^bb_")
        self.assertEqual(self.store.get_binding(binding.binding_id)["state"], "bound")
        run = data_sink.get_run(run_id)
        self.assertEqual(run["run_uid"], "run_test")
        self.assertEqual(run["browser_binding_id"], binding.binding_id)

    async def test_same_url_distinct_targets_receive_distinct_bindings(self):
        url = "https://agentseller.temu.com/newon/goods-data"
        first_run_id = data_sink.begin_run("temu", "goods_data", run_uid="run_first", status="allocating")
        second_run_id = data_sink.begin_run("temu", "activity_data", run_uid="run_second", status="allocating")

        first = await self.service.allocate_for_run(
            run_uid="run_first",
            run_id=first_run_id,
            adapter_id="temu",
            task_id="goods_data",
            entry_url=url,
            site_scope="temu-seller",
            create_target=AsyncMock(return_value={"id": "target-first", "url": url, "title": "Temu"}),
        )
        second = await self.service.allocate_for_run(
            run_uid="run_second",
            run_id=second_run_id,
            adapter_id="temu",
            task_id="activity_data",
            entry_url=url,
            site_scope="temu-seller",
            create_target=AsyncMock(return_value={"id": "target-second", "url": url, "title": "Temu"}),
        )

        self.assertNotEqual(first.binding_id, second.binding_id)
        self.assertEqual(first.url, second.url)
        self.assertNotEqual(first.target_id, second.target_id)

    async def test_binding_failure_compensates_only_owned_target_binding_and_run(self):
        run_id = data_sink.begin_run("temu", "goods_data", run_uid="run_owned", status="allocating")
        other = self.service.allocate_binding_request(
            run_uid="run_other",
            target_id="target-other",
            adapter_id="temu",
            task_id="goods_data",
            site_scope="temu-seller",
            owner="run_other",
        )
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        async def create_target(_url):
            return {"id": "target-owned", "url": "https://agentseller.temu.com/newon/goods-data", "title": "Owned"}

        with patch.object(self.store, "insert_binding", side_effect=RuntimeError("insert failed")):
            with self.assertRaises(BindingAllocationError):
                await self.service.allocate_for_run(
                    run_uid="run_owned",
                    run_id=run_id,
                    adapter_id="temu",
                    task_id="goods_data",
                    entry_url="https://agentseller.temu.com/newon/goods-data",
                    site_scope="temu-seller",
                    create_target=create_target,
                    close_target=close_target,
                )

        self.assertEqual(closed_targets, ["target-owned"])
        self.assertEqual(self.service.get(other.binding_id).state, "bound")
        self.assertEqual(data_sink.get_run(run_id)["status"], "error")

    async def test_mark_dispatched_failure_releases_inserted_binding_and_closes_owned_target(self):
        run_id = data_sink.begin_run("temu", "goods_data", run_uid="run_dispatch_fail", status="allocating")
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        with patch("core.browser_workspace.service.data_sink.mark_run_dispatched", side_effect=RuntimeError("dispatch persist failed")):
            with self.assertRaises(BindingAllocationError):
                await self.service.allocate_for_run(
                    run_uid="run_dispatch_fail",
                    run_id=run_id,
                    adapter_id="temu",
                    task_id="goods_data",
                    entry_url="https://agentseller.temu.com/newon/goods-data",
                    site_scope="temu-seller",
                    create_target=AsyncMock(return_value={"id": "target-dispatch-fail", "url": "https://agentseller.temu.com/newon/goods-data"}),
                    close_target=close_target,
                )

        self.assertEqual(closed_targets, ["target-dispatch-fail"])
        self.assertIsNone(self.store.active_main_for_run("run_dispatch_fail"))
        self.assertEqual(data_sink.get_run(run_id)["status"], "error")

    async def test_start_task_run_returns_run_and_binding_after_bound(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask()]

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        created_background = []

        async def fake_background(*args, **kwargs):
            created_background.append((args, kwargs))

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock(side_effect=fake_background)), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-api", "url": "https://agentseller.temu.com/newon/goods-data", "title": "Goods"})):
                result = await api_server._start_task_run("temu", "goods_data", {"mode": "new"}, {})
                await asyncio.sleep(0)

            self.assertTrue(result["ok"])
            self.assertRegex(result["run_uid"], r"^run_")
            self.assertIsInstance(result["run_id"], int)
            self.assertRegex(result["browser_binding_id"], r"^bb_")
            self.assertEqual(self.store.get_binding(result["browser_binding_id"])["state"], "bound")
            self.assertEqual(data_sink.get_run(result["run_id"])["browser_binding_id"], result["browser_binding_id"])
            args = created_background[0][0]
            self.assertEqual(args[6], result["run_id"])
            self.assertEqual(args[7], result["run_uid"])
            self.assertEqual(args[8], result["browser_binding_id"])
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_start_task_run_cancel_during_concurrency_acquire_compensates_pre_dispatch_saga(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask()]

        class BlockingConcurrency:
            def __init__(self):
                self.entered = asyncio.Event()
                self.binding = None

            async def acquire(self, binding, _policy):
                self.binding = binding
                self.entered.set()
                await asyncio.Event().wait()

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        blocking_concurrency = BlockingConcurrency()
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = blocking_concurrency
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background, \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-cancel", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target):
                task = asyncio.create_task(api_server._start_task_run("temu", "goods_data", {"mode": "new"}, {}))
                await asyncio.wait_for(blocking_concurrency.entered.wait(), timeout=1)
                run_uid = blocking_concurrency.binding.run_uid
                run_id = data_sink.get_latest_run("temu", "goods_data")["id"]

                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

            self.assertEqual(closed_targets, ["target-cancel"])
            self.assertIsNone(self.store.active_main_for_run(run_uid))
            self.assertEqual(data_sink.get_run(run_id)["status"], "error")
            self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
            background.assert_not_called()
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_cleanup_helper_finishes_all_resources_before_reraising_cancel(self):
        from core import api_server

        calls = []
        release_started = asyncio.Event()
        release_can_finish = asyncio.Event()

        class SlowLease:
            async def release(self):
                calls.append("lease")
                release_started.set()
                await release_can_finish.wait()

        class FakeWorkspace:
            def release_binding(self, binding_id, owner):
                calls.append(f"binding:{binding_id}:{owner}")

        original_workspace = api_server.browser_workspace
        original_guard = api_server.runtime_install_guard
        try:
            api_server.browser_workspace = FakeWorkspace()
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            token = api_server.runtime_install_guard.begin_operation("task", "run_cleanup", "run_cleanup")
            cleanup_task = asyncio.create_task(api_server._cleanup_browser_run_resources(
                concurrency_lease=SlowLease(),
                binding_id="bb_cleanup",
                run_uid="run_cleanup",
                runtime_operation_token=token,
            ))
            await asyncio.wait_for(release_started.wait(), timeout=1)
            cleanup_task.cancel()
            release_can_finish.set()

            with self.assertRaises(asyncio.CancelledError):
                await cleanup_task

            self.assertEqual(calls, ["lease", "binding:bb_cleanup:run_cleanup"])
            self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
        finally:
            api_server.browser_workspace = original_workspace
            api_server.runtime_install_guard = original_guard


if __name__ == "__main__":
    unittest.main()
