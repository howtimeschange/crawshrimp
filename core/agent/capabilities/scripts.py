from __future__ import annotations

import hashlib
import inspect
import json
import secrets
from typing import Callable, Iterable

from core import adapter_loader
from core.agent.store import AgentStore


class CapabilityBindingError(RuntimeError):
    pass


def _catalog_revision(adapters: Iterable[object]) -> str:
    payload = []
    for adapter in adapters:
        tasks = getattr(adapter, "tasks", None) or adapter.get("tasks", []) if isinstance(adapter, dict) else getattr(adapter, "tasks", [])
        task_payload = []
        for task in tasks:
            if isinstance(task, dict):
                task_payload.append({"id": task.get("id"), "params": task.get("params", [])})
            else:
                params = getattr(task, "params", [])
                task_payload.append({"id": getattr(task, "id", ""), "params": [getattr(item, "model_dump", lambda: item)() for item in params]})
        if isinstance(adapter, dict):
            payload.append({"id": adapter.get("id"), "version": adapter.get("version"), "tasks": task_payload})
        else:
            payload.append({"id": getattr(adapter, "id", ""), "version": getattr(adapter, "version", ""), "tasks": task_payload})
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


def _adapter_id(adapter: object) -> str:
    return str(adapter.get("id") if isinstance(adapter, dict) else getattr(adapter, "id", ""))


def _adapter_name(adapter: object) -> str:
    return str(adapter.get("name") if isinstance(adapter, dict) else getattr(adapter, "name", ""))


def _adapter_tasks(adapter: object) -> list:
    return list(adapter.get("tasks", []) if isinstance(adapter, dict) else getattr(adapter, "tasks", []))


def _task_id(task: object) -> str:
    return str(task.get("id") if isinstance(task, dict) else getattr(task, "id", ""))


def _task_name(task: object) -> str:
    return str(task.get("name") if isinstance(task, dict) else getattr(task, "name", ""))


class ScriptCapabilities:
    def __init__(
        self,
        store: AgentStore,
        catalog_provider: Callable[[], list] | None = None,
        run_dispatcher: Callable[[str, str, dict], dict] | None = None,
        runtime_bridge=None,
    ):
        self.store = store
        self.catalog_provider = catalog_provider or adapter_loader.scan_all
        self.run_dispatcher = run_dispatcher
        self.runtime_bridge = runtime_bridge

    def search(self, session_id: str, query: str = "") -> dict:
        adapters = list(self.catalog_provider() or [])
        term = str(query or "").strip().lower()
        results = []
        for adapter in adapters:
            adapter_id = _adapter_id(adapter)
            adapter_name = _adapter_name(adapter)
            for task in _adapter_tasks(adapter):
                task_id = _task_id(task)
                haystack = f"{adapter_id} {adapter_name} {task_id} {_task_name(task)}".lower()
                if term and term not in haystack:
                    continue
                results.append(
                    {
                        "adapter_id": adapter_id,
                        "adapter_name": adapter_name,
                        "task_id": task_id,
                        "task_name": _task_name(task),
                    }
                )
        revision = _catalog_revision(adapters)
        token = secrets.token_urlsafe(32)
        result_ids = [f"{item['adapter_id']}:{item['task_id']}" for item in results]
        self.store.save_capability_token(
            token,
            session_id=session_id,
            kind="search",
            catalog_revision=revision,
            payload={"result_ids": result_ids, "query": query},
            expires_in=600,
        )
        return {"search_token": token, "catalog_revision": revision, "results": results}

    def inspect(self, session_id: str, search_token: str, adapter_id: str, task_id: str) -> dict:
        try:
            token = self.store.consume_capability_token(search_token, session_id=session_id, kind="search")
        except (KeyError, PermissionError, TimeoutError) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        result_id = f"{adapter_id}:{task_id}"
        if result_id not in set(token["payload"].get("result_ids") or []):
            raise CapabilityBindingError("script capability is outside search results")
        adapters = list(self.catalog_provider() or [])
        if _catalog_revision(adapters) != token["catalog_revision"]:
            raise CapabilityBindingError("script catalog changed after search")
        task = self._find_task(adapters, adapter_id, task_id)
        if task is None:
            raise CapabilityBindingError("script capability no longer exists")
        ref = secrets.token_urlsafe(32)
        params_schema = getattr(task, "params", task.get("params", []) if isinstance(task, dict) else [])
        self.store.save_capability_ref(
            ref,
            session_id=session_id,
            kind="script_run",
            catalog_revision=token["catalog_revision"],
            payload={
                "adapter_id": adapter_id,
                "task_id": task_id,
                "params_schema_hash": self._hash_payload(params_schema),
            },
            expires_in=600,
        )
        return {
            "capability_ref": ref,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "params": json.loads(json.dumps(params_schema, ensure_ascii=False, default=str)),
        }

    async def run(self, session_id: str, capability_ref: str, params: dict) -> dict:
        try:
            ref = self.store.consume_capability_ref(capability_ref, session_id=session_id, kind="script_run")
        except (KeyError, PermissionError, TimeoutError) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        payload = ref["payload"]
        adapters = list(self.catalog_provider() or [])
        if _catalog_revision(adapters) != ref["catalog_revision"]:
            raise CapabilityBindingError("script catalog changed before run")
        run = await self._start_runtime_run(payload["adapter_id"], payload["task_id"], dict(params or {}))
        return {"status": "submitted", "run": run}

    async def get_run(self, session_id: str, run_id: str) -> dict:
        if not self.runtime_bridge or not hasattr(self.runtime_bridge, "get_run"):
            raise RuntimeError("agent runtime bridge is not configured")
        result = self.runtime_bridge.get_run(run_id)
        if inspect.isawaitable(result):
            result = await result
        return dict(result or {})

    async def control(self, session_id: str, run_id: str, action: str) -> dict:
        normalized = str(action or "").strip().lower()
        if normalized not in {"pause", "resume", "stop"}:
            raise ValueError("scripts.control action must be pause, resume, or stop")
        if not self.runtime_bridge or not hasattr(self.runtime_bridge, "control"):
            raise RuntimeError("agent runtime bridge is not configured")
        result = self.runtime_bridge.control(run_id, normalized)
        if inspect.isawaitable(result):
            result = await result
        return dict(result or {})

    def _find_task(self, adapters: list, adapter_id: str, task_id: str):
        for adapter in adapters:
            if _adapter_id(adapter) != adapter_id:
                continue
            for task in _adapter_tasks(adapter):
                if _task_id(task) == task_id:
                    return task
        return None

    def _hash_payload(self, payload: object) -> str:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(body).hexdigest()

    async def _start_runtime_run(self, adapter_id: str, task_id: str, params: dict) -> dict:
        if self.run_dispatcher is not None:
            result = self.run_dispatcher(adapter_id, task_id, params)
        else:
            if not self.runtime_bridge or not hasattr(self.runtime_bridge, "start_run"):
                raise RuntimeError("agent runtime bridge is not configured")
            result = self.runtime_bridge.start_run(adapter_id, task_id, params)
        if inspect.isawaitable(result):
            result = await result
        return dict(result or {})
