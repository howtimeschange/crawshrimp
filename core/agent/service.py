from __future__ import annotations

import os
import secrets
from pathlib import Path
from uuid import uuid4

from core.agent.capabilities.chrome import ChromeCapabilities
from core.agent.capabilities.data import DataCapabilities
from core.agent.capabilities.author import AuthorCapabilities
from core.agent.capabilities.browser import BrowserCapabilities
from core.agent.capabilities.knowledge import KnowledgeCapabilities
from core.agent.capabilities.scripts import CapabilityBindingError, ScriptCapabilities, normalize_run_status
from core.agent.models import AgentStateConflict, ModelRef
from core.agent.providers import ProviderService
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs, canonical_id_for_wire
from core import runtime_paths

ACTIVE_WORKER_TURN_STATUSES = {"queued", "running", "awaiting_approval"}
TERMINAL_TURN_STATUSES = {"completed", "failed", "cancelled", "interrupted"}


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
        self.data_root = Path(data_root) if data_root is not None else runtime_paths.data_root()
        self.development_zone = bool(development_zone)
        self.process_generation = f"gateway-{uuid4().hex}"
        self.owner = f"pid:{os.getpid()}"
        self.store.recover_stale_tool_calls(self.process_generation)
        if resolver is None:
            self.providers = ProviderService(store, self.data_root)
        else:
            self.providers = ProviderService(store, self.data_root, resolver=resolver)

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

    def list_active_turns(self) -> list[dict]:
        return self.store.list_active_turns()

    def issue_worker_token(self, turn_id: str, process_id: str, expires_in: int = 300) -> dict:
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        token = f"worker-{secrets.token_urlsafe(32)}"
        return self.store.save_worker_token(
            token,
            session_id=turn["session_id"],
            turn_id=turn_id,
            process_id=process_id,
            expires_in=expires_in,
        )

    def worker_bootstrap(self, turn_id: str, token: str) -> dict:
        binding = self.store.consume_worker_bootstrap(token, turn_id)
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        if turn["status"] == "queued":
            turn = self.store.transition_turn(turn_id, {"queued"}, "running", {
                **turn.get("checkpoint", {}),
                "worker_process_id": binding["process_id"],
            })
        tools = build_tool_specs(turn["mode"], development_zone=self.development_zone)
        provider_id = turn["model_ref"]["provider_id"]
        credential = self.store.get_agent_credential(provider_id)
        selected_credential = None
        credentials = []
        provider = {
            "id": provider_id,
            "model": turn["model_ref"]["model_id"],
        }
        if credential is not None:
            selected_credential = {
                "id": f"credential-{provider_id}",
                "provider_id": credential["provider_id"],
                "origin": credential["origin"],
                "mask": credential["mask"],
            }
            credentials = [selected_credential]
            provider["credentialRef"] = selected_credential["id"]
        return {
            "turnId": turn["turn_id"],
            "turn": {
                "turn_id": turn["turn_id"],
                "session_id": turn["session_id"],
                "content": turn["content"],
                "mode": turn["mode"],
                "status": turn["status"],
            },
            "model": turn["model_ref"],
            "provider": provider,
            "credentials": credentials,
            "tools": [
                {
                    "name": tool.wire_name,
                    "description": tool.canonical_id,
                    "parameters": {"type": "object"},
                    "canonical_id": tool.canonical_id,
                    "schema_version": tool.schema_version,
                }
                for tool in tools[:15]
            ],
            "selected_credential": selected_credential,
            "expires_at": binding["expires_at"],
        }

    def append_worker_event(self, turn_id: str, token: str, event: dict) -> dict:
        self.store.validate_worker_token(token, turn_id)
        turn = self.store.get_turn(turn_id)
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
        return self.store.append_worker_event(
            turn_id=turn_id,
            event_id=str(event.get("event_id") or ""),
            event_type=str(event.get("type") or event.get("event_type") or ""),
            payload=event.get("payload") if isinstance(event.get("payload"), dict) else {},
            idempotency_key=str(event.get("idempotency_key") or ""),
        )

    def cancel_turn(self, turn_id: str) -> dict:
        turn = self.store.get_turn(turn_id)
        return self.store.transition_turn(
            turn_id,
            {"queued", "running", "awaiting_approval"},
            "cancelled",
            {**turn.get("checkpoint", {}), "cancel_reason": "user_cancelled"},
            revoke_worker_tokens=True,
        )

    def interrupt_turn(self, turn_id: str, reason: str) -> dict:
        turn = self.store.get_turn(turn_id)
        if turn["status"] in TERMINAL_TURN_STATUSES:
            self.store.revoke_worker_tokens_for_turn(turn_id)
            return turn
        return self.store.transition_turn(
            turn_id,
            {"queued", "running", "awaiting_approval"},
            "interrupted",
            {**turn.get("checkpoint", {}), "interrupt_reason": str(reason or "worker_interrupted")},
            revoke_worker_tokens=True,
        )

    def settle_turn(self, turn_id: str, status: str, checkpoint: dict | None = None) -> dict:
        target = str(status or "").strip()
        if target not in {"completed", "failed", "cancelled", "interrupted"}:
            raise ValueError("agent turn settle status must be completed, failed, cancelled, or interrupted")
        turn = self.store.get_turn(turn_id)
        if turn["status"] in TERMINAL_TURN_STATUSES:
            self.store.revoke_worker_tokens_for_turn(turn_id)
            return turn
        if target == "completed":
            self._assert_turn_script_runs_terminal_success(turn_id)
        return self.store.transition_turn(
            turn_id,
            {"queued", "running", "awaiting_approval"},
            target,
            {**turn.get("checkpoint", {}), **(checkpoint or {})},
            revoke_worker_tokens=True,
        )

    def _assert_turn_script_runs_terminal_success(self, turn_id: str) -> None:
        for run_ref in self.store.list_run_refs_for_turn(turn_id):
            status = self._runtime_status_for_run_ref(run_ref)
            if not status["terminal"] or not status["success"]:
                current = f"script_run_{status['status']}"
                raise AgentStateConflict(turn_id, current, {"script_runs_terminal_success"})

    def _runtime_status_for_run_ref(self, run_ref: dict) -> dict:
        if not self.runtime_bridge or not hasattr(self.runtime_bridge, "get_run"):
            return {"status": "unknown", "terminal": False, "success": False}
        handle = run_ref.get("runtime_handle") if isinstance(run_ref.get("runtime_handle"), dict) else {}
        run_id = str(handle.get("run_id") or handle.get("jid") or "").strip()
        if not run_id:
            return {"status": "unknown", "terminal": False, "success": False}
        result = self.runtime_bridge.get_run(run_id)
        if hasattr(result, "__await__"):
            return {"status": "unknown", "terminal": False, "success": False}
        return normalize_run_status(dict(result or {}))

    def list_providers_public(self) -> list[dict]:
        return self.providers.list_public()

    def upsert_provider(self, config: dict) -> dict:
        return self.providers.upsert(config)

    def default_model_ref(self) -> dict:
        return self.providers.default_model_ref()

    def store_credential(self, provider_id: str, api_key: str) -> dict:
        return self.providers.store_credential(provider_id, api_key)

    def copy_image_key_to_credential(self, provider_id: str, source_key: str) -> dict:
        return self.providers.copy_image_key_to_credential(provider_id, source_key)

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
        if turn["status"] in TERMINAL_TURN_STATUSES:
            replayed = self.store.replay_completed_tool_call(
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                tool_name=canonical,
                args=args or {},
                idempotency_key=idempotency_key,
                schema_version=1,
            )
            if replayed is None:
                raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)
            replay = {
                "tool_call_id": replayed["tool_call_id"],
                "status": replayed["status"],
                "output": replayed["output"],
            }
            if replayed["status"] == "failed":
                replay["error"] = replayed.get("error", "")
            return replay
        if turn["status"] not in ACTIVE_WORKER_TURN_STATUSES:
            raise AgentStateConflict(turn_id, turn["status"], ACTIVE_WORKER_TURN_STATUSES)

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
                run_uid=args.get("run_uid", ""),
                browser_binding_id=args.get("browser_binding_id", ""),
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
        return AuthorCapabilities(self.store, self.data_root)
