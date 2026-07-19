from __future__ import annotations

from urllib.parse import urlparse

from core.cdp_bridge import get_bridge


def normalize_browser_open_url(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    try:
        host = (urlparse(raw).hostname or "").lower()
    except ValueError:
        return raw
    if host == "kuajing.pinduoduo.com":
        return "https://seller.kuajingmaihuo.com/mms/login"
    return raw


class ChromeCapabilities:
    def health(self, session_id: str | None = None) -> dict:
        bridge = get_bridge()
        available = bool(bridge.is_available(timeout=2))
        return {
            "available": available,
            "message": "内置 managed Chrome 已连接" if available else "内置 managed Chrome 未连接，请先 chrome.ensure_open 或让用户从桌面启动浏览器",
        }

    def ensure_open(self, session_id: str | None = None, url: str = "") -> dict:
        """Report managed-Chrome readiness and request the desktop browser panel to expand.

        Launching the OS browser or shell `open` is forbidden; only the desktop-managed
        Chrome profile (CDP 9222) is in scope for Agent tools.
        """
        bridge = get_bridge()
        available = bool(bridge.is_available(timeout=2))
        tabs = []
        if available:
            try:
                raw_tabs = bridge.get_tabs(timeout=5) or []
            except Exception:
                raw_tabs = []
            for tab in raw_tabs:
                tabs.append(
                    {
                        "type": str(tab.get("type") or ""),
                        "title": str(tab.get("title") or ""),
                        "url": str(tab.get("url") or ""),
                    }
                )
        safe_url = str(url or "").strip()
        return {
            "ok": available,
            "available": available,
            "tabs": tabs,
            "requested_url": safe_url,
            "message": (
                "内置 managed Chrome 已就绪，右侧浏览器预览应展开。后续用 scripts.run 执行脚本，"
                "或 browser.observe 探查当前绑定页；禁止建议用户运行 open/xdg-open/shell。"
                if available
                else "内置 managed Chrome 尚未连接。请用户点击桌面标题栏启动浏览器，或等待应用自动拉起；"
                "不要输出 open/xdg-open 等终端命令。"
            ),
            "ui": {
                "expand_browser_panel": True,
                "launch_chrome_required": not available,
            },
        }

    def list_tabs(self, session_id: str | None = None) -> dict:
        bridge = get_bridge()
        tabs = bridge.get_tabs(timeout=5)
        visible = []
        for tab in tabs:
            visible.append(
                {
                    "type": str(tab.get("type") or ""),
                    "title": str(tab.get("title") or ""),
                    "url": str(tab.get("url") or ""),
                }
            )
        return {"tabs": visible, "count": len(visible)}
