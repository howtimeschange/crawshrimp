from __future__ import annotations

from core.agent.models import ModelRef
from core.agent.store import AgentStore


class AgentService:
    def __init__(self, store: AgentStore):
        self.store = store

    def close(self) -> None:
        self.store.close()

    def create_session(self, mode: str, model_ref: ModelRef | dict) -> dict:
        return self.store.create_session(mode, model_ref)

    def create_turn(self, session_id: str, content: str, mode: str, model_ref: ModelRef | dict) -> dict:
        return self.store.create_turn(session_id, content, mode, model_ref)

    def get_turn(self, turn_id: str) -> dict:
        return self.store.get_turn(turn_id)

    def list_events(self, turn_id: str, after_sequence: int = 0) -> list[dict]:
        return self.store.list_events(turn_id, after_sequence)

    def recover_interrupted_turns(self) -> list[dict]:
        return self.store.recover_interrupted_turns()
