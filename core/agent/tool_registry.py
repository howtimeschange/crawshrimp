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

TOOL_MODES = {
    "执行": EXPECTED_C1_IDS,
    "auto": EXPECTED_C1_IDS + EXPECTED_C2_IDS,
    "编写": EXPECTED_C1_IDS + EXPECTED_C2_IDS,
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


def build_tool_specs(mode: str, development_zone: bool = False) -> list[ToolSpec]:
    ids = TOOL_MODES.get(str(mode or "").strip(), EXPECTED_C1_IDS)
    if str(mode or "").strip() == "编写" and development_zone:
        ids = ids + EXPECTED_C3_IDS
    if len(ids) > 15:
        raise ValueError("agent MVP tool registry cannot exceed 15 tools")
    return [ToolSpec(canonical_id=item, wire_name=wire_name_for(item)) for item in ids]


def execution_tool_ids() -> set[str]:
    return set(EXPECTED_C1_IDS + EXPECTED_C2_IDS + EXPECTED_C3_IDS)
