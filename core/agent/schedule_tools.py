from __future__ import annotations

import inspect
import json
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from core import data_sink
from core import runtime_paths
from core import scheduler as sched_module
from core.agent.heartbeat import HeartbeatService
from core.agent.public_trace import redact_public


_DATA_ROOT_CONTEXT_LOCK = threading.RLock()


def _parse_dt(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except Exception:
        return None


def _age_seconds(value: str) -> int | None:
    dt = _parse_dt(value)
    if dt is None:
        return None
    now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
    return max(0, int((now - dt).total_seconds()))


def _validate_time_of_day(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("time_of_day is required")
    parts = text.split(":", 1)
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError("time_of_day must use HH:MM")
    hour = int(parts[0])
    minute = int(parts[1])
    if hour < 0 or hour > 23 or minute < 0 or minute > 59:
        raise ValueError("time_of_day is out of range")
    return f"{hour:02d}:{minute:02d}"


def _validate_frequency(frequency: str, weekday) -> tuple[str, int | None]:
    value = str(frequency or "").strip().lower()
    if value not in {"daily", "weekly"}:
        raise ValueError("frequency must be daily or weekly")
    if value == "weekly":
        try:
            day = int(weekday or 0)
        except Exception:
            day = 0
        if day < 1 or day > 7:
            raise ValueError("weekday must be 1..7 for weekly schedules")
        return value, day
    return value, None


def _require_identifier(value: str, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{label} is required")
    return text


def _safe_schedule(row: dict) -> dict:
    detail = dict(row or {})
    params = detail.get("params") if isinstance(detail.get("params"), dict) else {}
    if not params and detail.get("params_json"):
        try:
            parsed = json.loads(str(detail.get("params_json") or "{}"))
            params = parsed if isinstance(parsed, dict) else {}
        except Exception:
            params = {}
    return {
        "schedule_uid": str(detail.get("schedule_uid") or ""),
        "adapter_id": str(detail.get("adapter_id") or ""),
        "task_id": str(detail.get("task_id") or ""),
        "title": str(detail.get("title") or ""),
        "enabled": int(detail.get("enabled") or 0),
        "frequency": str(detail.get("frequency") or ""),
        "time_of_day": str(detail.get("time_of_day") or ""),
        "weekday": detail.get("weekday"),
        "params": redact_public(params),
        "notify_channel": str(detail.get("notify_channel") or ""),
        "last_run_id": detail.get("last_run_id"),
        "last_instance_uid": str(detail.get("last_instance_uid") or ""),
        "last_status": str(detail.get("last_status") or ""),
        "last_error": str(redact_public(detail.get("last_error") or "")),
        "last_triggered_at": str(detail.get("last_triggered_at") or ""),
        "created_at": str(detail.get("created_at") or ""),
        "updated_at": str(detail.get("updated_at") or ""),
    }


def _safe_run(row: dict | None, stale_after_seconds: int = 900) -> dict:
    if not row:
        return {"health": "never_run", "recommendation": "还没有运行记录；可以先 run_now 或等待下一次定时。"}
    age = _age_seconds(str(row.get("last_seen_at") or ""))
    status = str(row.get("status") or "")
    health = "healthy"
    recommendation = "最近心跳正常。"
    if status in {"error", "rejected", "expired", "cancelled", "stopped"}:
        health = "failed"
        recommendation = "最近一次运行未成功；需要查看任务日志或页面登录状态。"
    elif status in {"running", "pausing", "paused", "stopping"} and age is not None and age > stale_after_seconds:
        health = "stale"
        recommendation = "运行心跳已超时；建议检查浏览器、登录态或停止后重跑。"
    elif status == "done":
        health = "completed"
        recommendation = "最近一次运行已完成。"
    return {
        "run_id": row.get("id"),
        "adapter_id": str(row.get("adapter_id") or ""),
        "task_id": str(row.get("task_id") or ""),
        "status": status,
        "phase": str(row.get("phase") or ""),
        "current_row": int(row.get("current_row") or 0),
        "records_count": int(row.get("records_count") or 0),
        "last_seen_at": str(row.get("last_seen_at") or ""),
        "heartbeat_age_seconds": age,
        "health": health,
        "recommendation": recommendation,
        "error": str(redact_public(row.get("error") or ""))[:500],
    }


class AgentScheduleTools:
    def __init__(self, schedule_run_callback: Callable | None = None, data_root: str | Path | None = None):
        self.schedule_run_callback = schedule_run_callback
        self.data_root = Path(data_root) if data_root is not None else None

    @contextmanager
    def _data_root_context(self):
        if self.data_root is None:
            yield
            return
        try:
            if self.data_root.resolve() == Path(runtime_paths.data_root()).resolve():
                data_sink.init_db()
                yield
                return
        except Exception:
            pass
        with _DATA_ROOT_CONTEXT_LOCK:
            original = runtime_paths.data_root
            runtime_paths.data_root = lambda: self.data_root
            try:
                data_sink.init_db()
                yield
            finally:
                runtime_paths.data_root = original

    def list(self, adapter_id: str = "", task_id: str = "", enabled=None, keyword: str = "", limit: int = 20) -> dict:
        with self._data_root_context():
            rows = data_sink.list_task_schedules(
                adapter_id=adapter_id,
                task_id=task_id,
                enabled=enabled if isinstance(enabled, bool) else None,
                keyword=keyword,
                limit=max(1, min(int(limit or 20), 100)),
            )
        return {"schedules": [_safe_schedule(row) for row in rows]}

    def create(
        self,
        adapter_id: str,
        task_id: str,
        title: str,
        frequency: str,
        time_of_day: str,
        weekday=None,
        params: dict | None = None,
        notify_channel: str = "none",
    ) -> dict:
        safe_adapter_id = _require_identifier(adapter_id, "adapter_id")
        safe_task_id = _require_identifier(task_id, "task_id")
        safe_frequency, safe_weekday = _validate_frequency(frequency, weekday)
        safe_time = _validate_time_of_day(time_of_day)
        with self._data_root_context():
            row = data_sink.create_task_schedule(
                adapter_id=safe_adapter_id,
                task_id=safe_task_id,
                title=str(title or "").strip() or "智能体定时任务",
                frequency=safe_frequency,
                time_of_day=safe_time,
                weekday=safe_weekday,
                params=params or {},
                notify_channel=str(notify_channel or "none").strip() or "none",
                enabled=True,
            )
            registered = 0
            if self.schedule_run_callback is not None:
                registered = sched_module.register_task_schedule(row, self.schedule_run_callback)
        return {"schedule": _safe_schedule(row), "registered": registered}

    async def run_now(self, schedule_uid: str) -> dict:
        uid = str(schedule_uid or "").strip()
        with self._data_root_context():
            schedule = data_sink.get_task_schedule_detail(uid)
            if not schedule:
                raise KeyError(uid)
        if self.schedule_run_callback is None:
            return {"schedule_uid": uid, "status": "unavailable", "message": "schedule run callback is not configured"}
        result = self.schedule_run_callback(uid)
        if inspect.isawaitable(result):
            result = await result
        return {"schedule_uid": uid, "status": "submitted", "result": redact_public(result or {})}

    def review(self, schedule_uid: str, stale_after_seconds: int = 900) -> dict:
        service = HeartbeatService(data_root=self.data_root)
        result = service.review_schedule(schedule_uid, stale_after_seconds=max(1, int(stale_after_seconds or 900)))
        heartbeat = result.get("heartbeat_summary") if isinstance(result.get("heartbeat_summary"), dict) else {}
        result["schedule"] = result.get("schedule_summary") or {}
        result["last_run"] = result.get("task_run_summary") or {}
        result["health"] = heartbeat.get("classification") or result.get("classification") or ""
        result["recommendation"] = heartbeat.get("reason") or ""
        return result

    def heartbeat_check(
        self,
        run_id: str | int = "",
        adapter_id: str = "",
        task_id: str = "",
        stale_after_seconds: int = 900,
    ) -> dict:
        service = HeartbeatService(data_root=self.data_root)
        result = service.review_run(
            run_id=run_id,
            adapter_id=adapter_id,
            task_id=task_id,
            stale_after_seconds=max(1, int(stale_after_seconds or 900)),
        )
        result["heartbeat"] = result.get("heartbeat_summary") or {}
        result["heartbeat"]["health"] = result["heartbeat"].get("classification") or result.get("classification") or ""
        return result
