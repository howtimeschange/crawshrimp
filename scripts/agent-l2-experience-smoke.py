#!/usr/bin/env python3
"""Explicitly opt-in L2 Agent experience smoke runner.

This runner is deliberately conservative.  Preflight and business execution
have independent opt-ins; only ``--execute`` may cross the ``scripts.run``
boundary.  The caller must supply an authenticated, user-approved binding and
bounded task parameters.  Browser input is never dispatched.

Reports contain public classifications only.  Browser profiles, CDP endpoints,
target IDs, response bodies, tokens, filesystem paths, and provider secrets
are never included.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_GATEWAY_URL = "http://127.0.0.1:18766"
DEFAULT_REPORT_PATH = Path("docs/superpowers/verification/agent-l2-experience-report.json")
REPORT_SCHEMA_PATH = ROOT / "docs" / "superpowers" / "verification" / "agent-l2-experience-report.schema.json"
TASK_KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}/[A-Za-z0-9][A-Za-z0-9_-]{0,119}\Z")
OPAQUE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,159}\Z")
EVENT_TYPE_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,79}\Z")
BASE_REQUIRED_L2_EVENTS = frozenset({"approval_required", "browser_workspace", "result_files"})
SUCCESS_TERMINAL_STATUSES = frozenset({"complete", "completed", "succeeded", "success"})
MAX_TASK_PARAMS_BYTES = 16 * 1024


class L2RunnerError(RuntimeError):
    """A deliberately public failure category, never a transport error dump."""

    def __init__(self, reason: str, outcome: str = "agent_failure"):
        super().__init__(reason)
        self.reason = reason
        self.outcome = outcome


def _blocked(reason: str, outcome: str) -> dict[str, Any]:
    return {
        "status": "blocked",
        "outcome": outcome,
        "reason": reason,
        "execution_kind": "local_chrome",
    }


def _safe_allowlist(items: list[str]) -> list[str]:
    safe = sorted({str(item).strip() for item in items if TASK_KEY_PATTERN.fullmatch(str(item).strip())})
    if len(safe) != len({str(item).strip() for item in items if str(item).strip()}):
        raise L2RunnerError("invalid_allowlist")
    return safe


def _required_event_types(value: str | list[str] | None) -> set[str]:
    if isinstance(value, str):
        items = value.split(",")
    else:
        items = value or []
    return {str(item).strip() for item in items if str(item).strip()}


def _safe_task_params(value: dict[str, Any] | None, allowed: list[str]) -> dict[str, dict[str, Any]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise L2RunnerError("task_params_invalid")
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise L2RunnerError("task_params_invalid") from exc
    if len(encoded) > MAX_TASK_PARAMS_BYTES:
        raise L2RunnerError("task_params_invalid")
    safe: dict[str, dict[str, Any]] = {}
    for task_key, params in value.items():
        key = str(task_key or "").strip()
        if key not in allowed or not isinstance(params, dict):
            raise L2RunnerError("task_params_invalid")
        safe[key] = params
    return safe


def parse_task_params_json(value: str) -> dict[str, Any]:
    raw = str(value or "{}").strip() or "{}"
    if len(raw.encode("utf-8")) > MAX_TASK_PARAMS_BYTES:
        raise L2RunnerError("task_params_invalid")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise L2RunnerError("task_params_invalid") from exc
    if not isinstance(parsed, dict):
        raise L2RunnerError("task_params_invalid")
    return parsed


def _sanitize_result_file(value: dict[str, Any]) -> dict[str, Any] | None:
    output_ref = str(value.get("output_ref") or "").strip()
    if not OPAQUE_ID_PATTERN.fullmatch(output_ref):
        return None
    raw_filename = str(value.get("filename") or value.get("label") or "result").replace("\\", "/")
    filename = re.sub(r"[\x00-\x1f\x7f]", "", raw_filename.rsplit("/", 1)[-1]).strip()[:240] or "result"
    kind = str(value.get("kind") or "file").strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,39}", kind):
        kind = "file"
    try:
        size_bytes = max(0, min(int(value.get("size_bytes") or 0), 10**15))
    except (TypeError, ValueError):
        size_bytes = 0
    return {
        "output_ref": output_ref,
        "filename": filename,
        "kind": kind,
        "size_bytes": size_bytes,
    }


def _canonical_terminal_status(value: Any) -> str:
    status = str(value or "completed").strip().lower()
    if status not in SUCCESS_TERMINAL_STATUSES:
        raise L2RunnerError("run_status_invalid")
    return "completed"


def _require_opaque_id(value: str, reason: str) -> str:
    safe = str(value or "").strip()
    if not OPAQUE_ID_PATTERN.fullmatch(safe):
        raise L2RunnerError(reason)
    return safe


def _tool_output(response: Any) -> dict[str, Any]:
    if not isinstance(response, dict):
        return {}
    output = response.get("output")
    return output if isinstance(output, dict) else response


def _classify_runtime_error(error: Exception) -> tuple[str, str]:
    if isinstance(error, L2RunnerError):
        return error.reason, error.outcome
    # Classification is intentionally small and never returns raw remote text.
    text = str(error).lower()
    if "captcha" in text:
        return "captcha_required", "blocked_captcha"
    if "login" in text or "not logged" in text:
        return "login_required", "blocked_login"
    return "agent_preflight_failed", "agent_failure"


def run_l2(
    *,
    profile_ready: bool,
    allowlist: list[str],
    client: Any | None = None,
    session_id: str = "",
    binding_id: str = "",
    window_id: str = "",
    scenario: str = "",
    item_code: str = "",
    require_events: str | list[str] | None = None,
    execute: bool = False,
    terminal_timeout_seconds: float = 300.0,
    poll_interval_seconds: float = 1.0,
    task_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the L2 checks with an injected client or the CLI's local client.

    ``profile_ready`` is an explicit confirmation from the human running this
    command; no profile or cookie data is ever inspected or emitted here.
    """
    try:
        scenario = str(scenario or "").strip()
        if scenario == "semir-planner-broker" and not allowlist:
            allowlist = ["semir-cloud-drive/batch_image_download"]
        if scenario == "semir-planner-broker" and not str(item_code or "").strip():
            raise L2RunnerError("item_code_required")
        allowed = _safe_allowlist(allowlist)
        params_by_task = _safe_task_params(task_params, allowed)
    except L2RunnerError as error:
        return _blocked(error.reason, error.outcome)
    if os.environ.get("CRAWSHRIMP_AGENT_L2") != "1":
        return _blocked("opt_in_required", "agent_failure")
    if not allowed:
        return _blocked("allowlist_required", "agent_failure")
    if not profile_ready:
        return _blocked("login_required", "blocked_login")
    if client is None:
        return _blocked("gateway_client_required", "agent_failure")

    try:
        safe_session_id = _require_opaque_id(session_id, "lease_context_required")
        safe_binding_id = _require_opaque_id(binding_id, "lease_context_required")
        safe_window_id = _require_opaque_id(window_id, "lease_context_required")

        health = client.health()
        if not isinstance(health, dict) or health.get("chrome") is not True:
            raise L2RunnerError("browser_not_ready")

        inspected_tasks: list[tuple[str, str]] = []
        for task_key in allowed:
            adapter_id, task_id = task_key.split("/", 1)
            search = _tool_output(client.search(adapter_id, task_id))
            search_token = str(search.get("search_token") or "").strip()
            if not search_token:
                raise L2RunnerError("search_failed")
            inspected = _tool_output(client.inspect(search_token, adapter_id, task_id))
            capability_ref = str(inspected.get("capability_ref") or "").strip()
            if not capability_ref:
                raise L2RunnerError("inspect_failed")
            inspected_tasks.append((task_key, capability_ref))

        # The bootstrap is intentionally read-only.  Use only its public
        # generation revision; never serialize the rest of the response.
        bootstrap = client.media_bootstrap(safe_binding_id)
        if not isinstance(bootstrap, dict):
            raise L2RunnerError("browser_frame_unavailable")
        revision = int(bootstrap.get("target_generation") or bootstrap.get("viewport_revision") or 0)
        if revision <= 0:
            raise L2RunnerError("browser_frame_unavailable")

        lease = client.request_control(safe_binding_id, safe_session_id, safe_window_id, revision)
        lease_id = str((lease or {}).get("lease_id") or "").strip()
        if not lease_id:
            raise L2RunnerError("control_lease_unavailable")
        released = client.release_control(lease_id, safe_binding_id, safe_session_id, safe_window_id)
        if not isinstance(released, dict) or str(released.get("state") or "") != "released":
            raise L2RunnerError("control_release_failed")

        checks = ["preflight", "search_inspect", "browser_frame", "control_lease"]
        if not execute:
            return {
                **_blocked("execute_opt_in_required", "agent_failure"),
                "checks": checks,
                "checked_tasks": allowed,
            }
        if not callable(getattr(client, "run", None)):
            raise L2RunnerError("scripts_run_unavailable")

        timeout_seconds = max(0.01, min(float(terminal_timeout_seconds or 300.0), 900.0))
        interval_seconds = max(0.01, min(float(poll_interval_seconds or 1.0), 5.0))
        configure_execution_timeout = getattr(client, "configure_execution_timeout", None)
        if callable(configure_execution_timeout):
            configure_execution_timeout(timeout_seconds)
        executions: list[dict[str, Any]] = []
        for task_key, capability_ref in inspected_tasks:
            deadline = time.monotonic() + timeout_seconds
            run_result = _tool_output(client.run(capability_ref, params_by_task.get(task_key, {})))
            run_ref = _require_opaque_id(str(run_result.get("run_ref") or ""), "run_ref_missing")
            terminal = run_result
            if terminal.get("terminal") is not True:
                wait_run_terminal = getattr(client, "wait_run_terminal", None)
                if not callable(wait_run_terminal):
                    raise L2RunnerError("run_status_unavailable")
                remaining_seconds = deadline - time.monotonic()
                if remaining_seconds <= 0:
                    raise L2RunnerError("run_timeout")
                try:
                    terminal = _tool_output(wait_run_terminal(
                        run_ref,
                        timeout_seconds=remaining_seconds,
                        poll_interval_seconds=interval_seconds,
                    ))
                except TimeoutError as exc:
                    raise L2RunnerError("run_timeout") from exc
            if terminal.get("terminal") is not True:
                raise L2RunnerError("run_not_terminal")
            if terminal.get("success") is not True:
                raise L2RunnerError("run_failed", "business_failure")
            terminal_status = _canonical_terminal_status(terminal.get("status"))
            result_files = terminal.get("result_files")
            safe_result_files = [
                safe for safe in (
                    _sanitize_result_file(item) for item in (result_files if isinstance(result_files, list) else [])
                    if isinstance(item, dict)
                ) if safe is not None
            ]
            if not safe_result_files:
                raise L2RunnerError("result_files_missing", "business_failure")
            executions.append({
                "task_key": task_key,
                "run_ref": run_ref,
                "terminal_status": terminal_status,
                "terminal": True,
                "success": True,
                "result_files": safe_result_files,
            })
        checks.extend(["scripts_run", "terminal_success", "result_files"])

        required = set(BASE_REQUIRED_L2_EVENTS) | _required_event_types(require_events)
        if scenario == "semir-planner-broker":
            required.update({"intent_plan", "capability_match"})
        events_method = getattr(client, "events", None)
        events_payload = events_method() if callable(events_method) else {}
        events = events_payload.get("events") if isinstance(events_payload, dict) else []
        seen = {
            str(event.get("type") or event.get("event_type") or "").strip()
            for event in (events if isinstance(events, list) else [])
            if isinstance(event, dict)
        }
        seen = {event_type for event_type in seen if EVENT_TYPE_PATTERN.fullmatch(event_type)}
        if "browser_workspace_request" in seen:
            seen.add("browser_workspace")
        missing = sorted(required - seen)
        if missing:
            raise L2RunnerError("missing_required_l2_events")
        checks.append("required_events")
    except Exception as error:  # noqa: BLE001 - classify without exposing private detail
        reason, outcome = _classify_runtime_error(error)
        return _blocked(reason, outcome)

    return {
        "status": "passed",
        "outcome": "passed",
        "execution_kind": "local_chrome",
        "checks": checks,
        "checked_tasks": allowed,
        "resume_required": True,
        "execution_evidence": {
            "execute_opt_in": True,
            "scripts_run_called": len(executions) == len(allowed) and bool(executions),
            "runs": executions,
            "required_events": sorted(required),
            "observed_events": sorted(seen),
        },
    }


