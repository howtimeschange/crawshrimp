import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.js_runner import JSRunner
from core.models import JSResult


class FakeChildTargetRegistry:
    def __init__(self):
        self.children = {}
        self.claimed = set()
        self.closed = []
        self.binding_targets = {}

    def bind(self, binding_id, target_id, generation=1, active=True):
        self.binding_targets[binding_id] = {
            "target_id": target_id,
            "target_generation": generation,
            "active": active,
        }

    def register_child_target(self, binding_id, target_id, kind):
        self.children[(binding_id, target_id)] = {
            "binding_id": binding_id,
            "target_id": target_id,
            "kind": kind,
            "state": "open",
        }

    def list_children(self, binding_id):
        return [
            dict(row)
            for (owner, _), row in self.children.items()
            if owner == binding_id and row["state"] in {"open", "closing"}
        ]

    def claim_for_close(self, binding_id, target_id):
        key = (binding_id, target_id)
        if key in self.claimed:
            return False
        row = self.children.get(key)
        if not row or row["state"] != "open":
            return False
        self.claimed.add(key)
        row["state"] = "closing"
        return True

    def mark_closed(self, binding_id, target_id):
        row = self.children[(binding_id, target_id)]
        row["state"] = "closed"
        self.closed.append((binding_id, target_id))

    def validate_binding_target(self, binding_id, target_id, target_generation):
        row = self.binding_targets.get(binding_id) or {}
        return (
            bool(row.get("active"))
            and row.get("target_id") == target_id
            and int(row.get("target_generation") or 0) == int(target_generation)
        )

    def validate_owned_target(self, binding_id, target_id, target_generation):
        if self.validate_binding_target(binding_id, target_id, target_generation):
            return True
        binding = self.binding_targets.get(binding_id, {})
        row = self.children.get((binding_id, target_id)) or {}
        return (
            row.get("state") == "open"
            and bool(binding.get("active"))
            and int(binding.get("target_generation") or 0) == int(target_generation)
        )


class FakeForegroundLock:
    def __init__(self, fail_after_acquire=False):
        self.fail_after_acquire = fail_after_acquire
        self.events = []

    async def acquire(self, binding_id):
        self.events.append(("acquire", binding_id))
        if self.fail_after_acquire:
            raise RuntimeError("foreground unavailable")

    def release(self, binding_id):
        self.events.append(("release", binding_id))


class BlockingForegroundLock:
    def __init__(self):
        self._lock = asyncio.Lock()
        self.events = []

    async def acquire(self, owner_label):
        self.events.append(("acquire-start", owner_label))
        await self._lock.acquire()
        self.events.append(("acquire-done", owner_label))

    def release(self, owner_label):
        self.events.append(("release", owner_label))
        self._lock.release()


class OwnedRunner(JSRunner):
    def __init__(self, *args, **kwargs):
        self.cdp_calls = []
        self.closed_tabs = []
        super().__init__(*args, artifact_dir=tempfile.mkdtemp(prefix="runner-owned-"), **kwargs)

    async def _cdp_send(self, method, params):
        self.cdp_calls.append((method, params))
        if method == "Input.dispatchMouseEvent" and params.get("type") == "mousePressed":
            raise RuntimeError("click failed")
        return {}

    async def _bridge_close_tab(self, tab_id):
        self.closed_tabs.append(tab_id)


class CancelledOwnedRunner(OwnedRunner):
    async def _cdp_send(self, method, params):
        self.cdp_calls.append((method, params))
        if method == "Input.dispatchMouseEvent" and params.get("type") == "mousePressed":
            raise asyncio.CancelledError()
        return {}


class BlockingLegacyRunner(OwnedRunner):
    def __init__(self, *args, first_bring_to_front_event=None, continue_event=None, fail_after_continue=False, **kwargs):
        self.first_bring_to_front_event = first_bring_to_front_event
        self.continue_event = continue_event
        self.fail_after_continue = fail_after_continue
        super().__init__(*args, **kwargs)

    async def _cdp_send(self, method, params):
        self.cdp_calls.append((method, params))
        if method == "Page.bringToFront" and self.first_bring_to_front_event is not None:
            self.first_bring_to_front_event.set()
            if self.continue_event is not None:
                await self.continue_event.wait()
            return {}
        if (
            self.fail_after_continue
            and method == "Input.dispatchMouseEvent"
            and params.get("type") == "mousePressed"
        ):
            raise RuntimeError("legacy foreground op failed")
        return {}


