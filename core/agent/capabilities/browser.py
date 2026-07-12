from __future__ import annotations

import asyncio
import inspect
from typing import Callable

from core.browser_session import open_browser_session
from core.probe_service import DOM_SNAPSHOT_EXPR, _evaluate_row


class BrowserCapabilities:
    def __init__(self, observe_runner: Callable | None = None):
        self.observe_runner = observe_runner

    def observe(self, session_id: str, current_tab_id: str = "", adapter_id: str = "", task_id: str = "", entry_url: str = "") -> dict:
        if self.observe_runner is not None:
            result = self.observe_runner.observe(session_id=session_id, current_tab_id=str(current_tab_id or ""))
            return dict(result or {})
        if not adapter_id or not task_id:
            raise ValueError("browser.observe requires adapter_id and task_id")
        return asyncio.run(self.observe_async(session_id, current_tab_id, adapter_id, task_id, entry_url))

    async def observe_async(self, session_id: str, current_tab_id: str = "", adapter_id: str = "", task_id: str = "", entry_url: str = "") -> dict:
        if self.observe_runner is not None:
            result = self.observe_runner.observe(session_id=session_id, current_tab_id=str(current_tab_id or ""))
            if inspect.isawaitable(result):
                result = await result
            return dict(result or {})
        browser_session = await open_browser_session(
            adapter_id,
            task_id,
            mode="current" if current_tab_id else "reuse_or_open",
            current_tab_id=str(current_tab_id or ""),
            entry_url_override=str(entry_url or ""),
        )
        dom = await _evaluate_row(browser_session.runner, DOM_SNAPSHOT_EXPR)
        return {"ok": True, "tab": browser_session.tab, "dom": dom}
