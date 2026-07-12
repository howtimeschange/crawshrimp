from __future__ import annotations

from pydantic import BaseModel


class ModelRef(BaseModel):
    provider_id: str
    model_id: str


class AgentStateConflict(RuntimeError):
    def __init__(self, turn_id: str, current: str, expected: set[str]):
        self.turn_id = turn_id
        self.current = current
        self.expected = set(expected)
        expected_label = ", ".join(sorted(expected))
        super().__init__(f"turn {turn_id} is {current}; expected one of: {expected_label}")
