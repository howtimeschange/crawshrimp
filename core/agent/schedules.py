from __future__ import annotations

import inspect
import json
import re
import threading
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from typing import Callable

from core import data_sink
from core import runtime_paths
from core import scheduler as sched_module
from core.agent.approvals import (
    ApprovalAlreadyConsumed,
    ApprovalBindingMismatch,
    ApprovalError,
    ApprovalExpired,
    ApprovalNotUsable,
    ApprovalService,
)
from core.agent.models import Risk, ToolInvocation
from core.agent.public_trace import redact_public
from core.agent.schedule_tools import _safe_schedule, _validate_frequency, _validate_time_of_day
from core.agent.store import AgentStore


class ScheduleCapabilityRejected(RuntimeError):
    pass


class SchedulePreviewExpired(RuntimeError):
    pass


_DATA_ROOT_CONTEXT_LOCK = threading.RLock()
_ABSOLUTE_PATH_RE = re.compile(r"(^|[\s=:])(?:/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/|$)|[A-Za-z]:\\)")
_SECRET_VALUE_RE = re.compile(r"\bsk-[A-Za-z0-9_-]+\b|bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE)
_FORBIDDEN_PARAM_KEY_PARTS = (
    "path",
    "dir",
    "file",
    "token",
    "secret",
    "credential",
    "password",
    "cookie",
    "api_key",
    "apikey",
    "authorization",
    "browser_ws",
    "websocket",
    "runtime",
    "target_id",
)


def _stable_hash(payload: dict) -> str:
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(body).hexdigest()


def _params_summary(params: dict, *, binding: bool = False) -> dict:
    source = params if isinstance(params, dict) else {}
    keys = sorted(str(key) for key in source.keys())
    if binding:
        keys = [key for key in keys if key not in {"path", "file_path", "output_path", "output_dir", "runtime_path"}]
    return {"keys": keys, "count": len(keys)}


def _reject_unsafe_preview_params(params: dict, path: str = "params") -> None:
    if not isinstance(params, dict):
        return
    for key, value in params.items():
        text_key = str(key or "")
        lowered = text_key.lower().replace("-", "_")
        if any(part in lowered for part in _FORBIDDEN_PARAM_KEY_PARTS):
            raise ScheduleCapabilityRejected(f"unsafe preview param key: {path}.{text_key}")
        if isinstance(value, dict):
            _reject_unsafe_preview_params(value, f"{path}.{text_key}")
            continue
        if isinstance(value, list):
            for index, child in enumerate(value[:100]):
                if isinstance(child, dict):
                    _reject_unsafe_preview_params(child, f"{path}.{text_key}[{index}]")
                elif isinstance(child, str):
                    _reject_unsafe_preview_value(child, f"{path}.{text_key}[{index}]")
            continue
        if isinstance(value, str):
            _reject_unsafe_preview_value(value, f"{path}.{text_key}")


def _reject_unsafe_preview_value(value: str, path: str) -> None:
    text = str(value or "")
    lowered = text.lower()
    if lowered.startswith(("ws://", "wss://", "file://")) or "devtools/browser" in lowered:
        raise ScheduleCapabilityRejected(f"unsafe preview param value: {path}")
    if _ABSOLUTE_PATH_RE.search(text) or _SECRET_VALUE_RE.search(text):
        raise ScheduleCapabilityRejected(f"unsafe preview param value: {path}")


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
        capability_refresh: Callable[[str], dict | None] | None = None,
    ):
        self.store = store
        self.data_root = Path(data_root) if data_root is not None else None
        self.scheduler = scheduler
        self.schedule_run_callback = schedule_run_callback
        self.capability_refresh = capability_refresh
        self._preview_params: dict[str, dict] = {}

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
        safe_params = params if isinstance(params, dict) else {}
        _reject_unsafe_preview_params(safe_params)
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
            "params_hash": _stable_hash(safe_params),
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
                "params": safe_params,
                "params_summary": _params_summary(safe_params),
            }
        )
        self._preview_params[preview_id] = dict(safe_params)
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
            "params_summary": _params_summary(safe_params),
            "risk_summary": _risk_summary(capability),
            "requires_login_check": bool(payload["prerequisites"]),
        }

    def create_from_approved_preview(self, preview_id: str, approval_id: str) -> dict:
        preview = self._load_preview(preview_id)
        existing = self.store.find_schedule_binding_by_preview(preview_id)
        if existing:
            raise ScheduleCapabilityRejected("schedule approval has already been consumed")
        capability = self._revalidate_preview(preview, mutation=True)
        payload = preview["payload"]
        params = self._params_for_preview(preview)
        self._consume_schedule_approval(preview, approval_id, canonical_tool="schedules.create")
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
                    params=params,
                    notify_channel=payload["notify_channel"],
                    enabled=True,
                    schedule_uid=payload["schedule_uid"],
                )
            registered = 0
            if self.schedule_run_callback is not None:
                try:
                    registered = sched_module.register_task_schedule(row, self.schedule_run_callback)
                except Exception:
                    row = data_sink.update_task_schedule(payload["schedule_uid"], enabled=False)
                    self.store.create_schedule_binding(
                        self._binding_payload(preview, capability, approval_id, params, state="registration_failed")
                    )
                    raise
        binding = self.store.create_schedule_binding(
            self._binding_payload(preview, capability, approval_id, params, state="active")
        )
        return {"schedule": _safe_schedule(row), "binding": _public_binding(binding), "registered": registered}

    def patch_from_approved_preview(self, preview_id: str, approval_id: str, schedule_uid: str) -> dict:
        preview = self._load_preview(preview_id)
        binding = self._revalidate_binding(schedule_uid)
        if binding["capability_id"] != preview["capability_id"]:
            raise ScheduleCapabilityRejected("preview capability does not match schedule binding")
        capability = self._revalidate_preview(preview, mutation=True)
        params = self._params_for_preview(preview)
        self._consume_schedule_approval(preview, approval_id, canonical_tool="schedules.patch", schedule_uid=schedule_uid)
        payload = preview["payload"]
        with self._data_root_context():
            row = data_sink.update_task_schedule(
                schedule_uid,
                title=payload["title"],
                frequency=payload["frequency"],
                time_of_day=payload["time_of_day"],
                weekday=payload.get("weekday"),
                params=params,
                notify_channel=payload["notify_channel"],
            )
            if row.get("enabled") and self.schedule_run_callback is not None:
                sched_module.register_task_schedule(row, self.schedule_run_callback)
        updated_binding = self.store.update_schedule_binding(
            schedule_uid,
            self._binding_payload(preview, capability, approval_id, params, state=binding.get("state") or "active"),
        )
        return {"schedule": _safe_schedule(row), "binding": _public_binding(updated_binding), "approval_id": str(approval_id or "")}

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

    def issue_create_approval(self, preview_id: str, expires_in: int = 600) -> dict:
        preview = self._load_preview(preview_id)
        invocation = self._approval_invocation(preview, canonical_tool="schedules.create")
        ticket = ApprovalService(self.store).issue(invocation, expires_in=expires_in, scope="allow_once")
        return {
            "approval_id": ticket["approval_id"],
            "state": ticket["state"],
            "scope": ticket["scope"],
            "canonical_tool": ticket["canonical_tool"],
            "expires_at": ticket["expires_at"],
            "preview_id": preview["preview_id"],
            "schedule_uid": preview["schedule_uid"],
            "params_summary": preview["params_summary"],
            "risk_summary": preview["payload"].get("risk_summary") if isinstance(preview["payload"].get("risk_summary"), dict) else {},
        }

    def issue_patch_approval(self, preview_id: str, schedule_uid: str, expires_in: int = 600) -> dict:
        preview = self._load_preview(preview_id)
        binding = self._revalidate_binding(schedule_uid)
        if binding["capability_id"] != preview["capability_id"]:
            raise ScheduleCapabilityRejected("preview capability does not match schedule binding")
        self._revalidate_preview(preview, mutation=True)
        invocation = self._approval_invocation(preview, canonical_tool="schedules.patch", schedule_uid=schedule_uid)
        ticket = ApprovalService(self.store).issue(invocation, expires_in=expires_in, scope="allow_once")
        return {
            "approval_id": ticket["approval_id"],
            "state": ticket["state"],
            "scope": ticket["scope"],
            "canonical_tool": ticket["canonical_tool"],
            "expires_at": ticket["expires_at"],
            "preview_id": preview["preview_id"],
            "schedule_uid": str(schedule_uid or ""),
            "params_summary": preview["params_summary"],
            "risk_summary": preview["payload"].get("risk_summary") if isinstance(preview["payload"].get("risk_summary"), dict) else {},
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
        if _stable_hash(self._params_for_preview(preview)) != payload.get("params_hash"):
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
        capability = self._refresh_installed_capability(str(capability_id or ""))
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

    def _refresh_installed_capability(self, capability_id: str) -> dict | None:
        if self.capability_refresh is not None:
            refreshed = self.capability_refresh(str(capability_id or ""))
            if refreshed is None:
                return None
            return refreshed
        return self.store.get_capability(str(capability_id or ""))

    def _params_for_preview(self, preview: dict) -> dict:
        params = self._preview_params.get(preview["preview_id"])
        if params is None and isinstance(preview.get("params"), dict) and preview["params"]:
            params = preview["params"]
        if params is None:
            raise ScheduleCapabilityRejected("approved schedule preview params are no longer available")
        return dict(params)

    def _binding_payload(self, preview: dict, capability: dict, approval_id: str, params: dict, *, state: str) -> dict:
        payload = preview["payload"]
        return {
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
            "params_summary": _params_summary(params, binding=True),
            "heartbeat_policy": payload.get("heartbeat_policy") if isinstance(payload.get("heartbeat_policy"), dict) else {},
            "state": state,
        }

    def _approval_invocation(
        self,
        preview: dict,
        *,
        canonical_tool: str,
        schedule_uid: str | None = None,
        approval_nonce: str | None = None,
    ) -> ToolInvocation:
        payload = preview["payload"]
        args = {
            "preview_id": preview["preview_id"],
            "schedule_uid": str(schedule_uid or preview["schedule_uid"]),
            "capability_id": preview["capability_id"],
            "adapter_id": payload["adapter_id"],
            "task_id": payload["task_id"],
            "capability_profile_hash": payload["capability_profile_hash"],
            "capability_node_hash": payload["capability_node_hash"],
            "task_execution_fingerprint": payload["task_execution_fingerprint"],
            "frequency": payload["frequency"],
            "time_of_day": payload["time_of_day"],
            "weekday": payload.get("weekday"),
            "title": payload["title"],
            "notify_channel": payload["notify_channel"],
            "params_hash": payload["params_hash"],
            "risk_summary": payload["risk_summary"],
            "prerequisites": payload["prerequisites"],
        }
        return ToolInvocation(
            session_id=preview["session_id"],
            turn_id=str(preview["payload"].get("turn_id") or preview["plan_id"].replace("plan:", "")),
            tool_call_id=f"{canonical_tool}:{preview['preview_id']}",
            tool_name=canonical_tool,
            canonical_tool=canonical_tool,
            args=args,
            risk=Risk(effect_level="remote_mutate", egress_level="business_detail"),
            task_execution_fingerprint=payload["task_execution_fingerprint"],
            approval_scope="allow_once",
            approval_nonce=approval_nonce,
        )

    def _consume_schedule_approval(
        self,
        preview: dict,
        approval_id: str,
        *,
        canonical_tool: str,
        schedule_uid: str | None = None,
    ) -> dict:
        approval_id = str(approval_id or "")
        try:
            ticket = self.store.get_approval(approval_id)
        except KeyError as exc:
            raise ScheduleCapabilityRejected("schedule approval not found") from exc
        if ticket.get("scope") != "allow_once" or ticket.get("decision") != "allow_once" or ticket.get("state") != "approved":
            raise ScheduleCapabilityRejected("schedule approval must be approved allow_once")
        invocation = self._approval_invocation(
            preview,
            canonical_tool=canonical_tool,
            schedule_uid=schedule_uid,
            approval_nonce=ticket.get("nonce") or "",
        )
        try:
            return ApprovalService(self.store).consume(approval_id, invocation)
        except (ApprovalAlreadyConsumed, ApprovalBindingMismatch, ApprovalExpired, ApprovalNotUsable, ApprovalError, KeyError) as exc:
            raise ScheduleCapabilityRejected("schedule approval is not usable for this preview") from exc
