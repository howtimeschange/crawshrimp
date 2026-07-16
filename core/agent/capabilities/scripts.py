from __future__ import annotations

import hashlib
import inspect
import json
import re
import secrets
from dataclasses import dataclass
from typing import Callable, Iterable

import yaml

from core import adapter_loader
from core.agent.capabilities.capability_atoms import task_to_capability_atom
from core.agent.capabilities.script_profiles import (
    build_script_capability_profile,
    compact_capability_profile,
    profile_hash,
)
from core.agent.policy import task_risk
from core.agent.store import AgentStore, CapabilityRefInProgress
from core.models import AdapterManifest


class CapabilityBindingError(RuntimeError):
    pass


TERMINAL_SUCCESS_STATUSES = {"completed", "complete", "succeeded", "success"}
TERMINAL_FAILURE_STATUSES = {
    "failed",
    "failure",
    "error",
    "cancelled",
    "canceled",
    "aborted",
    "interrupted",
    "rejected",
    "expired",
}


def normalize_run_status(payload: dict | None) -> dict:
    result = dict(payload or {})
    live = result.get("live") if isinstance(result.get("live"), dict) else {}
    raw_status = str(result.get("status") or live.get("status") or "unknown").strip().lower() or "unknown"
    terminal = raw_status in TERMINAL_SUCCESS_STATUSES or raw_status in TERMINAL_FAILURE_STATUSES
    success = raw_status in TERMINAL_SUCCESS_STATUSES
    result["status"] = raw_status
    result["terminal"] = terminal
    result["success"] = success
    return result


