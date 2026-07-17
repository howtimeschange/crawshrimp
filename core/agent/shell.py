from __future__ import annotations

import asyncio
import os
import re
import shutil
from contextlib import suppress
from pathlib import Path
from typing import Any

from core.agent.trust import SECRET_KEY_PATTERN, is_denied_path


class ShellDeniedCommand(PermissionError):
    pass


_BACKGROUND_TASKS: dict[str, dict[str, Any]] = {}
SANDBOX_EXEC = shutil.which("sandbox-exec") or "/usr/bin/sandbox-exec"
_SHELL_PROCESS_GENERATION = f"shell-pid-{os.getpid()}"


class ShellService:
    def __init__(self, store, session_id: str, workspace_root: str | Path, process_generation: str = ""):
        self.store = store
        self.session_id = str(session_id)
        self.root = Path(workspace_root).expanduser().resolve()
        self.profile = store.get_trust_profile(session_id)
        self.process_generation = str(process_generation or _SHELL_PROCESS_GENERATION)

    def _resolve_cwd(self, cwd: str | Path = ".") -> Path:
        raw = Path(str(cwd or "."))
        target = raw if raw.is_absolute() else self.root / raw
        resolved = target.expanduser().resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise ShellDeniedCommand("cwd escapes workspace root") from exc
        if is_denied_path(resolved, self.profile):
            raise ShellDeniedCommand("cwd denied by trust profile")
        return resolved

    def _check_command(self, cmd: str) -> None:
        if self.profile.get("shell_policy") == "deny":
            raise ShellDeniedCommand("shell is denied by trust profile")
        text = str(cmd or "")
        if not text.strip():
            raise ValueError("cmd is required")
        if re.search(r"(^|[\s'\"=:;|&<>])\.\.(?:/|\\)", text):
            raise ShellDeniedCommand("command references a parent-directory traversal")
        denied_path_re = re.compile(
            r"(^|[\s'\"=:;|&<>])(?:\.env(?:\.local)?|~?/?.*?\.ssh(?:/|\\)|.*?id_rsa\b|.*?Cookies\b|.*?Login Data\b|.*?Keychain\b)",
            re.I,
        )
        if denied_path_re.search(text):
            raise ShellDeniedCommand("command references denied path or secret material")
        for raw_path in _iter_literal_absolute_paths(text):
            try:
                resolved = Path(raw_path).expanduser().resolve()
                resolved.relative_to(self.root)
            except Exception as exc:
                raise ShellDeniedCommand("command references a path outside workspace root") from exc
        if re.search(r"\b(rm\s+-rf\s+/|sudo\b|security\s+find|osascript\b)", text):
            raise ShellDeniedCommand("command is blocked by P0 shell policy")
        self._check_network_launcher_policy(text)

    def _check_network_launcher_policy(self, cmd: str) -> None:
        policy = str(self.profile.get("network_policy") or "deny")
        if policy == "deny":
            if not SANDBOX_EXEC or not Path(SANDBOX_EXEC).exists():
                raise ShellDeniedCommand("network deny requires sandbox-exec")
            return
        if policy == "allowlist" and self.profile.get("allowed_hosts"):
            raise ShellDeniedCommand("shell host allowlist cannot be enforced by the selected launcher")
        if policy not in {"allowlist", "deny"}:
            raise ShellDeniedCommand("unsupported shell network policy")

    def _launch_argv(self, cmd: str) -> list[str]:
        if str(self.profile.get("network_policy") or "deny") == "deny":
            profile = "(version 1)\n(allow default)\n(deny network*)\n"
            return [str(SANDBOX_EXEC), "-p", profile, "/bin/sh", "-lc", cmd]
        return ["/bin/sh", "-lc", cmd]

    def _safe_env(self, env: dict | None = None) -> dict:
        allowed = {}
        for key, value in os.environ.items():
            name = str(key or "")
            if SECRET_KEY_PATTERN.search(name):
                continue
            if (
                name in {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "SYSTEMROOT", "WINDIR"}
                or name.startswith("LC_")
                or name == "LANG"
            ):
                allowed[name] = str(value)
        for key, value in (env or {}).items():
            name = str(key or "")
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,80}", name):
                raise ShellDeniedCommand("environment variable name is invalid")
            if SECRET_KEY_PATTERN.search(name):
                raise ShellDeniedCommand("environment variable references secret material")
            allowed[name] = str(value)
        tmp_root = self.root / ".crawshrimp-agent-shell-tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        allowed["HOME"] = str(self.root)
        allowed["TMPDIR"] = str(tmp_root)
        allowed["TMP"] = str(tmp_root)
        allowed["TEMP"] = str(tmp_root)
        return allowed

    def _redact_output(self, output: str, env: dict) -> str:
        text = str(output or "")
        replacements = {str(self.root): "[workspace]"}
        home = env.get("HOME") or os.environ.get("HOME") or ""
        if home and home != str(self.root):
            replacements[str(home)] = "[home]"
        for raw, replacement in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
            if raw:
                text = text.replace(raw, replacement)
        return re.sub(r"/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\s,;]+)+", "[path]", text)

    async def exec(
        self,
        cmd: str,
        cwd: str = ".",
        timeout_seconds: int | None = None,
        output_limit: int | None = None,
        env: dict | None = None,
        background: bool = False,
        tool_call_id: str = "",
        turn_id: str = "",
    ) -> dict:
        self._check_command(cmd)
        workdir = self._resolve_cwd(cwd)
        safe_env = self._safe_env(env)
        timeout = min(max(1, int(timeout_seconds or self.profile.get("max_runtime_seconds") or 120)), int(self.profile.get("max_runtime_seconds") or 120))
        limit = min(max(1, int(output_limit or self.profile.get("max_output_bytes") or 20000)), int(self.profile.get("max_output_bytes") or 20000))
        task = self.store.create_shell_task(self.session_id, turn_id, tool_call_id, ".", _summary(cmd), process_generation=self.process_generation)
        proc = await asyncio.create_subprocess_exec(
            *self._launch_argv(cmd),
            cwd=str(workdir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=safe_env,
        )
        task = self.store.set_shell_task_process(task["shell_task_id"], int(proc.pid or 0), self.process_generation)
        if background:
            runner = asyncio.create_task(self._collect_background_task(task["shell_task_id"], proc, timeout, limit, safe_env))
            _BACKGROUND_TASKS[task["shell_task_id"]] = {
                "session_id": self.session_id,
                "process": proc,
                "task": runner,
                "killed": False,
            }
            return {
                "shell_task_id": task["shell_task_id"],
                "status": "running",
                "exit_code": 0,
                "cwd": ".",
                "output": "",
                "truncated": False,
            }
        status = "completed"
        try:
            output_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            exit_code = int(proc.returncode or 0)
            if exit_code != 0:
                status = "failed"
        except asyncio.TimeoutError:
            proc.kill()
            output_bytes, _ = await proc.communicate()
            status = "timeout"
            exit_code = -1
        output = self._redact_output(output_bytes.decode("utf-8", errors="replace"), safe_env)
        truncated = len(output) > limit
        public_output = output[:limit]
        stored = self.store.finish_shell_task(task["shell_task_id"], status, exit_code, public_output, truncated)
        return {
            "shell_task_id": stored["shell_task_id"],
            "status": status,
            "exit_code": exit_code,
            "cwd": ".",
            "output": public_output,
            "truncated": truncated,
        }

    async def _collect_background_task(self, shell_task_id: str, proc: asyncio.subprocess.Process, timeout: int, limit: int, env: dict) -> None:
        output = ""
        truncated = False

        async def _read_loop() -> None:
            nonlocal output, truncated
            assert proc.stdout is not None
            while True:
                chunk = await proc.stdout.read(4096)
                if not chunk:
                    break
                output += self._redact_output(chunk.decode("utf-8", errors="replace"), env)
                if len(output) > limit:
                    output = output[:limit]
                    truncated = True
                self.store.update_shell_task_output(shell_task_id, output, truncated, status="running")

        read_task = asyncio.create_task(_read_loop())
        status = "completed"
        exit_code = 0
        try:
            exit_code = int(await asyncio.wait_for(proc.wait(), timeout=timeout) or 0)
            await asyncio.wait_for(read_task, timeout=2)
            entry = _BACKGROUND_TASKS.get(shell_task_id) or {}
            if entry.get("killed"):
                status = "killed"
                exit_code = exit_code or -9
            elif exit_code != 0:
                status = "failed"
        except asyncio.TimeoutError:
            if proc.returncode is None:
                proc.kill()
            with suppress(Exception):
                await proc.wait()
            status = "timeout"
            exit_code = -1
        finally:
            if not read_task.done():
                read_task.cancel()
                with suppress(asyncio.CancelledError):
                    await read_task
            self.store.finish_shell_task(shell_task_id, status, exit_code, output, truncated)
            _BACKGROUND_TASKS.pop(shell_task_id, None)

    def _assert_task_owned(self, shell_task_id: str) -> dict:
        task = self.store.get_shell_task(shell_task_id)
        if task["session_id"] != self.session_id:
            raise ShellDeniedCommand("shell task belongs to another session")
        return task

    async def task_output(self, shell_task_id: str, output_limit: int | None = None) -> dict:
        task = self._assert_task_owned(shell_task_id)
        limit = min(max(1, int(output_limit or self.profile.get("max_output_bytes") or 20000)), int(self.profile.get("max_output_bytes") or 20000))
        output = str(task.get("output") or "")
        truncated = bool(task.get("truncated")) or len(output) > limit
        return {
            "shell_task_id": task["shell_task_id"],
            "status": task["status"],
            "exit_code": int(task.get("exit_code") or 0),
            "cwd": task.get("cwd") or ".",
            "output": output[:limit],
            "truncated": truncated,
        }

    async def kill(self, shell_task_id: str) -> dict:
        task = self._assert_task_owned(shell_task_id)
        if task["status"] != "running":
            return await self.task_output(shell_task_id)
        entry = _BACKGROUND_TASKS.get(shell_task_id)
        if not entry:
            output = (str(task.get("output") or "") + "\n[process handle unavailable; kill was not confirmed]").strip()
            stored = self.store.finish_shell_task(shell_task_id, "failed", -1, output, bool(task.get("truncated")))
            return {
                "shell_task_id": stored["shell_task_id"],
                "status": stored["status"],
                "exit_code": stored["exit_code"],
                "cwd": stored["cwd"],
                "output": stored["output"],
                "truncated": stored["truncated"],
            }
        entry["killed"] = True
        proc = entry["process"]
        if proc.returncode is None:
            proc.kill()
        runner = entry.get("task")
        if runner is not None:
            try:
                await asyncio.wait_for(runner, timeout=3)
            except asyncio.TimeoutError:
                pass
        return await self.task_output(shell_task_id)


def _summary(cmd: str) -> str:
    text = " ".join(str(cmd or "").split())
    return text[:240]


def _iter_literal_absolute_paths(command: str) -> list[str]:
    """Return obvious literal filesystem roots in a shell command.

    This is not a shell parser. It is a conservative guardrail for the product
    runtime: workspace-relative commands remain available, while explicit local
    machine roots need to stay out of the Gateway shell tool.
    """
    roots = r"(?:/Users|/home|/private|/var|/tmp|/Volumes|/etc|/Library|~)"
    pattern = re.compile(rf"(?<![\w./:-])({roots}(?:/[^\s'\";|&<>]*)?)", re.I)
    return [match.group(1).rstrip(").,") for match in pattern.finditer(str(command or ""))]
