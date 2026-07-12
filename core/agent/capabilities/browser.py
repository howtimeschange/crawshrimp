from __future__ import annotations

import asyncio
import inspect
from typing import Callable

from core.browser_session import open_browser_session
from core.cdp_bridge import get_bridge
from core.js_runner import JSRunner
from core.probe_service import DOM_SNAPSHOT_EXPR


class BrowserBindingRequired(RuntimeError):
    pass


class BrowserCapabilities:
    def __init__(self, observe_runner: Callable | None = None, browser_workspace=None):
        self.observe_runner = observe_runner
        self.browser_workspace = browser_workspace

    def observe(self, session_id: str, current_tab_id: str = "", run_uid: str = "", browser_binding_id: str = "", focused_binding_id: str = "") -> dict:
        if self.observe_runner is not None:
            binding = self._resolve_binding(run_uid=run_uid, browser_binding_id=browser_binding_id)
            result = self.observe_runner.observe(
                session_id=session_id,
                browser_binding_id=binding.binding_id,
                target_id=binding.target_id,
                runtime_generation=binding.runtime_generation,
                target_generation=binding.target_generation,
            )
            return self._public_observe_result(dict(result or {}), binding)
        return asyncio.run(self.observe_async(session_id, current_tab_id, run_uid=run_uid, browser_binding_id=browser_binding_id))

    async def observe_async(self, session_id: str, current_tab_id: str = "", run_uid: str = "", browser_binding_id: str = "") -> dict:
        if self.observe_runner is not None:
            binding = self._resolve_binding(run_uid=run_uid, browser_binding_id=browser_binding_id)
            result = self.observe_runner.observe(
                session_id=session_id,
                browser_binding_id=binding.binding_id,
                target_id=binding.target_id,
                runtime_generation=binding.runtime_generation,
                target_generation=binding.target_generation,
            )
            if inspect.isawaitable(result):
                result = await result
            return self._public_observe_result(dict(result or {}), binding)
        binding = self._resolve_binding(run_uid=run_uid, browser_binding_id=browser_binding_id)
        tab_id = binding.target_id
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
        return self._public_observe_result({
            "ok": True,
            "browser_binding_id": binding.binding_id,
            "run_uid": binding.run_uid,
            "page": {
                "title": str(tab.get("title") or ""),
                "url": str(tab.get("url") or ""),
            },
            "dom": dom,
        }, binding)

    def _resolve_binding(self, *, run_uid: str = "", browser_binding_id: str = ""):
        if not self.browser_workspace:
            from core.api_server import browser_workspace
            self.browser_workspace = browser_workspace
        binding_id = str(browser_binding_id or "").strip()
        run = str(run_uid or "").strip()
        if binding_id:
            return self.browser_workspace.get_current(binding_id)
        if run:
            return self.browser_workspace.get_current_for_run(run)
        raise BrowserBindingRequired("browser.observe requires run_uid or browser_binding_id")

    def _public_observe_result(self, result: dict, binding) -> dict:
        page = result.get("page") if isinstance(result.get("page"), dict) else {}
        if not page and isinstance(result.get("tab"), dict):
            tab = result.get("tab") or {}
            page = {
                "title": str(tab.get("title") or ""),
                "url": str(tab.get("url") or ""),
            }
        public = {
            "ok": bool(result.get("ok", True)),
            "browser_binding_id": binding.binding_id,
            "run_uid": binding.run_uid,
            "page": {
                "title": str(page.get("title") or result.get("title") or ""),
                "url": str(page.get("url") or result.get("url") or ""),
            },
            "dom": result.get("dom") if isinstance(result.get("dom"), dict) else {},
        }
        return public
