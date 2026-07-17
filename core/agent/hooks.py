from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from core.agent.credential_store import normalize_origin
from core.agent.provider_network import ProviderNetworkError, is_forbidden_internet_ip, resolve_addresses
from core.agent.trust import SECRET_KEY_PATTERN, normalize_allowed_hosts


class HookDenied(PermissionError):
    pass


SANDBOX_EXEC = shutil.which("sandbox-exec") or "/usr/bin/sandbox-exec"


class _NoCrossOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if normalize_origin(req.full_url) != normalize_origin(newurl):
            raise HookDenied("hook redirect changed origin")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HookService:
    def __init__(self, store, session_id: str, workspace_root: str | Path):
        self.store = store
        self.session_id = str(session_id or "")
        self.root = Path(workspace_root).expanduser().resolve()
        self.profile = store.get_trust_profile(session_id)

    async def pre_tool(self, turn_id: str, tool_call_id: str, tool_name: str, args: dict) -> list[dict]:
        return await self._run("pre_tool", turn_id, tool_call_id, {"tool_name": tool_name, "args": args if isinstance(args, dict) else {}})

    async def post_tool(self, turn_id: str, tool_call_id: str, tool_name: str, output: dict) -> list[dict]:
        return await self._run("post_tool", turn_id, tool_call_id, {"tool_name": tool_name, "output": output if isinstance(output, dict) else {}})

    async def pre_install(self, turn_id: str, tool_call_id: str, artifact_ref: str) -> list[dict]:
        return await self._run("pre_install", turn_id, tool_call_id, {"artifact_ref": str(artifact_ref or "")})

    async def post_review(self, turn_id: str, review: dict) -> list[dict]:
        return await self._run("post_review", turn_id, str((review or {}).get("review_id") or ""), {"review": review if isinstance(review, dict) else {}})

    async def _run(self, phase: str, turn_id: str, tool_call_id: str, payload: dict) -> list[dict]:
        hooks = self._hooks_for_phase(phase)
        results = []
        for index, hook in enumerate(hooks):
            try:
                if hook.get("type") == "command":
                    result = await self._run_command_hook(hook, payload)
                elif hook.get("type") == "http":
                    result = await self._run_http_hook(hook, payload)
                else:
                    raise HookDenied("unsupported hook type")
                result = {**result, "phase": phase, "index": index}
                self._audit(turn_id, phase, result)
                results.append(result)
            except Exception as exc:
                result = {"phase": phase, "index": index, "status": "denied", "error": _public_error(exc), "kind": str(hook.get("type") or "")}
                self._audit(turn_id, phase, result)
                raise HookDenied(str(exc) or "hook denied") from exc
        return results

    def _hooks_for_phase(self, phase: str) -> list[dict]:
        if self.profile.get("mode") != "trusted_project":
            hooks = (self.profile.get("hooks") or {}).get(phase, []) if isinstance(self.profile.get("hooks"), dict) else []
            if hooks:
                raise HookDenied("hooks require trusted_project mode")
            return []
        raw = self.profile.get("hooks") if isinstance(self.profile.get("hooks"), dict) else {}
        hooks = raw.get(phase, [])
        return [hook for hook in hooks if isinstance(hook, dict)] if isinstance(hooks, list) else []

    async def _run_command_hook(self, hook: dict, payload: dict) -> dict:
        argv = hook.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(item, str) and item for item in argv):
            raise HookDenied("command hook requires argv")
        if any(SECRET_KEY_PATTERN.search(item) for item in argv):
            raise HookDenied("command hook argv references secret material")
        argv = self._trusted_command_argv(argv)
        timeout = _timeout(hook, self.profile)
        env = self._safe_env()
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(self.root),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.PIPE,
            env=env,
        )
        input_bytes = json.dumps(_redact(payload), ensure_ascii=False).encode("utf-8")
        try:
            output_bytes, _ = await asyncio.wait_for(proc.communicate(input=input_bytes), timeout=timeout)
        except asyncio.TimeoutError as exc:
            proc.kill()
            await proc.communicate()
            raise HookDenied("command hook timed out") from exc
        output = _redact_text(output_bytes.decode("utf-8", errors="replace"), self.root)
        if int(proc.returncode or 0) != 0:
            raise HookDenied(f"command hook failed with exit code {int(proc.returncode or 0)}")
        return {"status": "completed", "kind": "command", "exit_code": int(proc.returncode or 0), "output": output[:_limit(hook, self.profile)]}

    async def _run_http_hook(self, hook: dict, payload: dict) -> dict:
        url = str(hook.get("url") or "").strip()
        self._validate_hook_url(url)
        timeout = _timeout(hook, self.profile)
        body = json.dumps(_redact(payload), ensure_ascii=False).encode("utf-8")

        def _request() -> dict:
            request = urllib.request.Request(url, data=body, method="POST", headers={"Content-Type": "application/json"})
            opener = urllib.request.build_opener(_NoCrossOriginRedirect)
            try:
                with opener.open(request, timeout=timeout) as response:
                    return {"status_code": int(response.status)}
            except urllib.error.HTTPError as exc:
                if 300 <= int(exc.code) < 400:
                    raise HookDenied("hook redirect rejected") from exc
                raise HookDenied(f"hook request failed with HTTP {int(exc.code)}") from exc
            except HookDenied:
                raise
            except Exception as exc:
                raise HookDenied("hook request failed") from exc

        result = await asyncio.to_thread(_request)
        return {"status": "completed", "kind": "http", **result}

    def _validate_hook_url(self, url: str) -> None:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise HookDenied("hook URL is invalid")
        allowed_hosts = normalize_allowed_hosts(self.profile.get("allowed_hosts"))
        host = parsed.hostname.lower()
        if host not in allowed_hosts:
            raise HookDenied("hook host is not allowed")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            for address in resolve_addresses(host, port):
                if parsed.scheme == "https":
                    if is_forbidden_internet_ip(address):
                        raise HookDenied("hook target resolved to forbidden address")
                elif address not in {"127.0.0.1", "::1"}:
                    raise HookDenied("plain HTTP hooks must target loopback")
        except ProviderNetworkError as exc:
            raise HookDenied(str(exc)) from exc

    def _trusted_command_argv(self, argv: list[str]) -> list[str]:
        policy = str(self.profile.get("network_policy") or "deny")
        if policy == "deny":
            if not SANDBOX_EXEC or not Path(SANDBOX_EXEC).exists():
                raise HookDenied("network deny requires sandbox-exec")
            profile = "(version 1)\n(allow default)\n(deny network*)\n"
            return [str(SANDBOX_EXEC), "-p", profile, *argv]
        if policy == "allowlist" and self.profile.get("allowed_hosts"):
            raise HookDenied("command hook host allowlist cannot be enforced by the selected launcher")
        if policy not in {"allowlist", "deny"}:
            raise HookDenied("unsupported hook network policy")
        return argv

    def _safe_env(self) -> dict:
        env = {}
        for key, value in os.environ.items():
            name = str(key or "")
            if SECRET_KEY_PATTERN.search(name):
                continue
            if name in {"PATH", "HOME", "USER", "LOGNAME", "SHELL"} or name.startswith("LC_") or name == "LANG":
                env[name] = str(value)
        env["HOME"] = str(self.root)
        return env

    def _audit(self, turn_id: str, phase: str, result: dict) -> None:
        safe = {key: value for key, value in result.items() if key not in {"output"}}
        if "output" in result:
            safe["output_preview"] = str(result.get("output") or "")[:500]
        self.store.append_audit(self.session_id, turn_id, f"agent.hook.{phase}", safe)


def _timeout(hook: dict, profile: dict) -> int:
    return min(max(1, int(hook.get("timeout_seconds") or 5)), int(profile.get("max_runtime_seconds") or 120))


def _limit(hook: dict, profile: dict) -> int:
    return min(max(1, int(hook.get("output_limit") or 4000)), int(profile.get("max_output_bytes") or 20000))


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): ("[redacted]" if SECRET_KEY_PATTERN.search(str(key)) else _redact(item)) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value[:100]]
    if isinstance(value, str):
        return re.sub(r"\bsk-[A-Za-z0-9_-]+\b", "[redacted]", value[:4000])
    return value


def _redact_text(value: str, root: Path) -> str:
    text = str(value or "").replace(str(root), "[workspace]")
    return re.sub(r"/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\s,;]+)+", "[path]", text)


def _public_error(exc: Exception) -> str:
    text = str(exc or exc.__class__.__name__)
    return _redact_text(text, Path("/"))
