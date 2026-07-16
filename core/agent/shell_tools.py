from __future__ import annotations

from pathlib import Path

from core.agent.shell import ShellService


class ShellTools:
    def __init__(self, store, workspace_root: str | Path):
        self.store = store
        self.workspace_root = Path(workspace_root)

    async def dispatch(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict:
        if canonical == "shell.exec":
            return await ShellService(self.store, session_id, self.workspace_root).exec(
                cmd=args.get("cmd", ""),
                cwd=args.get("cwd", "."),
                timeout_seconds=args.get("timeout_seconds"),
                output_limit=args.get("output_limit"),
                env=args.get("env") if isinstance(args.get("env"), dict) else None,
                background=bool(args.get("background")),
                tool_call_id=tool_call_id,
                turn_id=turn_id,
            )
        if canonical == "shell.kill":
            return await ShellService(self.store, session_id, self.workspace_root).kill(args.get("shell_task_id", ""))
        if canonical == "shell.task_output":
            return await ShellService(self.store, session_id, self.workspace_root).task_output(
                args.get("shell_task_id", ""),
                output_limit=args.get("output_limit"),
            )
        raise ValueError(f"unsupported shell tool: {canonical}")
