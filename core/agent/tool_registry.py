from __future__ import annotations

from dataclasses import dataclass


SCHEMA_VERSION = 1
EXPECTED_C1_IDS = (
    "scripts.search",
    "scripts.inspect",
    "scripts.run",
    "scripts.get_run",
    "scripts.control",
    "chrome.health",
    "chrome.ensure_open",
    "chrome.list_tabs",
    "data.list_outputs",
    "data.preview_table",
    "data.summarize_output",
)
EXPECTED_C2_IDS = ("browser.observe", "knowledge.search")
EXPECTED_C3_IDS = (
    "author.draft_adapter",
    "author.validate_adapter",
    "author.install_adapter",
)
EXPECTED_WORKSPACE_READ_IDS = (
    "workspace.read_file",
    "workspace.list_dir",
    "workspace.grep",
    "workspace.diff",
)
EXPECTED_WORKSPACE_WRITE_IDS = (
    "workspace.apply_patch",
    "workspace.write_file",
    "workspace.rollback",
)
EXPECTED_SHELL_IDS = (
    "shell.exec",
    "shell.kill",
    "shell.task_output",
)
EXPECTED_MEMORY_IDS = (
    "memory.remember",
    "memory.search",
    "memory.forget",
)
EXPECTED_SCHEDULE_IDS = (
    "schedules.list",
    "schedules.preview",
    "schedules.confirm",
    "schedules.patch_confirmed",
    "schedules.enable",
    "schedules.disable",
    "schedules.create",
    "schedules.run_now",
    "schedules.review",
    "heartbeat.check",
)

# Product modes: auto/ask/manual are *approval preferences* (same tool surface).
# Legacy Spec labels 执行/编写 still accepted for tests and older sessions.
APPROVAL_PREFERENCE_MODES = ("auto", "ask", "manual")
LEGACY_EXECUTION_MODES = ("执行", "编写")

# Default orchestration pack: scripts + observe (C1+C2). C3 author only when
# development_zone is enabled (product 探查/编写 path). chrome.health is dropped
# when author tools are added to keep the default product surface compact.
ORCHESTRATION_TOOL_IDS = EXPECTED_C1_IDS + EXPECTED_C2_IDS
# Redundant with chrome.ensure_open; free a slot for C3 author tools.
_AUTHOR_ZONE_DROP_IDS = frozenset({"chrome.health"})

TOOL_MODES = {
    "auto": ORCHESTRATION_TOOL_IDS,
    "ask": ORCHESTRATION_TOOL_IDS,
    "manual": ORCHESTRATION_TOOL_IDS,
    # Legacy labels keep the same orchestration surface as approval prefs.
    "执行": ORCHESTRATION_TOOL_IDS,
    "编写": ORCHESTRATION_TOOL_IDS,
}


@dataclass(frozen=True)
class ToolSpec:
    canonical_id: str
    wire_name: str
    schema_version: int = SCHEMA_VERSION

    @property
    def registry_identity(self) -> str:
        return f"{self.canonical_id}@v{self.schema_version}"


def wire_name_for(canonical_id: str) -> str:
    return str(canonical_id or "").replace(".", "_")


def canonical_id_for_wire(wire_name: str) -> str:
    wire = str(wire_name or "")
    for ids in (
        *TOOL_MODES.values(),
        EXPECTED_C3_IDS,
        EXPECTED_WORKSPACE_READ_IDS,
        EXPECTED_WORKSPACE_WRITE_IDS,
        EXPECTED_SHELL_IDS,
        EXPECTED_MEMORY_IDS,
        EXPECTED_SCHEDULE_IDS,
    ):
        for canonical_id in ids:
            if wire_name_for(canonical_id) == wire:
                return canonical_id
    return wire.replace("_", ".")


def normalize_session_mode(mode: str) -> str:
    """Normalize UI/session mode. Unknown values fall back to auto (full C1+C2)."""
    value = str(mode or "").strip()
    if value in TOOL_MODES:
        return value
    return "auto"


def is_approval_preference_mode(mode: str) -> bool:
    return normalize_session_mode(mode) in APPROVAL_PREFERENCE_MODES


def build_tool_specs(mode: str, development_zone: bool = False, trust_profile: dict | None = None) -> list[ToolSpec]:
    normalized = normalize_session_mode(mode)
    ids = list(TOOL_MODES.get(normalized, ORCHESTRATION_TOOL_IDS))
    # Author pack (draft/validate/install) when development zone is on —
    # product 探查/编写 path. Any approval preference may author; risk is
    # gated by install approval, not by hiding tools.
    if development_zone:
        ids = [item for item in ids if item not in _AUTHOR_ZONE_DROP_IDS]
        for author_id in EXPECTED_C3_IDS:
            if author_id not in ids:
                ids.append(author_id)
    profile = trust_profile if isinstance(trust_profile, dict) else {}
    trust_mode = str(profile.get("mode") or "").strip()
    if trust_mode in {"developer_workspace", "trusted_project"}:
        for workspace_id in EXPECTED_WORKSPACE_READ_IDS + EXPECTED_WORKSPACE_WRITE_IDS:
            if workspace_id not in ids:
                ids.append(workspace_id)
    shell_policy = str(profile.get("shell_policy") or "deny").strip()
    if shell_policy and shell_policy != "deny":
        for shell_id in EXPECTED_SHELL_IDS:
            if shell_id not in ids:
                ids.append(shell_id)
    if trust_mode in {"developer_workspace", "trusted_project"}:
        for memory_id in EXPECTED_MEMORY_IDS:
            if memory_id not in ids:
                ids.append(memory_id)
        for schedule_id in EXPECTED_SCHEDULE_IDS:
            if schedule_id not in ids:
                ids.append(schedule_id)
    return [ToolSpec(canonical_id=item, wire_name=wire_name_for(item)) for item in ids]


def execution_tool_ids() -> set[str]:
    return set(
        EXPECTED_C1_IDS
        + EXPECTED_C2_IDS
        + EXPECTED_C3_IDS
        + EXPECTED_WORKSPACE_READ_IDS
        + EXPECTED_WORKSPACE_WRITE_IDS
        + EXPECTED_SHELL_IDS
        + EXPECTED_MEMORY_IDS
        + EXPECTED_SCHEDULE_IDS
    )
