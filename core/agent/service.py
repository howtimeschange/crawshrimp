from __future__ import annotations

from pathlib import Path

from core.agent.approvals import ApprovalService
from core.agent.models import ModelRef
from core.agent.providers import ProviderService
from core.agent.store import AgentStore
from core import runtime_paths


class AgentService:
    def __init__(self, store: AgentStore, data_root: str | Path | None = None, resolver=None):
        self.store = store
        if resolver is None:
            self.providers = ProviderService(store, data_root or runtime_paths.data_root())
        else:
            self.providers = ProviderService(store, data_root or runtime_paths.data_root(), resolver=resolver)
        self.approvals = ApprovalService(store)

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

    def list_providers_public(self) -> list[dict]:
        return self.providers.list_public()

    def default_model_ref(self) -> dict:
        return self.providers.default_model_ref()

    def store_credential(self, provider_id: str, api_key: str) -> dict:
        return self.providers.store_credential(provider_id, api_key)

    def refresh_models(self, provider_id: str) -> dict:
        return self.providers.refresh_models(provider_id)

    def test_provider(self, provider_id: str) -> dict:
        return self.providers.test_provider(provider_id)

    def issue_approval(self, invocation, expires_in: int, scope: str = "tool_call") -> dict:
        return self.approvals.issue(invocation, expires_in, scope)

    def decide_approval(self, approval_id: str, decision: str) -> dict:
        return self.approvals.decide(approval_id, decision)

    def consume_approval(self, approval_id: str, invocation) -> dict:
        return self.approvals.consume(approval_id, invocation)
