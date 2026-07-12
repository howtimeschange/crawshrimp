import asyncio
import tempfile
import unittest
from pathlib import Path

from core.js_runner import JSRunner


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
            if owner == binding_id and row["state"] == "open"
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


if __name__ == "__main__":
    unittest.main()