def _item_value(item: object, key: str, default=None):
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _json_ready(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value


def task_execution_definition(adapter: object, task: object) -> dict:
    task_entry_url = str(_item_value(task, "entry_url", "") or "").strip()
    adapter_entry_url = str(_item_value(adapter, "entry_url", "") or "").strip()
    return {
        "adapter_id": str(_item_value(adapter, "id", "") or ""),
        "adapter_version": str(_item_value(adapter, "version", "") or ""),
        "adapter_auth": _json_ready(_item_value(adapter, "auth")),
        "adapter_tab_match_prefixes": _json_ready(_item_value(adapter, "tab_match_prefixes") or []),
        "task_id": str(_item_value(task, "id", "") or ""),
        "script": str(_item_value(task, "script", "") or ""),
        "param_probe_script": str(_item_value(task, "param_probe_script", "") or ""),
        "entry_url": task_entry_url or adapter_entry_url,
        "tab_match_prefixes": _json_ready(_item_value(task, "tab_match_prefixes") or []),
        "skip_auth": bool(_item_value(task, "skip_auth", False)),
        "browser_workspace": bool(_item_value(task, "browser_workspace", False)),
        "browser_concurrency": _json_ready(_item_value(task, "browser_concurrency")),
        "params": _task_params_schema(task),
        "output": _json_ready(_item_value(task, "output") or []),
        "risk": task_risk(task).model_dump(mode="json"),
    }


def task_execution_fingerprint(adapter: object, task: object) -> str:
    body = json.dumps(
        task_execution_definition(adapter, task),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(body).hexdigest()


@dataclass(frozen=True)
class TaskExecutionSnapshot:
    fingerprint: str
    adapter_manifest_json: str
    manifest_sha256: str
    executable_files: tuple[tuple[str, bytes], ...]

    def materialize_adapter(self) -> AdapterManifest:
        return AdapterManifest.model_validate_json(self.adapter_manifest_json)

    def executable_bytes(self, relative_path: str) -> bytes:
        wanted = str(relative_path or "").replace("\\", "/")
        for path, content in self.executable_files:
            if path == wanted:
                return bytes(content)
        raise KeyError(wanted)


def _snapshot_fingerprint(snapshot: object) -> str:
    if isinstance(snapshot, dict):
        return str(snapshot.get("fingerprint") or "")
    return str(getattr(snapshot, "fingerprint", "") or "")


def build_task_execution_snapshot(
    adapter: object,
    task: object,
    *,
    manifest_bytes: bytes | None = None,
    executable_files: dict[str, bytes] | None = None,
) -> TaskExecutionSnapshot:
    if hasattr(adapter, "model_dump"):
        manifest_payload = adapter.model_dump(mode="json")
    elif isinstance(adapter, dict):
        manifest_payload = dict(adapter)
    else:
        manifest_payload = {
            "id": _adapter_id(adapter),
            "name": _adapter_name(adapter) or _adapter_id(adapter),
            "version": str(_item_value(adapter, "version", "1.0.0") or "1.0.0"),
            "entry_url": str(_item_value(adapter, "entry_url", "") or ""),
            "tasks": [task_execution_definition(adapter, item) for item in _adapter_tasks(adapter)],
        }
    canonical_manifest = json.dumps(
        manifest_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    frozen_manifest_bytes = bytes(manifest_bytes) if manifest_bytes is not None else canonical_manifest.encode("utf-8")
    frozen_files = tuple(sorted(
        (
            str(path or "").replace("\\", "/"),
            bytes(content),
        )
        for path, content in (executable_files or {}).items()
    ))
    digest_payload = {
        "task": task_execution_definition(adapter, task),
        "manifest_sha256": hashlib.sha256(frozen_manifest_bytes).hexdigest(),
        "executable_files": [
            {"path": path, "sha256": hashlib.sha256(content).hexdigest()}
            for path, content in frozen_files
        ],
    }
    digest_body = json.dumps(
        digest_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return TaskExecutionSnapshot(
        fingerprint=hashlib.sha256(digest_body).hexdigest(),
        adapter_manifest_json=canonical_manifest,
        manifest_sha256=digest_payload["manifest_sha256"],
        executable_files=frozen_files,
    )


def capture_installed_task_execution_snapshot(adapter: object, task: object) -> TaskExecutionSnapshot:
    adapter_id = _adapter_id(adapter)
    task_id = _task_id(task)
    adapter_dir = adapter_loader.get_adapter_dir(adapter_id)
    if not adapter_dir:
        raise CapabilityBindingError(f"adapter directory is unavailable for execution snapshot: {adapter_id}")
    manifest_path = adapter_loader.resolve_adapter_relative_file(
        adapter_dir,
        "manifest.yaml",
        allowed_suffixes=None,
    )
    manifest_bytes = manifest_path.read_bytes()
    raw_manifest = yaml.safe_load(manifest_bytes.decode("utf-8"))
    frozen_adapter = AdapterManifest.model_validate(raw_manifest)
    if frozen_adapter.id != adapter_id:
        raise CapabilityBindingError("adapter manifest identity changed during execution snapshot")
    frozen_task = next((item for item in frozen_adapter.tasks if item.id == task_id), None)
    if frozen_task is None:
        raise CapabilityBindingError("script capability no longer exists")
    executable_paths = [str(frozen_task.script or "").strip()]
    if frozen_task.param_probe_script:
        executable_paths.append(str(frozen_task.param_probe_script).strip())
    if frozen_adapter.auth and frozen_adapter.auth.check_script:
        executable_paths.append(str(frozen_adapter.auth.check_script).strip())
    executable_files = {}
    for relative_path in dict.fromkeys(path for path in executable_paths if path):
        resolved = adapter_loader.resolve_adapter_relative_file(
            adapter_dir,
            relative_path,
            allowed_suffixes=adapter_loader.SCRIPT_SUFFIXES,
        )
        executable_files[relative_path.replace("\\", "/")] = resolved.read_bytes()
    return build_task_execution_snapshot(
        frozen_adapter,
        frozen_task,
        manifest_bytes=manifest_bytes,
        executable_files=executable_files,
    )


def _catalog_revision(adapters: Iterable[object]) -> str:
    payload = []
    for adapter in adapters:
        tasks = sorted(_adapter_tasks(adapter), key=_task_id)
        payload.append({
            "id": _adapter_id(adapter),
            "version": str(_item_value(adapter, "version", "") or ""),
            "entry_url": str(_item_value(adapter, "entry_url", "") or ""),
            "auth": _json_ready(_item_value(adapter, "auth")),
            "tasks": [task_execution_definition(adapter, task) for task in tasks],
        })
    payload.sort(key=lambda item: item["id"])
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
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


def _task_params_schema(task: object) -> list[dict]:
    params = getattr(task, "params", task.get("params", []) if isinstance(task, dict) else [])
    result = []
    for item in params or []:
        if isinstance(item, dict):
            result.append(dict(item))
        elif hasattr(item, "model_dump"):
            result.append(item.model_dump(mode="json"))
        elif hasattr(item, "dict"):
            result.append(item.dict())
    return result


def _task_description(task: object) -> str:
    if isinstance(task, dict):
        return str(task.get("description") or "")
    return str(getattr(task, "description", "") or "")


def _task_entry_url(task: object) -> str:
    if isinstance(task, dict):
        return str(task.get("entry_url") or "")
    return str(getattr(task, "entry_url", "") or "")


_SEARCH_NOISE_TOKENS = {
    "的",
    "了",
    "在",
    "和",
    "与",
    "把",
    "将",
    "请",
    "帮我",
    "帮忙",
    "一下",
    "运行",
    "启动",
    "执行",
    "脚本",
    "任务",
    "数据抓取",
}

_SEARCH_QUERY_ALIASES = {
    "唯品会": ("唯品会", "vipshop", "vipshop-ops-assistant"),
    "抖音": ("抖音", "tiktok", "tiktok-ops-assistant"),
    "森马云盘": ("森马云盘", "semir", "semir-cloud-drive"),
    "特穆": ("特穆", "temu"),
}

_SEARCH_SEMANTIC_TOKENS = (
    "商品数据",
    "商品流量",
    "商品图",
    "文件夹",
    "云盘",
    "下载",
    "导出",
    "抓取",
    "上传",
    "发布",
    "分析",
    "报告",
)


def _snapshot_executable_files(snapshot: object) -> dict[str, bytes]:
    files = getattr(snapshot, "executable_files", ())
    if isinstance(snapshot, dict):
        files = snapshot.get("executable_files") or ()
    result: dict[str, bytes] = {}
    if isinstance(files, dict):
        for path, content in files.items():
            result[str(path).replace("\\", "/")] = bytes(content)
        return result
    for item in files or ():
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        path, content = item
        result[str(path).replace("\\", "/")] = bytes(content)
    return result


def _read_task_executable_files(adapter: object, task: object) -> dict[str, bytes]:
    adapter_id = _adapter_id(adapter)
    adapter_dir = adapter_loader.get_adapter_dir(adapter_id)
    if not adapter_dir:
        return {}
    paths = [str(_item_value(task, "script", "") or "").strip()]
    if _item_value(task, "param_probe_script"):
        paths.append(str(_item_value(task, "param_probe_script") or "").strip())
    auth = _item_value(adapter, "auth")
    check_script = _item_value(auth, "check_script", "") if auth else ""
    if check_script:
        paths.append(str(check_script).strip())
    files: dict[str, bytes] = {}
    for relative_path in dict.fromkeys(path for path in paths if path):
        try:
            resolved = adapter_loader.resolve_adapter_relative_file(
                adapter_dir,
                relative_path,
                allowed_suffixes=adapter_loader.SCRIPT_SUFFIXES,
            )
        except Exception:
            continue
        files[relative_path.replace("\\", "/")] = resolved.read_bytes()
    return files


def _profile_from_snapshot(adapter: object, task: object, snapshot: object) -> dict:
    files = _snapshot_executable_files(snapshot)
    if not files:
        files = _read_task_executable_files(adapter, task)
    manifest_sha = str(getattr(snapshot, "manifest_sha256", "") or "")
    if isinstance(snapshot, dict):
        manifest_sha = str(snapshot.get("manifest_sha256") or manifest_sha)
    return build_script_capability_profile(
        adapter,
        task,
        executable_files=files,
        manifest_sha256=manifest_sha,
    )


def _script_search_haystack(adapter: object, task: object, profile: dict | None = None) -> str:
    task_id = _task_id(task)
    profile = profile if isinstance(profile, dict) else {}
    parts = [
        _adapter_id(adapter),
        _adapter_name(adapter),
        task_id,
        task_id.replace("_", " "),
        task_id.replace("_", ""),
        _task_name(task),
        _task_description(task),
        _task_entry_url(task),
        profile.get("purpose_summary"),
        profile.get("platform_aliases"),
        profile.get("supported_actions"),
        profile.get("supported_entities"),
        profile.get("required_inputs"),
        profile.get("optional_inputs"),
        profile.get("outputs"),
        profile.get("runtime_actions"),
        profile.get("examples"),
    ]
    return " ".join(str(part or "") for part in parts).lower()


def _tokenize_script_query(query: str) -> list[str]:
    term = str(query or "").strip().lower()
    if not term:
        return []
    tokens = re.findall(r"[a-z0-9_]+", term)
    for marker, aliases in _SEARCH_QUERY_ALIASES.items():
        if marker.lower() in term:
            tokens.extend(aliases)
    tokens.extend(token for token in _SEARCH_SEMANTIC_TOKENS if token in term)
    for run in re.findall(r"[\u4e00-\u9fff]+", term):
        if not any(token in run for token in _SEARCH_SEMANTIC_TOKENS) and not any(marker in run for marker in _SEARCH_QUERY_ALIASES):
            tokens.append(run)
    cleaned = []
    for token in tokens:
        token = str(token or "").strip().lower()
        if not token or token in _SEARCH_NOISE_TOKENS:
            continue
        if token.isdigit() and len(token) <= 2:
            continue
        if len(token) < 2 and not token.isascii():
            continue
        if token not in cleaned:
            cleaned.append(token)
    return cleaned


def _token_matches_haystack(haystack: str, token: str) -> bool:
    needle = str(token or "").strip().lower()
    if not needle:
        return False
    if needle in haystack:
        return True
    if len(needle) < 2:
        return False
    for word in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]+", haystack):
        if len(word) < 2:
            continue
        if needle in word or word in needle:
            return True
    return False


def score_script_search_match(haystack: str, query: str) -> int:
    """Rank script search hits. Empty query matches everything with score 1."""
    term = str(query or "").strip().lower()
    text = str(haystack or "").lower()
    if not term:
        return 1
    if term in text:
        return 1000 + min(len(term), 100)
    tokens = _tokenize_script_query(term)
    if not tokens:
        return 0
    hits = [token for token in tokens if _token_matches_haystack(text, token)]
    if not hits:
        return 0
    # Natural-language recall: one solid token is enough; rank by breadth.
    return len(hits) * 20 + sum(len(token) for token in hits)


def list_catalog_task_keys(adapters: list | None = None) -> list[dict]:
    """Stable full-catalog listing for matrix / canary tests."""
    source = list(adapters if adapters is not None else (adapter_loader.scan_all() or []))
    rows = []
    for adapter in source:
        adapter_id = _adapter_id(adapter)
        adapter_name = _adapter_name(adapter)
        for task in _adapter_tasks(adapter):
            rows.append(
                {
                    "adapter_id": adapter_id,
                    "adapter_name": adapter_name,
                    "task_id": _task_id(task),
                    "task_name": _task_name(task),
                }
            )
    rows.sort(key=lambda item: (item["adapter_id"], item["task_id"]))
    return rows


class ScriptCapabilities:
    def __init__(
        self,
        store: AgentStore,
        catalog_provider: Callable[[], list] | None = None,
        run_dispatcher: Callable[[str, str, dict], dict] | None = None,
        runtime_bridge=None,
        execution_snapshot_provider: Callable[[object, object], object] | None = None,
    ):
        self.store = store
        self.catalog_provider = catalog_provider or adapter_loader.scan_all
        self.run_dispatcher = run_dispatcher
        self.runtime_bridge = runtime_bridge
        if execution_snapshot_provider is not None:
            self.execution_snapshot_provider = execution_snapshot_provider
        elif catalog_provider is None:
            self.execution_snapshot_provider = capture_installed_task_execution_snapshot
        else:
            self.execution_snapshot_provider = lambda adapter, task: build_task_execution_snapshot(adapter, task)

    def _capture_catalog(self, adapters: list) -> tuple[str, dict[tuple[str, str], object]]:
        snapshots = {}
        payload = []
        for adapter in adapters:
            adapter_id = _adapter_id(adapter)
            for task in _adapter_tasks(adapter):
                task_id = _task_id(task)
                snapshot = self.execution_snapshot_provider(adapter, task)
                fingerprint = _snapshot_fingerprint(snapshot)
                if not fingerprint:
                    raise CapabilityBindingError("task execution snapshot fingerprint is required")
                snapshots[(adapter_id, task_id)] = snapshot
                payload.append({"adapter_id": adapter_id, "task_id": task_id, "fingerprint": fingerprint})
        payload.sort(key=lambda item: (item["adapter_id"], item["task_id"]))
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(body).hexdigest(), snapshots

    def search(self, session_id: str, query: str = "", limit: int = 10) -> dict:
        """Search the adapter catalog.

        Full match ids stay on the search_token so inspect can still target any
        hit; only a short top-N list is returned to the model to keep tool
        payloads small enough for the next tool round.
        """
        adapters = list(self.catalog_provider() or [])
        revision, snapshots = self._capture_catalog(adapters)
        term = str(query or "").strip()
        scored: list[tuple[int, dict]] = []
        for adapter in adapters:
            adapter_id = _adapter_id(adapter)
            adapter_name = _adapter_name(adapter)
            for task in _adapter_tasks(adapter):
                task_id = _task_id(task)
                profile = _profile_from_snapshot(adapter, task, snapshots[(adapter_id, task_id)])
                haystack = _script_search_haystack(adapter, task, profile)
                score = score_script_search_match(haystack, term)
                if score <= 0:
                    continue
                atom = task_to_capability_atom(adapter, task, profile=profile)
                compact_profile = compact_capability_profile(profile)
                scored.append(
                    (
                        score,
                        {
                            "adapter_id": adapter_id,
                            "adapter_name": adapter_name,
                            "task_id": task_id,
                            "task_name": _task_name(task),
                            "score": score,
                            "capability_atom": atom,
                            "capability_profile": compact_profile,
                        },
                    )
                )
        scored.sort(key=lambda item: (-item[0], item[1]["adapter_id"], item[1]["task_id"]))
        results = [item for _score, item in scored]
        # Keep full ids for inspect; truncate only the model-facing list.
        safe_limit = max(1, min(int(limit or 10), 12))
        visible = results[:safe_limit]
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
        top_hits = [
            {
                "adapter_id": item["adapter_id"],
                "adapter_name": item.get("adapter_name") or item["adapter_id"],
                "task_id": item["task_id"],
                "task_name": item.get("task_name") or item["task_id"],
                "score": item.get("score"),
                "capability_atom": item.get("capability_atom") or {},
                "capability_profile": item.get("capability_profile") or {},
            }
            for item in visible
        ]
        return {
            "search_token": token,
            "catalog_revision": revision,
            "results": visible,
            "top_hits": top_hits,
            "result_count": len(results),
            "returned_count": len(visible),
            "truncated": len(results) > len(visible),
            "message": (
                f"共命中 {len(results)} 个任务，已返回 top {len(visible)}。"
                "接下来：只搜索 → 用文字列出命中；要执行 → scripts_inspect 再 scripts_run。"
                if results
                else "未命中脚本。可换关键词再 search，或进入探查/编写模式。"
            ),
        }

    def inspect(self, session_id: str, search_token: str, adapter_id: str, task_id: str) -> dict:
        try:
            token = self.store.consume_capability_token(search_token, session_id=session_id, kind="search")
        except (KeyError, PermissionError, TimeoutError) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        result_id = f"{adapter_id}:{task_id}"
        if result_id not in set(token["payload"].get("result_ids") or []):
            raise CapabilityBindingError("script capability is outside search results")
        adapters = list(self.catalog_provider() or [])
        revision, snapshots = self._capture_catalog(adapters)
        if revision != token["catalog_revision"]:
            raise CapabilityBindingError("script catalog changed after search")
        adapter, task = self._find_adapter_task(adapters, adapter_id, task_id)
        if task is None:
            raise CapabilityBindingError("script capability no longer exists")
        ref = secrets.token_urlsafe(32)
        params_schema = _task_params_schema(task)
        normalized_risk = task_risk(task).model_dump(mode="json")
        execution_fingerprint = _snapshot_fingerprint(snapshots[(adapter_id, task_id)])
        profile = _profile_from_snapshot(adapter, task, snapshots[(adapter_id, task_id)])
        safe_profile = profile
        safe_profile_hash = profile_hash(safe_profile)
        self.store.save_capability_ref(
            ref,
            session_id=session_id,
            kind="script_run",
            catalog_revision=token["catalog_revision"],
            payload={
                "adapter_id": adapter_id,
                "task_id": task_id,
                "params_schema": params_schema,
                "params_schema_hash": self._hash_payload(params_schema),
                "risk": normalized_risk,
                "task_execution_fingerprint": execution_fingerprint,
                "profile_hash": safe_profile_hash,
            },
            expires_in=600,
        )
        return {
            "capability_ref": ref,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "params": params_schema,
            "risk": normalized_risk,
            "task_execution_fingerprint": execution_fingerprint,
            "capability_profile": safe_profile,
            "profile_hash": safe_profile_hash,
        }

    async def run(self, session_id: str, turn_id: str, tool_call_id: str, capability_ref: str, params: dict) -> dict:
        claim_owner = str(tool_call_id or "")
        try:
            ref = self.store.claim_capability_ref(
                capability_ref,
                session_id=session_id,
                kind="script_run",
                claim_owner=claim_owner,
            )
        except (KeyError, PermissionError, TimeoutError, CapabilityRefInProgress) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        try:
            adapters = list(self.catalog_provider() or [])
            revision, snapshots = self._capture_catalog(adapters)
            if revision != ref["catalog_revision"]:
                raise CapabilityBindingError("script catalog changed before run")
            payload = ref["payload"]
            self._validate_params_schema_hash(payload)
            self._validate_task_execution_snapshot(adapters, payload, snapshots)
            self._validate_params(payload.get("params_schema") or [], params or {})
        finally:
            self.store.release_capability_ref_claim(capability_ref, claim_owner)
        raise CapabilityBindingError("direct script start is disabled; use prepared approval")

    def validate_and_claim_run(
        self,
        session_id: str,
        tool_call_id: str,
        capability_ref: str,
        params: dict,
        *,
        allow_missing_required: bool = False,
    ) -> dict:
        claim_owner = str(tool_call_id or "")
        try:
            ref = self.store.claim_capability_ref(
                capability_ref,
                session_id=session_id,
                kind="script_run",
                claim_owner=claim_owner,
            )
        except (KeyError, PermissionError, TimeoutError, CapabilityRefInProgress) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        try:
            adapters = list(self.catalog_provider() or [])
            revision, snapshots = self._capture_catalog(adapters)
            if revision != ref["catalog_revision"]:
                raise CapabilityBindingError("script catalog changed before run")
            payload = ref["payload"]
            self._validate_params_schema_hash(payload)
            snapshot = self._validate_task_execution_snapshot(adapters, payload, snapshots)
            params_schema = payload.get("params_schema") or []
            validated, missing_required = self._validate_params(
                params_schema,
                params or {},
                allow_missing_required=allow_missing_required,
            )
            return {
                "capability_ref": capability_ref,
                "claim_owner": claim_owner,
                "adapter_id": payload["adapter_id"],
                "task_id": payload["task_id"],
                "params": validated,
                "risk": snapshot["risk"],
                "task_execution_fingerprint": snapshot["task_execution_fingerprint"],
                "catalog_revision": ref["catalog_revision"],
                # This is intentionally returned only to the Gateway service.
                # It is never sent to the Renderer with the capability ref.
                "params_schema": params_schema,
                "missing_required": missing_required,
            }
        except Exception:
            self.store.release_capability_ref_claim(capability_ref, claim_owner)
            raise

    async def get_run(self, session_id: str, run_ref: str) -> dict:
        if not self.runtime_bridge or not hasattr(self.runtime_bridge, "get_run"):
            raise RuntimeError("agent runtime bridge is not configured")
        try:
            binding = self.store.resolve_run_ref(run_ref, session_id)
        except (KeyError, PermissionError, TimeoutError) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        run_id = self._runtime_run_id(binding["runtime_handle"])
        result = self.runtime_bridge.get_run(run_id)
        if inspect.isawaitable(result):
            result = await result
        return normalize_run_status(dict(result or {}))

    async def control(self, session_id: str, run_ref: str, action: str) -> dict:
        normalized = str(action or "").strip().lower()
        if normalized not in {"pause", "resume", "stop"}:
            raise ValueError("scripts.control action must be pause, resume, or stop")
        if not self.runtime_bridge or not hasattr(self.runtime_bridge, "control"):
            raise RuntimeError("agent runtime bridge is not configured")
        try:
            binding = self.store.resolve_run_ref(run_ref, session_id)
        except (KeyError, PermissionError, TimeoutError) as exc:
            raise CapabilityBindingError(str(exc)) from exc
        run_id = self._runtime_run_id(binding["runtime_handle"])
        result = self.runtime_bridge.control(run_id, normalized)
        if inspect.isawaitable(result):
            result = await result
        return dict(result or {})

    def _find_adapter_task(self, adapters: list, adapter_id: str, task_id: str):
        for adapter in adapters:
            if _adapter_id(adapter) != adapter_id:
                continue
            for task in _adapter_tasks(adapter):
                if _task_id(task) == task_id:
                    return adapter, task
        return None, None

    def _find_task(self, adapters: list, adapter_id: str, task_id: str):
        _adapter, task = self._find_adapter_task(adapters, adapter_id, task_id)
        return task

    def _hash_payload(self, payload: object) -> str:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(body).hexdigest()

    def _validate_params_schema_hash(self, payload: dict) -> None:
        params_schema = payload.get("params_schema") or []
        expected = str(payload.get("params_schema_hash") or "").strip()
        actual = self._hash_payload(params_schema)
        if not expected or actual != expected:
            raise CapabilityBindingError("script params schema hash mismatch")

    def _validate_task_execution_snapshot(
        self,
        adapters: list,
        payload: dict,
        snapshots: dict[tuple[str, str], object] | None = None,
    ) -> dict:
        adapter, task = self._find_adapter_task(
            adapters,
            str(payload.get("adapter_id") or ""),
            str(payload.get("task_id") or ""),
        )
        if task is None:
            raise CapabilityBindingError("script capability no longer exists")
        snapshot = (snapshots or {}).get((_adapter_id(adapter), _task_id(task)))
        if snapshot is None:
            snapshot = self.execution_snapshot_provider(adapter, task)
        actual_fingerprint = _snapshot_fingerprint(snapshot)
        expected_fingerprint = str(payload.get("task_execution_fingerprint") or "")
        if not expected_fingerprint or actual_fingerprint != expected_fingerprint:
            raise CapabilityBindingError("script task execution definition changed before run")
        normalized_risk = task_risk(task).model_dump(mode="json")
        if payload.get("risk") != normalized_risk:
            raise CapabilityBindingError("script task risk changed before run")
        return {
            "risk": normalized_risk,
            "task_execution_fingerprint": actual_fingerprint,
        }

    def _validate_params(
        self,
        params_schema: list[dict],
        params: dict,
        *,
        allow_missing_required: bool = False,
    ) -> tuple[dict, list[str]]:
        supplied = dict(params or {})
        schema_by_id = {}
        for item in params_schema or []:
            if not isinstance(item, dict):
                continue
            param_id = str(item.get("id") or "").strip()
            if param_id:
                schema_by_id[param_id] = item
        unknown = sorted(set(supplied) - set(schema_by_id))
        if unknown:
            raise ValueError(f"undeclared script params: {', '.join(unknown)}")
        result = {}
        missing_required: list[str] = []
        for param_id, spec in schema_by_id.items():
            has_value = param_id in supplied
            value = supplied.get(param_id)
            if not has_value:
                if "default" in spec and spec.get("default") is not None:
                    value = spec.get("default")
                    has_value = True
                elif spec.get("required"):
                    if allow_missing_required:
                        missing_required.append(param_id)
                        continue
                    raise ValueError(f"required script param missing: {param_id}")
            if not has_value:
                continue
            result[param_id] = self._coerce_param(param_id, spec, value)
        return result, missing_required

    def _coerce_param(self, param_id: str, spec: dict, value):
        param_type = str(spec.get("type") or "")
        if param_type == "number":
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"script param must be numeric: {param_id}") from exc
            return int(number) if number.is_integer() else number
        if param_type in {"text", "textarea", "week", "month"}:
            return "" if value is None else str(value)
        return value

    def _runtime_run_id(self, handle: dict) -> str:
        run_id = str((handle or {}).get("run_id") or (handle or {}).get("jid") or "").strip()
        if not run_id:
            raise CapabilityBindingError("runtime handle does not include a run id")
        return run_id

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

    async def _stop_runtime_run(self, handle: dict) -> dict:
        run_id = self._runtime_run_id(handle)
        if self.runtime_bridge and hasattr(self.runtime_bridge, "stop_run"):
            result = self.runtime_bridge.stop_run(run_id)
        elif self.runtime_bridge and hasattr(self.runtime_bridge, "control"):
            result = self.runtime_bridge.control(run_id, "stop")
        else:
            raise RuntimeError("agent runtime bridge cannot stop run")
        if inspect.isawaitable(result):
            result = await result
        return dict(result or {})