class CancelledLegacyRunner(OwnedRunner):
    async def _cdp_send(self, method, params):
        self.cdp_calls.append((method, params))
        if method == "Page.bringToFront":
            raise asyncio.CancelledError()
        return {}


class RefreshRunner(JSRunner):
    def __init__(self, tabs, *args, **kwargs):
        self.tabs = list(tabs)
        self.get_tab_calls = []
        self.get_tabs_calls = 0
        super().__init__(*args, artifact_dir=tempfile.mkdtemp(prefix="runner-refresh-"), **kwargs)

    async def _bridge_get_tab(self, tab_id):
        self.get_tab_calls.append(tab_id)
        return next((tab for tab in self.tabs if tab["id"] == tab_id), None)

    async def _bridge_get_tabs(self):
        self.get_tabs_calls += 1
        return list(self.tabs)

    async def _bridge_new_tab(self, url):
        raise AssertionError("owner-scoped refresh must not reopen by URL")


class DiscoveryRunner(OwnedRunner):
    def __init__(self, child_targets, tabs, *args, **kwargs):
        self.child_targets = list(child_targets)
        self.tabs = {str(tab["id"]): dict(tab) for tab in tabs}
        super().__init__(*args, **kwargs)

    async def _bridge_get_child_targets(self, parent_target_ids):
        return list(self.child_targets)

    async def _bridge_get_tab(self, tab_id):
        return self.tabs.get(str(tab_id))


class RaisingDownloadRunner(OwnedRunner):
    async def _bridge_new_tab(self, url, kind="page"):
        raise RuntimeError("new tab failed")


class FakeCaptureWs:
    def __init__(self):
        self.recv_count = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def send(self, payload):
        return None

    async def recv(self):
        self.recv_count += 1
        if self.recv_count == 1:
            return '{"id": 1, "result": {}}'
        if self.recv_count == 2:
            return '{"id": 2, "result": {}}'
        raise RuntimeError("capture failed")


class JSRunnerBindingOwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_b_cannot_close_run_a_popup(self):
        registry = FakeChildTargetRegistry()
        registry.register_child_target("bb-a", "popup-a", "popup")
        registry.register_child_target("bb-b", "popup-b", "popup")
        runner_b = OwnedRunner(
            "ws://target-b",
            tab_id="target-b",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
        )

        await runner_b.close_owned_child_targets()

        self.assertEqual(runner_b.closed_tabs, ["popup-b"])
        self.assertEqual(registry.closed, [("bb-b", "popup-b")])
        self.assertEqual(registry.children[("bb-a", "popup-a")]["state"], "open")

    async def test_owner_discovery_registers_only_opener_owned_children_before_cleanup(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-b", "target-b", generation=1)
        runner_b = DiscoveryRunner(
            [
                {"id": "popup-a", "type": "page", "openerId": "target-a", "url": "https://a.test/popup"},
                {"id": "popup-b", "type": "page", "openerId": "target-b", "url": "https://b.test/popup"},
                {"id": "orphan", "type": "page", "url": "https://unknown.test"},
            ],
            [
                {"id": "popup-b", "type": "page", "url": "https://b.test/popup", "webSocketDebuggerUrl": "ws://popup-b"},
            ],
            "ws://target-b",
            tab_id="target-b",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
        )

        await runner_b._discover_owned_child_targets("popup")
        await runner_b.close_owned_child_targets()

        self.assertIn(("bb-b", "popup-b"), registry.children)
        self.assertNotIn(("bb-b", "popup-a"), registry.children)
        self.assertNotIn(("bb-b", "orphan"), registry.children)
        self.assertEqual(runner_b.closed_tabs, ["popup-b"])

    async def test_claim_for_close_is_idempotent_for_same_child_target(self):
        registry = FakeChildTargetRegistry()
        registry.register_child_target("bb-a", "popup-a", "popup")
        runner_a1 = OwnedRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            child_target_registry=registry,
        )
        runner_a2 = OwnedRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            child_target_registry=registry,
        )

        await asyncio.gather(
            runner_a1.close_owned_child_targets(),
            runner_a2.close_owned_child_targets(),
        )

        self.assertEqual(runner_a1.closed_tabs + runner_a2.closed_tabs, ["popup-a"])
        self.assertEqual(registry.closed, [("bb-a", "popup-a")])

    async def test_refresh_ws_url_fails_closed_when_binding_generation_changed(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-a", "target-a", generation=2, active=True)
        runner = RefreshRunner(
            [{"id": "target-a", "type": "page", "url": "https://seller.example/app", "webSocketDebuggerUrl": "ws://new"}],
            "ws://old",
            tab_id="target-a",
            tab_url="https://seller.example/app",
            binding_id="bb-a",
            target_generation=1,
            child_target_registry=registry,
        )

        with self.assertRaises(RuntimeError):
            await runner._refresh_ws_url()

        self.assertEqual(runner.ws_url, "ws://old")
        self.assertEqual(runner.get_tab_calls, ["target-a"])
        self.assertEqual(runner.get_tabs_calls, 0)

    async def test_refresh_ws_url_allows_registered_owned_child_without_url_fallback(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-b", "target-b", generation=1)
        registry.register_child_target("bb-b", "popup-b", "popup")
        runner = RefreshRunner(
            [{"id": "popup-b", "type": "page", "url": "https://seller.example/popup", "webSocketDebuggerUrl": "ws://popup-b-new"}],
            "ws://popup-b-old",
            tab_id="popup-b",
            tab_url="https://seller.example/popup",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
        )

        await runner._refresh_ws_url()

        self.assertEqual(runner.ws_url, "ws://popup-b-new")
        self.assertEqual(runner.get_tab_calls, ["popup-b"])
        self.assertEqual(runner.get_tabs_calls, 0)

    async def test_refresh_ws_url_rejects_wrong_owner_or_closed_child(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-b", "target-b", generation=1)
        registry.register_child_target("bb-a", "popup-b", "popup")
        wrong_owner = RefreshRunner(
            [{"id": "popup-b", "type": "page", "url": "https://seller.example/popup", "webSocketDebuggerUrl": "ws://popup-b-new"}],
            "ws://popup-b-old",
            tab_id="popup-b",
            tab_url="https://seller.example/popup",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
        )

        with self.assertRaises(RuntimeError):
            await wrong_owner._refresh_ws_url()

        registry.register_child_target("bb-b", "popup-b", "popup")
        registry.mark_closed("bb-b", "popup-b")
        closed_child = RefreshRunner(
            [{"id": "popup-b", "type": "page", "url": "https://seller.example/popup", "webSocketDebuggerUrl": "ws://popup-b-new"}],
            "ws://popup-b-old",
            tab_id="popup-b",
            tab_url="https://seller.example/popup",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
        )

        with self.assertRaises(RuntimeError):
            await closed_child._refresh_ws_url()

    async def test_transient_child_runner_preserves_binding_identity_for_reconnect(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-b", "target-b", generation=1)
        registry.register_child_target("bb-b", "popup-b", "transient")
        runner = DiscoveryRunner(
            [],
            [{"id": "popup-b", "type": "page", "url": "https://agentseller.temu.com/main/authentication", "webSocketDebuggerUrl": "ws://popup-b"}],
            "ws://target-b",
            tab_id="target-b",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
        )
        captured = {}

        async def fake_eval(child_runner, expression, allow_navigation_retry=False):
            captured.update({
                "binding_id": child_runner.binding_id,
                "target_generation": child_runner.target_generation,
                "tab_id": child_runner.tab_id,
                "registry": child_runner.child_target_registry,
                "foreground_lock": child_runner.foreground_lock,
                "allow_navigation_retry": allow_navigation_retry,
            })
            return JSResult(success=True, data=[{"handled": True}], meta={"has_more": False})

        with patch.object(JSRunner, "evaluate_with_reconnect", fake_eval):
            actions = await runner._handle_transient_download_tabs()

        self.assertEqual(actions[0]["tabId"], "popup-b")
        self.assertEqual(captured["binding_id"], "bb-b")
        self.assertEqual(captured["target_generation"], 1)
        self.assertEqual(captured["tab_id"], "popup-b")
        self.assertIs(captured["registry"], registry)
        self.assertTrue(captured["allow_navigation_retry"])

    async def test_cdp_target_eval_child_runner_preserves_binding_identity(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-b", "target-b", generation=1)
        registry.register_child_target("bb-b", "child-b", "page")
        lock = FakeForegroundLock()
        runner = DiscoveryRunner(
            [],
            [{"id": "child-b", "type": "page", "url": "https://seller.example/child", "webSocketDebuggerUrl": "ws://child-b"}],
            "ws://target-b",
            tab_id="target-b",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
            foreground_lock=lock,
            foreground_owner="run-b",
        )
        captured = {}

        async def fake_evaluate_raw(child_runner, expression, user_gesture=False):
            captured.update({
                "binding_id": child_runner.binding_id,
                "target_generation": child_runner.target_generation,
                "tab_id": child_runner.tab_id,
                "tab_url": child_runner.tab_url,
                "registry": child_runner.child_target_registry,
                "foreground_lock": child_runner.foreground_lock,
                "foreground_owner": child_runner.foreground_owner,
                "expression": expression,
            })
            return {"result": {"result": {"value": {"success": True, "data": [{"ok": True}], "meta": {"has_more": False}}}}}

        with patch.object(JSRunner, "_evaluate_raw", fake_evaluate_raw):
            result = await runner.evaluate_cdp_target("1 + 1", target_url_contains=["/child"])

        self.assertTrue(result["ok"])
        self.assertEqual(captured["binding_id"], "bb-b")
        self.assertEqual(captured["target_generation"], 1)
        self.assertEqual(captured["tab_id"], "child-b")
        self.assertIs(captured["registry"], registry)
        self.assertIs(captured["foreground_lock"], lock)
        self.assertEqual(captured["foreground_owner"], "run-b")

    async def test_cdp_target_eval_owned_child_reconnect_fails_closed_on_wrong_generation(self):
        registry = FakeChildTargetRegistry()
        registry.bind("bb-b", "target-b", generation=2)
        registry.register_child_target("bb-b", "child-b", "page")
        runner = DiscoveryRunner(
            [],
            [{"id": "child-b", "type": "page", "url": "https://seller.example/child", "webSocketDebuggerUrl": "ws://child-b"}],
            "ws://target-b",
            tab_id="target-b",
            binding_id="bb-b",
            target_generation=1,
            child_target_registry=registry,
            foreground_owner="run-b",
        )

        async def fake_evaluate_raw(child_runner, expression, user_gesture=False):
            await child_runner._validate_bound_target({"id": "child-b"})
            return {"result": {"result": {"value": {"success": True, "data": [], "meta": {"has_more": False}}}}}

        with patch.object(JSRunner, "_evaluate_raw", fake_evaluate_raw):
            result = await runner.evaluate_cdp_target("1 + 1", target_url_contains=["/child"])

        self.assertFalse(result["ok"])
        self.assertIn("generation", result["error"])

    async def test_bring_to_front_requires_runtime_foreground_lock_and_releases_on_error(self):
        lock = FakeForegroundLock()
        runner = OwnedRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            foreground_lock=lock,
        )

        with self.assertRaises(RuntimeError):
            await runner.cdp_mouse_click(10, 20)

        self.assertEqual(lock.events, [("acquire", "bb-a"), ("release", "bb-a")])
        self.assertEqual(runner.cdp_calls[0], ("Page.bringToFront", {}))

    async def test_foreground_lock_releases_on_cancelled_click(self):
        lock = FakeForegroundLock()
        runner = CancelledOwnedRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            foreground_lock=lock,
        )

        with self.assertRaises(asyncio.CancelledError):
            await runner.cdp_mouse_click(10, 20)

        self.assertEqual(lock.events, [("acquire", "bb-a"), ("release", "bb-a")])

    async def test_unbound_legacy_foreground_ops_share_lock_and_block_until_release(self):
        lock = BlockingForegroundLock()
        first_started = asyncio.Event()
        release_first = asyncio.Event()
        runner_a = BlockingLegacyRunner(
            "ws://legacy-a",
            tab_id="legacy-a",
            foreground_lock=lock,
            first_bring_to_front_event=first_started,
            continue_event=release_first,
            fail_after_continue=True,
        )
        runner_b = BlockingLegacyRunner(
            "ws://legacy-b",
            tab_id="legacy-b",
            foreground_lock=lock,
        )

        task_a = asyncio.create_task(runner_a.cdp_mouse_click(10, 20, delay_ms=0))
        await asyncio.wait_for(first_started.wait(), timeout=1)
        task_b = asyncio.create_task(runner_b.cdp_mouse_click(30, 40, delay_ms=0))
        await asyncio.sleep(0.05)

        self.assertEqual(runner_b.cdp_calls, [])

        release_first.set()
        with self.assertRaises(RuntimeError):
            await task_a
        await asyncio.wait_for(task_b, timeout=1)

        self.assertIn(("release", "legacy-a"), lock.events)
        self.assertEqual(lock.events[-1], ("release", "legacy-b"))
        self.assertEqual(runner_b.cdp_calls[0], ("Page.bringToFront", {}))

    async def test_unbound_legacy_foreground_lock_releases_on_cancelled_click(self):
        lock = BlockingForegroundLock()
        runner = CancelledLegacyRunner(
            "ws://legacy-cancelled",
            tab_id="legacy-cancelled",
            foreground_lock=lock,
        )

        with self.assertRaises(asyncio.CancelledError):
            await runner.cdp_mouse_click(10, 20, delay_ms=0)

        self.assertEqual(lock.events, [
            ("acquire-start", "legacy-cancelled"),
            ("acquire-done", "legacy-cancelled"),
            ("release", "legacy-cancelled"),
        ])

    async def test_file_chooser_releases_foreground_lock_when_websocket_fails(self):
        lock = FakeForegroundLock()
        temp_file = Path(tempfile.mkdtemp(prefix="file-chooser-lock-")) / "upload.txt"
        temp_file.write_text("payload", encoding="utf-8")
        runner = OwnedRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            foreground_lock=lock,
        )

        class FailingConnect:
            async def __aenter__(self):
                raise RuntimeError("ws failed")

            async def __aexit__(self, exc_type, exc, tb):
                return False

        with patch("core.js_runner.websockets.connect", return_value=FailingConnect()):
            with self.assertRaises(RuntimeError):
                await runner._upload_via_file_chooser_item({
                    "clicks": [{"x": 1, "y": 2}],
                    "files": [str(temp_file)],
                })

        self.assertEqual(lock.events, [("acquire", "bb-a"), ("release", "bb-a")])

    async def test_browser_session_download_releases_foreground_lock_when_new_tab_fails(self):
        lock = FakeForegroundLock()
        runner = RaisingDownloadRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            foreground_lock=lock,
        )

        with self.assertRaises(RuntimeError):
            await runner._download_via_browser_session("https://example.test/file.xlsx", Path(tempfile.mkdtemp()) / "file.xlsx")

        self.assertEqual(lock.events, [("acquire", "bb-a"), ("release", "bb-a")])

    async def test_request_capture_releases_foreground_lock_when_cdp_fails(self):
        lock = FakeForegroundLock()
        runner = OwnedRunner(
            "ws://target-a",
            tab_id="target-a",
            binding_id="bb-a",
            target_generation=1,
            foreground_lock=lock,
        )

        with patch("core.js_runner.websockets.connect", return_value=FakeCaptureWs()):
            with self.assertRaises(RuntimeError):
                await runner._capture_requests_on_ws("ws://target-a", clicks=[{"x": 1, "y": 2}], timeout_ms=1000)

        self.assertEqual(lock.events, [("acquire", "bb-a"), ("release", "bb-a")])


if __name__ == "__main__":
    unittest.main()
