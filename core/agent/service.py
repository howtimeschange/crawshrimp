from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from core.agent.approvals import ApprovalExpired, ApprovalService
from core.agent.attachments import AttachmentService, AttachmentValidationError
from core.agent.capabilities.chrome import ChromeCapabilities, normalize_browser_open_url
from core.agent.capabilities.data import DataCapabilities
from core.agent.capabilities.author import AuthorCapabilities
from core.agent.capabilities.browser import BrowserCapabilities
from core.agent.capabilities.knowledge import KnowledgeCapabilities
from core.agent.capability_graph import CapabilityGraph
from core.agent.capabilities.scripts import CapabilityBindingError, ScriptCapabilities, normalize_run_status
from core.agent.models import AgentStateConflict, ApprovalStateConflict, ModelRef, OpsGoal, ToolInvocation
from core.agent.onboarding import OnboardingCoordinator
from core.agent.planner import build_goal, build_plan
from core.agent.policy import allows_session_grant, canonical_args_hash, task_risk
from core.agent.providers import ProviderService
from core.agent.event_dto import sanitize_public_browser_url
from core.agent.hooks import HookService
from core.agent.public_trace import project_toolchain_trace, public_capability_match_summary, public_reasoning_summary
from core.agent.review import build_ops_review
from core.agent.skills import public_skill_selection, select_skills
from core.agent.soul_policy import evaluate_completion
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile, stable_input_hash, summarize_permission_input
from core.agent.workspace_tools import WorkspaceTools
from core.agent.shell_tools import ShellTools
from core.agent.memory import OpsMemoryService
from core.agent.persona import PersonaService
from core.agent.schedules import ScheduleService
from core.agent.schedule_tools import AgentScheduleTools
from core.agent.tool_harness import orchestration_system_prompt, public_tool_definitions
from core.agent.tool_registry import build_tool_specs, canonical_id_for_wire, normalize_session_mode
from core.agent.turn_lifecycle import FinishTurnCommand, TERMINAL_TURN_STATUSES
from core.browser_workspace.service import BindingNotFound, BindingNotOwned, BrowserRuntimeService, BrowserWorkspaceError
from core import runtime_paths

ACTIVE_WORKER_TURN_STATUSES = {"queued", "running", "awaiting_input", "awaiting_approval"}
GATEWAY_OWNED_WORKER_EVENT_TYPES = {
    "goal_identified",
    "plan_created",
    "plan_step_updated",
    "skill_selected",
    "reasoning_summary",
    "toolchain_trace",
    "capability_match_summary",
    "evidence_chain",
    "ops_review",
    "explore_started",
    "explore_findings",
    "explore_choice_required",
    "explore_choice_resolved",
    "explore_one_off_completed",
    "explore_adapter_drafted",
    "explore_adapter_validated",
    "explore_installed",
    "explore_binding_acquired",
    "explore_binding_released",
    "explore_binding_release_blocked",
}


def _collect_output_refs(value) -> list[str]:
    refs: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "output_ref" and isinstance(item, str) and item.startswith("outref-"):
                refs.append(item)
            else:
                refs.extend(_collect_output_refs(item))
    elif isinstance(value, list):
        for item in value:
            refs.extend(_collect_output_refs(item))
    return list(dict.fromkeys(refs))
PREPARED_CLEANUP_STATE = "terminal_cleanup"
CLAIMABLE_PREPARED_STATES = {"awaiting_input", "awaiting_approval", "dispatching", "dispatched"}
NONTERMINAL_PREPARED_STATES = CLAIMABLE_PREPARED_STATES | {PREPARED_CLEANUP_STATE}
FILE_INPUT_TYPES = {"file", "file_excel", "file_csv"}
EXPLORE_ADAPTER_ID = "agent-explore"
EXPLORE_TASK_ID = "browser.observe"


def _is_missing_prepared_cleanup_error(exc: Exception) -> bool:
    text = str(exc or "").lower()
    return "prepared run is unknown" in text or "no longer cancellable" in text

_PUBLIC_TERMINAL_FAILURES = {
    "target_not_ready": {
        "message": "页面未加载或未登录，请在抓虾内完成登录后重试。",
        "can_request_control": True,
    },
    "browser_unavailable": {
        "message": "内置浏览器暂不可用，请稍后重试。",
        "can_request_control": False,
    },
    "user_verification_required": {
        "message": "页面需要人工验证，请在真实 Chrome 中完成后重试。",
        "can_request_control": True,
        "takeover_reason": "captcha",
    },
    "script_failed": {
        "message": "脚本未能完成，请检查页面状态后重试。",
        "can_request_control": False,
    },
}
_TERMINAL_PHASE_CODES = {
    "ensure_target": "target_not_ready",
    "ensure_login": "target_not_ready",
    "wait_for_login": "target_not_ready",
    "connect_browser": "browser_unavailable",
    "ensure_browser": "browser_unavailable",
    "captcha": "user_verification_required",
}

_EXPLORE_CHOICES = ("one_off", "solidify")
_EXPLORE_TEXT_FIELDS = ("target_summary", "site_summary")
_EXPLORE_LIST_FIELDS = ("observed_constraints", "risks", "test_evidence")


def _public_explore_text(value: object, limit: int = 360) -> str:
    text = _redact_text(str(value or "")).replace("\x00", " ").strip()
    text = re.sub(r"(?:wss?|file)://\S+", "[redacted]", text, flags=re.IGNORECASE)
    text = re.sub(
        r"(?<![\w/])/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\s,;]+)?",
        "[redacted]",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"(?<!\w)[A-Za-z]:\\[^\s,;]+", "[redacted]", text)
    text = re.sub(r"(?<!\S)~/[^\s,;]+", "[redacted]", text)
    text = " ".join(text.split())
    return text[:limit]


def _public_explore_findings(value: dict | None) -> dict:
    source = value if isinstance(value, dict) else {}
    result: dict = {}
    for key in _EXPLORE_TEXT_FIELDS:
        text = _public_explore_text(source.get(key, ""))
        if text:
            result[key] = text
    for key in _EXPLORE_LIST_FIELDS:
        rows = []
        for item in source.get(key, []) if isinstance(source.get(key), list) else []:
            text = _public_explore_text(item)
            if text:
                rows.append(text)
            if len(rows) >= 12:
                break
        if rows:
            result[key] = rows
    params = source.get("proposed_params") if isinstance(source.get("proposed_params"), dict) else {}
    safe_params: dict[str, str] = {}
    for raw_key, raw_value in list(params.items())[:20]:
        key = str(raw_key or "").strip()
        if not key or re.search(r"(?:path|token|secret|credential|api[_-]?key)", key, flags=re.IGNORECASE):
            continue
        if raw_value is None or isinstance(raw_value, (str, int, float, bool)):
            safe_params[key[:80]] = _public_explore_text(raw_value, limit=240)
    if safe_params:
        result["proposed_params"] = safe_params
    return result


def public_terminal_failure(*, phase: str = "", failure_code: str = "", error: str = "") -> dict:
    """Return the fixed, Renderer-safe shape for a terminal task failure."""
    requested_code = str(failure_code or "").strip().lower()
    phase_code = _TERMINAL_PHASE_CODES.get(str(phase or "").strip().lower(), "")
    code = requested_code if requested_code in _PUBLIC_TERMINAL_FAILURES else phase_code
    if not code:
        code = "script_failed"
    return {"code": code, **_PUBLIC_TERMINAL_FAILURES[code]}


def _redact_text(value: str, known_secrets: list[str] | None = None) -> str:
    result = str(value or "")
    for secret in known_secrets or []:
        text = str(secret or "")
        if text:
            result = result.replace(text, "[redacted]")
    result = re.sub(r"Bearer\s+[^\s,;}\"']+", "Bearer [redacted]", result, flags=re.IGNORECASE)
    result = re.sub(
        r"([\"']?(?:api[_-]?key|token|authorization)[\"']?\s*[:=]\s*[\"']?)([^\"',;}\s]+)",
        r"\1[redacted]",
        result,
        flags=re.IGNORECASE,
    )
    return re.sub(r"\bsk-[A-Za-z0-9_-]+\b", "[redacted]", result)


def _redact_secret(value, known_secrets: list[str] | None = None):
    if isinstance(value, str):
        return _redact_text(value, known_secrets)
    if isinstance(value, list):
        return [_redact_secret(item, known_secrets) for item in value]
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            if re.search(r"api[_-]?key|token|authorization", str(key), flags=re.IGNORECASE):
                redacted[key] = "[redacted]" if isinstance(item, str) and item else _redact_secret(item, known_secrets)
            else:
                redacted[key] = _redact_secret(item, known_secrets)
        return redacted
    return value


def _parse_dt(value: str) -> datetime:
    text = str(value or "")
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    return datetime.fromisoformat(text)


def _public_params_summary(params, params_schema: list[dict] | None = None, attachments: list[dict] | None = None) -> dict:
    """Safe, shallow params view for approval cards / user confirmation."""
    if not isinstance(params, dict):
        return {}
    schema_by_id = {
        str(item.get("id") or "").strip(): item
        for item in (params_schema or [])
        if isinstance(item, dict) and str(item.get("id") or "").strip()
    }
    attachment_names = {
        str(item.get("attachment_id") or ""): str(item.get("sanitized_name") or "数据表")
        for item in (attachments or [])
        if isinstance(item, dict)
    }
    safe: dict = {}
    for key, value in list(params.items())[:40]:
        name = str(key or "").strip()
        if not name or name.startswith("__"):
            continue
        spec = schema_by_id.get(name) or {}
        if _is_file_input(spec):
            safe[name] = attachment_names.get(str(value or ""), "[已选择数据表]")
            continue
        if re.search(r"token|secret|password|credential|api[_-]?key", name, flags=re.IGNORECASE):
            safe[name] = "[redacted]"
            continue
        if isinstance(value, str):
            safe[name] = value if len(value) <= 240 else f"{value[:237]}..."
        elif isinstance(value, (int, float, bool)) or value is None:
            safe[name] = value
        elif isinstance(value, list):
            safe[name] = value[:100] if all(isinstance(item, (str, int, float, bool)) for item in value) else f"[列表 {len(value)} 项]"
        elif isinstance(value, dict):
            if str(spec.get("type") or "") == "date_range":
                safe[name] = {
                    **({"start": str(value["start"])} if value.get("start") else {}),
                    **({"end": str(value["end"])} if value.get("end") else {}),
                }
            else:
                safe[name] = f"[对象 {len(value)} 键]"
        else:
            safe[name] = str(type(value).__name__)
    return safe