class LocalGatewayClient:
    """Minimal local Gateway client; raw transport failures stay private."""

    def __init__(self, *, base_url: str, session_id: str, provider_id: str, model_id: str, events_turn_id: str = ""):
        parsed = urlparse(str(base_url or ""))
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Gateway URL must point to local Crawshrimp")
        self.base_url = parsed.geturl().rstrip("/") + "/"
        self.session_id = _require_opaque_id(session_id, "lease_context_required")
        self.events_turn_id = _require_opaque_id(events_turn_id, "lease_context_required") if str(events_turn_id or "").strip() else ""
        self.provider_id = str(provider_id or "").strip()
        self.model_id = str(model_id or "").strip()
        self.turn_id = ""
        self._execution_timeout_seconds = 10.0

    def configure_execution_timeout(self, timeout_seconds: float) -> None:
        self._execution_timeout_seconds = max(0.01, min(float(timeout_seconds), 900.0))

    def _request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        main_token: bool = False,
        request_timeout_seconds: float | None = None,
        timeout_reason: str = "gateway_unavailable",
    ) -> dict:
        headers = {"accept": "application/json"}
        api_token = str(os.environ.get("CRAWSHRIMP_API_TOKEN") or "").strip()
        if api_token:
            headers["x-crawshrimp-token"] = api_token
        data = None
        if payload is not None:
            headers["content-type"] = "application/json"
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if main_token:
            token = str(os.environ.get("CRAWSHRIMP_MAIN_TOKEN") or "").strip()
            if not token:
                raise L2RunnerError("main_token_required")
            headers["x-crawshrimp-main-token"] = token
        request = Request(urljoin(self.base_url, path.lstrip("/")), data=data, headers=headers, method=method)
        request_timeout = 10.0 if request_timeout_seconds is None else max(
            0.01,
            min(float(request_timeout_seconds), 900.0),
        )
        try:
            with urlopen(request, timeout=request_timeout) as response:  # noqa: S310 - loopback host is validated above
                body = response.read(2 * 1024 * 1024)
        except TimeoutError as exc:
            raise L2RunnerError(timeout_reason) from exc
        except URLError as exc:
            if isinstance(getattr(exc, "reason", None), TimeoutError):
                raise L2RunnerError(timeout_reason) from exc
            raise L2RunnerError("gateway_unavailable") from exc
        except OSError as exc:
            raise L2RunnerError("gateway_unavailable") from exc
        try:
            result = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise L2RunnerError("gateway_invalid_response") from exc
        return result if isinstance(result, dict) else {}

    def _ensure_turn(self) -> str:
        if self.turn_id:
            return self.turn_id
        if not self.provider_id or not self.model_id:
            raise L2RunnerError("model_required")
        turn = self._request(
            "POST",
            "/agent/turns",
            {
                "session_id": self.session_id,
                "content": "L2 non-destructive preflight",
                "mode": "auto",
                "model": {"provider_id": self.provider_id, "model_id": self.model_id},
                "attachment_ids": [],
            },
        )
        self.turn_id = _require_opaque_id(str(turn.get("turn_id") or ""), "turn_creation_failed")
        return self.turn_id

    def health(self) -> dict:
        return self._request("GET", "/health")

    def _execute_tool(
        self,
        name: str,
        args: dict,
        *,
        request_timeout_seconds: float | None = None,
        timeout_reason: str = "gateway_unavailable",
    ) -> dict:
        turn_id = self._ensure_turn()
        call_id = f"l2-{uuid.uuid4().hex}"
        return self._request(
            "POST",
            "/agent/tools/execute",
            {
                "turn_id": turn_id,
                "tool_call_id": call_id,
                "name": name,
                "args": args,
                "idempotency_key": call_id,
            },
            request_timeout_seconds=request_timeout_seconds,
            timeout_reason=timeout_reason,
        )

    def search(self, adapter_id: str, task_id: str) -> dict:
        return self._execute_tool("scripts_search", {"query": f"{adapter_id} {task_id}", "limit": 12})

    def inspect(self, search_token: str, adapter_id: str, task_id: str) -> dict:
        return self._execute_tool(
            "scripts_inspect",
            {"search_token": search_token, "adapter_id": adapter_id, "task_id": task_id},
        )

    def run(self, capability_ref: str, params: dict[str, Any]) -> dict:
        return self._execute_tool(
            "scripts_run",
            {"capability_ref": capability_ref, "params": params},
            request_timeout_seconds=self._execution_timeout_seconds,
            timeout_reason="run_timeout",
        )

    def get_run(self, run_ref: str, *, timeout_seconds: float | None = None) -> dict:
        return self._execute_tool(
            "scripts_get_run",
            {"run_ref": run_ref},
            request_timeout_seconds=timeout_seconds,
            timeout_reason="run_timeout",
        )

    def wait_run_terminal(
        self,
        run_ref: str,
        *,
        timeout_seconds: float,
        poll_interval_seconds: float,
    ) -> dict:
        timeout = max(0.01, min(float(timeout_seconds), 900.0))
        interval = max(0.001, min(float(poll_interval_seconds), 5.0))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("L2 terminal polling timed out")
            result = self.get_run(run_ref, timeout_seconds=remaining)
            if _tool_output(result).get("terminal") is True:
                return result
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("L2 terminal polling timed out")
            time.sleep(min(interval, remaining))

    def media_bootstrap(self, binding_id: str) -> dict:
        return self._request("POST", f"/browser/bindings/{binding_id}/media-bootstrap", {}, main_token=True)

    def request_control(self, binding_id: str, session_id: str, window_id: str, viewport_revision: int) -> dict:
        return self._request(
            "POST",
            f"/browser/bindings/{binding_id}/control-lease",
            {
                "session_id": session_id,
                "window_id": window_id,
                "viewport_revision": int(viewport_revision),
                "lease_seconds": 15,
            },
            main_token=True,
        )

    def release_control(self, lease_id: str, binding_id: str, session_id: str, window_id: str) -> dict:
        return self._request(
            "POST",
            f"/browser/control-leases/{lease_id}/release",
            {"binding_id": binding_id, "session_id": session_id, "window_id": window_id},
            main_token=True,
        )

    def events(self) -> dict:
        return self._request("GET", f"/agent/turns/{self.events_turn_id or self._ensure_turn()}/events")


