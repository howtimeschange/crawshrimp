from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from core import api_server


class AgentExploreTargetTests(unittest.TestCase):
    def setUp(self):
        self.bridge = Mock()
        self.bridge.get_tabs_async = AsyncMock(return_value=[
            {"id": "tab-blank", "type": "page", "url": "about:blank"},
        ])
        self.bridge.new_tab_async = AsyncMock(return_value={
            "id": "target-new",
            "type": "page",
            "url": "https://seller.example.test/products",
        })

    def test_runtime_without_http_tab_clones_the_latest_safe_audited_binding_url(self):
        recent_urls = [
            "https://seller.example.test/products",
            "about:blank",
        ]
        with (
            patch.object(api_server, "get_bridge", return_value=self.bridge),
            patch.object(api_server.browser_workspace.store, "list_recent_page_urls", return_value=recent_urls, create=True),
        ):
            result = asyncio.run(api_server._create_agent_explore_target())

        self.bridge.new_tab_async.assert_awaited_once_with("https://seller.example.test/products")
        self.assertEqual(result["id"], "target-new")
        self.assertNotEqual(result["id"], "tab-blank")

    def test_credential_like_and_non_http_history_is_rejected_before_safe_fallback(self):
        recent_urls = [
            "https://user:password@seller.example.test/private",
            "https://seller.example.test/products?access_token=secret",
            "javascript:alert(1)",
            "file:///tmp/private.html",
            "https://seller.example.test/safe",
        ]
        with (
            patch.object(api_server, "get_bridge", return_value=self.bridge),
            patch.object(api_server.browser_workspace.store, "list_recent_page_urls", return_value=recent_urls, create=True),
        ):
            asyncio.run(api_server._create_agent_explore_target())

        self.bridge.new_tab_async.assert_awaited_once_with("https://seller.example.test/safe")


if __name__ == "__main__":
    unittest.main()
