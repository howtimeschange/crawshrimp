from __future__ import annotations

from core.cdp_bridge import get_bridge


class ChromeCapabilities:
    def health(self, session_id: str | None = None) -> dict:
        bridge = get_bridge()
        return {"available": bool(bridge.is_available(timeout=2))}

    def list_tabs(self, session_id: str | None = None) -> dict:
        bridge = get_bridge()
        tabs = bridge.get_tabs(timeout=5)
        visible = []
        for tab in tabs:
            visible.append(
                {
                    "id": str(tab.get("id") or ""),
                    "type": str(tab.get("type") or ""),
                    "title": str(tab.get("title") or ""),
                    "url": str(tab.get("url") or ""),
                }
            )
        return {"tabs": visible}
