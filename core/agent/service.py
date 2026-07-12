from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

from core.agent.capabilities.chrome import ChromeCapabilities
from core.agent.capabilities.data import DataCapabilities
from core.agent.capabilities.author import AuthorCapabilities
from core.agent.capabilities.browser import BrowserCapabilities
from core.agent.capabilities.knowledge import KnowledgeCapabilities
from core.agent.capabilities.scripts import CapabilityBindingError, ScriptCapabilities
from core.agent.models import ModelRef
from core.agent.providers import ProviderService
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs, canonical_id_for_wire
from core import runtime_paths


class AgentService:
    def __init__(
        self,
        store: AgentStore,
        data_root: str | Path | None = None,
        resolver=None,
        runtime_bridge=None,
        table_reader=None,
        output_path_checker=None,
        development_zone: bool = False,
    ):
        self.store = store
        self.runtime_bridge = runtime_bridge
        self.table_reader = table_reader
        self.output_path_checker = output_path_checker
        self.development_zone = bool(development_zone)
        self.process_generation = f"gateway-{uuid4().hex}"
        self.owner = f"pid:{os.getpid()}"
        self.store.recover_stale_tool_calls(self.process_generation)
        if resolver is None:
            self.providers = ProviderService(store, data_root or runtime_paths.data_root())
        else:
            self.providers = ProviderService(store, data_root or runtime_paths.data_root(), resolver=resolver)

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

    async def execute_tool(
        self,
        turn_id: str,
        tool_call_id: str,
        wire_name: str,
        args: dict,
        idempotency_key: str,
    ) -> dict:
        canonical = canonical_id_for_wire(wire_name)
        turn = self.store.get_turn(turn_id)
        allowed = {tool.canonical_id for tool in build_tool_specs(turn["mode"], development_zone=self.development_zone)}
        if canonical not in allowed:
            raise ValueError(f"unsupported agent tool: {wire_name}")

        call, should_dispatch = self.store.begin_tool_call(
            turn_id=turn_id,
            tool_call_id=tool_call_id,
            tool_name=canonical,
            args=args or {},
            idempotency_key=idempotency_key,
            schema_version=1,
            process_generation=self.process_generation,
            owner=self.owner,
        )
        if not should_dispatch:
            replay = {
                "tool_call_id": call["tool_call_id"],
                "status": call["status"],
                "output": call["output"],
            }
            if call["status"] == "failed":
                replay["error"] = call.get("error", "")
            return replay

        try:
            session_id = turn["session_id"]
            output = await self._dispatch_c1_tool(canonical, session_id, turn_id, tool_call_id, args or {})
            stored = self.store.complete_tool_call(tool_call_id, output)
        except Exception as exc:
            self.store.fail_tool_call(tool_call_id, str(exc))
            raise
        return {
            "tool_call_id": stored["tool_call_id"],
            "status": stored["status"],
            "output": stored["output"],
        }

    async def _dispatch_c1_tool(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict:
        scripts = ScriptCapabilities(self.store, runtime_bridge=self.runtime_bridge)
        if canonical == "scripts.search":
            return scripts.search(session_id, args.get("query", ""))
        if canonical == "scripts.inspect":
            return scripts.inspect(
                session_id,
                args.get("search_token", ""),
                args.get("adapter_id", ""),
                args.get("task_id", ""),
            )
        if canonical == "scripts.run":
            return await scripts.run(
                session_id,
                turn_id,
                tool_call_id,
                args.get("capability_ref", ""),
                args.get("params") or {},
            )
        if canonical == "scripts.get_run":
            return await scripts.get_run(session_id, args.get("run_ref") or args.get("run_id", ""))
        if canonical == "scripts.control":
            return await scripts.control(
                session_id,
                args.get("run_ref") or args.get("run_id", ""),
                args.get("action", ""),
            )
        if canonical == "chrome.health":
            return ChromeCapabilities().health(session_id)
        if canonical == "chrome.list_tabs":
            return ChromeCapabilities().list_tabs(session_id)
        if canonical == "data.list_outputs":
            return self._data_capabilities().list_outputs(session_id, args.get("limit", 50))
        if canonical == "data.preview_table":
            return self._data_capabilities().preview_table(
                session_id,
                turn_id,
                args.get("output_ref", ""),
                args.get("provider_id") or self.store.get_turn(turn_id)["model_ref"]["provider_id"],
                args.get("max_rows", 20),
            )
        if canonical == "data.summarize_output":
            return self._data_capabilities().summarize_output(
                session_id,
                turn_id,
                args.get("output_ref", ""),
                args.get("provider_id") or self.store.get_turn(turn_id)["model_ref"]["provider_id"],
            )
        if canonical == "browser.observe":
            return await BrowserCapabilities().observe_async(
                session_id,
                current_tab_id=args.get("current_tab_id", ""),
                adapter_id=args.get("adapter_id", ""),
                task_id=args.get("task_id", ""),
                entry_url=args.get("entry_url", ""),
            )
        if canonical == "knowledge.search":
            return KnowledgeCapabilities().search(
                args.get("query", ""),
                adapter_id=args.get("adapter_id", ""),
                task_id=args.get("task_id", ""),
                url=args.get("url", ""),
                limit=args.get("limit", 8),
            )
        if canonical == "author.draft_adapter":
            return self._author_capabilities().draft_adapter(session_id, args.get("files") or {})
        if canonical == "author.validate_adapter":
            return self._author_capabilities().validate_adapter(session_id, args.get("artifact_ref", ""))
        if canonical == "author.install_adapter":
            return self._author_capabilities().install_adapter(
                session_id,
                args.get("artifact_ref", ""),
                args.get("approved_hash", ""),
                install_mode=args.get("install_mode", "copy"),
            )
        raise CapabilityBindingError(f"unimplemented C1 tool: {canonical}")

    def _data_capabilities(self) -> DataCapabilities:
        return DataCapabilities(
            self.store,
            table_reader=self.table_reader,
            output_path_checker=self.output_path_checker,
        )

    def _author_capabilities(self) -> AuthorCapabilities:
        return AuthorCapabilities(self.store, runtime_paths.data_root())
