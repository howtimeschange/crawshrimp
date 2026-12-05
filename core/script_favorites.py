"""Persistent favorites for installed script adapters."""

from datetime import datetime, timezone

from core.config import load_config, update_config


def _normalize(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}

    normalized: dict[str, str] = {}
    for adapter_id, value in raw.items():
        key = str(adapter_id or "").strip()
        timestamp = str(value or "").strip()
        if not key or not timestamp:
            continue
        try:
            datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        normalized[key] = timestamp
    return normalized


def list_favorites() -> dict[str, str]:
    return _normalize(load_config().get("script_favorites"))


def _update_favorite(adapter_id: str, timestamp: str | None) -> dict[str, str]:
    key = str(adapter_id or "").strip()

    def update(config: dict) -> dict:
        items = _normalize(config.get("script_favorites"))
        if timestamp is None:
            items.pop(key, None)
        else:
            items[key] = timestamp
        config["script_favorites"] = items
        return config

    return update_config(update)["script_favorites"]


def favorite(adapter_id: str, now: datetime | None = None) -> dict[str, str]:
    return _update_favorite(adapter_id, (now or datetime.now(timezone.utc)).isoformat())


def unfavorite(adapter_id: str) -> dict[str, str]:
    return _update_favorite(adapter_id, None)
