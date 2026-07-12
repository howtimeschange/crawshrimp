from __future__ import annotations

import asyncio
import inspect
from typing import Callable

from core.browser_session import open_browser_session
from core.cdp_bridge import get_bridge
from core.js_runner import JSRunner
from core.probe_service import DOM_SNAPSHOT_EXPR


class BrowserCapabilities:
    def __init__(self, observe_runner: Callable | None = None):
        self.observe_runner = observe_runner

    def observe(self, session_id: str, current_tab_id: str = "") -> dict:
        if self.observe_runner is not None:
            result = self.observe_runner.observe(session_id=session_id, current_tab_id=str(current_tab_id or ""))
            return dict(result or {})
        return asyncio.run(self.observe_async(session_id, current_tab_id))

    async def observe_async(self, session_id: str, current_tab_id: str = "") -> dict:
        if self.observe_runner is not None:
            result = self.observe_runner.observe(session_id=session_id, current_tab_id=str(current_tab_id or ""))
            if inspect.isawaitable(result):
                result = await result
            return dict(result or {})
        tab_id = str(current_tab_id or "").strip()
        if not tab_id:
            raise ValueError("browser.observe requires current_tab_id")
        bridge = get_bridge()
        get_tabs_async = getattr(bridge, "get_tabs_async", None)
        tabs = None
        if get_tabs_async:
            maybe_tabs = get_tabs_async()
            if inspect.isawaitable(maybe_tabs):
                maybe_tabs = await maybe_tabs
            if isinstance(maybe_tabs, list):
                tabs = maybe_tabs
        if tabs is None:
            tabs = await asyncio.to_thread(bridge.get_tabs)
        tab = next((item for item in tabs if str(item.get("id") or "") == tab_id and item.get("type") == "page"), None)
        if not tab:
            raise RuntimeError("browser.observe current_tab_id was not found")
        ws_url = bridge.get_tab_ws_url(tab) or str(tab.get("webSocketDebuggerUrl") or "")
        if not ws_url:
            raise RuntimeError("browser.observe tab does not expose a CDP websocket")
        runner = JSRunner(ws_url, tab_id=tab_id, tab_url=str(tab.get("url") or ""))
        result = await runner.evaluate(DOM_SNAPSHOT_EXPR)
        if not result.success:
            raise RuntimeError(result.error or "browser.observe snapshot failed")
        if not result.data or not isinstance(result.data, list):
            dom = {}
        else:
            row = result.data[0] or {}
            dom = row if isinstance(row, dict) else {}
        return {"ok": True, "tab": tab, "dom": dom}
