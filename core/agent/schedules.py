from __future__ import annotations

import inspect
import json
import threading
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Callable

from core import data_sink
from core import runtime_paths
from core import scheduler as sched_module
from core.agent.public_trace import redact_public
from core.agent.schedule_tools import _safe_schedule, _validate_frequency, _validate_time_of_day
from core.agent.store import AgentStore


class ScheduleCapabilityRejected(RuntimeError):
    pass


class SchedulePreviewExpired(RuntimeError):
    pass


_DATA_ROOT_CONTEXT_LOCK = threading.RLock()


def _stable_hash(payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(body).hexdigest()


def _params_summary(params: dict, *, binding: bool = False) -> dict:
    source = params if isinstance(params, dict) else {}
    keys = sorted(str(key) for key in source.keys())
    if binding:
        keys = [key for key in keys if key not in {"path", "file_path", "output_path", "output_dir", "runtime_path"}]
    return {"keys": keys, "count": len(keys)}


def _risk_summary(capability: dict) -> dict:
    risk = capability.get("risk_profile") if isinstance(capability.get("risk_profile"), dict) else {}
    return {
        "effect": str(risk.get("effect") or risk.get("effect_level") or "read"),
        "egress": str(risk.get("egress") or risk.get("egress_level") or "business_summary"),
    }


def _schedule_identity(payload: dict) -> tuple[str, str]:
    preview_id = "schedule-preview-" + _stable_hash(payload)[:32]
    return preview_id, "agent-sched-" + _stable_hash({"preview_id": preview_id})[:24]


def _public_binding(binding: dict) -> dict:
    return {
        "schedule_uid": str(binding.get("schedule_uid") or ""),
        "goal_id": str(binding.get("goal_id") or ""),
        "plan_id": str(binding.get("plan_id") or ""),
        "capability_id": str(binding.get("capability_id") or ""),
        "state": str(binding.get("state") or ""),
        "params_summary": binding.get("params_summary") if isinstance(binding.get("params_summary"), dict) else {},
    }


class ScheduleService:
    def __init__(
        self,
        store: AgentStore,
        data_root: str | Path | None = None,
        scheduler: object | None = None,
        schedule_run_callback: Callable | None = None,
    ):
        self.store = store
        self.data_root = Path(data_root) if data_root is not None else None
        self.scheduler = scheduler
        self.schedule_run_callback = schedule_run_callback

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

    def preview(
        self,
        *,
        session_id,
        goal,
        plan,
        capability_id,
        params,
        frequency,
        time_of_day,
        weekday=None,
        title="",
        notify_channel="none",
        heartbeat_policy=None,
    ) -> dict:
        safe_frequency, safe_weekday = _validate_frequency(frequency, weekday)
        safe_time = _validate_time_of_day(time_of_day)
        capability = self._require_schedulable_capability(capability_id, allow_login_required=True)
        normalized = {
            "session_id": str(session_id or ""),
            "goal_id": str(getattr(goal, "goal_id", "") or ""),
            "plan_id": str(getattr(plan, "plan_id", "") or ""),
            "capability_id": str(capability_id or ""),
            "frequency": safe_frequency,
            "time_of_day": safe_time,
            "weekday": safe_weekday,
            "title": str(title or "").strip() or "智能体定时任务",
            "notify_channel": str(notify_channel or "none").strip() or "none",
            "params_hash": _stable_hash(params if isinstance(params, dict) else {}),
        }
        preview_id, schedule_uid = _schedule_identity(normalized)
        payload = {
            **normalized,
            "schedule_uid": schedule_uid,
            "adapter_id": capability["adapter_id"],
            "task_id": capability["task_id"],
            "capability_profile_hash": capability["profile_hash"],
            "capability_node_hash": capability["node_hash"],
            "task_execution_fingerprint": capability["execution_fingerprint"],
            "risk_summary": _risk_summary(capability),
            "prerequisites": list(capability.get("prerequisites") or []),
            "heartbeat_policy": heartbeat_policy if isinstance(heartbeat_policy, dict) else {},
        }
        self.store.create_schedule_preview(
            {
                "preview_id": preview_id,
                "session_id": normalized["session_id"],
                "goal_id": normalized["goal_id"],
                "plan_id": normalized["plan_id"],
                "schedule_uid": schedule_uid,
                "capability_id": normalized["capability_id"],
                "payload": payload,
                "params": params if isinstance(params, dict) else {},
                "params_summary": _params_summary(params if isinstance(params, dict) else {}),
            }
        )
        return {
            "type": "schedule_preview",
            "requires_confirmation": True,
            "preview_id": preview_id,
            "schedule_uid": schedule_uid,
            "capability_id": normalized["capability_id"],
            "adapter_id": capability["adapter_id"],
            "task_id": capability["task_id"],
            "title": normalized["title"],
            "frequency": safe_frequency,
            "time_of_day": safe_time,
            "weekday": safe_weekday,
            "time_zone": "Asia/Shanghai",
            "params_summary": _params_summary(params if isinstance(params, dict) else {}),
            "risk_summary": _risk_summary(capability),
            "requires_login_check": bool(payload["prerequisites"]),
        }

    def create_from_approved_preview(self, preview_id: str, approval_id: str) -> dict:
        preview = self._load_preview(preview_id)
        existing = self.store.find_schedule_binding_by_preview(preview_id)
        if existing:
            if existing["approval_id"] != str(approval_id or ""):
                raise ScheduleCapabilityRejected("schedule preview was already approved with a different approval")
            with self._data_root_context():
                row = data_sink.get_task_schedule_detail(existing["schedule_uid"])
            return {"schedule": _safe_schedule(row), "binding": _public_binding(existing), "idempotent": True}
        capability = self._revalidate_preview(preview, mutation=True)
        payload = preview["payload"]
        with self._data_root_context():
            row = data_sink.get_task_schedule_detail(payload["schedule_uid"])
            if not row:
                row = data_sink.create_task_schedule(
                    adapter_id=payload["adapter_id"],
                    task_id=payload["task_id"],
                    title=payload["title"],
                    frequency=payload["frequency"],
                    time_of_day=payload["time_of_day"],
                    weekday=payload.get("weekday"),
                    params=preview["params"],
                    notify_channel=payload["notify_channel"],
                    enabled=True,
                    schedule_uid=payload["schedule_uid"],
                )
            registered = 0
            if self.schedule_run_callback is not None:
                registered = sched_module.register_task_schedule(row, self.schedule_run_callback)
        binding = self.store.create_schedule_binding(
            {
                "schedule_uid": payload["schedule_uid"],
                "session_id": preview["session_id"],
                "goal_id": preview["goal_id"],
                "plan_id": preview["plan_id"],
                "capability_id": preview["capability_id"],
                "skill_id": "scheduled-data-crawl-skill",
                "adapter_id": capability["adapter_id"],
                "task_id": capability["task_id"],
                "capability_profile_hash": capability["profile_hash"],
                "capability_node_hash": capability["node_hash"],
                "task_execution_fingerprint": capability["execution_fingerprint"],
                "approval_id": str(approval_id or ""),
                "preview_id": preview["preview_id"],
                "params_summary": _params_summary(preview["params"], binding=True),
                "heartbeat_policy": payload.get("heartbeat_policy") if isinstance(payload.get("heartbeat_policy"), dict) else {},
            }
        )
        return {"schedule": _safe_schedule(row), "binding": _public_binding(binding), "registered": registered}

    def patch_from_approved_preview(self, preview_id: str, approval_id: str, schedule_uid: str) -> dict:
        preview = self._load_preview(preview_id)
        binding = self._revalidate_binding(schedule_uid)
        if binding["preview_id"] != preview["preview_id"]:
            raise ScheduleCapabilityRejected("preview does not match schedule binding")
        self._revalidate_preview(preview, mutation=True)
        payload = preview["payload"]
        with self._data_root_context():
            row = data_sink.update_task_schedule(
                schedule_uid,
                title=payload["title"],
                frequency=payload["frequency"],
                time_of_day=payload["time_of_day"],
                weekday=payload.get("weekday"),
                params=preview["params"],
                notify_channel=payload["notify_channel"],
            )
            if row.get("enabled") and self.schedule_run_callback is not None:
                sched_module.register_task_schedule(row, self.schedule_run_callback)
        return {"schedule": _safe_schedule(row), "approval_id": str(approval_id or "")}

    def enable(self, schedule_uid: str, approval_id: str | None = None) -> dict:
        self._revalidate_binding(schedule_uid)
        with self._data_root_context():
            row = data_sink.update_task_schedule(schedule_uid, enabled=True)
            registered = 0
            if self.schedule_run_callback is not None:
                registered = sched_module.register_task_schedule(row, self.schedule_run_callback)
        self.store.update_schedule_binding_state(schedule_uid, "active")
        return {"schedule": _safe_schedule(row), "registered": registered, "approval_id": str(approval_id or "")}

    def disable(self, schedule_uid: str, approval_id: str | None = None) -> dict:
        self._revalidate_binding(schedule_uid)
        with self._data_root_context():
            row = data_sink.update_task_schedule(schedule_uid, enabled=False)
            unregistered = sched_module.unregister_task_schedule(schedule_uid)
        self.store.update_schedule_binding_state(schedule_uid, "disabled")
        return {"schedule": _safe_schedule(row), "unregistered": unregistered, "approval_id": str(approval_id or "")}

    async def run_now(self, schedule_uid: str, approval_id: str | None = None) -> dict:
        binding = self.store.get_schedule_binding(schedule_uid)
        if binding:
            self._revalidate_binding(schedule_uid)
        if self.schedule_run_callback is None:
            return {"schedule_uid": str(schedule_uid or ""), "status": "unavailable"}
        result = self.schedule_run_callback(str(schedule_uid or ""))
        if inspect.isawaitable(result):
            result = await result
        return {
            "schedule_uid": str(schedule_uid or ""),
            "status": "submitted",
            "approval_id": str(approval_id or ""),
            "result": redact_public(result or {}),
        }

    def public_preview_event(self, preview_id: str) -> dict:
        preview = self._load_preview(preview_id)
        payload = preview["payload"]
        return {
            "type": "schedule_preview",
            "preview_id": preview["preview_id"],
            "schedule_uid": preview["schedule_uid"],
            "title": payload.get("title", ""),
            "frequency": payload.get("frequency", ""),
            "time_of_day": payload.get("time_of_day", ""),
            "weekday": payload.get("weekday"),
            "time_zone": "Asia/Shanghai",
            "params_summary": preview["params_summary"],
            "risk_summary": payload.get("risk_summary") if isinstance(payload.get("risk_summary"), dict) else {},
            "requires_confirmation": True,
        }

    def _load_preview(self, preview_id: str) -> dict:
        preview = self.store.get_schedule_preview(preview_id)
        if not preview:
            raise SchedulePreviewExpired(preview_id)
        return preview

    def _revalidate_preview(self, preview: dict, *, mutation: bool) -> dict:
        payload = preview["payload"]
        capability = self._require_schedulable_capability(preview["capability_id"], allow_login_required=not mutation)
        expected = {
            "profile_hash": "capability_profile_hash",
            "node_hash": "capability_node_hash",
            "execution_fingerprint": "task_execution_fingerprint",
        }
        for current_key, preview_key in expected.items():
            if str(capability.get(current_key) or "") != str(payload.get(preview_key) or ""):
                raise ScheduleCapabilityRejected(f"capability drift: {current_key}")
        if _risk_summary(capability) != payload.get("risk_summary"):
            raise ScheduleCapabilityRejected("capability risk drift")
        if _stable_hash(preview["params"]) != payload.get("params_hash"):
            raise ScheduleCapabilityRejected("schedule params drift")
        return capability

    def _revalidate_binding(self, schedule_uid: str) -> dict:
        binding = self.store.get_schedule_binding(schedule_uid)
        if not binding:
            raise KeyError(schedule_uid)
        capability = self._require_schedulable_capability(binding["capability_id"], allow_login_required=False)
        if capability["profile_hash"] != binding["capability_profile_hash"]:
            raise ScheduleCapabilityRejected("capability profile hash drift")
        if capability["node_hash"] != binding["capability_node_hash"]:
            raise ScheduleCapabilityRejected("capability node hash drift")
        if capability["execution_fingerprint"] != binding["task_execution_fingerprint"]:
            raise ScheduleCapabilityRejected("capability execution fingerprint drift")
        return binding

    def _require_schedulable_capability(self, capability_id: str, *, allow_login_required: bool) -> dict:
        capability = self.store.get_capability(str(capability_id or ""))
        if not capability:
            raise ScheduleCapabilityRejected("capability not found")
        expected_id = f"script:{capability.get('adapter_id')}/{capability.get('task_id')}"
        if capability.get("source") != "adapter_task" or str(capability_id or "") != expected_id:
            raise ScheduleCapabilityRejected("only installed adapter-task capabilities can be scheduled")
        if not capability.get("available"):
            raise ScheduleCapabilityRejected("capability unavailable")
        if not capability.get("adapter_id") or not capability.get("task_id") or not capability.get("profile_hash"):
            raise ScheduleCapabilityRejected("capability missing stable adapter/task identity")
        if not capability.get("execution_fingerprint"):
            raise ScheduleCapabilityRejected("capability missing execution fingerprint")
        risk = _risk_summary(capability)
        if any(word in risk["effect"].lower() for word in ["write", "upload", "publish", "delete", "submit", "irreversible"]):
            raise ScheduleCapabilityRejected("capability risk is not schedulable")
        prerequisites = [str(item) for item in capability.get("prerequisites") or []]
        if not allow_login_required and any(item in {"logged_in_browser_session", "browser_workspace"} for item in prerequisites):
            raise ScheduleCapabilityRejected("login prerequisite must be rechecked before scheduling")
        return capability
