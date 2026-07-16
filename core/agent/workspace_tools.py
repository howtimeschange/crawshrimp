from __future__ import annotations

from pathlib import Path

from core.agent.workspace import WorkspaceService


class WorkspaceTools:
    def __init__(self, store, workspace_root: str | Path):
        self.store = store
        self.workspace_root = Path(workspace_root)

    def dispatch(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict:
        service = WorkspaceService(self.store, session_id, self.workspace_root)
        if canonical == "workspace.read_file":
            return service.read_file(args.get("path", ""), max_bytes=args.get("max_bytes", 65536))
        if canonical == "workspace.list_dir":
            return service.list_dir(args.get("path", "."), limit=args.get("limit", 200))
        if canonical == "workspace.grep":
            return service.grep(args.get("pattern", ""), args.get("path", "."), limit=args.get("limit", 100))
        if canonical == "workspace.apply_patch":
            return service.apply_patch(args.get("edits") or [], tool_call_id=tool_call_id)
        if canonical == "workspace.write_file":
            return service.write_file(args.get("path", ""), args.get("content", ""), overwrite=bool(args.get("overwrite")), tool_call_id=tool_call_id)
        if canonical == "workspace.diff":
            return service.diff()
        raise ValueError(f"unsupported workspace tool: {canonical}")
