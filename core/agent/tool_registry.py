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

# Product modes: auto/ask/manual are *approval preferences* (same tool surface).
# Legacy Spec labels 执行/编写 still accepted for tests and older sessions.
APPROVAL_PREFERENCE_MODES = ("auto", "ask", "manual")
LEGACY_EXECUTION_MODES = ("执行", "编写")

# Default orchestration pack: scripts + observe (C1+C2). C3 author only when
# development_zone and mode is 编写 (Phase P4).
ORCHESTRATION_TOOL_IDS = EXPECTED_C1_IDS + EXPECTED_C2_IDS

TOOL_MODES = {
    "auto": ORCHESTRATION_TOOL_IDS,
    "ask": ORCHESTRATION_TOOL_IDS,
    "manual": ORCHESTRATION_TOOL_IDS,
    # Legacy: 执行 kept C1-only in old Spec; product now keeps C1+C2 so the
    # model can still observe when scripts are insufficient. Side-effect
    # author tools remain off without development_zone+编写.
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
    for ids in (*TOOL_MODES.values(), EXPECTED_C3_IDS):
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


def build_tool_specs(mode: str, development_zone: bool = False) -> list[ToolSpec]:
    normalized = normalize_session_mode(mode)
    ids = TOOL_MODES.get(normalized, ORCHESTRATION_TOOL_IDS)
    # Author pack only in development zone under explicit 编写 (Phase P4).
    if normalized == "编写" and development_zone:
        ids = ids + EXPECTED_C3_IDS
    if len(ids) > 15:
        raise ValueError("agent MVP tool registry cannot exceed 15 tools")
    return [ToolSpec(canonical_id=item, wire_name=wire_name_for(item)) for item in ids]


def execution_tool_ids() -> set[str]:
    return set(EXPECTED_C1_IDS + EXPECTED_C2_IDS + EXPECTED_C3_IDS)
