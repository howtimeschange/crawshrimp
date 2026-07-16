from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Mapping, cast


TerminalTurnStatus = Literal["completed", "failed", "cancelled", "interrupted", "expired"]
TERMINAL_TURN_STATUSES = frozenset({"completed", "failed", "cancelled", "interrupted", "expired"})


@dataclass(frozen=True, slots=True)
class FinishTurnCommand:
    turn_id: str
    status: TerminalTurnStatus
    reason: str = ""
    checkpoint: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        turn_id = str(self.turn_id or "").strip()
        status = str(self.status or "").strip()
        if not turn_id:
            raise ValueError("turn id is required")
        if status not in TERMINAL_TURN_STATUSES:
            raise ValueError("turn status must be terminal")
        object.__setattr__(self, "turn_id", turn_id)
        object.__setattr__(self, "status", cast(TerminalTurnStatus, status))
        object.__setattr__(self, "reason", str(self.reason or "").strip())
        object.__setattr__(self, "checkpoint", MappingProxyType(dict(self.checkpoint or {})))
