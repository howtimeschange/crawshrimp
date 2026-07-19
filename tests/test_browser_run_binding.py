import asyncio
import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import data_sink
from core.agent.capabilities.scripts import task_execution_fingerprint
from core.agent.capabilities import scripts as scripts_module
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

    async def test_terminal_cleanup_releases_binding_and_closes_only_owned_child_targets(self):
        from core import api_server

        owned = self.service.allocate_binding_request(
            run_uid="run_owned_cleanup",
            target_id="target-owned-cleanup",
            adapter_id="temu",
            task_id="goods_data",
            site_scope="temu-seller",
            owner="run_owned_cleanup",
        )
        other = self.service.allocate_binding_request(
            run_uid="run_other_cleanup",
            target_id="target-other-cleanup",
            adapter_id="temu",
            task_id="goods_data",
            site_scope="temu-seller",
            owner="run_other_cleanup",
        )
        self.store.register_child_target(owned.binding_id, "popup-owned-cleanup", "popup")
        self.store.register_child_target(other.binding_id, "popup-other-cleanup", "popup")
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        original_workspace = api_server.browser_workspace
        try:
            api_server.browser_workspace = self.service
            with patch("core.api_server._close_browser_workspace_target", new=close_target):
                await api_server._cleanup_browser_run_resources(
                    binding_id=owned.binding_id,
                    run_uid="run_owned_cleanup",
                )
        finally:
            api_server.browser_workspace = original_workspace

        self.assertEqual(closed_targets, ["popup-owned-cleanup"])
        self.assertEqual(self.store.get_binding(owned.binding_id)["state"], "released")
        self.assertEqual(self.store.get_binding(other.binding_id)["state"], "bound")
        self.assertEqual(self.store.list_children(other.binding_id)[0]["target_id"], "popup-other-cleanup")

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

    async def test_prepare_task_run_allocates_browser_binding_without_dispatch_side_effects(self):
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

        class TrackingConcurrency:
            def __init__(self):
                self.calls = 0

            async def acquire(self, *_args):
                self.calls += 1

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        tracking_concurrency = TrackingConcurrency()

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = tracking_concurrency
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background, \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-prepare", "url": "https://agentseller.temu.com/newon/goods-data"})):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {"mode": "new"}, {})

            self.assertEqual(prepared.state, "prepared")
            self.assertRegex(prepared.run_uid, r"^run_")
            self.assertRegex(prepared.binding_id, r"^bb_")
            self.assertEqual(self.store.get_binding(prepared.binding_id)["state"], "bound")
            self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "awaiting_approval")
            self.assertEqual(tracking_concurrency.calls, 0)
            self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
            self.assertEqual(api_server._run_controls, {})
            background.assert_not_called()
        finally:
            with contextlib.suppress(Exception):
                await api_server._cancel_prepared_task_run(prepared)
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_prepare_temu_binding_opens_agentseller_shell_before_protected_deep_link(self):
        from core import api_server

        class FakeTask:
            id = "goods_traffic_list"
            entry_url = "https://agentseller.temu.com/main/flux-analysis-full"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            entry_url = "https://agentseller.temu.com"

        run_uid = "run_prepare_temu_shell"
        run_id = data_sink.begin_run("temu", FakeTask.id, run_uid=run_uid, status="allocating")
        create_target = AsyncMock(return_value={
            "id": "target-prepare-shell",
            "url": "https://agentseller.temu.com/",
            "title": "TEMU Agent Center",
        })
        original_workspace = api_server.browser_workspace
        try:
            api_server.browser_workspace = self.service
            with patch("core.api_server._create_browser_workspace_target", new=create_target):
                binding = await api_server._allocate_prepared_browser_binding(
                    adapter_id="temu",
                    task_id=FakeTask.id,
                    task=FakeTask(),
                    adapter=FakeAdapter(),
                    run_params={},
                    run_uid=run_uid,
                    run_id=run_id,
                    policy=api_server._task_browser_concurrency_policy(FakeTask(), "temu-seller"),
                )

            create_target.assert_awaited_once_with("https://agentseller.temu.com/")
            self.assertEqual(binding.url, "https://agentseller.temu.com/")
        finally:
            api_server.browser_workspace = original_workspace

    async def test_prepare_task_run_rejects_risk_only_fingerprint_change_before_side_effects(self):
        from core import api_server

        class OriginalTask:
            id = "goods_data"
            script = "goods.js"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {
                "mode": "read_safe",
                "site_scope": "temu-seller",
                "requires_foreground": False,
            }
            params = []
            output = []
            risk = {"effect_level": "irreversible", "egress_level": "business_detail"}

        class ChangedTask(OriginalTask):
            risk = {"effect_level": "local_read", "egress_level": "none"}

        class OriginalAdapter:
            id = "temu"
            version = "1.0.0"
            entry_url = "https://agentseller.temu.com"
            tasks = [OriginalTask()]

        class ChangedAdapter(OriginalAdapter):
            tasks = [ChangedTask()]

        original_snapshot = scripts_module.build_task_execution_snapshot(
            OriginalAdapter(),
            OriginalAdapter.tasks[0],
            executable_files={"goods.js": b"window.__risk = 'original';"},
        )
        changed_snapshot = scripts_module.build_task_execution_snapshot(
            ChangedAdapter(),
            ChangedAdapter.tasks[0],
            executable_files={"goods.js": b"window.__risk = 'original';"},
        )
        expected = original_snapshot.fingerprint
        create_target = AsyncMock()
        with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                patch("core.api_server.adapter_loader.get_adapter", return_value=ChangedAdapter()), \
                patch("core.api_server.capture_installed_task_execution_snapshot", return_value=changed_snapshot), \
                patch("core.api_server.data_sink.begin_run") as begin_run, \
                patch("core.api_server._create_browser_workspace_target", new=create_target):
            with self.assertRaisesRegex(
                api_server.CapabilityBindingError,
                "task execution definition changed before prepare",
            ):
                await api_server._prepare_task_run(
                    "temu",
                    "goods_data",
                    {"mode": "new"},
                    {},
                    expected_task_execution_fingerprint=expected,
                )

        begin_run.assert_not_called()
        create_target.assert_not_awaited()

    async def test_dispatch_fails_closed_for_post_prepare_risk_or_script_byte_change(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            name = "商品数据"
            script = "goods.js"
            param_probe_script = "probe.js"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}
            params = []
            output = []
            risk = {"effect_level": "remote_mutate", "egress_level": "business_detail"}
            skip_auth = False
            tab_match_prefixes = []

        class FakeAdapter:
            id = "temu"
            name = "Temu"
            version = "1.0.0"
            entry_url = "https://agentseller.temu.com"
            auth = None
            tab_match_prefixes = []
            tasks = [FakeTask()]

        class FakeSnapshot:
            def __init__(self, fingerprint):
                self.fingerprint = fingerprint

            def materialize_adapter(self):
                return FakeAdapter()

            def executable_bytes(self, relative_path):
                return b"window.__approvedVersion = 'a';"

        expected = task_execution_fingerprint(FakeAdapter(), FakeAdapter.tasks[0])
        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)

        try:
            for mutation in ("risk", "script-bytes"):
                with self.subTest(mutation=mutation):
                    api_server.browser_workspace = self.service
                    api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
                    api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
                    api_server._run_controls.clear()
                    bridge = api_server.AgentRuntimeBridge()
                    background = AsyncMock()
                    capture = AsyncMock(return_value={
                        "artifact_hash": f"sha256:evidence-{mutation}",
                        "artifact_url": f"/agent/approval-evidence/{mutation}.png",
                        "url": FakeTask.entry_url,
                        "runtime_generation": self.identity().runtime_generation,
                        "target_generation": 1,
                    })
                    with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                            patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                            patch(
                                "core.api_server.capture_installed_task_execution_snapshot",
                                side_effect=[FakeSnapshot(expected), FakeSnapshot(f"changed-{mutation}")],
                                create=True,
                            ), \
                            patch("core.api_server._run_task_background", new=background), \
                            patch.object(self.service, "capture_approval_evidence", new=capture), \
                            patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": f"target-{mutation}", "url": FakeTask.entry_url})):
                        prepared = await bridge.prepare_run(
                            "temu",
                            "goods_data",
                            {"mode": "new", "__task_instance_uid": f"snapshot-{mutation}"},
                            expected_task_execution_fingerprint=expected,
                        )
                        await bridge.capture_approval_evidence(prepared["prepared_id"])
                        dispatch_error = None
                        try:
                            await bridge.dispatch_prepared_run(prepared["prepared_id"])
                        except api_server.CapabilityBindingError as exc:
                            dispatch_error = exc
                        if dispatch_error is None:
                            await self.service.release_binding_resources(
                                prepared["browser_binding_id"],
                                prepared["run_uid"],
                                AsyncMock(),
                            )
                            data_sink.mark_run_terminal(prepared["task_run_id"], "error", "red cleanup")
                            api_server._run_controls.clear()
                        self.assertIsNotNone(dispatch_error)
                        self.assertIn("task execution snapshot changed before dispatch", str(dispatch_error))

                    background.assert_not_called()
                    self.assertEqual(self.store.get_binding(prepared["browser_binding_id"])["state"], "released")
                    self.assertEqual(data_sink.get_run(prepared["task_run_id"])["status"], "error")
                    self.assertEqual(api_server._run_controls, {})
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_agent_runtime_bridge_prepared_run_safe_evidence_and_cancel(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            name = "商品数据"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            name = "Temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask()]

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            bridge = api_server.AgentRuntimeBridge()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background, \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-bridge-safe", "url": "https://agentseller.temu.com/newon/goods-data"})):
                prepared = await bridge.prepare_run("temu", "goods_data", {"mode": "new"})

                self.assertEqual(prepared["adapter_id"], "temu")
                self.assertEqual(prepared["task_id"], "goods_data")
                self.assertEqual(prepared["adapter_label"], "Temu")
                self.assertEqual(prepared["task_label"], "商品数据")
                self.assertRegex(prepared["prepared_id"], r"^prepared_")
                self.assertRegex(prepared["run_uid"], r"^run_")
                self.assertRegex(prepared["browser_binding_id"], r"^bb_")
                self.assertIsInstance(prepared["task_run_id"], int)
                forbidden = {
                    "target_id",
                    "runtime_id",
                    "pid",
                    "profile_path",
                    "cdp_base_url",
                    "browser_ws_url",
                    "artifact_path",
                    "nonce",
                    "params",
                }
                self.assertFalse(forbidden.intersection(prepared))
                self.assertEqual(api_server._run_controls, {})
                background.assert_not_called()

                captured_binding_ids = []

                async def fake_evidence(binding_id):
                    captured_binding_ids.append(binding_id)
                    return {
                        "artifact_path": "agent-approval-evidence/private.png",
                        "artifact_hash": "sha256:evidence-bridge",
                        "artifact_url": f"/agent/approval-evidence/{binding_id}/public.png",
                        "url": "https://agentseller.temu.com/newon/goods-data",
                        "runtime_generation": prepared["runtime_generation"],
                        "target_generation": prepared["target_generation"],
                        "captured_at": "2026-07-13T00:00:00+00:00",
                    }

                with patch.object(self.service, "capture_approval_evidence", new=fake_evidence):
                    evidence = await bridge.capture_approval_evidence(prepared["prepared_id"])

                self.assertEqual(captured_binding_ids, [prepared["browser_binding_id"]])
                self.assertEqual(evidence["evidence_hash"], "sha256:evidence-bridge")
                self.assertEqual(evidence["evidence_url"], f"/agent/approval-evidence/{prepared['browser_binding_id']}/public.png")
                self.assertEqual(evidence["url"], "https://agentseller.temu.com/newon/goods-data")
                self.assertNotIn("artifact_path", evidence)

                await bridge.cancel_prepared_run(prepared["prepared_id"], status="rejected", error="approval_rejected")
                await bridge.cancel_prepared_run(prepared["prepared_id"], status="rejected", error="approval_rejected")

            run = data_sink.get_run(prepared["task_run_id"])
            self.assertEqual(run["status"], "rejected")
            self.assertEqual(run["error"], "approval_rejected")
            self.assertEqual(self.store.get_binding(prepared["browser_binding_id"])["state"], "released")
            with self.assertRaisesRegex(RuntimeError, "prepared"):
                await bridge.capture_approval_evidence(prepared["prepared_id"])
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_agent_runtime_bridge_dispatches_once_and_waits_for_terminal_done(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            name = "商品数据"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            name = "Temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask()]

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        finish_background = asyncio.Event()
        created_background = []

        async def fake_background(*args, **kwargs):
            created_background.append((args, kwargs))
            await finish_background.wait()
            data_sink.finish_run(args[6], 3, [])

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            bridge = api_server.AgentRuntimeBridge()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=fake_background), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-bridge-dispatch", "url": "https://agentseller.temu.com/newon/goods-data"})):
                prepared = await bridge.prepare_run("temu", "goods_data", {"mode": "new"})
                runtime_handle = await bridge.dispatch_prepared_run(prepared["prepared_id"])
                with self.assertRaisesRegex(RuntimeError, "prepared"):
                    await bridge.dispatch_prepared_run(prepared["prepared_id"])
                await asyncio.sleep(0)
                self.assertEqual(len(created_background), 1)

                wait_task = asyncio.create_task(bridge.wait_run_terminal(runtime_handle))
                await asyncio.sleep(0.05)
                self.assertFalse(wait_task.done())
                finish_background.set()
                terminal = await asyncio.wait_for(wait_task, timeout=1)

            self.assertEqual(terminal["status"], "completed")
            self.assertTrue(terminal["terminal"])
            self.assertTrue(terminal["success"])
            self.assertEqual(terminal["run_uid"], prepared["run_uid"])
            self.assertEqual(terminal["browser_binding_id"], prepared["browser_binding_id"])
        finally:
            finish_background.set()
            for control in list(api_server._run_controls.values()):
                task_handle = control.get("task") if isinstance(control, dict) else None
                if task_handle and not task_handle.done():
                    task_handle.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task_handle
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_agent_runtime_bridge_stops_dispatched_run_through_run_control(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            name = "商品数据"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            name = "Temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask()]

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        original_status = dict(api_server._run_status)
        background_started = asyncio.Event()
        cancellation_started = asyncio.Event()
        release_cancellation_cleanup = asyncio.Event()

        async def fake_execute(*args, **kwargs):
            background_started.set()
            run_id = kwargs.get("run_id")
            api_server._run_status["temu::goods_data"] = {
                "status": "running",
                "run_id": run_id,
                "adapter_id": "temu",
                "task_id": "goods_data",
            }
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancellation_started.set()
                await release_cancellation_cleanup.wait()
                data_sink.stop_run(run_id, 0, [], "cancelled")
                raise

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            api_server._run_status.clear()
            bridge = api_server.AgentRuntimeBridge()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._execute_task", new=fake_execute), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-bridge-stop", "url": "https://agentseller.temu.com/newon/goods-data"})):
                prepared = await bridge.prepare_run("temu", "goods_data", {"mode": "new"})
                runtime_handle = await bridge.dispatch_prepared_run(prepared["prepared_id"])
                await asyncio.wait_for(background_started.wait(), timeout=1)
                self.assertEqual(runtime_handle["run_uid"], prepared["run_uid"])
                self.assertEqual(runtime_handle["control_jid"], "temu::goods_data")
                self.assertNotEqual(runtime_handle["control_jid"], runtime_handle["run_uid"])

                stop_task = asyncio.create_task(bridge.stop_dispatched_run(runtime_handle, reason="cancelled"))
                await asyncio.wait_for(cancellation_started.wait(), timeout=1)
                await asyncio.sleep(0)
                self.assertFalse(stop_task.done())
                self.assertEqual(self.store.get_binding(prepared["browser_binding_id"])["state"], "bound")

                release_cancellation_cleanup.set()
                terminal = await asyncio.wait_for(stop_task, timeout=1)

            self.assertEqual(terminal["status"], "stopped")
            self.assertTrue(terminal["terminal"])
            self.assertFalse(terminal["success"])
            self.assertEqual(data_sink.get_run(prepared["task_run_id"])["status"], "stopped")
            self.assertEqual(self.store.get_binding(prepared["browser_binding_id"])["state"], "released")
            self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
        finally:
            release_cancellation_cleanup.set()
            for control in list(api_server._run_controls.values()):
                task_handle = control.get("task") if isinstance(control, dict) else None
                if task_handle and not task_handle.done():
                    task_handle.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task_handle
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)
            api_server._run_status.clear()
            api_server._run_status.update(original_status)

    async def test_agent_runtime_bridge_recovery_releases_and_closes_verified_owned_target_once(self):
        from core import api_server

        run_id = data_sink.begin_run("temu", "goods_data", run_uid="run_recover_owned", status="awaiting_approval")
        binding = await self.service.allocate_for_run(
            run_uid="run_recover_owned",
            run_id=run_id,
            adapter_id="temu",
            task_id="goods_data",
            entry_url="https://agentseller.temu.com/newon/goods-data",
            site_scope="temu-seller",
            create_target=AsyncMock(return_value={"id": "target-recover-owned", "url": "https://agentseller.temu.com/newon/goods-data"}),
        )
        bridge = api_server.AgentRuntimeBridge()
        original_workspace = api_server.browser_workspace
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        try:
            api_server.browser_workspace = self.service
            with patch("core.api_server._close_browser_workspace_target", new=close_target):
                first = await bridge.recover_prepared_intent({
                    "run_uid": "run_recover_owned",
                    "task_run_id": run_id,
                    "browser_binding_id": binding.binding_id,
                    "runtime_generation": binding.runtime_generation,
                    "target_generation": binding.target_generation,
                })
                second = await bridge.recover_prepared_intent({
                    "run_uid": "run_recover_owned",
                    "task_run_id": run_id,
                    "browser_binding_id": binding.binding_id,
                    "runtime_generation": binding.runtime_generation,
                    "target_generation": binding.target_generation,
                })
        finally:
            api_server.browser_workspace = original_workspace

        self.assertEqual(first["status"], "interrupted")
        self.assertEqual(second["status"], "interrupted")
        self.assertEqual(closed_targets, ["target-recover-owned"])
        self.assertEqual(self.store.get_binding(binding.binding_id)["state"], "released")
        self.assertEqual(data_sink.get_run(run_id)["status"], "cancelled")

    async def test_agent_runtime_bridge_recovery_does_not_close_mismatched_generation_target(self):
        from core import api_server

        run_id = data_sink.begin_run("temu", "goods_data", run_uid="run_recover_mismatch", status="awaiting_approval")
        binding = await self.service.allocate_for_run(
            run_uid="run_recover_mismatch",
            run_id=run_id,
            adapter_id="temu",
            task_id="goods_data",
            entry_url="https://agentseller.temu.com/newon/goods-data",
            site_scope="temu-seller",
            create_target=AsyncMock(return_value={"id": "target-recover-mismatch", "url": "https://agentseller.temu.com/newon/goods-data"}),
        )
        bridge = api_server.AgentRuntimeBridge()
        original_workspace = api_server.browser_workspace
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        try:
            api_server.browser_workspace = self.service
            with patch("core.api_server._close_browser_workspace_target", new=close_target):
                await bridge.recover_prepared_intent({
                    "run_uid": "run_recover_mismatch",
                    "task_run_id": run_id,
                    "browser_binding_id": binding.binding_id,
                    "runtime_generation": "other-generation",
                    "target_generation": binding.target_generation,
                })
        finally:
            api_server.browser_workspace = original_workspace

        self.assertEqual(closed_targets, [])
        self.assertEqual(self.store.get_binding(binding.binding_id)["state"], "bound")

    async def test_agent_runtime_bridge_fails_closed_for_non_browser_prepared_run(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            name = "商品数据"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = False
            browser_concurrency = None

        class FakeAdapter:
            id = "temu"
            name = "Temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask()]

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            bridge = api_server.AgentRuntimeBridge()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background:
                with self.assertRaisesRegex(RuntimeError, "browser-backed"):
                    await bridge.prepare_run("temu", "goods_data", {"mode": "new"})

            background.assert_not_called()
            self.assertEqual(api_server._run_controls, {})
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_prepare_task_run_rejects_duplicate_awaiting_approval_until_cancelled(self):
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
        second_after_cancel = None

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(side_effect=[
                        {"id": "target-prepared-conflict", "url": "https://agentseller.temu.com/newon/goods-data"},
                        {"id": "target-after-cancel", "url": "https://agentseller.temu.com/newon/goods-data"},
                    ])):
                prepared = await api_server._prepare_task_run(
                    "temu",
                    "goods_data",
                    {"__task_instance_uid": "instance-prepared"},
                    {},
                )
                with self.assertRaises(api_server.HTTPException) as conflict:
                    await api_server._prepare_task_run(
                        "temu",
                        "goods_data",
                        {"__task_instance_uid": "instance-prepared"},
                        {},
                    )
                self.assertEqual(conflict.exception.status_code, 409)
                self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "awaiting_approval")

                await api_server._cancel_prepared_task_run(prepared, error="approval cancelled")
                second_after_cancel = await api_server._prepare_task_run(
                    "temu",
                    "goods_data",
                    {"__task_instance_uid": "instance-prepared"},
                    {},
                )
                self.assertEqual(data_sink.get_run(second_after_cancel.run_id)["status"], "awaiting_approval")
        finally:
            if second_after_cancel is not None:
                with contextlib.suppress(Exception):
                    await api_server._cancel_prepared_task_run(second_after_cancel)
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_dispatch_prepared_task_run_acquires_resources_and_registers_background_once(self):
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

        class TrackingLease:
            def __init__(self):
                self.releases = 0

            async def release(self):
                self.releases += 1

        class TrackingConcurrency:
            def __init__(self):
                self.calls = []
                self.lease = TrackingLease()

            async def acquire(self, binding, policy):
                self.calls.append((binding, policy))
                return self.lease

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        created_background = []
        tracking_concurrency = TrackingConcurrency()
        prepared = None

        async def fake_background(*args, **kwargs):
            created_background.append((args, kwargs))

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = tracking_concurrency
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock(side_effect=fake_background)), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-dispatch", "url": "https://agentseller.temu.com/newon/goods-data"})):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {"mode": "new"}, {})
                self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
                result = await api_server._dispatch_prepared_task_run(prepared)
                await asyncio.sleep(0)

            self.assertTrue(result["ok"])
            self.assertEqual(result["run_uid"], prepared.run_uid)
            self.assertEqual(result["run_id"], prepared.run_id)
            self.assertEqual(result["browser_binding_id"], prepared.binding_id)
            self.assertEqual(prepared.state, "dispatched")
            self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "running")
            self.assertEqual(len(tracking_concurrency.calls), 1)
            self.assertEqual(tracking_concurrency.calls[0][0].binding_id, prepared.binding_id)
            self.assertEqual(len(created_background), 1)
            self.assertEqual(created_background[0][0][9], tracking_concurrency.lease)
            self.assertEqual(tracking_concurrency.lease.releases, 0)
            self.assertEqual(
                {(item["kind"], item["id"]) for item in api_server.runtime_install_guard.readiness()["blockers"]},
                {("task", prepared.run_uid)},
            )
            await api_server._cleanup_browser_run_resources(
                concurrency_lease=tracking_concurrency.lease,
                binding_id=prepared.binding_id,
                run_uid=prepared.run_uid,
                runtime_operation_token=prepared.runtime_operation_token,
            )
            self.assertEqual(tracking_concurrency.lease.releases, 1)
            self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
        finally:
            for control in list(api_server._run_controls.values()):
                task_handle = control.get("task") if isinstance(control, dict) else None
                if task_handle and not task_handle.done():
                    task_handle.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task_handle
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_cancel_during_dispatch_lease_acquire_does_not_steal_dispatch_resources(self):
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

        class TrackingLease:
            def __init__(self):
                self.releases = 0

            async def release(self):
                self.releases += 1

        class BlockingConcurrency:
            def __init__(self):
                self.entered = asyncio.Event()
                self.can_finish = asyncio.Event()
                self.lease = TrackingLease()

            async def acquire(self, _binding, _policy):
                self.entered.set()
                await self.can_finish.wait()
                return self.lease

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)
        blocking_concurrency = BlockingConcurrency()
        closed_targets = []
        prepared = None

        async def close_target(target_id):
            closed_targets.append(target_id)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = blocking_concurrency
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-dispatch-cancel", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                dispatch_task = asyncio.create_task(api_server._dispatch_prepared_task_run(prepared))
                await asyncio.wait_for(blocking_concurrency.entered.wait(), timeout=1)

                cancel_task = asyncio.create_task(api_server._cancel_prepared_task_run(prepared, error="approval cancelled"))
                await asyncio.sleep(0)
                self.assertFalse(cancel_task.done())
                self.assertEqual(closed_targets, [])
                self.assertEqual(self.store.get_binding(prepared.binding_id)["state"], "bound")
                self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "awaiting_approval")

                blocking_concurrency.can_finish.set()
                result = await dispatch_task
                await cancel_task

            self.assertTrue(result["ok"])
            self.assertEqual(prepared.state, "dispatched")
            self.assertEqual(closed_targets, [])
            self.assertEqual(self.store.get_binding(prepared.binding_id)["state"], "bound")
            self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "running")
            self.assertEqual(blocking_concurrency.lease.releases, 0)
            await api_server._cleanup_browser_run_resources(
                concurrency_lease=blocking_concurrency.lease,
                binding_id=prepared.binding_id,
                run_uid=prepared.run_uid,
                runtime_operation_token=prepared.runtime_operation_token,
            )
            self.assertEqual(blocking_concurrency.lease.releases, 1)
        finally:
            if prepared is not None and prepared.state != "dispatched":
                with contextlib.suppress(Exception):
                    await api_server._cancel_prepared_task_run(prepared)
            for control in list(api_server._run_controls.values()):
                task_handle = control.get("task") if isinstance(control, dict) else None
                if task_handle and not task_handle.done():
                    task_handle.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task_handle
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_dispatch_rejects_while_cancel_cleanup_is_in_progress(self):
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
        close_started = asyncio.Event()
        close_can_finish = asyncio.Event()
        closed_targets = []
        dispatch_task = None

        async def close_target(target_id):
            closed_targets.append(target_id)
            close_started.set()
            await close_can_finish.wait()

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background, \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-cancel-dispatch", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                cancel_task = asyncio.create_task(api_server._cancel_prepared_task_run(prepared, error="approval cancelled"))
                await asyncio.wait_for(close_started.wait(), timeout=1)

                dispatch_task = asyncio.create_task(api_server._dispatch_prepared_task_run(prepared))
                await asyncio.sleep(0)
                self.assertTrue(dispatch_task.done())
                with self.assertRaisesRegex(RuntimeError, "cancel"):
                    await dispatch_task
                background.assert_not_called()
                self.assertEqual(closed_targets, ["target-cancel-dispatch"])

                close_can_finish.set()
                await cancel_task

            self.assertEqual(prepared.state, "cancelled")
            self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "cancelled")
        finally:
            close_can_finish.set()
            if dispatch_task is not None and not dispatch_task.done():
                dispatch_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await dispatch_task
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_simultaneous_cancel_calls_join_single_cleanup(self):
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
        close_started = asyncio.Event()
        close_can_finish = asyncio.Event()
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)
            close_started.set()
            await close_can_finish.wait()

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-double-cancel", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target), \
                    patch("core.api_server.data_sink.mark_run_terminal", wraps=data_sink.mark_run_terminal) as terminal_update:
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                first = asyncio.create_task(api_server._cancel_prepared_task_run(prepared, status="cancelled", error="approval cancelled"))
                await asyncio.wait_for(close_started.wait(), timeout=1)
                second = asyncio.create_task(api_server._cancel_prepared_task_run(prepared, status="cancelled", error="approval cancelled again"))
                await asyncio.sleep(0)

                self.assertFalse(first.done())
                self.assertFalse(second.done())
                self.assertEqual(closed_targets, ["target-double-cancel"])

                close_can_finish.set()
                await first
                await second

            run = data_sink.get_run(prepared.run_id)
            self.assertEqual(prepared.state, "cancelled")
            self.assertEqual(closed_targets, ["target-double-cancel"])
            self.assertEqual(run["status"], "cancelled")
            self.assertEqual(run["error"], "approval cancelled")
            self.assertEqual(terminal_update.call_count, 1)
        finally:
            close_can_finish.set()
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_cancel_prepared_task_run_releases_binding_target_and_marks_terminal(self):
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
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background, \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-cancel-prepared", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                await api_server._cancel_prepared_task_run(prepared, status="cancelled", error="approval cancelled")
                await api_server._cancel_prepared_task_run(prepared, status="cancelled", error="approval cancelled again")

            self.assertEqual(prepared.state, "cancelled")
            self.assertEqual(closed_targets, ["target-cancel-prepared"])
            self.assertEqual(self.store.get_binding(prepared.binding_id)["state"], "released")
            run = data_sink.get_run(prepared.run_id)
            self.assertEqual(run["status"], "cancelled")
            self.assertEqual(run["error"], "approval cancelled")
            self.assertEqual(api_server._run_controls, {})
            background.assert_not_called()
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_cancel_prepared_task_run_persists_distinct_terminal_statuses(self):
        from core import api_server
        from core.agent.capabilities.scripts import normalize_run_status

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

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(side_effect=[
                        {"id": "target-rejected", "url": "https://agentseller.temu.com/newon/goods-data"},
                        {"id": "target-expired", "url": "https://agentseller.temu.com/newon/goods-data"},
                        {"id": "target-cancelled", "url": "https://agentseller.temu.com/newon/goods-data"},
                    ])):
                for terminal_status in ("rejected", "expired", "cancelled"):
                    prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                    await api_server._cancel_prepared_task_run(
                        prepared,
                        status=terminal_status,
                        error=f"approval {terminal_status}",
                    )
                    run = data_sink.get_run(prepared.run_id)
                    normalized = normalize_run_status({"status": run["status"]})
                    self.assertEqual(run["status"], terminal_status)
                    self.assertEqual(run["error"], f"approval {terminal_status}")
                    self.assertIsNone(data_sink.find_active_task_run_conflict(
                        "temu",
                        "goods_data",
                        "",
                        api_server.PREPARED_TASK_RUN_ACTIVE_STATUSES,
                    ))
                    self.assertTrue(normalized["terminal"])
                    self.assertFalse(normalized["success"])
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_task_schedule_skips_browser_task_awaiting_approval_without_adapter_execution(self):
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
        prepared = None

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-schedule-conflict", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._execute_task", new=AsyncMock()) as execute_task:
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                schedule = data_sink.create_task_schedule(
                    "temu",
                    "goods_data",
                    "Browser schedule",
                    "daily",
                    "09:00",
                    params={},
                    enabled=True,
                )
                await api_server._run_task_schedule(schedule["schedule_uid"])

            execute_task.assert_not_called()
            schedule_detail = data_sink.get_task_schedule_detail(schedule["schedule_uid"])
            instance = data_sink.get_task_instance(schedule_detail["last_instance_uid"])
            self.assertEqual(schedule_detail["last_status"], "skipped")
            self.assertIn("任务正在运行中", schedule_detail["last_error"])
            self.assertEqual(instance["status"], "failed")
        finally:
            if prepared is not None:
                with contextlib.suppress(Exception):
                    await api_server._cancel_prepared_task_run(prepared)
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_prepare_task_run_cancellation_closes_created_target_and_marks_run_error(self):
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
        close_started = asyncio.Event()
        close_can_finish = asyncio.Event()
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)
            close_started.set()
            await close_can_finish.wait()

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch.object(self.service, "allocate_binding_request", side_effect=asyncio.CancelledError), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-prepare-cancel", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target):
                task = asyncio.create_task(api_server._prepare_task_run("temu", "goods_data", {}, {}))
                await asyncio.wait_for(close_started.wait(), timeout=1)
                self.assertEqual(closed_targets, ["target-prepare-cancel"])
                self.assertFalse(task.done())
                self.assertEqual(api_server._run_controls, {})
                self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
                self.assertEqual(closed_targets, ["target-prepare-cancel"])
                close_can_finish.set()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                latest = data_sink.get_latest_run("temu", "goods_data")
                self.assertEqual(data_sink.get_run(latest["id"])["status"], "error")
        finally:
            close_can_finish.set()
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_dispatch_rejects_stale_prepared_binding_before_adapter_execution(self):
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
        closed_targets = []

        async def close_target(target_id):
            closed_targets.append(target_id)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()) as background, \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(return_value={"id": "target-stale", "url": "https://agentseller.temu.com/newon/goods-data"})), \
                    patch("core.api_server._close_browser_workspace_target", new=close_target):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                self.service.ensure_runtime(ManagedRuntimeIdentity(
                    runtime_id="managed-chrome-9222",
                    profile_id="default",
                    runtime_generation="g2",
                    pid=4321,
                    profile_path=str(self.profile),
                    port=9222,
                    cdp_base_url="http://127.0.0.1:9222",
                    browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-2",
                    managed=True,
                ))
                with self.assertRaises(api_server.BrowserWorkspaceError):
                    await api_server._dispatch_prepared_task_run(prepared)

            self.assertEqual(prepared.state, "cancelled")
            self.assertEqual(closed_targets, ["target-stale"])
            self.assertEqual(data_sink.get_run(prepared.run_id)["status"], "error")
            self.assertEqual(api_server._run_controls, {})
            self.assertEqual(api_server.runtime_install_guard.readiness()["blockers"], [])
            background.assert_not_called()
        finally:
            api_server.browser_workspace = original_workspace
            api_server.run_concurrency = original_concurrency
            api_server.runtime_install_guard = original_guard
            api_server._run_controls.clear()
            api_server._run_controls.update(original_controls)

    async def test_prepared_task_run_state_machine_rejects_double_dispatch_and_cancel_after_dispatch(self):
        from core import api_server

        class FakeTask:
            id = "goods_data"
            entry_url = "https://agentseller.temu.com/newon/goods-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeSecondTask:
            id = "activity_data"
            entry_url = "https://agentseller.temu.com/newon/activity-data"
            browser_workspace = True
            browser_concurrency = {"mode": "read_safe", "site_scope": "temu-seller", "requires_foreground": False}

        class FakeAdapter:
            id = "temu"
            entry_url = "https://agentseller.temu.com"
            tasks = [FakeTask(), FakeSecondTask()]

        original_workspace = api_server.browser_workspace
        original_concurrency = api_server.run_concurrency
        original_guard = api_server.runtime_install_guard
        original_controls = dict(api_server._run_controls)

        try:
            api_server.browser_workspace = self.service
            api_server.run_concurrency = api_server.RunConcurrency(global_limit=2)
            api_server.runtime_install_guard = api_server.RuntimeInstallGuard()
            api_server._run_controls.clear()
            with patch("core.api_server.adapter_loader.scan_all", return_value=None), \
                    patch("core.api_server.adapter_loader.get_adapter", return_value=FakeAdapter()), \
                    patch("core.api_server._run_task_background", new=AsyncMock()), \
                    patch("core.api_server._create_browser_workspace_target", new=AsyncMock(side_effect=[
                        {"id": "target-once", "url": "https://agentseller.temu.com/newon/goods-data"},
                        {"id": "target-cancelled", "url": "https://agentseller.temu.com/newon/goods-data"},
                    ])):
                prepared = await api_server._prepare_task_run("temu", "goods_data", {}, {})
                await api_server._dispatch_prepared_task_run(prepared)
                with self.assertRaisesRegex(RuntimeError, "already dispatched"):
                    await api_server._dispatch_prepared_task_run(prepared)
                await api_server._cancel_prepared_task_run(prepared)
                self.assertEqual(prepared.state, "dispatched")
                await api_server._cleanup_browser_run_resources(
                    concurrency_lease=prepared.concurrency_lease,
                    binding_id=prepared.binding_id,
                    run_uid=prepared.run_uid,
                    runtime_operation_token=prepared.runtime_operation_token,
                )

                cancelled = await api_server._prepare_task_run("temu", "activity_data", {"__task_instance_uid": "second"}, {})
                await api_server._cancel_prepared_task_run(cancelled)
                with self.assertRaisesRegex(RuntimeError, "cancelled"):
                    await api_server._dispatch_prepared_task_run(cancelled)

            self.assertEqual(self.store.get_binding(prepared.binding_id)["state"], "released")
        finally:
            for control in list(api_server._run_controls.values()):
                task_handle = control.get("task") if isinstance(control, dict) else None
                if task_handle and not task_handle.done():
                    task_handle.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task_handle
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