def validate_l2_report(report: dict[str, Any], schema_path: Path = REPORT_SCHEMA_PATH) -> None:
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    errors = sorted(
        Draft202012Validator(schema).iter_errors(report),
        key=lambda error: tuple(str(item) for item in error.absolute_path),
    )
    if errors:
        error = errors[0]
        location = "$" + "".join(
            f"[{item}]" if isinstance(item, int) else f".{item}"
            for item in error.absolute_path
        )
        raise ValueError(f"L2 report schema validation failed at {location}: {error.message}")


def _write_report(path: Path, report: dict[str, Any]) -> None:
    validate_l2_report(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the explicit Agent L2 execution check.")
    parser.add_argument("--allow", dest="allowlist", action="append", default=[], metavar="ADAPTER/TASK", help="Allowed task (repeatable).")
    parser.add_argument("--scenario", default="", choices=["", "semir-planner-broker"], help="Optional named L2 scenario.")
    parser.add_argument("--item-code", default="", help="Scenario item/style code, e.g. 208326102205.")
    parser.add_argument("--require-events", default="", help="Comma-separated event types that must appear in the active turn.")
    parser.add_argument("--profile-ready", action="store_true", help="Confirm this target is already authenticated.")
    parser.add_argument("--execute", action="store_true", help="Independently authorize the allowlisted scripts.run call.")
    parser.add_argument("--task-params-json", default="{}", help="Bounded JSON object keyed by ADAPTER/TASK.")
    parser.add_argument("--terminal-timeout-seconds", type=float, default=300.0, help="Bounded terminal polling timeout (max 900s).")
    parser.add_argument("--poll-interval-seconds", type=float, default=1.0, help="Terminal polling interval (max 5s).")
    parser.add_argument("--session-id", required=True, help="Existing Agent session owning the active browser binding.")
    parser.add_argument("--events-turn-id", default="", help="Existing UI turn whose planner/broker/browser events should be checked.")
    parser.add_argument("--binding-id", required=True, help="Existing active browser binding ID.")
    parser.add_argument("--window-id", required=True, help="Electron window identity that owns the lease.")
    parser.add_argument("--gateway-url", default=DEFAULT_GATEWAY_URL)
    parser.add_argument("--provider-id", default="1xm")
    parser.add_argument("--model-id", default="gpt-5.6-terra")
    parser.add_argument("--report", default=str(DEFAULT_REPORT_PATH))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        task_params = parse_task_params_json(args.task_params_json)
        client = LocalGatewayClient(
            base_url=args.gateway_url,
            session_id=args.session_id,
            provider_id=args.provider_id,
            model_id=args.model_id,
            events_turn_id=args.events_turn_id,
        )
    except L2RunnerError as exc:
        result = _blocked(exc.reason, exc.outcome)
    except ValueError:
        result = _blocked("invalid_local_configuration", "agent_failure")
    else:
        allowlist = list(args.allowlist)
        if args.scenario == "semir-planner-broker" and not allowlist:
            allowlist = ["semir-cloud-drive/batch_image_download"]
        result = run_l2(
            profile_ready=bool(args.profile_ready),
            allowlist=allowlist,
            client=client,
            session_id=args.session_id,
            binding_id=args.binding_id,
            window_id=args.window_id,
            scenario=args.scenario,
            item_code=args.item_code,
            require_events=args.require_events,
            execute=bool(args.execute),
            task_params=task_params,
            terminal_timeout_seconds=args.terminal_timeout_seconds,
            poll_interval_seconds=args.poll_interval_seconds,
        )
    _write_report(Path(args.report), result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("status") == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
