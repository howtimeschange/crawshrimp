from __future__ import annotations

import asyncio
import re
from pathlib import Path

from core.agent.trust import is_denied_path


class ShellDeniedCommand(PermissionError):
    pass


class ShellService:
    def __init__(self, store, session_id: str, workspace_root: str | Path):
        self.store = store
        self.session_id = str(session_id)
        self.root = Path(workspace_root).expanduser().resolve()
        self.profile = store.get_trust_profile(session_id)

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
        denied_fragments = [".env", ".ssh", "id_rsa", "Cookies", "Login Data", "Keychain"]
        if any(fragment in text for fragment in denied_fragments):
            raise ShellDeniedCommand("command references denied path or secret material")
        if re.search(r"\b(rm\s+-rf\s+/|sudo\b|security\s+find|osascript\b)", text):
            raise ShellDeniedCommand("command is blocked by P0 shell policy")

    async def exec(
        self,
        cmd: str,
        cwd: str = ".",
        timeout_seconds: int | None = None,
        output_limit: int | None = None,
        env: dict | None = None,
        tool_call_id: str = "",
        turn_id: str = "",
    ) -> dict:
        self._check_command(cmd)
        workdir = self._resolve_cwd(cwd)
        timeout = min(max(1, int(timeout_seconds or self.profile.get("max_runtime_seconds") or 120)), int(self.profile.get("max_runtime_seconds") or 120))
        limit = min(max(1, int(output_limit or self.profile.get("max_output_bytes") or 20000)), int(self.profile.get("max_output_bytes") or 20000))
        task = self.store.create_shell_task(self.session_id, turn_id, tool_call_id, ".", _summary(cmd))
        proc = await asyncio.create_subprocess_shell(
            cmd,
            cwd=str(workdir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=None,
        )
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
        output = output_bytes.decode("utf-8", errors="replace")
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


def _summary(cmd: str) -> str:
    text = " ".join(str(cmd or "").split())
    return text[:240]