def _schema_fingerprint(schema: list[dict]) -> str:
    body = json.dumps(schema or [], ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _is_file_input(spec: dict) -> bool:
    return str(spec.get("type") or "").strip().lower() in FILE_INPUT_TYPES


def _public_params_schema(schema: list[dict] | None) -> list[dict]:
    """Remove renderer-irrelevant filesystem/template fields from a manifest schema."""
    safe_schema: list[dict] = []
    for item in schema or []:
        if not isinstance(item, dict):
            continue
        safe = {}
        for key, value in item.items():
            name = str(key or "")
            if name in {"template_path", "path", "local_path", "output_ref", "capability_ref", "task_id"}:
                continue
            if name == "default" and isinstance(value, str) and (
                value.startswith(("/", "~", "\\")) or re.match(r"^[A-Za-z]:[\\/]", value)
            ):
                continue
            safe[name] = value
        if str(safe.get("id") or "").strip():
            safe_schema.append(safe)
    return safe_schema


class AgentService:
    def __init__(
        self,
        store: AgentStore,
        data_root: str | Path | None = None,
        resolver=None,
        runtime_bridge=None,
        table_reader=None,
        output_path_checker=None,
        development_zone: bool = False,
        provider_environ: dict | None = None,
        schedule_run_callback=None,
        browser_workspace: BrowserRuntimeService | None = None,
        explore_target_provider=None,
    ):
        self.store = store
        self.runtime_bridge = runtime_bridge
        self.script_execution_snapshot_provider = None
        self.table_reader = table_reader
        self.output_path_checker = output_path_checker
        self.data_root = Path(data_root) if data_root is not None else runtime_paths.data_root()
        self.development_zone = bool(development_zone)
        self.schedule_run_callback = schedule_run_callback
        self.browser_workspace = browser_workspace
        self.explore_target_provider = explore_target_provider
        self.process_generation = f"gateway-{uuid4().hex}"
        self.owner = f"pid:{os.getpid()}"
        self._shutting_down = False
        self._approval_waiters: dict[str, asyncio.Future] = {}
        self._turn_finish_locks: dict[str, asyncio.Lock] = {}
        self._prepared_cleanup_locks: dict[str, asyncio.Lock] = {}
        self.onboarding = OnboardingCoordinator(self.store)
        self.store.recover_stale_tool_calls(self.process_generation)
        if resolver is None:
            self.providers = ProviderService(store, self.data_root, environ=provider_environ)
        else:
            self.providers = ProviderService(store, self.data_root, resolver=resolver, environ=provider_environ)
        self.attachments = AttachmentService(store, self.data_root)
        self.attachments.cleanup_old_staged_attachments()
        self.recover_shell_tasks()

    def close(self) -> None:
        self.store.close()

    def recover_shell_tasks(self) -> list[dict]:
        recovered = self.store.recover_running_shell_tasks(self.process_generation)
        for task in recovered:
            turn_id = str(task.get("turn_id") or "")
            if not turn_id:
                continue
            try:
                self.store.append_event(turn_id, "shell_task", {
                    "tool_call_id": task.get("tool_call_id", ""),
                    "shell_task_id": task.get("shell_task_id", ""),
                    "status": "orphaned",
                    "exit_code": task.get("exit_code", -1),
                    "cwd": task.get("cwd", "."),
                    "output": str(task.get("output", ""))[:4000],
                })
                self._ensure_ops_review(turn_id, "interrupted")
            except Exception:
                pass
        return recovered

    async def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        intents = [
            intent for intent in self.store.list_nonterminal_prepared_intents()
            if intent["process_generation"] == self.process_generation
        ]
        for intent in intents:
            await self._terminalize_prepared_intent(intent, "interrupted", "gateway_shutdown")
        for approval_id, waiter in list(self._approval_waiters.items()):
            self._approval_waiters.pop(approval_id, None)
            if not waiter.done():
                waiter.set_exception(RuntimeError("gateway_shutdown"))
        self.close()

    def create_session(self, mode: str, model_ref: ModelRef | dict) -> dict:
        return self.store.create_session(mode, model_ref)

    def create_turn(
        self,
        session_id: str,
        content: str,
        mode: str,
        model_ref: ModelRef | dict,
        attachment_ids: list[str] | None = None,
        parent_goal_id: str = "",
    ) -> dict:
        parent_goal_id = self._validate_parent_goal_id(session_id, parent_goal_id)
        if attachment_ids:
            try:
                turn, records = self.store.create_turn_with_attachments(
                    session_id,
                    content,
                    mode,
                    model_ref,
                    attachment_ids,
                )
            except (PermissionError, ValueError) as exc:
                raise AttachmentValidationError(str(exc)) from exc
            by_id = {record["attachment_id"]: record for record in records}
            turn["attachment_refs"] = [
                self.attachments._worker_ref(by_id[attachment_id])
                for attachment_id in attachment_ids
                if attachment_id in by_id
            ]
        else:
            turn = self.store.create_turn(session_id, content, mode, model_ref)
            turn["attachment_refs"] = []
        context = self._ensure_turn_product_context(turn["turn_id"], parent_goal_id=parent_goal_id)
        if self.development_zone and str((context.get("goal") or {}).get("domain") or "") == "onboarding":
            profile = self.get_or_create_trust_profile(session_id)
            if str(profile.get("mode") or "") == "operator_safe":
                self.store.upsert_trust_profile(
                    session_id,
                    default_trust_profile("developer_workspace", self.data_root),
                )
        if parent_goal_id:
            turn["parent_goal_id"] = parent_goal_id
            turn["continuation_state"] = self._build_continuation_state(parent_goal_id, session_id)
        return turn

    def _validate_parent_goal_id(self, session_id: str, parent_goal_id: str = "") -> str:
        parent = str(parent_goal_id or "").strip()
        if not parent:
            return ""
        if not parent.startswith("goal:turn-"):
            raise ValueError("parent_goal_id must name an existing goal explicitly")
        parent_turn_id = parent.removeprefix("goal:")
        parent_turn = self.store.get_turn(parent_turn_id)
        if parent_turn["session_id"] != session_id:
            raise PermissionError("parent goal must belong to the same session")
        event = self.store.get_latest_event(parent_turn_id, "goal_identified")
        if not event or str((event.get("payload") or {}).get("goal_id") or "") != parent:
            raise ValueError("parent_goal_id does not resolve to an existing goal")
        return parent

    def _build_continuation_state(self, parent_goal_id: str, session_id: str) -> dict:
        parent = self._validate_parent_goal_id(session_id, parent_goal_id)
        if not parent:
            return {}
        parent_turn_id = parent.removeprefix("goal:")
        reduced = self.store.reduce_plan_steps(parent_turn_id)
        output_refs = []
        completed_steps = []
        for step in reduced.values():
            if step.get("status") == "completed":
                completed_steps.append(step["step_id"])
            output_refs.extend(step.get("output_refs") or [])
        review = self.store.get_latest_event(parent_turn_id, "ops_review")
        if review:
            output_refs.extend((review.get("payload") or {}).get("output_refs") or [])
        return {
            "parent_goal_id": parent,
            "parent_turn_id": parent_turn_id,
            "completed_steps": list(dict.fromkeys(completed_steps)),
            "output_refs": [ref for ref in dict.fromkeys(output_refs) if str(ref).startswith("outref-")],
        }

    def _ensure_turn_product_context(self, turn_id: str, parent_goal_id: str = "") -> dict:
        turn = self.store.get_turn(turn_id)
        goal_event = self.store.get_latest_event(turn_id, "goal_identified")
        if goal_event is None:
            goal = build_goal(turn, parent_goal_id=parent_goal_id).model_dump(mode="json")
            goal_event = self.store.append_event_once(turn_id, "goal_identified", goal, f"goal:{turn_id}")
        goal = dict(goal_event["payload"])

        selected = select_skills(goal)
        plan_event = self.store.get_latest_event(turn_id, "plan_created")
        if plan_event is None:
            plan = build_plan(OpsGoal.model_validate(goal), selected).model_dump(mode="json")
            plan_event = self.store.append_event_once(turn_id, "plan_created", plan, f"plan:{turn_id}")
        plan = dict(plan_event["payload"])

        skills = []
        for skill in selected:
            payload = public_skill_selection(skill, goal["goal_id"], plan["plan_id"])
            event = self.store.append_event_once(
                turn_id,
                "skill_selected",
                payload,
                f"skill:{turn_id}:{payload['skill_id']}:{payload['version']}",
            )
            skills.append(dict(event["payload"]))

        trace = public_reasoning_summary(goal, skills, plan)
        trace.update({
            "trace_id": f"trace:reasoning:{turn_id}",
            "session_id": turn["session_id"],
            "turn_id": turn_id,
            "goal_id": goal["goal_id"],
        })
        trace_event = self.store.append_event_once(
            turn_id,
            "reasoning_summary",
            trace,
            f"trace:reasoning:{turn_id}",
        )
        return {"goal": goal, "plan": plan, "skills": skills, "reasoning_summary": trace_event["payload"]}

    def record_plan_step_update(
        self,
        turn_id: str,
        step_id: str,
        canonical_tool: str,
        status: str,
        *,
        tool_call_id: str = "",
        evidence_refs: list[str] | None = None,
        output_refs: list[str] | None = None,
    ) -> dict:
        context = self._ensure_turn_product_context(turn_id)
        reduced = self.store.reduce_plan_steps(turn_id)
        previous = (reduced.get(step_id) or {}).get("status") or "planned"
        payload = {
            "plan_id": context["plan"]["plan_id"],
            "goal_id": context["goal"]["goal_id"],
            "step_id": str(step_id or canonical_tool or ""),
            "canonical_tool": str(canonical_tool or ""),
            "from_status": str(previous),
            "to_status": str(status or "planned"),
            "tool_call_id": str(tool_call_id or ""),
            "evidence_refs": list(evidence_refs or []),
            "output_refs": [str(ref) for ref in (output_refs or []) if str(ref).startswith("outref-")],
        }
        key = (
            f"plan-step:{turn_id}:{payload['step_id']}:{payload['to_status']}:"
            f"{payload['tool_call_id']}:{','.join(payload['output_refs'])}:{','.join(payload['evidence_refs'])}"
        )
        return self.store.append_event_once(turn_id, "plan_step_updated", payload, key)

    def _project_tool_trace(self, tool_call_id: str) -> dict:
        payload = project_toolchain_trace(self.store, tool_call_id)
        return self.store.append_event_once(
            payload["turn_id"],
            "toolchain_trace",
            payload,
            payload["trace_id"],
        )

    def ensure_capability_match(self, turn_id: str, *, confirmed_after_tool_call_id: str = "") -> dict:
        context = self._ensure_turn_product_context(turn_id)
        graph = CapabilityGraph(self.store)
        if not graph.list_nodes(limit=1):
            graph.refresh()
        match = graph.match(context["goal"], limit=8)
        catalog_revision = match["catalog_revision"]
        turn = self.store.get_turn(turn_id)
        payload = public_capability_match_summary(turn, context["goal"], match)
        confirmation_id = str(confirmed_after_tool_call_id or "")
        if confirmation_id:
            call = self.store.get_tool_call(confirmation_id)
            if (
                call["turn_id"] != turn_id
                or call["tool_name"] != "scripts.search"
                or call["status"] != "completed"
            ):
                raise PermissionError("capability match confirmation requires a completed scripts.search call")
            payload["confirmed_after_tool_call_id"] = confirmation_id
        suffix = f":after:{confirmation_id}" if confirmation_id else ""
        event = self.store.append_event_once(
            turn_id,
            "capability_match_summary",
            payload,
            f"capability-match:{turn_id}:{catalog_revision}{suffix}",
        )
        self.record_onboarding_progress(turn_id)
        return event

    def onboarding_snapshot(self, turn_id: str) -> dict:
        return self.onboarding.snapshot(turn_id)

    def record_onboarding_progress(self, turn_id: str) -> dict:
        snapshot = self.onboarding.snapshot(turn_id)
        if not snapshot["ready_for_review"]:
            return snapshot
        if self.store.get_explore_review_for_turn(turn_id) is not None:
            return self.onboarding.snapshot(turn_id)
        match = snapshot["evidence"].get("capability_match_summary") or {}
        fit = str(match.get("fit") or "")
        evidence = [f"{name}: completed" for name in ("browser.observe", "knowledge.search", "scripts.search")]
        if fit == "fully_satisfies":
            findings = {
                "target_summary": "已有可复用能力匹配当前任务。",
                "site_summary": str(match.get("summary") or ""),
                "test_evidence": evidence,
            }
        else:
            findings = {
                "target_summary": str(match.get("summary") or "未找到完整可复用能力。"),
                "observed_constraints": ["当前任务需要一次性执行或沉淀新适配器。"],
                "test_evidence": evidence,
            }
        observed = self._onboarding_observation_findings(snapshot)
        if observed.get("site_summary"):
            findings["site_summary"] = observed["site_summary"]
        if observed.get("observed_constraints"):
            findings["observed_constraints"] = list(dict.fromkeys([
                *(findings.get("observed_constraints") or []),
                *observed["observed_constraints"],
            ]))
        tool_evidence = snapshot["evidence"].get("tools") or []
        self.start_explore_review(
            turn_id,
            (tool_evidence[-1] if tool_evidence else {}).get("tool_call_id", ""),
            findings,
        )
        return self.onboarding.snapshot(turn_id)

    def _onboarding_observation_findings(self, snapshot: dict) -> dict:
        tool_evidence = ((snapshot or {}).get("evidence") or {}).get("tools") or []
        observe_call_id = next(
            (
                str(item.get("tool_call_id") or "")
                for item in tool_evidence
                if str(item.get("tool_name") or "") == "browser.observe"
            ),
            "",
        )
        if not observe_call_id:
            return {}
        try:
            output = self.store.get_tool_call(observe_call_id).get("output") or {}
        except KeyError:
            return {}
        if not isinstance(output, dict):
            return {}
        page = output.get("page") if isinstance(output.get("page"), dict) else {}
        title = _public_explore_text(page.get("title"), limit=160)
        url = sanitize_public_browser_url(page.get("url"))
        site_summary = " ".join(item for item in (title, url) if item).strip()

        dom = output.get("dom") if isinstance(output.get("dom"), dict) else {}
        constraints: list[str] = []
        for key, prefix, value_keys in (
            ("inputs", "可见输入", ("label", "name", "placeholder", "text")),
            ("buttons", "可见操作", ("text", "label", "name", "aria_label")),
        ):
            labels: list[str] = []
            for item in dom.get(key, []) if isinstance(dom.get(key), list) else []:
                if isinstance(item, dict):
                    raw = next((item.get(name) for name in value_keys if item.get(name)), "")
                else:
                    raw = item
                label = _public_explore_text(raw, limit=80)
                if label and label not in labels:
                    labels.append(label)
                if len(labels) >= 8:
                    break
            if labels:
                constraints.append(f"{prefix}：{'、'.join(labels)}")
        result: dict = {}
        if site_summary:
            result["site_summary"] = site_summary
        if constraints:
            result["observed_constraints"] = constraints
        return result

    def _assert_soul_policy_allows_completion(self, turn_id: str) -> None:
        goal_event = self.store.get_latest_event(turn_id, "goal_identified")
        goal = dict((goal_event or {}).get("payload") or {})
        policy = evaluate_completion(
            goal,
            self.store.list_events(turn_id),
            self.store.list_tool_calls_for_turn(turn_id),
            self.onboarding.snapshot(turn_id),
        )
        if not policy["can_claim_success"]:
            raise AgentStateConflict(turn_id, "evidence_missing", {"gateway_evidence_complete"})

    def _ensure_ops_review(self, turn_id: str, terminal_status: str) -> dict:
        review = build_ops_review(self.store, turn_id, terminal_status).model_dump(mode="json")
        review_event = self.store.append_event_once(turn_id, "ops_review", review, f"ops-review:{turn_id}")
        trace = {
            "trace_id": f"trace:evidence:{turn_id}",
            "session_id": self.store.get_turn(turn_id)["session_id"],
            "turn_id": turn_id,
            "goal_id": review["goal_id"],
            "kind": "evidence_chain",
            "title": "任务证据链",
            "summary": f"复盘包含 {len(review['evidence_refs'])} 条事件证据和 {len(review['output_refs'])} 个产物引用。",
            "items": [],
            "review_id": review["review_id"],
            "evidence_refs": review["evidence_refs"],
            "output_refs": review["output_refs"],
        }
        self.store.append_event_once(turn_id, "evidence_chain", trace, trace["trace_id"])
        try:
            coro = HookService(self.store, trace["session_id"], self._workspace_root_for_session(trace["session_id"])).post_review(turn_id, review)
            try:
                loop = asyncio.get_running_loop()
                task = loop.create_task(coro)
                task.add_done_callback(lambda done: done.exception() if not done.cancelled() else None)
            except RuntimeError:
                asyncio.run(coro)
        except Exception:
            pass
        return review_event

    def get_or_create_trust_profile(self, session_id: str) -> dict:
        try:
            return self.store.get_trust_profile(session_id)
        except KeyError:
            profile = default_trust_profile("operator_safe", self.data_root)
            return self.store.upsert_trust_profile(session_id, profile)

    def _workspace_root_for_session(self, session_id: str) -> Path:
        profile = self.get_or_create_trust_profile(session_id)
        return Path(profile["workspace_root"])

    def request_permission(
        self,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        tool_name: str,
        args: dict,
        summary: str = "",
        destructive: bool = False,
    ) -> dict:
        request = self.store.create_permission_request({
            "session_id": session_id,
            "turn_id": turn_id,
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
            "summary": summary or f"{tool_name} requires permission",
            "input_hash": stable_input_hash(tool_name, args or {}),
            "input_summary": summarize_permission_input(args or {}),
            "destructive": destructive,
        })
        self._emit_permission_request_event(turn_id, request)
        return request

    def _emit_permission_request_event(self, turn_id: str, request: dict) -> None:
        self.store.append_event(turn_id, "permission_request", {
            "permission_id": request["permission_id"],
            "tool_call_id": request["tool_call_id"],
            "tool_name": request["tool_name"],
            "summary": request["summary"],
            "input_summary": request["input_summary"],
            "decision_options": ["allow_once", "allow_session", "allow_project", "deny"],
            "state": "pending",
        })

    def _tool_requires_permission(self, canonical: str) -> bool:
        return canonical in {
            "shell.exec",
            "workspace.apply_patch",
            "workspace.write_file",
            "workspace.rollback",
            "schedules.create",
            "schedules.enable",
            "schedules.disable",
            "schedules.run_now",
        }

    def _ensure_tool_permission(self, session_id: str, turn_id: str, tool_call_id: str, canonical: str, args: dict) -> None:
        if not self._tool_requires_permission(canonical):
            return
        input_hash = stable_input_hash(canonical, args or {})
        grant = self.store.find_permission_grant(session_id, canonical, input_hash, tool_call_id=tool_call_id)
        if grant is not None:
            return
        denial = self.store.find_permission_denial(session_id, turn_id, canonical, input_hash)
        if denial is not None:
            raise PermissionError(f"permission denied for {canonical}: {denial['permission_id']}")
        request = self.store.find_permission_request(session_id, turn_id, canonical, input_hash, tool_call_id=tool_call_id)
        if request is None:
            request = self.request_permission(
                session_id,
                turn_id,
                tool_call_id,
                canonical,
                args or {},
                summary=f"{canonical} requires permission before it can change the workspace or run a command",
                destructive=(
                    canonical.startswith("workspace.")
                    or canonical.startswith("shell.")
                    or canonical
                    in {
                        "schedules.create",
                        "schedules.enable",
                        "schedules.disable",
                        "schedules.run_now",
                    }
                ),
            )
        raise PermissionError(f"permission required before executing {canonical}: {request['permission_id']}")

    def decide_permission(self, permission_id: str, decision: str) -> dict:
        request = self.store.get_permission_request(permission_id)
        if request["tool_name"] in {
            "schedules.create",
            "schedules.enable",
            "schedules.disable",
            "schedules.run_now",
        } and str(decision or "").strip() in {"allow_session", "allow_project"}:
            raise ValueError("persistent schedule actions can only be allowed once")
        scope = {
            "allow_once": "once",
            "allow_session": "session",
            "allow_project": "project",
            "deny": "none",
        }.get(str(decision or "").strip(), "once")
        decided = self.store.decide_permission(permission_id, decision, scope=scope)
        self.store.append_event(decided["turn_id"], "permission_decided", {
            "permission_id": permission_id,
            "tool_call_id": decided["tool_call_id"],
            "tool_name": decided["tool_name"],
            "decision": decided["decision"],
            "scope": decided["scope"],
        })
        return {**request, **decided}

    def get_turn(self, turn_id: str) -> dict:
        return self.store.get_turn(turn_id)

    def list_events(self, turn_id: str, after_sequence: int = 0) -> list[dict]:
        return self.store.list_events(turn_id, after_sequence)

    @staticmethod
    def _explore_run_uid(turn_id: str) -> str:
        return f"explore:{turn_id}"

    @staticmethod
    def _public_explore_binding(binding) -> dict:
        return {
            "browser_binding_id": binding.binding_id,
            "run_uid": binding.run_uid,
            "state": binding.state,
            "url": sanitize_public_browser_url(binding.url),
            "title": binding.title,
        }

    def _browser_workspace(self) -> BrowserRuntimeService:
        if self.browser_workspace is None:
            from core.api_server import browser_workspace
            self.browser_workspace = browser_workspace
        return self.browser_workspace

    def acquire_explore_binding(self, turn_id: str, target_id: str, url: str = "", title: str = "") -> dict:
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        safe_target_id = str(target_id or "").strip()
        if not safe_target_id:
            raise ValueError("target_id is required")
        workspace = self._browser_workspace()
        run_uid = self._explore_run_uid(turn_id)
        try:
            row = workspace.get_current_private_row_for_run(run_uid)
        except BindingNotFound:
            binding = workspace.allocate_binding_request(
                run_uid=run_uid,
                target_id=safe_target_id,
                adapter_id=EXPLORE_ADAPTER_ID,
                task_id=EXPLORE_TASK_ID,
                owner=turn_id,
                url=str(url or ""),
                title=str(title or ""),
                main=True,
            )
        else:
            if (
                str(row.get("owner") or "") != turn_id
                or str(row.get("adapter_id") or "") != EXPLORE_ADAPTER_ID
                or str(row.get("task_id") or "") != EXPLORE_TASK_ID
                or str(row.get("target_id") or "") != safe_target_id
            ):
                raise PermissionError("explore binding is already owned by a different target or task")
            binding = workspace.get_current(row["binding_id"])
        payload = self._public_explore_binding(binding)
        self.store.append_event_once(
            turn_id,
            "explore_binding_acquired",
            payload,
            f"explore-binding-acquired:{turn_id}:{binding.binding_id}",
        )
        return payload

    def assert_explore_binding_owner(self, turn_id: str, browser_binding_id: str):
        try:
            binding = self._browser_workspace().assert_current_owned_binding(
                browser_binding_id,
                owner=turn_id,
                run_uid=self._explore_run_uid(turn_id),
                adapter_id=EXPLORE_ADAPTER_ID,
                task_id=EXPLORE_TASK_ID,
                main=True,
            )
        except BindingNotOwned as exc:
            raise PermissionError("explore binding owner mismatch") from exc
        return self._public_explore_binding(binding)

    def session_owns_explore_binding(self, session_id: str, browser_binding_id: str) -> dict | None:
        safe_session_id = str(session_id or "").strip()
        safe_binding_id = str(browser_binding_id or "").strip()
        if not safe_session_id or not safe_binding_id:
            return None
        try:
            binding = self._browser_workspace().get_current(safe_binding_id)
        except BrowserWorkspaceError:
            return None
        if (
            binding.adapter_id != EXPLORE_ADAPTER_ID
            or binding.task_id != EXPLORE_TASK_ID
            or not binding.main
            or not binding.run_uid.startswith("explore:")
        ):
            return None
        turn_id = binding.run_uid.removeprefix("explore:")
        if not turn_id or binding.run_uid != self._explore_run_uid(turn_id):
            return None
        try:
            turn = self.store.get_turn(turn_id)
        except KeyError:
            return None
        if turn["session_id"] != safe_session_id or turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            return None
        try:
            public_binding = self.assert_explore_binding_owner(turn_id, safe_binding_id)
        except (BrowserWorkspaceError, PermissionError):
            return None
        return {
            **public_binding,
            "session_id": safe_session_id,
            "turn_id": turn_id,
        }

    def _resolve_observe_explore_binding(self, turn_id: str, args: dict) -> dict:
        expected_run_uid = self._explore_run_uid(turn_id)
        supplied_run_uid = str((args or {}).get("run_uid") or "").strip()
        supplied_binding_id = str((args or {}).get("browser_binding_id") or "").strip()
        if supplied_run_uid and supplied_run_uid != expected_run_uid:
            raise PermissionError("browser.observe run_uid is not owned by this turn")
        if supplied_binding_id:
            return self.assert_explore_binding_owner(turn_id, supplied_binding_id)
        if supplied_run_uid:
            try:
                row = self._browser_workspace().get_current_private_row_for_run(expected_run_uid)
            except BindingNotFound as exc:
                raise PermissionError("browser.observe binding is not active for this turn") from exc
            return self.assert_explore_binding_owner(turn_id, row["binding_id"])
        raise PermissionError("browser.observe requires current turn explore binding")

    async def recover_interrupted_turns(self) -> list[dict]:
        recovered = []
        for turn in self.store.list_active_turns():
            recovered.append(await self.finish_turn(FinishTurnCommand(
                turn_id=turn["turn_id"],
                status="interrupted",
                reason="backend_restarted",
                checkpoint={
                    **turn.get("checkpoint", {}),
                    "recovered_from_status": turn["status"],
                    "recovery_reason": "backend_restarted",
                },
            )))
        return recovered

    def list_active_turns(self) -> list[dict]:
        return self.store.list_active_turns()

    def issue_worker_token(self, turn_id: str, process_id: str, expires_in: int = 300) -> dict:
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        token = f"worker-{secrets.token_urlsafe(32)}"
        return self.store.save_worker_token(
            token,
            session_id=turn["session_id"],
            turn_id=turn_id,
            process_id=process_id,
            expires_in=expires_in,
        )

    def worker_bootstrap(self, turn_id: str, token: str) -> dict:
        binding = self.store.consume_worker_bootstrap(token, turn_id)
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        context = self._ensure_turn_product_context(turn_id)
        capability_match_event = self.ensure_capability_match(turn_id)
        provider_id = turn["model_ref"]["provider_id"]
        runtime_provider = self.providers.runtime_provider_for_worker(provider_id, turn["model_ref"]["model_id"], turn_id=turn_id)
        provider = runtime_provider["provider"]
        selected_credential = runtime_provider["selected_credential"]
        if turn["status"] == "queued":
            turn = self.store.transition_turn(turn_id, {"queued"}, "running", {
                **turn.get("checkpoint", {}),
                "worker_process_id": binding["process_id"],
            })
        mode = normalize_session_mode(turn["mode"])
        trust_profile = self.get_or_create_trust_profile(turn["session_id"])
        tools = public_tool_definitions(mode, development_zone=self.development_zone, trust_profile=trust_profile)
        memory_service = OpsMemoryService(self.store, turn["session_id"])
        searched_memories = memory_service.search(turn["content"], limit=5)
        memories = [item for item in searched_memories if item.get("trusted_for_side_effects")]
        memory_hints = [
            {**item, "hint_only": True, "usage": "display_only_not_executable"}
            for item in searched_memories
            if not item.get("trusted_for_side_effects")
        ]
        persona_service = PersonaService(self.store)
        persona = persona_service.get_or_create_persona(turn["session_id"])
        soul_policy = persona_service.get_or_create_soul_policy(turn["session_id"])
        onboarding_snapshot = self.onboarding_snapshot(turn_id)
        explore_review = self.store.get_explore_review_for_turn(turn_id)
        system_prompt = (
            orchestration_system_prompt(mode, include_catalog=True, trust_profile=trust_profile)
            + persona_service.prompt_block(turn["session_id"], memories)
        )
        return {
            "turnId": turn["turn_id"],
            "turn": {
                "turn_id": turn["turn_id"],
                "session_id": turn["session_id"],
                "content": turn["content"],
                "mode": mode,
                "status": turn["status"],
            },
            "model": turn["model_ref"],
            "provider": provider,
            "credentials": [selected_credential],
            "tools": tools,
            "system_prompt": system_prompt,
            "selected_credential": selected_credential,
            "attachments": self.attachments.list_turn_refs(turn_id, worker_token_ref="turn_worker_token"),
            "pending_intent": self._worker_pending_intent_summary(turn_id),
            "continuation_state": self._build_continuation_state(
                str(context["goal"].get("parent_goal_id") or ""),
                turn["session_id"],
            ) if context["goal"].get("parent_goal_id") else None,
            "persona": persona,
            "soul_policy": soul_policy,
            "memories": memories,
            "memory_hints": memory_hints,
            "goal": context["goal"],
            "plan": context["plan"],
            "skills": context["skills"],
            "capability_match": capability_match_event["payload"],
            "onboarding": onboarding_snapshot,
            "explore_review": self._public_explore_review(explore_review) if explore_review else None,
            "expires_at": binding["expires_at"],
        }

    def proxy_worker_provider_request(
        self,
        turn_id: str,
        token: str,
        provider_id: str,
        provider_path: str,
        query_string: str,
        method: str,
        headers: dict,
        body: bytes,
    ) -> dict:
        self.store.validate_worker_token(token, turn_id)
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        if str(turn["model_ref"]["provider_id"]) != str(provider_id):
            raise PermissionError("worker provider binding mismatch")
        return self.providers.worker_proxy_request(
            provider_id,
            provider_path,
            query_string,
            method,
            headers,
            body,
        )

    def _worker_pending_intent_summary(self, turn_id: str) -> dict | None:
        intents = self.store.list_prepared_intents_for_turn(turn_id, {"awaiting_input", "awaiting_approval"})
        if not intents:
            return None
        intent = intents[-1]
        args = intent.get("canonical_args") if isinstance(intent.get("canonical_args"), dict) else {}
        params = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
        schema = list(intent.get("input_schema") or [])
        missing_inputs = [
            str(item.get("id") or "")
            for item in schema
            if isinstance(item, dict)
            and item.get("required")
            and not params.get(str(item.get("id") or ""))
        ]
        return {
            "pending_intent_id": intent["intent_id"],
            "session_id": intent["session_id"],
            "turn_id": intent["turn_id"],
            "approval_id": intent["approval_id"],
            "state": intent["state"],
            "adapter_id": intent["adapter_id"],
            "task_id": intent["task_id"],
            "params": params,
            "missing_inputs": missing_inputs,
            "browser_binding_id": intent.get("browser_binding_id") or "",
            "expires_at": intent["expires_at"],
        }

    def stage_attachments(self, session_id: str, paths: list[str | Path]) -> list[dict]:
        return self.attachments.stage_paths(session_id, paths)

    def open_result_file(self, session_id: str, output_ref: str) -> dict:
        """Resolve a chat result-file output_ref for desktop open/reveal (no path in public DTO)."""
        path = self._data_capabilities().resolve_openable_path(session_id, output_ref)
        return {
            "ok": True,
            "output_ref": str(output_ref or ""),
            "filename": path.name,
            "path": str(path),
        }

    def stage_attachments_structured(self, session_id: str, paths: list[str | Path]) -> dict:
        payload = self.attachments.stage_paths_structured(session_id, paths)
        return {
            "attachments": [self.attachments.attach_preview_bytes(item) for item in payload["attachments"]],
            "errors": payload["errors"],
        }

    def delete_staged_attachment(self, session_id: str, attachment_id: str) -> dict:
        return self.attachments.delete_staged_attachment(session_id, attachment_id)

    def inspect_attachment_for_worker(self, attachment_id: str, turn_id: str, token: str, max_bytes: int = 1048576) -> dict:
        return self.attachments.inspect_for_worker(attachment_id, turn_id, token, max_bytes=max_bytes)

    def append_worker_event(self, turn_id: str, token: str, event: dict) -> dict:
        self.store.validate_worker_token(token, turn_id)
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        event_type = str(event.get("type") or event.get("event_type") or "")
        if event_type in GATEWAY_OWNED_WORKER_EVENT_TYPES:
            raise PermissionError(f"{event_type} is Gateway-owned")
        return self.store.append_worker_event(
            turn_id=turn_id,
            event_id=str(event.get("event_id") or ""),
            event_type=event_type,
            payload=event.get("payload") if isinstance(event.get("payload"), dict) else {},
            idempotency_key=str(event.get("idempotency_key") or ""),
        )

    def _validate_worker_approval_binding(self, turn_id: str, token: str, approval_id: str) -> dict:
        binding = self.store.validate_worker_token(token, turn_id)
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        intent = self.store.get_prepared_intent_by_approval(approval_id)
        if intent is None:
            raise KeyError(approval_id)
        if intent["turn_id"] != turn_id or intent["session_id"] != binding["session_id"]:
            raise PermissionError("approval is not bound to this worker turn")
        return intent

    async def update_pending_approval_params_for_worker(self, turn_id: str, token: str, approval_id: str, params: dict) -> dict:
        self._validate_worker_approval_binding(turn_id, token, approval_id)
        return await self.update_pending_approval_params(approval_id, params)

    async def decide_approval_for_worker(self, turn_id: str, token: str, approval_id: str, decision: str) -> dict:
        self._validate_worker_approval_binding(turn_id, token, approval_id)
        return await self.decide_approval(approval_id, decision)

    async def cancel_turn(self, turn_id: str) -> dict:
        return await self.finish_turn(FinishTurnCommand(turn_id, "cancelled", "user_cancelled"))

    async def interrupt_turn(self, turn_id: str, reason: str) -> dict:
        return await self.finish_turn(FinishTurnCommand(
            turn_id,
            "interrupted",
            str(reason or "worker_interrupted"),
        ))

    def _finish_lock_for(self, turn_id: str) -> asyncio.Lock:
        lock = self._turn_finish_locks.get(turn_id)
        if lock is None:
            lock = asyncio.Lock()
            self._turn_finish_locks[turn_id] = lock
        return lock

    async def finish_turn(self, command: FinishTurnCommand) -> dict:
        if not isinstance(command, FinishTurnCommand):
            raise TypeError("finish_turn requires FinishTurnCommand")
        async with self._finish_lock_for(command.turn_id):
            return await self._finish_turn_locked(command)

    async def _finish_turn_locked(self, command: FinishTurnCommand) -> dict:
        turn = self.store.get_turn(command.turn_id)
        self._ensure_turn_product_context(command.turn_id)
        already_terminal = turn["status"] in TERMINAL_TURN_STATUSES

        if not already_terminal and command.status == "completed":
            intents = self.store.list_prepared_intents_for_turn(
                command.turn_id,
                NONTERMINAL_PREPARED_STATES,
            )
            if intents:
                raise AgentStateConflict(
                    command.turn_id,
                    f"prepared_intent_{intents[0]['state']}",
                    {"no_nonterminal_prepared_intents"},
                )
            pending = [
                approval for approval in self.store.list_approvals_for_turn(command.turn_id)
                if approval["state"] == "pending"
            ]
            if pending:
                raise AgentStateConflict(
                    command.turn_id,
                    "pending_approval",
                    {"no_pending_approvals"},
                )
            self._assert_turn_script_runs_terminal_success(command.turn_id)
            self._assert_soul_policy_allows_completion(command.turn_id)

        cleanup_target = command.status
        if already_terminal and cleanup_target == "completed":
            cleanup_target = "failed"
        if already_terminal or cleanup_target != "completed":
            intents = self.store.list_prepared_intents_for_turn(
                command.turn_id,
                NONTERMINAL_PREPARED_STATES,
            )
            for intent in intents:
                await self._terminalize_prepared_intent(
                    intent,
                    cleanup_target,
                    command.reason or f"turn_{cleanup_target}",
                    finalize_turn=False,
                )
            self._terminalize_pending_approvals_for_turn(
                command.turn_id,
                cleanup_target,
                command.reason or f"turn_{cleanup_target}",
            )

        if already_terminal:
            self._discard_uninstalled_author_artifacts_for_turn(command.turn_id)
            self._release_explore_binding_for_turn(command.turn_id)
            self.store.revoke_worker_tokens_for_turn(command.turn_id)
            self.attachments.cleanup_terminal_turn(command.turn_id)
            self._ensure_ops_review(command.turn_id, turn["status"])
            return self.store.get_turn(command.turn_id)

        checkpoint = {
            **turn.get("checkpoint", {}),
            **dict(command.checkpoint),
        }
        if command.reason:
            reason_key = {
                "cancelled": "cancel_reason",
                "interrupted": "interrupt_reason",
                "failed": "error",
                "expired": "expire_reason",
            }.get(command.status)
            if reason_key:
                checkpoint[reason_key] = command.reason
        known_secrets = self._known_provider_secrets(turn)
        try:
            result = self.store.transition_turn(
                command.turn_id,
                ACTIVE_WORKER_TURN_STATUSES,
                command.status,
                _redact_secret(checkpoint, known_secrets),
                revoke_worker_tokens=False,
            )
        except AgentStateConflict:
            latest = self.store.get_turn(command.turn_id)
            if latest["status"] not in TERMINAL_TURN_STATUSES:
                raise
            self._discard_uninstalled_author_artifacts_for_turn(command.turn_id)
            self._release_explore_binding_for_turn(command.turn_id)
            self.store.revoke_worker_tokens_for_turn(command.turn_id)
            result = latest
        self._discard_uninstalled_author_artifacts_for_turn(command.turn_id)
        self._release_explore_binding_for_turn(command.turn_id)
        self.store.revoke_worker_tokens_for_turn(command.turn_id)
        self.attachments.cleanup_terminal_turn(command.turn_id)
        self._ensure_ops_review(command.turn_id, result["status"])
        return result

    def _discard_uninstalled_author_artifacts_for_turn(self, turn_id: str) -> None:
        turn = self.store.get_turn(turn_id)
        review = self.store.get_explore_review_for_turn(turn_id)
        if review is None or review["session_id"] != turn["session_id"]:
            return
        author = self._author_capabilities()
        refs = [
            ref["capability_ref"]
            for ref in self.store.list_capability_refs(turn["session_id"], kind="author_artifact")
            if (ref.get("payload") or {}).get("turn_id") == turn_id
            and (ref.get("payload") or {}).get("review_id") == review["review_id"]
        ]
        installed_refs: set[str] = set()
        install_provenance = {
            item["artifact_ref"]: item
            for item in self.store.list_author_install_provenance_for_turn(turn_id)
            if item["session_id"] == turn["session_id"] and item["review_id"] == review["review_id"]
        }
        for artifact_ref, provenance in install_provenance.items():
            if artifact_ref not in refs:
                refs.append(artifact_ref)
            try:
                author.reconcile_install_provenance(
                    turn["session_id"],
                    artifact_ref,
                    turn_id=turn_id,
                    review_id=review["review_id"],
                    tool_call_id=provenance["tool_call_id"],
                )
            except (FileNotFoundError, KeyError, PermissionError, TimeoutError, ValueError):
                continue
            installed_refs.add(artifact_ref)
        for call in self.store.list_tool_calls_for_turn(turn_id):
            output = call.get("output") if isinstance(call.get("output"), dict) else {}
            ref = str(output.get("artifact_ref") or "")
            if ref and call.get("tool_name") == "author.draft_adapter" and ref not in refs:
                refs.append(ref)
            if call.get("tool_name") == "author.install_adapter" and call.get("status") == "completed":
                input_ref = str((call.get("input") or {}).get("artifact_ref") or "")
                if (
                    input_ref
                    and input_ref not in install_provenance
                    and output.get("artifact_ref") == input_ref
                ):
                    installed_refs.add(input_ref)
        for artifact_ref in dict.fromkeys(refs):
            try:
                author.discard_artifact(
                    turn["session_id"],
                    artifact_ref,
                    turn_id=turn_id,
                    review_id=review["review_id"],
                    installed_artifact_refs=installed_refs,
                )
            except (FileNotFoundError, KeyError, PermissionError, TimeoutError, ValueError):
                continue

    def _release_explore_binding_for_turn(self, turn_id: str) -> None:
        if self.browser_workspace is None:
            return
        workspace = self._browser_workspace()
        run_uid = self._explore_run_uid(turn_id)
        try:
            row = workspace.get_current_private_row_for_run(run_uid)
        except BindingNotFound:
            return
        try:
            binding = workspace.assert_current_owned_binding(
                row["binding_id"],
                owner=turn_id,
                run_uid=run_uid,
                adapter_id=EXPLORE_ADAPTER_ID,
                task_id=EXPLORE_TASK_ID,
                main=True,
            )
        except BindingNotOwned:
            self.store.append_event_once(
                turn_id,
                "explore_binding_release_blocked",
                {
                    "browser_binding_id": str(row.get("binding_id") or ""),
                    "run_uid": run_uid,
                    "state": "blocked",
                    "reason": "ownership_mismatch",
                },
                f"explore-binding-release-blocked:{turn_id}:{row.get('binding_id') or ''}",
            )
            return
        released = workspace.release_binding(binding.binding_id, turn_id)
        payload = self._public_explore_binding(released)
        self.store.append_event_once(
            turn_id,
            "explore_binding_released",
            payload,
            f"explore-binding-released:{turn_id}:{binding.binding_id}",
        )

    def _terminalize_pending_adapter_install_approvals_for_turn(self, turn_id: str, target: str, reason: str) -> list[dict]:
        pending = [
            approval
            for approval in self.store.list_approvals_for_turn(turn_id)
            if approval["state"] == "pending" and approval["canonical_tool"] == "author.install_adapter"
        ]
        finalized = []
        if not pending:
            return finalized
        with self.store.transaction(immediate=True) as conn:
            for approval in pending:
                current = self.store.get_approval(approval["approval_id"], conn=conn)
                if current["state"] != "pending" or current["canonical_tool"] != "author.install_adapter":
                    continue
                finalized.append(self.store.set_approval_terminal_state(approval["approval_id"], target, conn=conn))
        for approval in finalized:
            waiter = self._approval_waiters.pop(approval["approval_id"], None)
            if waiter is not None and not waiter.done():
                waiter.set_exception(RuntimeError(reason))
        return finalized

    def _terminalize_pending_approvals_for_turn(self, turn_id: str, target: str, reason: str) -> list[dict]:
        finalized = self._terminalize_pending_adapter_install_approvals_for_turn(turn_id, target, reason)
        pending = [
            approval
            for approval in self.store.list_approvals_for_turn(turn_id)
            if approval["state"] == "pending" and approval["canonical_tool"] != "author.install_adapter"
        ]
        if pending:
            with self.store.transaction(immediate=True) as conn:
                for approval in pending:
                    current = self.store.get_approval(approval["approval_id"], conn=conn)
                    if current["state"] != "pending":
                        continue
                    finalized.append(self.store.set_approval_terminal_state(
                        approval["approval_id"],
                        target,
                        conn=conn,
                    ))
        for approval in finalized:
            waiter = self._approval_waiters.pop(approval["approval_id"], None)
            if waiter is not None and not waiter.done():
                waiter.set_exception(RuntimeError(reason))
        return finalized

    async def settle_turn(self, turn_id: str, status: str, checkpoint: dict | None = None) -> dict:
        target = str(status or "").strip()
        if target not in {"completed", "failed", "cancelled", "interrupted"}:
            raise ValueError("agent turn settle status must be completed, failed, cancelled, or interrupted")
        reason = ""
        if isinstance(checkpoint, dict):
            reason = str(
                checkpoint.get("cancel_reason")
                or checkpoint.get("interrupt_reason")
                or checkpoint.get("error")
                or ""
            )
        return await self.finish_turn(FinishTurnCommand(
            turn_id=turn_id,
            status=target,
            reason=reason,
            checkpoint=checkpoint or {},
        ))

    def _known_provider_secrets(self, turn: dict) -> list[str]:
        try:
            model_ref = turn.get("model_ref") or {}
            provider_id = str(model_ref.get("provider_id") or "")
            provider = self.providers._provider_config(provider_id)
            api_key = self.providers.credential_for_worker(provider_id, provider["base_url"])
            return [api_key] if api_key else []
        except Exception:
            return []

    def _assert_turn_script_runs_terminal_success(self, turn_id: str) -> None:
        for run_ref in self.store.list_run_refs_for_turn(turn_id):
            status = self._runtime_status_for_run_ref(run_ref)
            if not status["terminal"] or not status["success"]:
                current = f"script_run_{status['status']}"
                raise AgentStateConflict(turn_id, current, {"script_runs_terminal_success"})

    def _runtime_status_for_run_ref(self, run_ref: dict) -> dict:
        if not self.runtime_bridge or not hasattr(self.runtime_bridge, "get_run"):
            return {"status": "unknown", "terminal": False, "success": False}
        handle = run_ref.get("runtime_handle") if isinstance(run_ref.get("runtime_handle"), dict) else {}
        run_id = str(handle.get("run_id") or handle.get("jid") or "").strip()
        if not run_id:
            return {"status": "unknown", "terminal": False, "success": False}
        result = self.runtime_bridge.get_run(run_id)
        if hasattr(result, "__await__"):
            return {"status": "unknown", "terminal": False, "success": False}
        return normalize_run_status(dict(result or {}))

    def list_providers_public(self) -> list[dict]:
        return self.providers.list_public()

    def upsert_provider(self, config: dict) -> dict:
        return self.providers.upsert(config)

    def default_model_ref(self) -> dict:
        return self.providers.default_model_ref()

    def store_credential(self, provider_id: str, api_key: str) -> dict:
        return self.providers.store_credential(provider_id, api_key)

    def copy_image_key_to_credential(self, provider_id: str, source_key: str) -> dict:
        return self.providers.copy_image_key_to_credential(provider_id, source_key)

    def refresh_models(self, provider_id: str) -> dict:
        return self.providers.refresh_models(provider_id)

    def test_provider(self, provider_id: str) -> dict:
        return self.providers.test_provider(provider_id)

    async def execute_tool(
        self,
        turn_id: str,
        tool_call_id: str,
        wire_name: str,
        args: dict,
        idempotency_key: str,
    ) -> dict:
        canonical = canonical_id_for_wire(wire_name)
        turn = self.store.get_turn(turn_id)
        trust_profile = self.get_or_create_trust_profile(turn["session_id"])
        allowed = {
            tool.canonical_id
            for tool in build_tool_specs(
                turn["mode"],
                development_zone=self.development_zone,
                trust_profile=trust_profile,
            )
        }
        if canonical not in allowed:
            if canonical.startswith("workspace.") or canonical.startswith("shell."):
                self.store.append_event(turn_id, "permission_request", {
                    "tool_call_id": tool_call_id,
                    "tool_name": canonical,
                    "summary": f"{canonical} is not allowed by current trust profile",
                    "decision_options": ["allow_once", "allow_session", "allow_project", "deny"],
                    "state": "blocked",
                })
                raise PermissionError("tool requires a trust profile that allows workspace/shell access")
            raise ValueError(f"unsupported agent tool: {wire_name}")
        if turn["status"] in TERMINAL_TURN_STATUSES:
            replayed = self.store.replay_completed_tool_call(
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                tool_name=canonical,
                args=args or {},
                idempotency_key=idempotency_key,
                schema_version=1,
            )
            if replayed is None:
                raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
            replayed = self._reconcile_replayed_author_install(canonical, turn, replayed)
            self._project_tool_trace(replayed["tool_call_id"])
            replay = {
                "tool_call_id": replayed["tool_call_id"],
                "status": replayed["status"],
                "output": replayed["output"],
            }
            if replayed["status"] == "failed":
                replay["error"] = replayed.get("error", "")
            return replay
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)

        replayed = self.store.replay_completed_tool_call(
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            tool_name=canonical,
            args=args or {},
            idempotency_key=idempotency_key,
            schema_version=1,
        )
        if replayed is not None:
            replayed = self._reconcile_replayed_author_install(canonical, turn, replayed)
            self._project_tool_trace(replayed["tool_call_id"])
            replay = {
                "tool_call_id": replayed["tool_call_id"],
                "status": replayed["status"],
                "output": replayed["output"],
            }
            if replayed["status"] == "failed":
                replay["error"] = replayed.get("error", "")
            return replay

        if canonical in {"author.draft_adapter", "author.validate_adapter", "author.install_adapter"}:
            self._assert_author_tool_authorized(turn_id, turn["session_id"])
        self._ensure_tool_permission(turn["session_id"], turn_id, tool_call_id, canonical, args or {})
        await HookService(self.store, turn["session_id"], self._workspace_root_for_session(turn["session_id"])).pre_tool(
            turn_id,
            tool_call_id,
            canonical,
            args or {},
        )

        call, should_dispatch = self.store.begin_tool_call(
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            tool_name=canonical,
            args=args or {},
            idempotency_key=idempotency_key,
            schema_version=1,
            process_generation=self.process_generation,
            owner=self.owner,
        )
        if not should_dispatch:
            self._project_tool_trace(call["tool_call_id"])
            replay = {
                "tool_call_id": call["tool_call_id"],
                "status": call["status"],
                "output": call["output"],
            }
            if call["status"] == "failed":
                replay["error"] = call.get("error", "")
            return replay

        self._project_tool_trace(tool_call_id)
        self.record_plan_step_update(
            turn_id,
            canonical,
            canonical,
            "running",
            tool_call_id=tool_call_id,
        )

        try:
            session_id = turn["session_id"]
            if canonical == "author.install_adapter":
                await HookService(self.store, session_id, self._workspace_root_for_session(session_id)).pre_install(
                    turn_id,
                    tool_call_id,
                    str((args or {}).get("artifact_ref") or ""),
                )
            output = await self._dispatch_c1_tool(canonical, session_id, turn_id, tool_call_id, args or {})
            stored = self.store.complete_tool_call(tool_call_id, output)
            result_output_refs = _collect_output_refs(output if isinstance(output, dict) else {})
            self.record_plan_step_update(
                turn_id,
                canonical,
                canonical,
                "completed",
                tool_call_id=tool_call_id,
                output_refs=result_output_refs,
            )
            try:
                await HookService(self.store, session_id, self._workspace_root_for_session(session_id)).post_tool(
                    turn_id,
                    tool_call_id,
                    canonical,
                    output if isinstance(output, dict) else {},
                )
            except Exception:
                pass
            try:
                self._record_explore_author_progress(canonical, session_id, turn_id, tool_call_id, output)
            except Exception:
                # Durable tool completion is authoritative; exact replay repairs this projection.
                pass
            if canonical == "scripts.search":
                self.ensure_capability_match(turn_id, confirmed_after_tool_call_id=tool_call_id)
            elif canonical in {"browser.observe", "knowledge.search"}:
                self.record_onboarding_progress(turn_id)
            self._project_tool_trace(tool_call_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            try:
                self.store.fail_tool_call(tool_call_id, str(exc))
                self.record_plan_step_update(
                    turn_id,
                    canonical,
                    canonical,
                    "failed",
                    tool_call_id=tool_call_id,
                )
                self._project_tool_trace(tool_call_id)
            except Exception as cleanup_exc:
                if hasattr(exc, "add_note"):
                    exc.add_note(f"tool call failure persistence failed: {cleanup_exc}")
            raise
        return {
            "tool_call_id": stored["tool_call_id"],
            "status": stored["status"],
            "output": stored["output"],
        }

    def _reconcile_replayed_author_install(self, canonical: str, turn: dict, replayed: dict) -> dict:
        if canonical != "author.install_adapter":
            return replayed
        tool_input = replayed.get("input") if isinstance(replayed.get("input"), dict) else {}
        artifact_ref = str(tool_input.get("artifact_ref") or "")
        provenance = self.store.get_author_install_provenance(artifact_ref)
        if provenance is None:
            return replayed
        output = self._author_capabilities().reconcile_install_provenance(
            turn["session_id"],
            artifact_ref,
            turn_id=turn["turn_id"],
            review_id=provenance["review_id"],
            tool_call_id=replayed["tool_call_id"],
        )
        if replayed.get("status") != "completed" or replayed.get("output") != output:
            replayed = self.store.complete_tool_call(replayed["tool_call_id"], output)
        try:
            self._record_explore_author_progress(
                canonical,
                turn["session_id"],
                turn["turn_id"],
                replayed["tool_call_id"],
                output,
            )
        except Exception:
            pass
        return replayed

    async def _dispatch_c1_tool(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict:
        scripts = ScriptCapabilities(
            self.store,
            runtime_bridge=self.runtime_bridge,
            execution_snapshot_provider=self.script_execution_snapshot_provider,
        )
        if canonical == "scripts.search":
            result = scripts.search(
                session_id,
                args.get("query", ""),
                limit=args.get("limit", 10),
            )
            return result
        if canonical == "scripts.inspect":
            return scripts.inspect(
                session_id,
                args.get("search_token", ""),
                args.get("adapter_id", ""),
                args.get("task_id", ""),
            )
        if canonical == "scripts.run":
            if self._supports_prepared_runtime_bridge():
                return await self._run_script_with_prepared_approval(
                    scripts,
                    session_id,
                    turn_id,
                    tool_call_id,
                    args.get("capability_ref", ""),
                    args.get("params") or {},
                )
            raise RuntimeError("prepared runtime bridge is required for scripts.run")
        if canonical == "scripts.get_run":
            return await scripts.get_run(session_id, args.get("run_ref") or args.get("run_id", ""))
        if canonical == "scripts.control":
            return await scripts.control(
                session_id,
                args.get("run_ref") or args.get("run_id", ""),
                args.get("action", ""),
            )
        if canonical == "chrome.health":
            return ChromeCapabilities().health(session_id)
        if canonical == "chrome.ensure_open":
            requested_url = normalize_browser_open_url(args.get("url") or "")
            result = ChromeCapabilities().ensure_open(session_id, url=requested_url)
            context = self._ensure_turn_product_context(turn_id)
            should_bind_page = (
                str((context.get("goal") or {}).get("domain") or "") == "onboarding"
                or bool(requested_url)
            )
            explore_binding = None
            if should_bind_page:
                run_uid = self._explore_run_uid(turn_id)
                try:
                    row = self._browser_workspace().get_current_private_row_for_run(run_uid)
                    explore_binding = self.assert_explore_binding_owner(turn_id, row["binding_id"])
                except BindingNotFound:
                    if self.explore_target_provider is None:
                        raise RuntimeError("onboarding browser target provider is unavailable")
                    target = await self._maybe_await(self.explore_target_provider(requested_url))
                    if not isinstance(target, dict) or not str(target.get("id") or "").strip():
                        raise RuntimeError("onboarding browser target provider returned no target")
                    explore_binding = self.acquire_explore_binding(
                        turn_id,
                        str(target["id"]),
                        url=str(target.get("url") or ""),
                        title=str(target.get("title") or ""),
                    )
                result = {**result, "explore_binding": explore_binding}
            self._emit_browser_workspace_request(
                turn_id,
                tool_call_id,
                expand=True,
                launch_required=bool((result.get("ui") or {}).get("launch_chrome_required")),
                message=str(result.get("message") or ""),
                browser_binding_id=str((explore_binding or {}).get("browser_binding_id") or ""),
            )
            return result
        if canonical == "chrome.list_tabs":
            return ChromeCapabilities().list_tabs(session_id)
        if canonical == "data.list_outputs":
            return self._data_capabilities().list_outputs(session_id, args.get("limit", 50))
        if canonical == "data.preview_table":
            turn = self.store.get_turn(turn_id)
            return self._data_capabilities().preview_table(
                session_id,
                turn_id,
                args.get("output_ref", ""),
                args.get("provider_id") or turn["model_ref"]["provider_id"],
                args.get("max_rows", 20),
                approval_preference=turn.get("mode") or "auto",
            )
        if canonical == "data.summarize_output":
            turn = self.store.get_turn(turn_id)
            return self._data_capabilities().summarize_output(
                session_id,
                turn_id,
                args.get("output_ref", ""),
                args.get("provider_id") or turn["model_ref"]["provider_id"],
                approval_preference=turn.get("mode") or "auto",
            )
        if canonical == "browser.observe":
            binding = self._resolve_observe_explore_binding(turn_id, args)
            result = await BrowserCapabilities(browser_workspace=self._browser_workspace()).observe_async(
                session_id,
                run_uid="",
                browser_binding_id=binding["browser_binding_id"],
            )
            return result
        if canonical == "knowledge.search":
            return KnowledgeCapabilities().search(
                args.get("query", ""),
                adapter_id=args.get("adapter_id", ""),
                task_id=args.get("task_id", ""),
                url=args.get("url", ""),
                limit=args.get("limit", 8),
            )
        if canonical == "author.draft_adapter":
            review = self._assert_author_tool_authorized(turn_id, session_id)
            return self._author_capabilities().draft_adapter(
                session_id,
                args.get("files") or {},
                turn_id=turn_id,
                review_id=review["review_id"],
            )
        if canonical == "author.validate_adapter":
            review = self._assert_author_tool_authorized(turn_id, session_id)
            return self._author_capabilities().validate_adapter(
                session_id,
                args.get("artifact_ref", ""),
                turn_id=turn_id,
                review_id=review["review_id"],
            )
        if canonical == "author.install_adapter":
            review = self._assert_author_tool_authorized(turn_id, session_id)
            return await self._install_adapter_with_approval(
                session_id,
                turn_id,
                tool_call_id,
                args.get("artifact_ref", ""),
                review_id=review["review_id"],
                install_mode=args.get("install_mode", "copy"),
            )
        if canonical.startswith("workspace."):
            output = WorkspaceTools(self.store, self._workspace_root_for_session(session_id), data_root=self.data_root).dispatch(
                canonical,
                session_id,
                turn_id,
                tool_call_id,
                args,
            )
            if canonical in {"workspace.apply_patch", "workspace.write_file", "workspace.diff", "workspace.rollback"}:
                if canonical == "workspace.rollback" and (output.get("idempotent_replay") or output.get("rollback_status") == "rolling_back"):
                    return output
                payload = {
                    "tool_call_id": tool_call_id,
                    "summary": output.get("summary") or output.get("path") or "workspace change",
                    "checkpoint_id": output.get("checkpoint_id", ""),
                    "files": output.get("files", []),
                    "diff_stat": output.get("diff_stat", {}),
                    "rollback_available": bool(output.get("rollback_available", False)),
                    "rollback_status": output.get("rollback_status", ""),
                    "restored_count": int(output.get("restored_count") or 0),
                    "refused_count": int(output.get("refused_count") or 0),
                }
                event = self.store.append_event(turn_id, "workspace_diff", payload)
                if canonical == "workspace.rollback" and output.get("checkpoint_id"):
                    self.store.bind_workspace_rollback_event(output["checkpoint_id"], event["event_id"])
            return output
        if canonical.startswith("shell."):
            output = await ShellTools(self.store, self._workspace_root_for_session(session_id), process_generation=self.process_generation).dispatch(
                canonical,
                session_id,
                turn_id,
                tool_call_id,
                args,
            )
            self.store.append_event(turn_id, "shell_task", {
                "tool_call_id": tool_call_id,
                "shell_task_id": output.get("shell_task_id", ""),
                "status": output.get("status", ""),
                "exit_code": output.get("exit_code", 0),
                "cwd": output.get("cwd", "."),
                "output": str(output.get("output", ""))[:4000],
                "truncated": bool(output.get("truncated")),
            })
            return output
        if canonical.startswith("memory."):
            memory_service = OpsMemoryService(self.store, session_id)
            if canonical == "memory.remember":
                if any(args.get(key) for key in ("source_goal_id", "source_review_id", "provenance", "idempotency_key")):
                    raise PermissionError("review memory provenance is Gateway-owned")
                output = memory_service.remember(
                    args.get("content", ""),
                    kind=args.get("kind", args.get("memory_type", "workflow")),
                    scope=args.get("scope", "workflow"),
                    source_ref=args.get("source_ref", ""),
                    confidence=args.get("confidence", 0.8),
                    expires_at=args.get("expires_at", ""),
                    memory_type=args.get("memory_type", ""),
                )
                event_type = "memory_updated"
            elif canonical == "memory.search":
                output = {
                    "memories": memory_service.search(
                        args.get("query", ""),
                        limit=args.get("limit", 5),
                        kind=args.get("kind", ""),
                        memory_type=args.get("memory_type", ""),
                    )
                }
                event_type = "memory_search"
            elif canonical == "memory.forget":
                output = memory_service.forget(args.get("memory_id", ""))
                event_type = "memory_updated"
            else:
                raise CapabilityBindingError(f"unimplemented memory tool: {canonical}")
            self.store.append_event(turn_id, event_type, {
                "tool_call_id": tool_call_id,
                "tool_name": canonical,
                **(output if isinstance(output, dict) else {}),
            })
            return output
        if canonical.startswith("schedules.") or canonical == "heartbeat.check":
            schedule_tools = AgentScheduleTools(self.schedule_run_callback, data_root=self.data_root)
            schedule_service = ScheduleService(self.store, data_root=self.data_root, schedule_run_callback=self.schedule_run_callback)
            if canonical == "schedules.list":
                output = schedule_tools.list(
                    adapter_id=args.get("adapter_id", ""),
                    task_id=args.get("task_id", ""),
                    enabled=args.get("enabled") if isinstance(args.get("enabled"), bool) else None,
                    keyword=args.get("keyword", ""),
                    limit=args.get("limit", 20),
                )
                event_type = "schedule_review"
            elif canonical == "schedules.preview":
                goal = SimpleNamespace(
                    goal_id=str(args.get("goal_id") or f"goal:{turn_id}"),
                    session_id=session_id,
                    turn_id=turn_id,
                )
                plan = SimpleNamespace(plan_id=str(args.get("plan_id") or f"plan:{turn_id}"))
                output = schedule_service.preview(
                    session_id=session_id,
                    goal=goal,
                    plan=plan,
                    capability_id=args.get("capability_id", ""),
                    params=args.get("params") if isinstance(args.get("params"), dict) else {},
                    frequency=args.get("frequency", ""),
                    time_of_day=args.get("time_of_day", ""),
                    weekday=args.get("weekday"),
                    title=args.get("title", ""),
                    notify_channel=args.get("notify_channel", "none"),
                    heartbeat_policy=args.get("heartbeat_policy") if isinstance(args.get("heartbeat_policy"), dict) else {},
                )
                approval = schedule_service.issue_create_approval(output["preview_id"])
                output = {**output, "approval_id": approval["approval_id"], "approval": approval}
                self.store.append_event(turn_id, "approval_required", {
                    "approval_id": approval["approval_id"],
                    "tool_call_id": tool_call_id,
                    "tool_name": "schedules.create",
                    "canonical_tool": "schedules.create",
                    "scope": "allow_once",
                    "state": "pending",
                    "summary": "批准后将创建这个定时任务",
                    "preview_id": output["preview_id"],
                    "schedule_uid": output["schedule_uid"],
                    "params_summary": output.get("params_summary") if isinstance(output.get("params_summary"), dict) else {},
                    "risk_summary": output.get("risk_summary") if isinstance(output.get("risk_summary"), dict) else {},
                    "expires_at": approval["expires_at"],
                })
                event_type = "schedule_preview"
            elif canonical == "schedules.confirm":
                output = schedule_service.create_from_approved_preview(
                    args.get("preview_id", ""),
                    args.get("approval_id", ""),
                )
                event_type = "schedule_summary"
            elif canonical == "schedules.patch_confirmed":
                approval_id = str(args.get("approval_id") or "")
                if not approval_id:
                    approval = schedule_service.issue_patch_approval(args.get("preview_id", ""), args.get("schedule_uid", ""))
                    output = {
                        "type": "schedule_patch_approval",
                        "requires_confirmation": True,
                        "approval_id": approval["approval_id"],
                        "approval": approval,
                        "preview_id": approval["preview_id"],
                        "schedule_uid": approval["schedule_uid"],
                        "params_summary": approval.get("params_summary") if isinstance(approval.get("params_summary"), dict) else {},
                        "risk_summary": approval.get("risk_summary") if isinstance(approval.get("risk_summary"), dict) else {},
                    }
                    self.store.append_event(turn_id, "approval_required", {
                        "approval_id": approval["approval_id"],
                        "tool_call_id": tool_call_id,
                        "tool_name": "schedules.patch",
                        "canonical_tool": "schedules.patch",
                        "scope": "allow_once",
                        "state": "pending",
                        "summary": "批准后将更新这个定时任务",
                        "preview_id": approval["preview_id"],
                        "schedule_uid": approval["schedule_uid"],
                        "params_summary": output["params_summary"],
                        "risk_summary": output["risk_summary"],
                        "expires_at": approval["expires_at"],
                    })
                    event_type = "schedule_preview"
                else:
                    output = schedule_service.patch_from_approved_preview(
                        args.get("preview_id", ""),
                        approval_id,
                        args.get("schedule_uid", ""),
                    )
                    event_type = "schedule_summary"
            elif canonical == "schedules.enable":
                output = schedule_service.enable(args.get("schedule_uid", ""), approval_id=args.get("approval_id", ""))
                event_type = "schedule_summary"
            elif canonical == "schedules.disable":
                output = schedule_service.disable(args.get("schedule_uid", ""), approval_id=args.get("approval_id", ""))
                event_type = "schedule_summary"
            elif canonical == "schedules.create":
                output = schedule_tools.create(
                    adapter_id=args.get("adapter_id", ""),
                    task_id=args.get("task_id", ""),
                    title=args.get("title", ""),
                    frequency=args.get("frequency", ""),
                    time_of_day=args.get("time_of_day", ""),
                    weekday=args.get("weekday"),
                    params=args.get("params") if isinstance(args.get("params"), dict) else {},
                    notify_channel=args.get("notify_channel", "none"),
                )
                event_type = "schedule_review"
            elif canonical == "schedules.run_now":
                if self.store.get_schedule_binding(args.get("schedule_uid", "")):
                    output = await schedule_service.run_now(args.get("schedule_uid", ""), approval_id=args.get("approval_id", ""))
                else:
                    output = await schedule_tools.run_now(args.get("schedule_uid", ""))
                event_type = "schedule_review"
            elif canonical == "schedules.review":
                output = schedule_tools.review(
                    args.get("schedule_uid", ""),
                    stale_after_seconds=args.get("stale_after_seconds", 900),
                )
                event_type = "schedule_review"
            elif canonical == "heartbeat.check":
                output = schedule_tools.heartbeat_check(
                    run_id=args.get("run_id", ""),
                    adapter_id=args.get("adapter_id", ""),
                    task_id=args.get("task_id", ""),
                    stale_after_seconds=args.get("stale_after_seconds", 900),
                )
                event_type = "heartbeat_status"
            else:
                raise CapabilityBindingError(f"unimplemented schedule tool: {canonical}")
            self.store.append_event(turn_id, event_type, {
                "tool_call_id": tool_call_id,
                "tool_name": canonical,
                **(output if isinstance(output, dict) else {}),
            })
            return output
        raise CapabilityBindingError(f"unimplemented C1 tool: {canonical}")

    def start_explore_review(
        self,
        turn_id: str,
        tool_call_id: str,
        findings: dict | None,
    ) -> dict:
        """Persist a no-match exploration review before a user chooses its outcome."""
        snapshot = self.onboarding.snapshot(turn_id)
        if not snapshot["ready_for_review"]:
            raise PermissionError("explore review requires authoritative onboarding readiness")
        tool_evidence = snapshot["evidence"].get("tools") or []
        authoritative_tool_call_id = str((tool_evidence[-1] if tool_evidence else {}).get("tool_call_id") or "")
        if str(tool_call_id or "") != authoritative_tool_call_id:
            raise PermissionError("explore review tool evidence does not match authoritative onboarding readiness")
        turn = self.store.get_turn(turn_id)
        if turn["status"] in TERMINAL_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        existing = self.store.get_explore_review_for_turn(turn_id)
        if existing is not None:
            return self._public_explore_review(existing)
        choices = list(snapshot["allowed_choices"])
        trust_mode = str(self.get_or_create_trust_profile(turn["session_id"]).get("mode") or "")
        solidify_allowed = self.development_zone and trust_mode in {"developer_workspace", "trusted_project"}
        if not solidify_allowed:
            choices = [choice for choice in choices if choice != "solidify"]
        now = datetime.now(timezone.utc).isoformat()
        review = self.store.create_explore_review(
            {
                "review_id": f"explore-{uuid4().hex}",
                "session_id": turn["session_id"],
                "turn_id": turn_id,
                "tool_call_id": str(tool_call_id or ""),
                "state": "exploring",
                "findings": {
                    **_public_explore_findings(findings),
                    "_allowed_choices": choices,
                    "_recommendation": snapshot["recommendation"],
                },
                "created_at": now,
                "updated_at": now,
            }
        )
        payload = self._public_explore_review(review)
        self._append_explore_event(turn_id, review["review_id"], "explore_started", {
            "review_id": review["review_id"],
            "state": review["state"],
            **{key: payload[key] for key in ("target_summary", "site_summary") if key in payload},
        })
        self._append_explore_event(turn_id, review["review_id"], "explore_findings", payload)
        choice_payload = {
            "review_id": review["review_id"],
            "state": review["state"],
            "choices": choices,
            "solidify_available": bool(solidify_allowed and "solidify" in choices),
        }
        if snapshot["recommendation"] == "reuse":
            choice_payload["recommendation"] = "reuse"
        self._append_explore_event(turn_id, review["review_id"], "explore_choice_required", choice_payload)
        current_turn = self.store.get_turn(turn_id)
        if current_turn["status"] in {"queued", "running"}:
            self.store.transition_turn(
                turn_id,
                {current_turn["status"]},
                "awaiting_input",
                {
                    **current_turn.get("checkpoint", {}),
                    "input_state": "explore_choice_required",
                    "explore_review_id": review["review_id"],
                },
            )
        return payload

    def _assert_author_tool_authorized(self, turn_id: str, session_id: str) -> dict:
        if not self.development_zone:
            raise PermissionError("adapter authoring is available only in the development zone")
        trust_mode = str(self.get_or_create_trust_profile(session_id).get("mode") or "")
        if trust_mode not in {"developer_workspace", "trusted_project"}:
            raise PermissionError("adapter authoring requires developer workspace trust")
        review = self.store.get_explore_review_for_turn(turn_id)
        if (
            review is None
            or review["session_id"] != session_id
            or review.get("choice") != "solidify"
            or review.get("state") != "reviewing_adapter"
        ):
            raise PermissionError("adapter authoring requires a persisted solidify choice in reviewing_adapter state")
        return review

    def _assert_author_install_evidence(
        self,
        turn_id: str,
        review_id: str,
        artifact_ref: str,
        install_tool_call_id: str,
    ) -> None:
        review = self.store.get_explore_review_for_turn(turn_id)
        if review is None or review["review_id"] != review_id or review.get("choice") != "solidify":
            raise PermissionError("adapter install requires the same persisted solidify review")
        calls = sorted(self.store.list_tool_calls_for_turn(turn_id), key=lambda item: int(item.get("sequence") or 0))
        install_call = next(
            (call for call in calls if call.get("tool_call_id") == install_tool_call_id),
            None,
        )
        safe_ref = str(artifact_ref or "")
        if (
            install_call is None
            or install_call.get("tool_name") != "author.install_adapter"
            or str((install_call.get("input") or {}).get("artifact_ref") or "") != safe_ref
        ):
            raise PermissionError("adapter install requires a persisted current install call")
        install_sequence = int(install_call.get("sequence") or 0)
        draft_sequences = [
            int(call.get("sequence") or 0)
            for call in calls
            if call.get("tool_name") == "author.draft_adapter"
            and call.get("status") == "completed"
            and str((call.get("output") or {}).get("artifact_ref") or "") == safe_ref
            and int(call.get("sequence") or 0) < install_sequence
        ]
        validated = any(
            call.get("tool_name") == "author.validate_adapter"
            and call.get("status") == "completed"
            and str((call.get("input") or {}).get("artifact_ref") or "") == safe_ref
            and (call.get("output") or {}).get("valid") is True
            and any(
                draft_sequence < int(call.get("sequence") or 0) < install_sequence
                for draft_sequence in draft_sequences
            )
            for call in calls
        )
        if not draft_sequences or not validated:
            raise PermissionError(
                "adapter install requires completed author draft and validate evidence for the same artifact"
            )

    def choose_explore_review(self, turn_id: str, session_id: str, review_id: str, choice: str) -> dict:
        safe_choice = str(choice or "").strip()
        if safe_choice not in _EXPLORE_CHOICES:
            raise ValueError("explore choice must be one_off or solidify")
        existing = self.store.get_explore_review_for_turn(turn_id)
        if existing is None or existing["review_id"] != review_id or existing["session_id"] != session_id:
            raise PermissionError("explore review ownership mismatch")
        if existing is not None and existing["review_id"] == review_id and existing.get("choice") == safe_choice:
            return self._public_explore_review(existing)
        frozen_choices = existing.get("findings", {}).get("_allowed_choices")
        if not isinstance(frozen_choices, list) or safe_choice not in frozen_choices:
            raise PermissionError("explore choice is not available for current onboarding evidence")
        if safe_choice == "solidify" and not self.development_zone:
            raise PermissionError("adapter solidification is available only in the development zone")
        if safe_choice == "solidify":
            trust_mode = str(self.get_or_create_trust_profile(session_id).get("mode") or "")
            if trust_mode not in {"developer_workspace", "trusted_project"}:
                raise PermissionError("adapter solidification requires developer workspace trust")
        if safe_choice == "one_off":
            reviewing = self.store.transition_explore_review(
                review_id,
                session_id=session_id,
                turn_id=turn_id,
                expected_states={"exploring"},
                state="reviewing_one_off",
                choice=safe_choice,
            )
            self._append_explore_event(turn_id, review_id, "explore_choice_resolved", {
                **self._public_explore_review(reviewing),
                "choice": safe_choice,
            })
            completed = self.store.transition_explore_review(
                review_id,
                session_id=session_id,
                turn_id=turn_id,
                expected_states={"reviewing_one_off"},
                state="one_off_completed",
                choice=safe_choice,
            )
            payload = self._public_explore_review(completed)
            self._append_explore_event(turn_id, review_id, "explore_one_off_completed", payload)
            return payload
        reviewed = self.store.transition_explore_review(
            review_id,
            session_id=session_id,
            turn_id=turn_id,
            expected_states={"exploring"},
            state="reviewing_adapter",
            choice=safe_choice,
        )
        payload = {**self._public_explore_review(reviewed), "next_tool": "author.draft_adapter"}
        self._append_explore_event(turn_id, review_id, "explore_choice_resolved", payload)
        return payload

    def _record_explore_observation(self, turn_id: str, tool_call_id: str, observed: dict) -> None:
        page = observed.get("page") if isinstance(observed.get("page"), dict) else {}
        finding_patch = {
            "site_summary": page.get("title") or "已观察目标页面",
            "test_evidence": ["browser.observe: 页面快照已读取"],
        }
        review = self.store.get_explore_review_for_turn(turn_id)
        if review is None:
            return
        if review["state"] != "exploring":
            return
        existing_evidence = review.get("findings", {}).get("test_evidence", [])
        if isinstance(existing_evidence, list):
            finding_patch["test_evidence"] = [*existing_evidence, *finding_patch["test_evidence"]]
        updated = self.store.update_explore_review_findings(review["review_id"], _public_explore_findings(finding_patch))
        self._append_explore_event(turn_id, review["review_id"], "explore_findings", self._public_explore_review(updated), suffix="observation")

    def _record_explore_author_progress(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, output: dict) -> None:
        if canonical not in {"author.draft_adapter", "author.validate_adapter", "author.install_adapter"}:
            return
        review = self.store.get_explore_review_for_turn(turn_id)
        if review is None or review["session_id"] != session_id:
            return
        if canonical == "author.install_adapter":
            if review["state"] == "reviewing_adapter":
                review = self.store.transition_explore_review(
                    review["review_id"],
                    session_id=session_id,
                    turn_id=turn_id,
                    expected_states={"reviewing_adapter"},
                    state="installed",
                    choice="solidify",
                )
            elif review["state"] != "installed":
                return
            event_type = "explore_installed"
        elif review["state"] != "reviewing_adapter":
            return
        elif canonical == "author.validate_adapter":
            event_type = "explore_adapter_validated"
        else:
            event_type = "explore_adapter_drafted"
        payload = self._public_explore_review(review)
        if isinstance(output, dict):
            for key in ("adapter_id", "version", "artifact_ref", "valid"):
                if key in output:
                    payload[key] = output[key]
        payload["tool_call_id"] = str(tool_call_id or "")
        self._append_explore_event(turn_id, review["review_id"], event_type, payload, suffix=tool_call_id)

    def _public_explore_review(self, review: dict) -> dict:
        findings = _public_explore_findings(review.get("findings") if isinstance(review, dict) else {})
        payload = {
            "review_id": str(review.get("review_id") or ""),
            "state": str(review.get("state") or "exploring"),
            **findings,
        }
        choice = str(review.get("choice") or "")
        if choice:
            payload["choice"] = choice
        return payload

    def _append_explore_event(self, turn_id: str, review_id: str, event_type: str, payload: dict, suffix: str = "") -> None:
        marker = re.sub(r"[^A-Za-z0-9_-]", "", str(suffix or ""))[:48]
        self.store.append_worker_event(
            turn_id=turn_id,
            event_id=f"{event_type}-{review_id}{('-' + marker) if marker else ''}",
            event_type=event_type,
            payload=payload,
            idempotency_key=f"{event_type}:{review_id}:{marker}",
        )

    def _supports_prepared_runtime_bridge(self) -> bool:
        required = [
            "prepare_run",
            "capture_approval_evidence",
            "dispatch_prepared_run",
            "cancel_prepared_run",
            "wait_run_terminal",
        ]
        return bool(self.runtime_bridge) and all(hasattr(self.runtime_bridge, name) for name in required)

    async def _maybe_await(self, value):
        if inspect.isawaitable(value):
            return await value
        return value

    def _adapter_install_invocation(
        self,
        *,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        descriptor: dict,
        ticket: dict | None = None,
    ) -> ToolInvocation:
        args = {
            "artifact_ref": descriptor["artifact_ref"],
            "install_mode": "copy",
        }
        return ToolInvocation(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            tool_name="author.install_adapter",
            canonical_tool="author.install_adapter",
            schema_version=1,
            args=args,
            artifact_hash=descriptor["content_hash"],
            evidence_hash=descriptor["content_hash"],
            risk={"effect_level": "local_write", "egress_level": "local_only"},
            approval_scope=(ticket or {}).get("scope"),
            approval_nonce=(ticket or {}).get("nonce"),
        )

    async def _install_adapter_with_approval(
        self,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        artifact_ref: str,
        review_id: str,
        install_mode: str = "copy",
    ) -> dict:
        author = self._author_capabilities()
        descriptor = author.prepare_adapter_install_descriptor(
            session_id,
            artifact_ref,
            turn_id=turn_id,
            review_id=review_id,
            install_mode=install_mode,
        )
        self._assert_author_install_evidence(turn_id, review_id, artifact_ref, tool_call_id)
        invocation = self._adapter_install_invocation(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            descriptor=descriptor,
        )
        ttl_seconds = float(getattr(self, "adapter_install_approval_ttl_seconds", 30 * 60))
        approval = ApprovalService(self.store).issue(invocation, expires_in=ttl_seconds, scope="tool_call")
        loop = asyncio.get_running_loop()
        waiter = loop.create_future()
        self._approval_waiters[approval["approval_id"]] = waiter
        self.store.transition_turn(
            turn_id,
            {"queued", "running", "awaiting_input", "awaiting_approval"},
            "awaiting_approval",
            {"awaiting_approval_id": approval["approval_id"], "tool_call_id": tool_call_id},
        )
        self.store.append_worker_event(
            turn_id=turn_id,
            event_id=f"approval-required-{approval['approval_id']}",
            event_type="approval_required",
            payload=self._public_adapter_install_approval_payload(approval, descriptor),
            idempotency_key=f"approval-required:{approval['approval_id']}",
        )
        timeout = max(0.0, (_parse_dt(approval["expires_at"]) - datetime.now(timezone.utc)).total_seconds())
        try:
            decided = await asyncio.wait_for(asyncio.shield(waiter), timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._approval_waiters.pop(approval["approval_id"], None)
            self.store.set_approval_terminal_state(approval["approval_id"], "expired")
            raise RuntimeError("approval_expired") from exc
        except asyncio.CancelledError:
            self._approval_waiters.pop(approval["approval_id"], None)
            try:
                self.store.set_approval_terminal_state(approval["approval_id"], "cancelled")
            except Exception:
                pass
            raise
        self._approval_waiters.pop(approval["approval_id"], None)
        self._raise_if_turn_terminal_before_adapter_install(turn_id)
        ticket = self.store.get_approval(approval["approval_id"])
        consumed = ApprovalService(self.store).consume(
            approval["approval_id"],
            self._adapter_install_invocation(
                session_id=session_id,
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                descriptor=descriptor,
                ticket=ticket,
            ),
        )
        if consumed["state"] != "consumed" or decided.get("state") not in {"approved", "consumed"}:
            raise RuntimeError("approval_not_usable")
        self._raise_if_turn_terminal_before_adapter_install(turn_id)
        current_review = self._assert_author_tool_authorized(turn_id, session_id)
        if current_review["review_id"] != review_id:
            raise PermissionError("adapter install review changed while approval was pending")
        self._assert_author_install_evidence(turn_id, review_id, artifact_ref, tool_call_id)
        result = author.install_validated_adapter(
            session_id,
            descriptor,
            turn_id=turn_id,
            review_id=review_id,
            tool_call_id=tool_call_id,
            approval_id=approval["approval_id"],
        )
        try:
            self.store.transition_turn(
                turn_id,
            {"awaiting_input", "awaiting_approval", "running", "queued"},
                "running",
                {"approved_tool_call_id": tool_call_id, "approval_id": approval["approval_id"]},
            )
        except Exception:
            pass
        return result

    def _raise_if_turn_terminal_before_adapter_install(self, turn_id: str) -> None:
        turn = self.store.get_turn(turn_id)
        if turn["status"] in TERMINAL_TURN_STATUSES:
            reason = (
                turn.get("checkpoint", {}).get("cancel_reason")
                or turn.get("checkpoint", {}).get("interrupt_reason")
                or turn["status"]
            )
            raise RuntimeError(str(reason or turn["status"]))

    async def _run_script_with_prepared_approval(
        self,
        scripts: ScriptCapabilities,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        capability_ref: str,
        params: dict,
    ) -> dict:
        claimed = scripts.validate_and_claim_run(
            session_id,
            tool_call_id,
            capability_ref,
            params,
            allow_missing_required=True,
        )
        if claimed.get("missing_required"):
            return await self._pause_script_for_required_input(
                session_id=session_id,
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                capability_ref=capability_ref,
                claimed=claimed,
            )
        reserved_run_ref = ""
        prepared_id = ""
        approval_id = ""
        try:
            claimed_risk = task_risk({"risk": claimed["risk"]})
            # Expand the in-app browser preview so the user watches injection live
            # (managed Chrome + screencast), not an independent "open Chrome yourself" path.
            self._emit_browser_workspace_request(
                turn_id,
                tool_call_id,
                expand=True,
                message=(
                    f"正在准备执行 {claimed.get('adapter_id')}/{claimed.get('task_id')}，"
                    "右侧内置浏览器预览将展示实时页面。"
                ),
            )
            reserved = self.store.reserve_run_ref(
                session_id=session_id,
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                capability_ref=capability_ref,
            )
            reserved_run_ref = reserved["run_ref"]
            prepared = dict(await self._maybe_await(
                self.runtime_bridge.prepare_run(
                    claimed["adapter_id"],
                    claimed["task_id"],
                    claimed["params"],
                    claimed["task_execution_fingerprint"],
                )
            ) or {})
            prepared_id = str(prepared.get("prepared_id") or "")
            if not prepared_id:
                raise RuntimeError("prepared runtime descriptor missing prepared_id")
            prepared_fingerprint = str(prepared.get("task_execution_fingerprint") or "")
            if prepared_fingerprint != str(claimed["task_execution_fingerprint"] or ""):
                raise CapabilityBindingError("prepared runtime execution snapshot mismatch")
            # Re-emit after prepare so the renderer can start screencast with a real binding id
            # before the user approves (approval card alone was too late / easily cleared).
            prepared_binding_id = str(prepared.get("browser_binding_id") or "").strip()
            if prepared_binding_id:
                self._emit_browser_workspace_request(
                    turn_id,
                    tool_call_id,
                    expand=True,
                    browser_binding_id=prepared_binding_id,
                    message=(
                        f"已绑定内置浏览器预览（{claimed.get('adapter_id')}/{claimed.get('task_id')}）。"
                        "右侧只读画面会同步内置浏览器页面；需要人工验证时可申请接管。"
                    ),
                )
            evidence = dict(await self._maybe_await(self.runtime_bridge.capture_approval_evidence(prepared_id)) or {})
            evidence_hash = str(evidence.get("evidence_hash") or evidence.get("artifact_hash") or "")
            if not evidence_hash:
                raise RuntimeError("approval evidence hash is required")
            approval_id = self._persist_prepared_approval(
                session_id=session_id,
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                capability_ref=capability_ref,
                run_ref=reserved_run_ref,
                claimed=claimed,
                prepared=prepared,
                evidence=evidence,
                evidence_hash=evidence_hash,
                risk=claimed_risk,
            )
            loop = asyncio.get_running_loop()
            waiter = loop.create_future()
            self._approval_waiters[approval_id] = waiter
            intent = self.store.get_prepared_intent_by_approval(approval_id)
            timeout = max(0.0, (_parse_dt(intent["expires_at"]) - datetime.now(timezone.utc)).total_seconds())
            auto_consumed = None
            try:
                auto_consumed = self._consume_matching_prepared_session_grant(approval_id, intent)
            except ApprovalStateConflict:
                auto_consumed = None
            if auto_consumed is not None:
                self._approval_waiters.pop(approval_id, None)
                runtime_handle = await self._dispatch_claimed_prepared_intent(auto_consumed["intent"], approval_id)
            else:
                self.store.transition_turn(
                    turn_id,
                    {"queued", "running", "awaiting_input", "awaiting_approval"},
                    "awaiting_approval",
                    {"awaiting_approval_id": approval_id, "tool_call_id": tool_call_id},
                )
                self.store.append_worker_event(
                    turn_id=turn_id,
                    event_id=f"approval-required-{approval_id}",
                    event_type="approval_required",
                    payload=self._public_approval_payload(
                        approval_id,
                        session_id,
                        prepared,
                        evidence,
                        claimed_risk,
                        params=claimed.get("params") if isinstance(claimed.get("params"), dict) else {},
                        params_schema=claimed.get("params_schema") if isinstance(claimed.get("params_schema"), list) else [],
                        attachments=self._public_input_attachments(session_id, turn_id),
                        input_state="awaiting_approval",
                    ),
                    idempotency_key=f"approval-required:{approval_id}",
                )
                try:
                    runtime_handle = await asyncio.wait_for(asyncio.shield(waiter), timeout=timeout)
                except asyncio.TimeoutError as exc:
                    await self._terminalize_prepared_intent(intent, "expired", "approval_expired")
                    raise RuntimeError("approval_expired") from exc
            try:
                terminal = normalize_run_status(dict(await self._maybe_await(
                    self.runtime_bridge.wait_run_terminal(runtime_handle)
                ) or {}))
                if not terminal["terminal"]:
                    raise RuntimeError("prepared run ended without terminal status")
                if not terminal["success"]:
                    failure = self._emit_run_failed(
                        turn_id=turn_id,
                        tool_call_id=tool_call_id,
                        terminal=terminal,
                        runtime_handle=runtime_handle,
                        run_ref=reserved_run_ref,
                    )
                    raise RuntimeError(failure["message"])
                saved = self.store.attach_reserved_run_ref(reserved_run_ref, runtime_handle)
                self.store.update_prepared_intent_state(
                    self.store.get_prepared_intent_by_approval(approval_id)["intent_id"],
                    {"dispatching", "dispatched"},
                    "completed",
                    terminal["status"],
                )
                self.store.consume_claimed_capability_ref(capability_ref, claimed["claim_owner"])
                result_files = self._collect_and_publish_result_files(
                    session_id=session_id,
                    turn_id=turn_id,
                    tool_call_id=tool_call_id,
                    runtime_handle=runtime_handle if isinstance(runtime_handle, dict) else {},
                    terminal=terminal,
                    claimed=claimed,
                    run_ref=saved["run_ref"],
                )
                return {
                    "status": terminal["status"],
                    "terminal": True,
                    "success": True,
                    "run_ref": saved["run_ref"],
                    "result_files": result_files,
                    "outputs": result_files,
                    "message": (
                        "脚本执行完成。结果文件已作为聊天附件发出；"
                        "可用 data_list_outputs / data_preview_table / data_summarize_output 继续分析。"
                        if result_files
                        else "脚本执行完成。未发现可下载结果文件；可用 scripts_get_run 查看状态。"
                    ),
                }
            except Exception as exc:
                latest_intent = self.store.get_prepared_intent_by_approval(approval_id)
                if latest_intent is not None:
                    await self._terminalize_preserving_original(latest_intent, "failed", str(exc) or exc.__class__.__name__, exc)
                raise
        except asyncio.CancelledError:
            if approval_id:
                intent = self.store.get_prepared_intent_by_approval(approval_id)
                if intent is not None:
                    cancel_exc = asyncio.CancelledError()
                    await self._terminalize_preserving_original(intent, "cancelled", "worker_request_cancelled", cancel_exc)
            else:
                if prepared_id:
                    try:
                        await self._maybe_await(self.runtime_bridge.cancel_prepared_run(
                            prepared_id,
                            status="cancelled",
                            error="worker_request_cancelled",
                        ))
                    except Exception:
                        pass
                if reserved_run_ref:
                    try:
                        self.store.mark_run_ref_failed(reserved_run_ref, "failed")
                    except Exception:
                        pass
                self.store.release_capability_ref_claim(capability_ref, claimed["claim_owner"])
            raise
        except Exception:
            if approval_id:
                self._approval_waiters.pop(approval_id, None)
                intent = self.store.get_prepared_intent_by_approval(approval_id)
                if intent is not None and intent["state"] in NONTERMINAL_PREPARED_STATES:
                    await self._terminalize_preserving_original(intent, "failed", "prepared approval failed", RuntimeError("prepared approval failed"))
                raise
            if prepared_id:
                try:
                    await self._maybe_await(self.runtime_bridge.cancel_prepared_run(
                        prepared_id,
                        status="cancelled",
                        error="approval_preparation_failed",
                    ))
                except Exception:
                    pass
            if reserved_run_ref:
                try:
                    self.store.mark_run_ref_failed(reserved_run_ref, "failed")
                except Exception:
                    pass
            self.store.release_capability_ref_claim(capability_ref, claimed["claim_owner"])
            raise

    async def _pause_script_for_required_input(
        self,
        *,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        capability_ref: str,
        claimed: dict,
    ) -> dict:
        """Persist the pre-execution input pause without opening a browser run."""
        now = datetime.now(timezone.utc)
        ttl_seconds = float(getattr(self, "prepared_approval_ttl_seconds", 30 * 60))
        expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
        params_schema = list(claimed.get("params_schema") or [])
        schema_hash = _schema_fingerprint(params_schema)
        canonical_args = {
            "capability_ref": capability_ref,
            "params": dict(claimed.get("params") or {}),
        }
        risk = task_risk({"risk": claimed.get("risk")})
        invocation = ToolInvocation(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            tool_name="scripts.run",
            canonical_tool="scripts.run",
            schema_version=1,
            args=canonical_args,
            # This marker makes an input ticket unusable as an execution ticket.
            artifact_hash=f"sha256:input:{schema_hash}",
            evidence_hash=f"sha256:input:{schema_hash}",
            risk=risk,
            task_execution_fingerprint=claimed["task_execution_fingerprint"],
            approval_scope="tool_call",
            approval_nonce=secrets.token_urlsafe(32),
        )
        normalized = ApprovalService(self.store)._normalized_invocation(invocation)
        ticket = {
            **normalized,
            "state": "pending",
            "expires_at": expires_at,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "consumed_at": None,
        }
        reserved = self.store.reserve_run_ref(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            capability_ref=capability_ref,
        )
        attachments = self._public_input_attachments(session_id, turn_id)
        permitted_attachment_ids = [item["attachment_id"] for item in attachments]
        with self.store.transaction(immediate=True) as conn:
            approval = self.store.create_approval(ticket, conn=conn)
            self.store.create_prepared_intent(
                {
                    "process_generation": self.process_generation,
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "tool_call_id": tool_call_id,
                    "run_ref": reserved["run_ref"],
                    "capability_ref": capability_ref,
                    "adapter_id": claimed["adapter_id"],
                    "task_id": claimed["task_id"],
                    "task_execution_fingerprint": claimed["task_execution_fingerprint"],
                    "canonical_args": canonical_args,
                    "input_schema": params_schema,
                    "input_schema_hash": schema_hash,
                    "permitted_attachment_ids": permitted_attachment_ids,
                    "args_hash": canonical_args_hash("scripts.run", 1, canonical_args),
                    "prepared_id": "",
                    "approval_id": approval["approval_id"],
                    "state": "awaiting_input",
                    "expires_at": expires_at,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                },
                conn=conn,
            )
        approval_id = approval["approval_id"]
        waiter = asyncio.get_running_loop().create_future()
        self._approval_waiters[approval_id] = waiter
        self.store.transition_turn(
            turn_id,
            {"queued", "running", "awaiting_input", "awaiting_approval"},
            "awaiting_input",
            {"awaiting_approval_id": approval_id, "tool_call_id": tool_call_id, "input_state": "awaiting_input"},
        )
        self.store.append_worker_event(
            turn_id=turn_id,
            event_id=f"approval-required-{approval_id}",
            event_type="approval_required",
            payload=self._public_approval_payload(
                approval_id,
                session_id,
                {
                    "adapter_id": claimed["adapter_id"],
                    "task_id": claimed["task_id"],
                    "adapter_label": claimed["adapter_id"],
                    "task_label": claimed["task_id"],
                },
                {},
                risk,
                params=canonical_args["params"],
                params_schema=params_schema,
                attachments=attachments,
                input_state="awaiting_input",
                missing_required=claimed.get("missing_required") or [],
            ),
            idempotency_key=f"approval-required:{approval_id}",
        )
        intent = self.store.get_prepared_intent_by_approval(approval_id)
        timeout = max(0.0, (_parse_dt(intent["expires_at"]) - datetime.now(timezone.utc)).total_seconds())
        try:
            runtime_handle = await asyncio.wait_for(asyncio.shield(waiter), timeout=timeout)
        except asyncio.TimeoutError as exc:
            await self._terminalize_prepared_intent(intent, "expired", "approval_expired")
            raise RuntimeError("approval_expired") from exc
        # The existing scripts.run path owns terminal waiting and result attachment.
        # The input pause returns only after update_pending_approval_params has rebound
        # this same intent and the user has subsequently allowed it.
        terminal = normalize_run_status(dict(await self._maybe_await(
            self.runtime_bridge.wait_run_terminal(runtime_handle)
        ) or {}))
        if not terminal["terminal"] or not terminal["success"]:
            failure = self._emit_run_failed(
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                terminal=terminal,
                runtime_handle=runtime_handle,
                run_ref=reserved["run_ref"],
            )
            raise RuntimeError(failure["message"])
        saved = self.store.attach_reserved_run_ref(reserved["run_ref"], runtime_handle)
        self.store.update_prepared_intent_state(
            self.store.get_prepared_intent_by_approval(approval_id)["intent_id"],
            {"dispatching", "dispatched"},
            "completed",
            terminal["status"],
        )
        self.store.consume_claimed_capability_ref(capability_ref, claimed["claim_owner"])
        result_files = self._collect_and_publish_result_files(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            runtime_handle=runtime_handle if isinstance(runtime_handle, dict) else {},
            terminal=terminal,
            claimed={**claimed, "params": self.store.get_prepared_intent_by_approval(approval_id)["canonical_args"].get("params") or {}},
            run_ref=saved["run_ref"],
        )
        return {
            "status": terminal["status"],
            "terminal": True,
            "success": True,
            "run_ref": saved["run_ref"],
            "result_files": result_files,
            "outputs": result_files,
            "message": "脚本执行完成。结果文件已作为聊天附件发出；可继续分析结果文件。",
        }

    def _public_input_attachments(self, session_id: str, turn_id: str) -> list[dict]:
        safe = []
        for item in self.store.list_session_attachments(session_id):
            if item.get("state") not in {"staged", "bound"}:
                continue
            bound_turn = str(item.get("turn_id") or "")
            if bound_turn and bound_turn != turn_id:
                continue
            safe.append({
                "attachment_id": str(item["attachment_id"]),
                "sanitized_name": str(item["sanitized_name"]),
                "media_type": str(item["media_type"]),
                "size": int(item.get("size") or 0),
            })
        return safe

    def _runtime_params_from_attachment_ids(self, intent: dict, params_schema: list[dict], public_params: dict) -> dict:
        runtime_params = dict(public_params or {})
        schema_by_id = {
            str(spec.get("id") or "").strip(): spec
            for spec in params_schema or []
            if isinstance(spec, dict) and str(spec.get("id") or "").strip()
        }
        for param_id, spec in schema_by_id.items():
            if not _is_file_input(spec) or param_id not in runtime_params:
                continue
            attachment_id = runtime_params[param_id]
            if not isinstance(attachment_id, str) or not re.fullmatch(r"att_[A-Za-z0-9_-]{20,}", attachment_id):
                raise ValueError(f"file parameter must be a staged attachment id: {param_id}")
            record = self.store.get_attachment(attachment_id)
            if record.get("session_id") != intent["session_id"]:
                raise PermissionError("attachment session mismatch")
            if record.get("state") not in {"staged", "bound"}:
                raise ValueError("attachment is not available")
            if record.get("turn_id") and record.get("turn_id") != intent["turn_id"]:
                raise PermissionError("attachment turn binding mismatch")
            runtime_params[param_id] = {
                "path": str(self.attachments._resolve_relative(record["relative_path"])),
                "filename": record["sanitized_name"],
            }
        return runtime_params

    def _return_pending_approval_to_input(
        self,
        intent: dict,
        approval_id: str,
        claimed: dict,
        params_schema: list[dict],
    ) -> None:
        """Make a failed re-prepare retryable without leaving a dispatchable stale run."""
        current = self.store.get_prepared_intent(intent["intent_id"])
        if current["state"] == "reconfiguring":
            current = self.store.update_prepared_intent_state(
                intent["intent_id"],
                {"reconfiguring"},
                "awaiting_input",
                "",
            )
        if current["state"] != "awaiting_input":
            return
        self.store.transition_turn(
            intent["turn_id"],
            {"awaiting_input", "awaiting_approval"},
            "awaiting_input",
            {
                "awaiting_approval_id": approval_id,
                "tool_call_id": intent["tool_call_id"],
                "input_state": "awaiting_input",
            },
        )
        attachments = self._public_input_attachments(intent["session_id"], intent["turn_id"])
        retry_key = secrets.token_hex(6)
        self.store.append_worker_event(
            turn_id=intent["turn_id"],
            event_id=f"approval-required-{approval_id}-retry-{retry_key}",
            event_type="approval_required",
            payload=self._public_approval_payload(
                approval_id,
                intent["session_id"],
                {
                    "adapter_id": claimed["adapter_id"],
                    "task_id": claimed["task_id"],
                    "adapter_label": claimed["adapter_id"],
                    "task_label": claimed["task_id"],
                },
                {},
                task_risk({"risk": claimed["risk"]}),
                params=claimed["params"],
                params_schema=params_schema,
                attachments=attachments,
                input_state="awaiting_input",
            ),
            idempotency_key=f"approval-required-retry:{approval_id}:{retry_key}",
        )

    async def update_pending_approval_params(self, approval_id: str, params: dict) -> dict:
        """Validate public values, rebuild a pending script approval, and keep its waiter alive."""
        if not isinstance(params, dict):
            raise ValueError("approval params must be an object")
        intent = self.store.get_prepared_intent_by_approval(approval_id)
        if intent is None:
            raise KeyError(approval_id)
        if intent["state"] not in {"awaiting_input", "awaiting_approval"}:
            raise ApprovalStateConflict(approval_id, intent["state"], {"awaiting_input", "awaiting_approval"})
        ticket = self.store.get_approval(approval_id)
        if ticket["state"] != "pending":
            raise ApprovalStateConflict(approval_id, ticket["state"], {"pending"})
        scripts = ScriptCapabilities(
            self.store,
            runtime_bridge=self.runtime_bridge,
            execution_snapshot_provider=self.script_execution_snapshot_provider,
        )
        claimed = scripts.validate_and_claim_run(
            intent["session_id"],
            intent["tool_call_id"],
            intent["capability_ref"],
            params,
        )
        params_schema = list(claimed.get("params_schema") or [])
        runtime_params = self._runtime_params_from_attachment_ids(intent, params_schema, claimed["params"])
        previous_prepared_id = ""
        if intent["state"] == "awaiting_approval":
            reconfiguring = self.store.update_prepared_intent_state(
                intent["intent_id"], {"awaiting_approval"}, "reconfiguring", "approval_params_changed"
            )
            previous_prepared_id = str(reconfiguring.get("prepared_id") or "")
            try:
                if previous_prepared_id:
                    await self._maybe_await(self.runtime_bridge.cancel_prepared_run(
                        previous_prepared_id,
                        status="cancelled",
                        error="approval_params_changed",
                    ))
            except Exception:
                self.store.update_prepared_intent_state(intent["intent_id"], {"reconfiguring"}, "awaiting_approval", "")
                raise
        prepared = {}
        prepared_id = ""
        try:
            self._emit_browser_workspace_request(
                intent["turn_id"],
                intent["tool_call_id"],
                expand=True,
                message="参数已确认，正在准备内置浏览器执行预览。",
            )
            prepared = dict(await self._maybe_await(
                self.runtime_bridge.prepare_run(
                    claimed["adapter_id"],
                    claimed["task_id"],
                    runtime_params,
                    claimed["task_execution_fingerprint"],
                )
            ) or {})
            prepared_id = str(prepared.get("prepared_id") or "")
            if not prepared_id:
                raise RuntimeError("prepared runtime descriptor missing prepared_id")
            if str(prepared.get("task_execution_fingerprint") or "") != str(claimed["task_execution_fingerprint"] or ""):
                raise CapabilityBindingError("prepared runtime execution snapshot mismatch")
            evidence = dict(await self._maybe_await(self.runtime_bridge.capture_approval_evidence(prepared_id)) or {})
            evidence_hash = str(evidence.get("evidence_hash") or evidence.get("artifact_hash") or "")
            if not evidence_hash:
                raise RuntimeError("approval evidence hash is required")
            canonical_args = {"capability_ref": intent["capability_ref"], "params": claimed["params"]}
            args_hash = canonical_args_hash("scripts.run", 1, canonical_args)
            attachments = self._public_input_attachments(intent["session_id"], intent["turn_id"])
            schema_hash = _schema_fingerprint(params_schema)
            nonce = secrets.token_urlsafe(32)
            with self.store.transaction(immediate=True) as conn:
                self.store.rebind_pending_approval(
                    approval_id,
                    args_hash=args_hash,
                    artifact_hash=evidence_hash,
                    evidence_hash=evidence_hash,
                    nonce=nonce,
                    browser_generation=prepared.get("browser_generation"),
                    browser_binding_id=str(prepared.get("browser_binding_id") or ""),
                    runtime_generation=str(prepared.get("runtime_generation") or ""),
                    target_generation=prepared.get("target_generation"),
                    task_execution_fingerprint=claimed["task_execution_fingerprint"],
                    conn=conn,
                )
                rebound = self.store.rebind_pending_input_intent(
                    intent["intent_id"],
                    canonical_args=canonical_args,
                    args_hash=args_hash,
                    prepared=prepared,
                    evidence_hash=evidence_hash,
                    evidence_url=evidence.get("evidence_url") or evidence.get("safe_evidence_url") or "",
                    input_schema=params_schema,
                    input_schema_hash=schema_hash,
                    permitted_attachment_ids=[item["attachment_id"] for item in attachments],
                    conn=conn,
                )
        except Exception:
            if prepared_id:
                try:
                    await self._maybe_await(self.runtime_bridge.cancel_prepared_run(
                        prepared_id,
                        status="cancelled",
                        error="approval_params_reprepare_failed",
                    ))
                except Exception:
                    pass
            self._return_pending_approval_to_input(intent, approval_id, claimed, params_schema)
            raise
        self.store.transition_turn(
            intent["turn_id"],
            {"awaiting_input", "awaiting_approval"},
            "awaiting_approval",
            {"awaiting_approval_id": approval_id, "tool_call_id": intent["tool_call_id"], "input_state": "awaiting_approval"},
        )
        binding_id = str(prepared.get("browser_binding_id") or "")
        if binding_id:
            self._emit_browser_workspace_request(
                intent["turn_id"], intent["tool_call_id"], expand=True, browser_binding_id=binding_id,
                message="参数已更新，等待你确认执行。",
            )
        payload = self._public_approval_payload(
            approval_id,
            intent["session_id"],
            prepared,
            evidence,
            task_risk({"risk": claimed["risk"]}),
            params=claimed["params"],
            params_schema=params_schema,
            attachments=attachments,
            input_state="awaiting_approval",
        )
        self.store.append_worker_event(
            turn_id=intent["turn_id"],
            event_id=f"approval-required-{approval_id}-rebound-{args_hash[:12]}",
            event_type="approval_required",
            payload=payload,
            idempotency_key=f"approval-required-rebound:{approval_id}:{args_hash}",
        )
        self.store.append_worker_event(
            turn_id=intent["turn_id"],
            event_id=f"approval-params-changed-{approval_id}-{args_hash[:12]}",
            event_type="approval_params_changed",
            payload={"approval_id": approval_id, "input_state": "awaiting_approval"},
            idempotency_key=f"approval-params-changed:{approval_id}:{args_hash}",
        )
        return {**payload, "input_state": "awaiting_approval", "intent_id": rebound["intent_id"]}

    def _persist_prepared_approval(
        self,
        *,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        capability_ref: str,
        run_ref: str,
        claimed: dict,
        prepared: dict,
        evidence: dict,
        evidence_hash: str,
        risk,
    ) -> str:
        now = datetime.now(timezone.utc)
        ttl_seconds = float(getattr(self, "prepared_approval_ttl_seconds", 30 * 60))
        expires_at = (now + timedelta(seconds=ttl_seconds)).isoformat()
        nonce = secrets.token_urlsafe(32)
        canonical_args = {
            "capability_ref": capability_ref,
            "params": claimed["params"],
        }
        invocation = ToolInvocation(
            session_id=session_id,
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            tool_name="scripts.run",
            canonical_tool="scripts.run",
            schema_version=1,
            args=canonical_args,
            artifact_hash=evidence_hash,
            evidence_hash=evidence_hash,
            risk=risk,
            browser_generation=prepared.get("browser_generation"),
            browser_binding_id=str(prepared.get("browser_binding_id") or ""),
            runtime_generation=str(prepared.get("runtime_generation") or ""),
            target_generation=prepared.get("target_generation"),
            task_execution_fingerprint=claimed["task_execution_fingerprint"],
            approval_scope="tool_call",
            approval_nonce=nonce,
        )
        normalized = ApprovalService(self.store)._normalized_invocation(invocation)
        ticket = {
            **normalized,
            "state": "pending",
            "expires_at": expires_at,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "consumed_at": None,
        }
        with self.store.transaction(immediate=True) as conn:
            approval = self.store.create_approval(ticket, conn=conn)
            self.store.create_prepared_intent(
                {
                    "process_generation": self.process_generation,
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "tool_call_id": tool_call_id,
                    "run_ref": run_ref,
                    "capability_ref": capability_ref,
                    "adapter_id": claimed["adapter_id"],
                    "task_id": claimed["task_id"],
                    "task_execution_fingerprint": claimed["task_execution_fingerprint"],
                    "canonical_args": canonical_args,
                    "args_hash": canonical_args_hash("scripts.run", 1, canonical_args),
                    "prepared_id": prepared["prepared_id"],
                    "run_uid": prepared.get("run_uid") or "",
                    "task_run_id": str(prepared.get("task_run_id") or ""),
                    "browser_binding_id": prepared.get("browser_binding_id") or "",
                    "runtime_generation": prepared.get("runtime_generation") or "",
                    "target_generation": prepared.get("target_generation"),
                    "approval_id": approval["approval_id"],
                    "evidence_hash": evidence_hash,
                    "evidence_url": evidence.get("evidence_url") or evidence.get("safe_evidence_url") or "",
                    "state": "awaiting_approval",
                    "expires_at": expires_at,
                    "created_at": now.isoformat(),
                    "updated_at": now.isoformat(),
                },
                conn=conn,
            )
            return approval["approval_id"]

    def _public_approval_payload(
        self,
        approval_id: str,
        session_id: str,
        prepared: dict,
        evidence: dict,
        risk=None,
        params: dict | None = None,
        params_schema: list[dict] | None = None,
        attachments: list[dict] | None = None,
        input_state: str = "awaiting_approval",
        missing_required: list[str] | None = None,
    ) -> dict:
        normalized_risk = task_risk({"risk": risk}) if risk else task_risk({})
        safe_params = _public_params_summary(
            params if isinstance(params, dict) else prepared.get("params"),
            params_schema=params_schema,
            attachments=attachments,
        )
        adapter_id = prepared.get("adapter_id")
        task_id = prepared.get("task_id")
        adapter_label = prepared.get("adapter_label") or adapter_id
        task_label = prepared.get("task_label") or task_id
        return {
            "approval_id": approval_id,
            "session_id": session_id,
            "canonical_tool": "scripts.run",
            "adapter_id": adapter_id,
            "task_id": task_id,
            "adapter_label": adapter_label,
            "task_label": task_label,
            "title": f"确认执行：{adapter_label} / {task_label}",
            "summary": f"将在内置浏览器中注入并执行脚本 {adapter_id}/{task_id}",
            "description": (
                "请确认下方参数与配置（数据表/时间范围等）。确认后将展开右侧内置浏览器预览并实时执行。"
            ),
            "params": safe_params,
            "params_schema": _public_params_schema(params_schema),
            "attachments": [
                {
                    "attachment_id": str(item.get("attachment_id") or ""),
                    "sanitized_name": str(item.get("sanitized_name") or "附件"),
                    "media_type": str(item.get("media_type") or ""),
                    "size": int(item.get("size") or 0),
                }
                for item in (attachments or [])
                if isinstance(item, dict) and str(item.get("attachment_id") or "")
            ],
            "input_state": str(input_state or "awaiting_approval"),
            "missing_required": [str(item) for item in (missing_required or []) if str(item)],
            "browser_binding_id": prepared.get("browser_binding_id"),
            "evidence_hash": evidence.get("evidence_hash"),
            "evidence_url": evidence.get("evidence_url") or evidence.get("safe_evidence_url"),
            "url": evidence.get("url"),
            "captured_at": evidence.get("captured_at"),
            "risk": {
                "effect_level": normalized_risk.effect_level,
                "egress_level": normalized_risk.egress_level,
            },
            "scope": "tool_call",
        }

    def _emit_browser_workspace_request(
        self,
        turn_id: str,
        tool_call_id: str,
        *,
        expand: bool = True,
        launch_required: bool = False,
        message: str = "",
        browser_binding_id: str = "",
    ) -> None:
        try:
            payload = {
                "expand": bool(expand),
                "launch_required": bool(launch_required),
                "message": str(message or ""),
            }
            safe_binding = str(browser_binding_id or "").strip()
            if safe_binding:
                payload["browser_binding_id"] = safe_binding
            self.store.append_worker_event(
                turn_id=turn_id,
                event_id=f"browser-workspace-{tool_call_id}-{secrets.token_hex(4)}",
                event_type="browser_workspace_request",
                payload=payload,
                idempotency_key=f"browser-workspace:{tool_call_id}:{secrets.token_hex(4)}",
            )
        except Exception:
            pass

    def _emit_run_failed(
        self,
        *,
        turn_id: str,
        tool_call_id: str,
        terminal: dict,
        runtime_handle: dict | None,
        run_ref: str = "",
    ) -> dict:
        """Publish only a retry-safe failure event; terminal internals stay Gateway-private."""
        safe_terminal = terminal if isinstance(terminal, dict) else {}
        safe_handle = runtime_handle if isinstance(runtime_handle, dict) else {}
        failure = public_terminal_failure(
            phase=str(safe_terminal.get("phase") or ""),
            failure_code=str(safe_terminal.get("failure_code") or ""),
            error=str(safe_terminal.get("error") or safe_terminal.get("message") or ""),
        )
        binding_id = str(
            safe_terminal.get("browser_binding_id")
            or safe_handle.get("browser_binding_id")
            or ""
        ).strip()
        payload = {
            "run_ref": str(run_ref or "").strip(),
            "browser_binding_id": binding_id,
            "code": failure["code"],
            "message": failure["message"],
            "can_request_control": bool(failure["can_request_control"]),
        }
        takeover_reason = str(failure.get("takeover_reason") or "").strip()
        if takeover_reason:
            payload["takeover_reason"] = takeover_reason
        self.store.append_worker_event(
            turn_id=turn_id,
            event_id=f"run-failed-{tool_call_id}-{secrets.token_hex(6)}",
            event_type="run_failed",
            payload=payload,
            idempotency_key=f"run-failed:{tool_call_id}:{secrets.token_hex(6)}",
        )
        return payload

    def _collect_and_publish_result_files(
        self,
        *,
        session_id: str,
        turn_id: str,
        tool_call_id: str,
        runtime_handle: dict,
        terminal: dict,
        claimed: dict,
        run_ref: str,
    ) -> list[dict]:
        data = self._data_capabilities()
        handle = runtime_handle if isinstance(runtime_handle, dict) else {}
        task_run_id = handle.get("task_run_id") or terminal.get("task_run_id")
        instance_uid = str(
            handle.get("run_uid")
            or terminal.get("run_uid")
            or handle.get("instance_uid")
            or ""
        ).strip()
        try:
            collected = data.collect_run_outputs(
                session_id,
                task_run_id=task_run_id,
                instance_uid=instance_uid,
                adapter_id=str(claimed.get("adapter_id") or ""),
                task_id=str(claimed.get("task_id") or ""),
            )
        except Exception:
            collected = {"outputs": []}
        outputs = list(collected.get("outputs") or [])
        cards = [data.public_result_file_card(item) for item in outputs if item]
        cards = [item for item in cards if item.get("output_ref")]
        analysis_context = [data.public_analysis_context(item) for item in cards]
        if cards:
            try:
                self.store.append_worker_event(
                    turn_id=turn_id,
                    event_id=f"result-files-{tool_call_id}",
                    event_type="result_files",
                    payload={
                        "run_ref": run_ref,
                        "tool_call_id": tool_call_id,
                        "adapter_id": claimed.get("adapter_id"),
                        "task_id": claimed.get("task_id"),
                        "files": cards,
                        "analysis_context": analysis_context,
                        "count": len(cards),
                        "message": f"已生成 {len(cards)} 个结果文件，可在聊天中打开或继续分析。",
                    },
                    idempotency_key=f"result-files:{tool_call_id}",
                )
            except Exception:
                pass
        return cards

    def _public_adapter_install_approval_payload(self, approval: dict, descriptor: dict) -> dict:
        return {
            "approval_id": approval["approval_id"],
            "state": approval["state"],
            "turn_id": approval.get("turn_id", ""),
            "tool_call_id": approval.get("tool_call_id", ""),
            "canonical_tool": "author.install_adapter",
            "session_id": approval.get("session_id", ""),
            "adapter_id": descriptor.get("adapter_id", ""),
            "version": descriptor.get("version", ""),
            "artifact_hash": descriptor.get("content_hash", ""),
            "content_hash": descriptor.get("content_hash", ""),
            "files": list(descriptor.get("files") or []),
            "summary": f"Install local adapter {descriptor.get('adapter_id', '')}",
            "description": "Copy validated adapter files into the local adapter directory without overwriting existing adapters.",
            "risk": {
                "effect_level": "local_write",
                "egress_level": "local_only",
            },
            "scope": "tool_call",
        }

    def _public_approval_decision_payload(self, approval: dict, decision: str) -> dict:
        return {
            "approval_id": approval["approval_id"],
            "state": approval["state"],
            "decision": str(decision or ""),
            "turn_id": approval.get("turn_id", ""),
            "tool_call_id": approval.get("tool_call_id", ""),
            "canonical_tool": approval.get("canonical_tool", ""),
            "scope": approval.get("scope", ""),
        }

    def _prepared_session_grant_identity(self, intent: dict, approval: dict) -> dict:
        canonical_args = intent.get("canonical_args") if isinstance(intent.get("canonical_args"), dict) else {}
        params = canonical_args.get("params") if isinstance(canonical_args.get("params"), dict) else {}
        payload = {
            "adapter_id": intent.get("adapter_id") or "",
            "task_id": intent.get("task_id") or "",
            "params": params,
            "risk_effect_level": approval["risk_effect_level"],
            "risk_egress_level": approval["risk_egress_level"],
            "browser_binding_id": intent.get("browser_binding_id") or "",
            "runtime_generation": intent.get("runtime_generation") or "",
            "target_generation": intent.get("target_generation"),
            "task_execution_fingerprint": intent.get("task_execution_fingerprint") or "",
        }
        return {
            "adapter_id": payload["adapter_id"],
            "task_id": payload["task_id"],
            "task_execution_fingerprint": payload["task_execution_fingerprint"],
            "stable_invocation_hash": canonical_args_hash("scripts.run.session_grant", 1, payload),
        }

    def _consume_matching_prepared_session_grant(self, approval_id: str, intent: dict) -> dict | None:
        with self.store.transaction(immediate=True) as conn:
            ticket = self.store.get_approval(approval_id, conn=conn)
            if ticket["state"] != "pending":
                return None
            grant = self.store.find_active_approval_grant(
                ticket,
                conn=conn,
                identity=self._prepared_session_grant_identity(intent, ticket),
            )
            if grant is None:
                return None
            self.store.update_approval_state(approval_id, "approved", conn=conn)
            consumed = self.store.mark_approval_consumed(approval_id, conn=conn)
            claimed_intent = self.store.update_prepared_intent_state(
                intent["intent_id"],
                {"awaiting_approval"},
                "dispatching",
                "",
                conn=conn,
            )
        return {"approval": consumed, "intent": claimed_intent}

    async def _terminalize_preserving_original(self, intent: dict, target: str, reason: str, original: BaseException) -> None:
        try:
            await self._terminalize_prepared_intent(intent, target, reason)
        except Exception as cleanup_exc:
            if hasattr(original, "add_note"):
                original.add_note(f"prepared intent cleanup failed: {cleanup_exc}")

    async def _dispatch_claimed_prepared_intent(self, claimed_intent: dict, approval_id: str) -> dict:
        self.store.transition_turn(
            claimed_intent["turn_id"],
            {"awaiting_input", "awaiting_approval", "running"},
            "running",
            {"approval_id": approval_id, "tool_call_id": claimed_intent["tool_call_id"]},
        )
        try:
            runtime_handle = dict(await self._maybe_await(
                self.runtime_bridge.dispatch_prepared_run(claimed_intent["prepared_id"])
            ) or {})
        except Exception as exc:
            await self._terminalize_preserving_original(
                claimed_intent,
                "failed",
                str(exc) or "prepared dispatch failed",
                exc,
            )
            waiter = self._approval_waiters.pop(approval_id, None)
            if waiter is not None and not waiter.done():
                waiter.set_exception(RuntimeError(str(exc) or "prepared dispatch failed"))
            raise RuntimeError(f"prepared dispatch failed: {str(exc) or 'prepared dispatch failed'}") from exc
        try:
            self.store.update_prepared_intent_state(
                claimed_intent["intent_id"],
                {"dispatching"},
                "dispatched",
                "",
                runtime_handle=runtime_handle,
            )
        except Exception:
            raced = self.store.get_prepared_intent(claimed_intent["intent_id"])
            if raced["state"] in {"cancelled", "interrupted"} and hasattr(self.runtime_bridge, "stop_dispatched_run"):
                await self._maybe_await(self.runtime_bridge.stop_dispatched_run(runtime_handle, reason=raced["state"]))
                waiter = self._approval_waiters.pop(approval_id, None)
                if waiter is not None and not waiter.done():
                    waiter.set_exception(RuntimeError(raced["terminal_reason"] or raced["state"]))
                raise RuntimeError(raced["terminal_reason"] or raced["state"])
            raise
        current_intent = self.store.get_prepared_intent(claimed_intent["intent_id"])
        if self.store.get_turn(claimed_intent["turn_id"])["status"] in {"cancelled", "interrupted"}:
            terminal_status = self.store.get_turn(claimed_intent["turn_id"])["status"]
            await self._terminalize_prepared_intent(current_intent, terminal_status, "turn_already_terminal")
            raise RuntimeError("turn_already_terminal")
        return runtime_handle

    async def decide_approval(self, approval_id: str, decision: str) -> dict:
        normalized = str(decision or "").strip()
        intent = self.store.get_prepared_intent_by_approval(approval_id)
        if intent is None:
            ticket = self.store.get_approval(approval_id)
            if ticket["canonical_tool"] in {"schedules.create", "schedules.patch"}:
                if normalized == "reject":
                    rejected = ApprovalService(self.store).decide(approval_id, normalized)
                    return self._public_approval_decision_payload(rejected, normalized)
                if normalized != "allow_once":
                    raise ValueError("schedule approvals can only be allowed once")
                decided = ApprovalService(self.store).decide(approval_id, normalized)
                return self._public_approval_decision_payload(decided, normalized)
            if ticket["canonical_tool"] != "author.install_adapter":
                decided = ApprovalService(self.store).decide(approval_id, normalized)
                return self._public_approval_decision_payload(decided, normalized)
            if normalized == "allow_session":
                raise ValueError("adapter installation approvals can only be allowed once")
            if normalized == "reject":
                try:
                    rejected = ApprovalService(self.store).decide(approval_id, normalized)
                except ApprovalExpired:
                    waiter = self._approval_waiters.pop(approval_id, None)
                    if waiter is not None and not waiter.done():
                        waiter.set_exception(RuntimeError("approval_expired"))
                    raise
                waiter = self._approval_waiters.pop(approval_id, None)
                if waiter is not None and not waiter.done():
                    waiter.set_exception(RuntimeError("approval_rejected"))
                return self._public_approval_decision_payload(rejected, normalized)
            try:
                decided = ApprovalService(self.store).decide(approval_id, normalized)
            except ApprovalExpired:
                waiter = self._approval_waiters.pop(approval_id, None)
                if waiter is not None and not waiter.done():
                    waiter.set_exception(RuntimeError("approval_expired"))
                raise
            waiter = self._approval_waiters.get(approval_id)
            if waiter is not None and not waiter.done():
                waiter.set_result(decided)
            return self._public_approval_decision_payload(decided, normalized)
        if intent["state"] == "awaiting_input" and normalized in {"allow_once", "allow_session"}:
            raise ValueError("required script parameters must be submitted before approval")
        if normalized == "reject":
            rejected = self.store.reject_pending_prepared_approval(approval_id, "approval_rejected")
            claimed_intent = rejected["intent"]
            claimed_intent["_previous_state"] = intent["state"]
            await self._finish_claimed_terminal_cleanup(claimed_intent, "rejected", "approval_rejected")
            finalized = self.store.update_prepared_intent_state(
                claimed_intent["intent_id"],
                {PREPARED_CLEANUP_STATE},
                "rejected",
                "approval_rejected",
                clear_cleanup=True,
            )
            self._notify_terminal_waiter(finalized, "approval_rejected")
            return self._public_approval_decision_payload(rejected["approval"], normalized)
        if normalized not in {"allow_once", "allow_session"}:
            raise ValueError("approval decision must be allow_once, allow_session, or reject")
        with self.store.transaction(immediate=True) as conn:
            ticket = self.store.get_approval(approval_id, conn=conn)
            if _parse_dt(ticket["expires_at"]) <= datetime.now(timezone.utc):
                claimed_intent = self.store.update_prepared_intent_state(
                    intent["intent_id"],
                    {"awaiting_approval"},
                    "expired",
                    "approval_expired",
                    conn=conn,
                )
                self.store.set_approval_terminal_state(approval_id, "expired", conn=conn)
                consumed = None
            else:
                if normalized == "allow_session" and ticket["risk_effect_level"] == "irreversible":
                    raise ValueError("irreversible approvals can only be allowed once")
                turn_mode = ""
                try:
                    turn_mode = str(self.store.get_turn(ticket["turn_id"]).get("mode") or "")
                except Exception:
                    turn_mode = ""
                if normalized == "allow_session" and not allows_session_grant(turn_mode):
                    raise ValueError("session grants are only available under auto approval preference")
                approved = self.store.update_approval_state(approval_id, "approved", conn=conn, decision=normalized)
                if normalized == "allow_session":
                    self.store.create_approval_grant(
                        approved,
                        conn=conn,
                        identity=self._prepared_session_grant_identity(intent, approved),
                    )
                consumed = self.store.mark_approval_consumed(approval_id, conn=conn)
                claimed_intent = self.store.update_prepared_intent_state(
                    intent["intent_id"],
                    {"awaiting_approval"},
                    "dispatching",
                    "",
                    conn=conn,
                )
        if consumed is None and claimed_intent["state"] == "expired":
            await self._finish_claimed_terminal_cleanup(claimed_intent, "expired", "approval_expired")
            raise RuntimeError("approval_expired")
        runtime_handle = await self._dispatch_claimed_prepared_intent(claimed_intent, approval_id)
        waiter = self._approval_waiters.get(approval_id)
        if waiter is None:
            try:
                self.store.fail_tool_call(claimed_intent["tool_call_id"], "prepared approval waiter disappeared")
            except Exception:
                pass
            try:
                self.store.transition_turn(
                    claimed_intent["turn_id"],
                    {"running", "awaiting_input", "awaiting_approval"},
                    "failed",
                    {"approval_id": approval_id, "tool_call_id": claimed_intent["tool_call_id"], "error": "prepared approval waiter disappeared"},
                )
            except Exception:
                pass
            raise RuntimeError("prepared approval has no live waiter")
        if not waiter.done():
            waiter.set_result(runtime_handle)
        return self._public_approval_decision_payload(consumed, normalized)

    async def _finish_claimed_terminal_cleanup(self, intent: dict, target: str, reason: str) -> dict:
        cleanup_state = intent.get("_previous_state") or intent.get("cleanup_previous_state") or intent.get("state")
        errors = []
        if cleanup_state == "dispatched":
            if hasattr(self.runtime_bridge, "stop_dispatched_run"):
                try:
                    await self._maybe_await(self.runtime_bridge.stop_dispatched_run(intent.get("runtime_handle") or {}, reason=target))
                except Exception as exc:
                    errors.append(exc)
        elif cleanup_state in {"awaiting_input", "awaiting_approval", "dispatching", "expired", "cancelled", "interrupted", "rejected"}:
            if intent.get("prepared_id") and hasattr(self.runtime_bridge, "cancel_prepared_run"):
                try:
                    await self._maybe_await(self.runtime_bridge.cancel_prepared_run(
                        intent["prepared_id"],
                        status=target,
                        error=reason,
                    ))
                except Exception as exc:
                    if not _is_missing_prepared_cleanup_error(exc):
                        errors.append(exc)
        try:
            self.store.mark_run_ref_failed(intent["run_ref"], "failed")
        except Exception as exc:
            errors.append(exc)
        try:
            self.store.fail_tool_call(intent["tool_call_id"], reason)
        except Exception as exc:
            errors.append(exc)
        try:
            approval = self.store.get_approval(intent["approval_id"])
        except Exception:
            approval = {}
        try:
            if approval.get("state") == "consumed":
                self.store.consume_claimed_capability_ref(intent["capability_ref"], intent["tool_call_id"])
            else:
                self.store.release_capability_ref_claim(intent["capability_ref"], intent["tool_call_id"])
        except Exception as exc:
            if "already consumed" not in str(exc) and "claim not active" not in str(exc):
                errors.append(exc)
        if errors:
            if len(errors) == 1:
                raise errors[0]
            failure = RuntimeError(f"prepared intent cleanup failed with {len(errors)} error(s)")
            failure.__cause__ = errors[0]
            raise failure
        return self.store.get_prepared_intent(intent["intent_id"])

    def _notify_terminal_waiter(self, intent: dict, reason: str) -> None:
        waiter = self._approval_waiters.pop(intent["approval_id"], None)
        if waiter is not None and not waiter.done():
            if reason in {"approval_expired", "worker_request_cancelled"}:
                waiter.cancel()
            else:
                waiter.set_exception(RuntimeError(reason))

    def _prepared_cleanup_lock_for(self, intent_id: str) -> asyncio.Lock:
        lock = self._prepared_cleanup_locks.get(intent_id)
        if lock is None:
            lock = asyncio.Lock()
            self._prepared_cleanup_locks[intent_id] = lock
        return lock

    async def _terminalize_prepared_intent(
        self,
        intent: dict,
        target: str,
        reason: str,
        *,
        finalize_turn: bool = True,
    ) -> dict:
        intent_id = str(intent.get("intent_id") or "")
        if not intent_id:
            raise KeyError("prepared intent id is required")
        async with self._prepared_cleanup_lock_for(intent_id):
            (
                finalized,
                effective_target,
                effective_reason,
                did_finalize,
            ) = await self._terminalize_prepared_intent_locked(
                intent_id, target, reason,
            )
        if did_finalize and finalize_turn and effective_target in {"cancelled", "interrupted", "expired", "failed"}:
            await self.finish_turn(FinishTurnCommand(
                turn_id=finalized["turn_id"],
                status=effective_target,
                reason=effective_reason,
                checkpoint={
                    "approval_id": finalized["approval_id"],
                    "tool_call_id": finalized["tool_call_id"],
                },
            ))
        return self.store.get_prepared_intent(finalized["intent_id"])

    async def _terminalize_prepared_intent_locked(
        self,
        intent_id: str,
        target: str,
        reason: str,
    ) -> tuple[dict, str, str, bool]:
        try:
            with self.store.transaction(immediate=True) as conn:
                current = self.store.get_prepared_intent(intent_id, conn=conn)
                previous_state = current["state"]
                if previous_state == PREPARED_CLEANUP_STATE:
                    claimed = current
                    target = current.get("cleanup_target") or target
                    reason = current.get("cleanup_reason") or reason
                    previous_state = current.get("cleanup_previous_state") or previous_state
                elif previous_state not in CLAIMABLE_PREPARED_STATES:
                    return current, target, reason, False
                else:
                    claimed = self.store.update_prepared_intent_state(
                        intent_id,
                        CLAIMABLE_PREPARED_STATES,
                        PREPARED_CLEANUP_STATE,
                        reason,
                        cleanup_target=target,
                        cleanup_reason=reason,
                        cleanup_previous_state=previous_state,
                        conn=conn,
                    )
                    approval_state = {
                        "expired": "expired",
                        "rejected": "rejected",
                        "cancelled": "rejected",
                        "interrupted": "rejected",
                        "failed": "failed",
                    }.get(target)
                    if approval_state:
                        self.store.set_approval_terminal_state(current["approval_id"], approval_state, conn=conn)
        except ApprovalStateConflict:
            return self.store.get_prepared_intent(intent_id), target, reason, False
        claimed["_previous_state"] = previous_state
        await self._finish_claimed_terminal_cleanup(claimed, target, reason)
        finalized = self.store.update_prepared_intent_state(
            claimed["intent_id"],
            {PREPARED_CLEANUP_STATE},
            target,
            reason,
            clear_cleanup=True,
        )
        self._notify_terminal_waiter(finalized, reason)
        return self.store.get_prepared_intent(finalized["intent_id"]), target, reason, True

    async def recover_prepared_intents(self) -> list[dict]:
        recovered = []
        for intent in self.store.list_nonterminal_prepared_intents(exclude_process_generation=self.process_generation):
            target = "interrupted"
            reason = "gateway_recovered"
            if intent["state"] == PREPARED_CLEANUP_STATE:
                claimed = intent
                target = intent.get("cleanup_target") or target
                reason = intent.get("cleanup_reason") or reason
                previous_state = intent.get("cleanup_previous_state") or intent["state"]
            else:
                try:
                    with self.store.transaction(immediate=True) as conn:
                        current = self.store.get_prepared_intent(intent["intent_id"], conn=conn)
                        previous_state = current["state"]
                        if previous_state == PREPARED_CLEANUP_STATE:
                            claimed = current
                            target = current.get("cleanup_target") or target
                            reason = current.get("cleanup_reason") or reason
                            previous_state = current.get("cleanup_previous_state") or previous_state
                        else:
                            claimed = self.store.update_prepared_intent_state(
                                intent["intent_id"],
                                CLAIMABLE_PREPARED_STATES,
                                PREPARED_CLEANUP_STATE,
                                reason,
                                cleanup_target=target,
                                cleanup_reason=reason,
                                cleanup_previous_state=previous_state,
                                conn=conn,
                            )
                            self.store.set_approval_terminal_state(intent["approval_id"], "rejected", conn=conn)
                except ApprovalStateConflict:
                    continue
            claimed["_previous_state"] = previous_state
            if target == "interrupted" and reason == "gateway_recovered" and hasattr(self.runtime_bridge, "recover_prepared_intent"):
                await self._maybe_await(self.runtime_bridge.recover_prepared_intent(
                    claimed,
                    status=target,
                    reason=reason,
                ))
            await self._finish_claimed_terminal_cleanup(claimed, target, reason)
            finalized = self.store.update_prepared_intent_state(
                claimed["intent_id"],
                {PREPARED_CLEANUP_STATE},
                target,
                reason,
                clear_cleanup=True,
            )
            turn_target = target if target in TERMINAL_TURN_STATUSES else "interrupted"
            turn_reason_key = {
                "cancelled": "cancel_reason",
                "expired": "expire_reason",
                "failed": "error",
            }.get(turn_target, "interrupt_reason")
            self._notify_terminal_waiter(finalized, reason)
            await self.finish_turn(FinishTurnCommand(
                turn_id=finalized["turn_id"],
                status=turn_target,
                reason=reason,
                checkpoint={
                    turn_reason_key: reason,
                    "approval_id": finalized["approval_id"],
                    "prepared_intent_state": target,
                },
            ))
            self.store.append_worker_event(
                turn_id=finalized["turn_id"],
                event_id=f"prepared-recovered-{finalized['intent_id']}",
                event_type="prepared_intent_recovered",
                payload={
                    "intent_id": finalized["intent_id"],
                    "status": target,
                    "turn_status": turn_target,
                },
                idempotency_key=f"prepared-recovered:{finalized['intent_id']}",
            )
            recovered.append(self.store.get_prepared_intent(finalized["intent_id"]))
        return recovered

    def _data_capabilities(self) -> DataCapabilities:
        return DataCapabilities(
            self.store,
            table_reader=self.table_reader,
            output_path_checker=self.output_path_checker,
        )

    def _author_capabilities(self) -> AuthorCapabilities:
        return AuthorCapabilities(self.store, self.data_root)
