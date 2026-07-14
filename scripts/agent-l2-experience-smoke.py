#!/usr/bin/env python3
"""Explicitly opt-in, non-destructive L2 Agent experience smoke runner.

This runner is deliberately conservative.  It verifies the local Gateway,
script discovery/inspection, a currently active Screencast binding, and the
lease handshake.  It never calls ``scripts.run`` or dispatches browser input.
The caller must supply an already authenticated, user-approved binding.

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
import uuid
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen


DEFAULT_GATEWAY_URL = "http://127.0.0.1:18766"
DEFAULT_REPORT_PATH = Path("docs/superpowers/verification/agent-l2-experience-report.json")
TASK_KEY_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}/[A-Za-z0-9][A-Za-z0-9_-]{0,119}\Z")
OPAQUE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,159}\Z")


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

        for task_key in allowed:
            adapter_id, task_id = task_key.split("/", 1)
            search = _tool_output(client.search(adapter_id, task_id))
            search_token = str(search.get("search_token") or "").strip()
            if not search_token:
                raise L2RunnerError("search_failed")
            inspected = _tool_output(client.inspect(search_token, adapter_id, task_id))
            if not str(inspected.get("capability_ref") or "").strip():
                raise L2RunnerError("inspect_failed")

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

        if scenario == "semir-planner-broker":
            required = _required_event_types(require_events)
            if required:
                events_payload = client.events() if hasattr(client, "events") else {}
                events = events_payload.get("events") if isinstance(events_payload, dict) else []
                seen = {
                    str(event.get("type") or event.get("event_type") or "").strip()
                    for event in (events if isinstance(events, list) else [])
                    if isinstance(event, dict)
                }
                if "browser_workspace_request" in seen:
                    seen.add("browser_workspace")
                missing = sorted(required - seen)
                if missing:
                    raise L2RunnerError("missing_required_l2_events")
    except Exception as error:  # noqa: BLE001 - classify without exposing private detail
        reason, outcome = _classify_runtime_error(error)
        return _blocked(reason, outcome)

    checks = ["preflight", "search_inspect", "browser_frame", "control_lease"]
    if scenario == "semir-planner-broker":
        checks.append("required_events")
    return {
        "status": "passed",
        "outcome": "passed",
        "execution_kind": "local_chrome",
        "checks": checks,
        "checked_tasks": allowed,
        "resume_required": True,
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

    def _request(self, method: str, path: str, payload: dict | None = None, *, main_token: bool = False) -> dict:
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
        try:
            with urlopen(request, timeout=10) as response:  # noqa: S310 - loopback host is validated above
                body = response.read(2 * 1024 * 1024)
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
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

    def _execute_tool(self, name: str, args: dict) -> dict:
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
        )

    def search(self, adapter_id: str, task_id: str) -> dict:
        return self._execute_tool("scripts_search", {"query": f"{adapter_id} {task_id}", "limit": 12})

    def inspect(self, search_token: str, adapter_id: str, task_id: str) -> dict:
        return self._execute_tool(
            "scripts_inspect",
            {"search_token": search_token, "adapter_id": adapter_id, "task_id": task_id},
        )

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


def _write_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the explicit, non-destructive Agent L2 smoke check.")
    parser.add_argument("--allow", dest="allowlist", action="append", default=[], metavar="ADAPTER/TASK", help="Allowed task (repeatable).")
    parser.add_argument("--scenario", default="", choices=["", "semir-planner-broker"], help="Optional named L2 scenario.")
    parser.add_argument("--item-code", default="", help="Scenario item/style code, e.g. 208326102205.")
    parser.add_argument("--require-events", default="", help="Comma-separated event types that must appear in the active turn.")
    parser.add_argument("--profile-ready", action="store_true", help="Confirm this target is already authenticated.")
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
        client = LocalGatewayClient(
            base_url=args.gateway_url,
            session_id=args.session_id,
            provider_id=args.provider_id,
            model_id=args.model_id,
            events_turn_id=args.events_turn_id,
        )
    except (ValueError, L2RunnerError):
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
        )
    _write_report(Path(args.report), result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("status") == "passed" else 2


if __name__ == "__main__":
    sys.exit(main())
