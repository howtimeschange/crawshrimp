"""
CDP 连接管理 — 复用自 temu-assistant，抽象泛化
Chrome 启动参数：--remote-debugging-port=9222
"""
import json
import logging
import asyncio
import base64
import os
from typing import Optional
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import URLError
from urllib.parse import quote
from websockets.sync.client import connect as websocket_create_connection

logger = logging.getLogger(__name__)

_NO_PROXY_OPENER = build_opener(ProxyHandler({}))


def cdp_urlopen(url_or_request, timeout: int = 5):
    """Open Chrome CDP management URLs without honoring process proxy env vars."""
    return _NO_PROXY_OPENER.open(url_or_request, timeout=timeout)


class CDPBridge:
    def __init__(self, cdp_url: str | None = None, token: str | None = None):
        if cdp_url is None:
            from core.config import get
            cdp_url = str(
                os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL")
                or get("chrome.remote_debugging_url", "http://127.0.0.1:9222")
            )
        self.cdp_url = str(cdp_url).rstrip("/")
        self.token = str(
            token if token is not None
            else os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_TOKEN") or ""
        ).strip()
        self._tabs: list = []

    def _request(self, url: str, *, method: str = "GET") -> Request:
        headers = {}
        if self.token:
            headers["X-Crawshrimp-Browser-Token"] = self.token
        return Request(url, headers=headers, method=method)

    def get_tabs(self, timeout: float = 5) -> list:
        try:
            resp = cdp_urlopen(self._request(f"{self.cdp_url}/json"), timeout=timeout)
            self._tabs = json.loads(resp.read())
            return self._tabs
        except URLError as e:
            raise ConnectionError(
                f"无法连接抓虾浏览器运行时 ({self.cdp_url})。详情: {e}"
            )

    def get_tab(self, tab_id: str) -> Optional[dict]:
        for tab in self.get_tabs():
            if str(tab.get("id")) == str(tab_id):
                return tab
        return None

    def find_tab(self, url_pattern: str) -> Optional[dict]:
        for tab in self.get_tabs():
            if tab.get("type") == "page" and tab.get("url", "").startswith(url_pattern):
                return tab
        return None

    def get_tab_ws_url(self, tab: dict) -> str:
        return tab.get("webSocketDebuggerUrl", "")

    def _exact_page_target(self, target_id: str) -> dict:
        safe_target_id = str(target_id or "").strip()
        if not safe_target_id:
            raise LookupError("CDP target_id is required")
        tab = self.get_tab(safe_target_id)
        if not tab or str(tab.get("type") or "") != "page":
            raise LookupError(f"CDP page target not found: {safe_target_id}")
        ws_url = self.get_tab_ws_url(tab)
        if not ws_url:
            raise LookupError(f"CDP page target websocket not found: {safe_target_id}")
        return tab

    def _send_page_command(self, ws, message_id: int, method: str, params: dict | None = None) -> dict:
        ws.send(json.dumps({
            "id": message_id,
            "method": method,
            "params": params or {},
        }))
        while True:
            raw = ws.recv()
            message = json.loads(raw)
            if int(message.get("id") or 0) != message_id:
                continue
            if message.get("error"):
                raise RuntimeError(message["error"].get("message") or str(message["error"]))
            return dict(message.get("result") or {})

    def capture_screenshot(self, target_id: str) -> bytes:
        tab = self._exact_page_target(target_id)
        ws_url = self.get_tab_ws_url(tab)
        with websocket_create_connection(ws_url, timeout=5) as ws:
            self._send_page_command(ws, 1, "Page.enable")
            result = self._send_page_command(ws, 2, "Page.captureScreenshot", {
                "format": "png",
                "fromSurface": True,
            })
        encoded = str(result.get("data") or "")
        if not encoded:
            raise RuntimeError("CDP screenshot payload is empty")
        return base64.b64decode(encoded)

    def target_url(self, target_id: str) -> str:
        tab = self._exact_page_target(target_id)
        url = str(tab.get("url") or "").strip()
        if not url:
            raise LookupError(f"CDP page target URL not found: {target_id}")
        return url

    def get_child_targets(self, parent_target_ids: set[str] | list[str] | tuple[str, ...], timeout: float = 5) -> list[dict]:
        owned_ids = {str(item or "").strip() for item in parent_target_ids or [] if str(item or "").strip()}
        if not owned_ids:
            return []
        remaining = [
            tab for tab in self.get_tabs(timeout=timeout)
            if str(tab.get("type") or "") == "page" and str(tab.get("id") or "").strip()
        ]
        discovered: list[dict] = []
        while True:
            batch = []
            next_remaining = []
            for tab in remaining:
                opener_id = str(tab.get("openerId") or "").strip()
                tab_id = str(tab.get("id") or "").strip()
                if opener_id and opener_id in owned_ids and tab_id not in owned_ids:
                    batch.append(tab)
                    owned_ids.add(tab_id)
                else:
                    next_remaining.append(tab)
            if not batch:
                return discovered
            discovered.extend(batch)
            remaining = next_remaining

    async def get_tabs_async(self, timeout: float = 5) -> list:
        return await asyncio.to_thread(self.get_tabs, timeout)

    async def get_tab_async(self, tab_id: str) -> Optional[dict]:
        return await asyncio.to_thread(self.get_tab, tab_id)

    async def get_child_targets_async(self, parent_target_ids: set[str] | list[str] | tuple[str, ...], timeout: float = 5) -> list[dict]:
        return await asyncio.to_thread(self.get_child_targets, parent_target_ids, timeout)

    async def find_tab_async(self, url_pattern: str) -> Optional[dict]:
        return await asyncio.to_thread(self.find_tab, url_pattern)

    async def new_tab_async(self, url: str) -> dict:
        return await asyncio.to_thread(self.new_tab, url)

    async def close_tab_async(self, tab_id: str) -> None:
        return await asyncio.to_thread(self.close_tab, tab_id)

    def is_available(self, timeout: float = 5) -> bool:
        try:
            self.get_tabs(timeout=timeout)
            return True
        except ConnectionError:
            return False

    def new_tab(self, url: str) -> dict:
        encoded = quote(url, safe='')
        req = self._request(f"{self.cdp_url}/json/new?{encoded}", method="PUT")
        try:
            resp = cdp_urlopen(req, timeout=8)
            return json.loads(resp.read())
        except URLError as e:
            raise ConnectionError(f"新建 Chrome tab 失败: {e}")

    def close_tab(self, tab_id: str) -> None:
        safe_tab_id = str(tab_id or "").strip()
        if not safe_tab_id:
            return
        req = self._request(f"{self.cdp_url}/json/close/{quote(safe_tab_id, safe='')}")
        cdp_urlopen(req, timeout=3)


_bridge: Optional[CDPBridge] = None


def get_bridge() -> CDPBridge:
    global _bridge
    from core.config import get
    if _bridge is None:
        cdp_url = str(
            os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL")
            or get("chrome.remote_debugging_url", "http://127.0.0.1:9222")
        )
        if isinstance(cdp_url, str) and "://localhost:" in cdp_url:
            cdp_url = cdp_url.replace("://localhost:", "://127.0.0.1:")
        token = str(os.environ.get("CRAWSHRIMP_EMBEDDED_BROWSER_TOKEN") or "").strip()
        _bridge = CDPBridge(cdp_url, token=token)
    return _bridge


def reset_bridge() -> None:
    global _bridge
    _bridge = None
