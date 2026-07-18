from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from core import data_sink
from core import runtime_paths
from core import scheduler as sched_module
from core.agent.public_trace import redact_public


HeartbeatReviewConflictError = data_sink.HeartbeatReviewConflictError

ACTIVE_STATUSES = {"running", "pausing", "paused", "stopping", "awaiting_approval"}
FAILED_STATUSES = {"error", "rejected", "expired", "cancelled", "stopped"}
LOGIN_MARKERS = ("captcha", "login", "auth", "verification", "verify", "takeover")
BLOCKED_MARKERS = ("site_blocked", "manual", "manual_intervention", "blocked")
OUTPUT_REF_RE = re.compile(r"^outref-[A-Za-z0-9_-]{8,200}$")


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


def _safe_output_refs(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            value = parsed
        except Exception:
            value = [value]
    if not isinstance(value, list):
        return []
    refs: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if OUTPUT_REF_RE.match(text):
            refs.append(text)
    return refs


def _public_schedule(row: dict | None, next_run: str = "", next_run_source: str = "scheduler_projection_unavailable") -> dict:
    if not row:
        return {"next_run": "", "next_run_source": next_run_source}
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    return {
        "schedule_uid": str(row.get("schedule_uid") or ""),
        "adapter_id": str(row.get("adapter_id") or ""),
        "task_id": str(row.get("task_id") or ""),
        "title": str(row.get("title") or ""),
        "enabled": bool(row.get("enabled")),
        "frequency": str(row.get("frequency") or ""),
        "time_of_day": str(row.get("time_of_day") or ""),
        "weekday": row.get("weekday"),
        "params": redact_public(params),
        "last_run_id": row.get("last_run_id"),
        "last_instance_uid": str(row.get("last_instance_uid") or ""),
        "last_status": str(row.get("last_status") or ""),
        "last_triggered_at": str(row.get("last_triggered_at") or ""),
        "next_run": str(next_run or ""),
        "next_run_source": str(next_run_source or "scheduler_projection_unavailable"),
    }


class HeartbeatService:
    def __init__(self, data_root: str | Path | None = None):
        self.data_root = Path(data_root) if data_root is not None else None

    @contextmanager
    def _data_root_context(self):
        if self.data_root is None:
            yield
            return
        original = runtime_paths.data_root
        runtime_paths.data_root = lambda: self.data_root
        try:
            data_sink.init_db()
            yield
        finally:
            runtime_paths.data_root = original

    def review_schedule(self, schedule_uid: str, *, stale_after_seconds: int = 900) -> dict:
        uid = str(schedule_uid or "").strip()
        with self._data_root_context():
            schedule = data_sink.get_task_schedule_detail(uid)
            if not schedule:
                raise KeyError(uid)
            run = data_sink.get_run(int(schedule.get("last_run_id") or 0)) if schedule.get("last_run_id") else None
            if run is None:
                run = data_sink.get_latest_run(str(schedule.get("adapter_id") or ""), str(schedule.get("task_id") or ""))
            if run is None:
                review = self._record_review(
                    {
                        "schedule_uid": uid,
                        "adapter_id": str(schedule.get("adapter_id") or ""),
                        "task_id": str(schedule.get("task_id") or ""),
                        "status": str(schedule.get("last_status") or ""),
                        "classification": "never_run",
                        "severity": "info",
                        "action": "review",
                        "reason": "还没有运行记录；可以先 run_now 或等待下一次定时。",
                        "stale_after_seconds": stale_after_seconds,
                        "idempotency_key": f"heartbeat-review:schedule:{uid}:never-run",
                    }
                )
                return self._result(review, schedule=schedule, run=None)
        return self.review_run(
            run_id=run.get("id"),
            schedule_uid=uid,
            stale_after_seconds=stale_after_seconds,
        )

    def review_run(
        self,
        *,
        run_id: int | str | None = None,
        schedule_uid: str = "",
        adapter_id: str = "",
        task_id: str = "",
        stale_after_seconds: int = 900,
        idempotency_scope: str = "manual",
    ) -> dict:
        stale_after = max(1, int(stale_after_seconds or 900))
        with self._data_root_context():
            run = None
            if str(run_id or "").strip():
                run = data_sink.get_run(int(run_id))
            elif adapter_id and task_id:
                run = data_sink.get_latest_run(adapter_id, task_id)
            if not run:
                review = self._record_review(
                    {
                        "schedule_uid": schedule_uid,
                        "adapter_id": adapter_id,
                        "task_id": task_id,
                        "status": "",
                        "classification": "never_run",
                        "severity": "info",
                        "action": "review",
                        "reason": "还没有运行记录。",
                        "stale_after_seconds": stale_after,
                        "idempotency_key": f"heartbeat-review:{idempotency_scope}:{schedule_uid or adapter_id}:{task_id}:never-run",
                    }
                )
                return self._result(review, schedule=self._schedule_for(schedule_uid, run), run=None)
            schedule = self._schedule_for(schedule_uid, run)
            review_source = self._review_source_for_run(
                run,
                schedule_uid=str((schedule or {}).get("schedule_uid") or schedule_uid),
                stale_after_seconds=stale_after,
            )
            review = self._record_review(review_source)
            return self._result(review, schedule=schedule, run=run)

    def record_skipped_schedule(
        self,
        *,
        schedule_uid: str,
        instance_uid: str,
        adapter_id: str,
        task_id: str,
        conflict: dict | None = None,
        reason: str = "",
    ) -> dict:
        conflict_run_id = int((conflict or {}).get("id") or 0)
        source = {
            "schedule_uid": schedule_uid,
            "instance_uid": instance_uid,
            "run_id": conflict_run_id or None,
            "run_uid": str((conflict or {}).get("run_uid") or ""),
            "adapter_id": adapter_id,
            "task_id": task_id,
            "status": "skipped",
            "classification": "skipped",
            "severity": "info",
            "action": "skipped",
            "reason": str(reason or "同一任务已有活动运行，已跳过本次触发。"),
            "source_status": str((conflict or {}).get("status") or "running"),
            "source_phase": str((conflict or {}).get("phase") or ""),
            "idempotency_key": f"heartbeat-review:skip:{schedule_uid}:{instance_uid}:{conflict_run_id or 'none'}",
        }
        with self._data_root_context():
            review = self._record_review(source)
            schedule = self._schedule_for(schedule_uid, conflict or source)
        result = self._result(review, schedule=schedule, run=conflict)
        result["heartbeat_summary"]["conflict_run_id"] = conflict_run_id
        return result

    def record_orphaned_run(self, run: dict, *, reason: str = "backend_restart") -> dict:
        if not run:
            raise ValueError("run is required")
        source = {
            "run_id": int(run.get("id") or 0),
            "run_uid": str(run.get("run_uid") or ""),
            "adapter_id": str(run.get("adapter_id") or ""),
            "task_id": str(run.get("task_id") or ""),
            "status": "stopped",
            "classification": "orphaned",
            "severity": "warning",
            "action": "review",
            "reason": str(reason or "backend_restart"),
            "source_status": str(run.get("status") or ""),
            "source_phase": str(run.get("phase") or ""),
            "idempotency_key": f"heartbeat-review:orphan:{int(run.get('id') or 0)}:{run.get('started_at') or run.get('last_seen_at') or ''}",
        }
        with self._data_root_context():
            review = self._record_review(source)
        return self._result(review, schedule=self._schedule_for("", run), run=run)

    def _schedule_for(self, schedule_uid: str, run: dict | None) -> dict | None:
        uid = str(schedule_uid or "").strip()
        if uid:
            schedule = data_sink.get_task_schedule_detail(uid)
            if schedule:
                return schedule
        if run:
            rows = data_sink.list_task_schedules(
                adapter_id=str(run.get("adapter_id") or ""),
                task_id=str(run.get("task_id") or ""),
                include_archived=True,
                limit=1,
            )
            if rows:
                return rows[0]
        return None

    def _next_run_for(self, schedule: dict | None) -> tuple[str, str]:
        uid = str((schedule or {}).get("schedule_uid") or "").strip()
        if not uid:
            return "", "scheduler_projection_unavailable"
        try:
            for job in sched_module.list_jobs():
                if str(job.get("kind") or "") != "task_schedule":
                    continue
                if str(job.get("schedule_uid") or "") != uid:
                    continue
                next_run = str(job.get("next_run") or "")
                if next_run:
                    return next_run, "apscheduler"
                return "", "scheduler_projection_unavailable"
        except Exception:
            return "", "scheduler_projection_unavailable"
        return "", "scheduler_projection_unavailable"

    def _review_source_for_run(self, run: dict, *, schedule_uid: str = "", stale_after_seconds: int = 900) -> dict:
        status = str(run.get("status") or "")
        phase = str(run.get("phase") or "")
        error = str(run.get("error") or "")
        marker_text = f"{phase} {error}".lower()
        age = _age_seconds(str(run.get("last_seen_at") or ""))
        classification = "healthy"
        severity = "info"
        action = "review"
        reason = "最近心跳正常。"
        if status == "done":
            classification = "completed"
            action = "completed"
            reason = "最近一次运行已完成。"
        elif status in FAILED_STATUSES:
            classification = "failed"
            severity = "error"
            action = "review"
            reason = "最近一次运行未成功；需要查看任务日志或页面登录状态。"
        elif any(marker in marker_text for marker in LOGIN_MARKERS):
            classification = "require_login"
            severity = "warning"
            action = "login_required"
            reason = "页面需要登录、验证码或人工接管。"
        elif any(marker in marker_text for marker in BLOCKED_MARKERS):
            classification = "blocked"
            severity = "warning"
            action = "blocked"
            reason = "运行需要人工介入或站点已阻断。"
        elif status in ACTIVE_STATUSES and age is not None and age > stale_after_seconds:
            classification = "stale"
            severity = "warning"
            action = "blocked"
            reason = "运行心跳已超时；需要检查浏览器、登录态或停止后重跑。"
        elif status in ACTIVE_STATUSES and age is not None and age > max(60, stale_after_seconds // 2):
            classification = "slow"
            severity = "warning"
            action = "watch"
            reason = "运行心跳偏慢，继续观察。"
        output_refs = _safe_output_refs(run.get("output_files"))
        finished = run.get("finished_at") or run.get("last_seen_at") or run.get("started_at") or ""
        key_status = status or "unknown"
        key_suffix = finished if classification in {"completed", "failed"} else str(run.get("last_seen_at") or "")
        return {
            "schedule_uid": schedule_uid,
            "run_id": int(run.get("id") or 0),
            "run_uid": str(run.get("run_uid") or ""),
            "adapter_id": str(run.get("adapter_id") or ""),
            "task_id": str(run.get("task_id") or ""),
            "status": status,
            "classification": classification,
            "severity": severity,
            "action": action,
            "reason": reason,
            "heartbeat_age_seconds": age,
            "stale_after_seconds": stale_after_seconds,
            "output_ref": output_refs[0] if output_refs else "",
            "output_files": output_refs,
            "source_status": key_status,
            "source_phase": phase,
            "idempotency_key": f"heartbeat-review:run:{int(run.get('id') or 0)}:{key_status}:{key_suffix}",
        }

    def _record_review(self, source: dict) -> dict:
        return data_sink.record_agent_heartbeat_review(source)

    def _result(self, review: dict, *, schedule: dict | None, run: dict | None) -> dict:
        heartbeat = {
            "review_id": str(review.get("review_id") or ""),
            "classification": str(review.get("classification") or ""),
            "status": str(review.get("status") or ""),
            "severity": str(review.get("severity") or "info"),
            "action": str(review.get("action") or ""),
            "reason": str(redact_public(review.get("reason") or "")),
            "run_id": review.get("run_id"),
            "run_uid": str(review.get("run_uid") or ""),
            "phase": str(review.get("source_phase") or ""),
            "heartbeat_age_seconds": review.get("heartbeat_age_seconds"),
            "stale_after_seconds": review.get("stale_after_seconds"),
            "created_at": str(review.get("created_at") or ""),
            "output_ref": str(review.get("output_ref") or ""),
        }
        if review.get("schedule_uid"):
            heartbeat["schedule_uid"] = str(review.get("schedule_uid") or "")
        task_run = {}
        if run:
            refs = _safe_output_refs(run.get("output_files"))
            task_run = {
                "run_id": run.get("id"),
                "run_uid": str(run.get("run_uid") or ""),
                "adapter_id": str(run.get("adapter_id") or ""),
                "task_id": str(run.get("task_id") or ""),
                "status": str(run.get("status") or ""),
                "phase": str(run.get("phase") or ""),
                "current_row": int(run.get("current_row") or 0),
                "records_count": int(run.get("records_count") or 0),
                "last_seen_at": str(run.get("last_seen_at") or ""),
                "heartbeat_age_seconds": _age_seconds(str(run.get("last_seen_at") or "")),
                "output_ref": refs[0] if refs else "",
                "output_files": refs,
                "error": str(redact_public(run.get("error") or ""))[:500],
            }
        next_run, next_run_source = self._next_run_for(schedule)
        schedule_summary = _public_schedule(schedule, next_run=next_run, next_run_source=next_run_source)
        return {
            "review_id": heartbeat["review_id"],
            "classification": heartbeat["classification"],
            "severity": heartbeat["severity"],
            "action": heartbeat["action"],
            "schedule_uid": schedule_summary.get("schedule_uid", ""),
            "run_id": heartbeat.get("run_id"),
            "heartbeat_summary": heartbeat,
            "schedule_summary": schedule_summary,
            "task_run_summary": task_run,
            "next_run": schedule_summary.get("next_run", ""),
            "next_run_source": schedule_summary.get("next_run_source", "scheduler_projection_unavailable"),
            "output_ref": heartbeat.get("output_ref", ""),
        }
