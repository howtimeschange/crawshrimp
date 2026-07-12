import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.browser_session import open_browser_session


class FakeBridge:
    def __init__(self):
        self.get_tabs_calls = 0
        self.new_tab_calls = []
        self.find_tab_calls = []
        self.tabs = {
            "bound-target": {
                "id": "bound-target",
                "type": "page",
                "url": "https://seller.example/bound",
                "webSocketDebuggerUrl": "ws://bound",
            },
            "wrong-current": {
                "id": "wrong-current",
                "type": "page",
                "url": "https://seller.example/current",
                "webSocketDebuggerUrl": "ws://wrong",
            },
        }

    async def get_tab_async(self, tab_id):
        return self.tabs.get(str(tab_id))

    async def get_tabs_async(self):
        self.get_tabs_calls += 1
        return list(self.tabs.values())

    async def new_tab_async(self, url):
        self.new_tab_calls.append(url)
        raise AssertionError("binding browser session must not create tabs")

    async def find_tab_async(self, url):
        self.find_tab_calls.append(url)
        raise AssertionError("binding browser session must not URL fallback")

    def get_tab_ws_url(self, tab):
        return tab.get("webSocketDebuggerUrl", "")


class FakeRegistry:
    def validate_owned_target(self, binding_id, target_id, target_generation):
        return binding_id == "bb-bound" and target_id == "bound-target" and int(target_generation) == 3


class BrowserSessionBindingTests(unittest.IsolatedAsyncioTestCase):
    async def test_binding_context_uses_exact_target_without_current_or_url_fallback(self):
        bridge = FakeBridge()
        adapter = SimpleNamespace(
            entry_url="https://seller.example/bound",
            tab_match_prefixes=["https://seller.example"],
            tasks=[SimpleNamespace(
                id="task",
                entry_url="https://seller.example/bound",
                tab_match_prefixes=["https://seller.example"],
                skip_auth=True,
            )],
            auth=None,
        )
        binding = SimpleNamespace(
            binding_id="bb-bound",
            target_id="bound-target",
            target_generation=3,
        )
        foreground_lock = object()

        with patch("core.browser_session.adapter_loader.get_adapter", return_value=adapter), \
                patch("core.browser_session.adapter_loader.get_adapter_dir", return_value=Path(".")), \
                patch("core.browser_session.get_bridge", return_value=bridge):
            session = await open_browser_session(
                "adapter",
                "task",
                mode="current",
                current_tab_id="wrong-current",
                binding_context=binding,
                child_target_registry=FakeRegistry(),
                foreground_lock=foreground_lock,
            )

        self.assertEqual(session.tab["id"], "bound-target")
        self.assertEqual(session.runner.binding_id, "bb-bound")
        self.assertEqual(session.runner.target_generation, 3)
        self.assertIs(session.runner.foreground_lock, foreground_lock)
        self.assertEqual(bridge.get_tabs_calls, 0)
        self.assertEqual(bridge.new_tab_calls, [])
        self.assertEqual(bridge.find_tab_calls, [])

    async def test_legacy_probe_session_can_remain_unbound_but_receives_foreground_lock(self):
        bridge = FakeBridge()
        adapter = SimpleNamespace(
            entry_url="https://seller.example/current",
            tab_match_prefixes=["https://seller.example/current"],
            tasks=[SimpleNamespace(
                id="task",
                entry_url="https://seller.example/current",
                tab_match_prefixes=["https://seller.example/current"],
                skip_auth=True,
            )],
            auth=None,
        )
        foreground_lock = object()

        with patch("core.browser_session.adapter_loader.get_adapter", return_value=adapter), \
                patch("core.browser_session.adapter_loader.get_adapter_dir", return_value=Path(".")), \
                patch("core.browser_session.get_bridge", return_value=bridge):
            session = await open_browser_session(
                "adapter",
                "task",
                mode="current",
                current_tab_id="wrong-current",
                foreground_lock=foreground_lock,
            )

        self.assertEqual(session.tab["id"], "wrong-current")
        self.assertEqual(session.runner.binding_id, "")
        self.assertIs(session.runner.foreground_lock, foreground_lock)


if __name__ == "__main__":
    unittest.main()
