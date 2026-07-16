from __future__ import annotations

import hashlib
import json
import re
from typing import Any


PROFILE_SCHEMA_VERSION = "script-capability-profile/v1"
SENSITIVE_KEY_RE = re.compile(
    r"(authorization|bearer|cookie|set-cookie|token|secret|credential|apikey|api_key|password)",
    re.I,
)
SENSITIVE_VALUE_RE = re.compile(
    r"(authorization\s*[:=]\s*[^,\s;'\"`]+|bearer\s+[a-z0-9._~+/=-]+|cookie\s*[:=]\s*[^,\s;'\"`]+|token\s*[:=]\s*[^,\s;'\"`]+)",
    re.I,
)
ABS_PATH_RE = re.compile(r"(/Users/[^\s'\"`<>]+|[A-Za-z]:\\[^\s'\"`<>]+)")
RUNTIME_ACTION_RE = re.compile(r"\baction\s*:\s*['\"]([a-zA-Z0-9_:-]+)['\"]")
CRAWSHRIMP_PARAM_RE = re.compile(r"(?:params|__CRAWSHRIMP_PARAMS__)\.([A-Za-z_][A-Za-z0-9_]*)")


def _get(obj: object, key: str, default: Any = "") -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _json_ready(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): _json_ready(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(v) for v in value]
    return value


def _uniq(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        item = str(value or "").strip()
        if item and item not in result:
            result.append(item)
    return result


def _lower_text(*parts: object) -> str:
    return " ".join(str(part or "") for part in parts).lower()


def scrub_profile_text(value: object) -> object:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            skey = str(key)
            if SENSITIVE_KEY_RE.search(skey):
                result[skey] = "[redacted-secret]"
            else:
                result[skey] = scrub_profile_text(item)
        return result
    if isinstance(value, list):
        return [scrub_profile_text(item) for item in value]
    if isinstance(value, tuple):
        return [scrub_profile_text(item) for item in value]
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    text = str(value)
    text = SENSITIVE_VALUE_RE.sub("[redacted-secret]", text)
    text = ABS_PATH_RE.sub("[redacted-path]", text)
    return text[:500]


def _safe_source_text(executable_files: dict[str, bytes] | None) -> str:
    chunks: list[str] = []
    for path, content in sorted((executable_files or {}).items()):
        normalized = str(path or "").replace("\\", "/")
        if not normalized.endswith((".js", ".mjs", ".cjs")):
            continue
        text = bytes(content).decode("utf-8", errors="ignore")
        chunks.append(text[:250_000])
    return "\n".join(chunks)


def _param_rows(task: object) -> list[dict]:
    rows: list[dict] = []
    for item in _get(task, "params", []) or []:
        row = _json_ready(item)
        if not isinstance(row, dict):
            continue
        param_id = str(row.get("id") or "").strip()
        if not param_id:
            continue
        clean = {
            "id": param_id,
            "type": str(row.get("type") or "text"),
            "label": scrub_profile_text(row.get("label") or param_id),
            "required": bool(row.get("required")),
        }
        if "default" in row:
            clean["default"] = scrub_profile_text(row.get("default"))
        if row.get("options"):
            clean["options"] = scrub_profile_text(row.get("options"))
        rows.append(clean)
    return rows


def _output_rows(task: object, actions: list[str], manifest_text: str, source_text: str) -> list[dict]:
    outputs = _json_ready(_get(task, "output", []) or [])
    text = _lower_text(outputs, manifest_text, source_text[:20_000])
    result: list[dict] = []
    if "download" in actions or re.search(r"download_urls|download_clicks|zip|打包|图片|文件夹", text):
        result.append({"type": "file_folder", "delivery": ["chat_attachment", "local_path"]})
    if re.search(r"excel|xlsx|csv|spreadsheet|表格|报表", text):
        result.append({"type": "spreadsheet", "delivery": ["chat_attachment", "data_tool"]})
    if not result:
        result.append({"type": "task_result", "delivery": ["message"]})
    return result


def _platform_aliases(adapter: object, task: object) -> list[str]:
    adapter_id = str(_get(adapter, "id") or "").strip()
    adapter_name = str(_get(adapter, "name") or "").strip()
    text = _lower_text(adapter_id, adapter_name, _get(adapter, "description"), _get(task, "entry_url"), _get(adapter, "entry_url"))
    aliases = [adapter_id]
    if adapter_name:
        aliases.append(adapter_name)
    if adapter_id == "semir-cloud-drive":
        aliases.extend(["semir-cloud-drive", "森马云盘", "semir", "yunpan", "cloud-drive"])
    elif "云盘" in text or "cloud" in text or "fmp.semirapp" in text:
        aliases.extend(["yunpan", "cloud-drive"])
    if "temu" in text:
        aliases.extend(["temu", "temu-seller"])
    if "tmall" in text or "天猫" in text:
        aliases.extend(["tmall", "天猫"])
    return _uniq(aliases)


def _supported_actions(manifest_text: str, source_text: str) -> list[str]:
    task_text = _lower_text(manifest_text)
    text = _lower_text(manifest_text, source_text[:60_000])
    actions: list[str] = []
    if re.search(r"search|查询|搜索|检索|查找|find|match|素材", text):
        actions.append("search")
    if re.search(r"download_urls|download_clicks|download|下载|打包|zip|保存|package", text):
        actions.append("download")
    if re.search(r"excel|xlsx|csv|export|导出|报表|数据", text):
        actions.append("export")
    if re.search(r"上传|发布|publish", task_text) or re.search(r"file_chooser_upload|action\s*:\s*['\"]upload", source_text, re.I):
        actions.append("upload")
    if re.search(r"analysis|analyze|分析|报告|评分|诊断", text):
        actions.append("analyze")
    if re.search(r"ai_generate|gpt-image|doubao|gemini|生图|生成|换脸|换背景", text):
        actions.append("generate")
    return _uniq(actions or ["operate"])


def _supported_entities(params: list[dict], manifest_text: str, source_text: str) -> list[str]:
    text = _lower_text(manifest_text, source_text[:60_000], params)
    entities: list[str] = []
    if re.search(r"item_codes?|款号|款色|skc|spu|style|货号", text):
        entities.append("item_code")
    if re.search(r"cloud_path|folder|文件夹|目录|模拍|平拍|静物|图片|image", text):
        entities.append("image_folder")
    if re.search(r"excel|xlsx|csv|spreadsheet|表格|报表|数据", text):
        entities.append("spreadsheet")
    if re.search(r"sku|商品|goods|product", text):
        entities.append("product")
    return _uniq(entities or ["web_task"])


def _runtime_actions(source_text: str) -> list[str]:
    actions = RUNTIME_ACTION_RE.findall(source_text)
    for keyword in ("download_urls", "download_clicks", "complete", "abort", "next_phase", "inject_files", "file_chooser_upload"):
        if re.search(rf"\b{re.escape(keyword)}\b", source_text) and keyword not in actions:
            actions.append(keyword)
    return _uniq(actions)


def _risk(task: object) -> str:
    raw = _json_ready(_get(task, "risk", {}) or {})
    if isinstance(raw, dict):
        level = str(raw.get("level") or raw.get("risk") or "").upper()
        effect = str(raw.get("effect_level") or "").lower()
        if level in {"L0", "L1", "L2", "L3"}:
            return level
        if effect in {"remote_mutate", "irreversible"}:
            return "L3"
        if effect in {"local_write", "local_read"}:
            return "L2"
    else:
        level = str(raw or "").upper()
        if level in {"L0", "L1", "L2", "L3"}:
            return level
    return "L2"


def _side_effects(actions: list[str], source_text: str) -> list[str]:
    effects = ["read_remote"]
    if "download" in actions or "download_urls" in source_text or "download_clicks" in source_text:
        effects.append("download_local")
    if "upload" in actions:
        effects.append("remote_mutate")
    return _uniq(effects)


def _examples(adapter: object, task: object, profile_aliases: list[str]) -> list[str]:
    task_name = str(_get(task, "name") or "").strip()
    description = str(_get(task, "description") or "").strip()
    examples = [task_name, description]
    if str(_get(adapter, "id") or "") == "semir-cloud-drive" and str(_get(task, "id") or "") == "batch_image_download":
        examples.insert(0, "下载款号 208326102205 的模拍原图和平拍原图")
    return _uniq([item for item in examples if item and item not in profile_aliases])


def build_script_capability_profile(
    adapter: object,
    task: object,
    executable_files: dict[str, bytes] | None = None,
    *,
    manifest_sha256: str = "",
) -> dict:
    adapter_id = str(_get(adapter, "id") or "").strip()
    task_id = str(_get(task, "id") or "").strip()
    source_text = _safe_source_text(executable_files)
    task_manifest_text = " ".join(str(_get(task, key) or "") for key in ("id", "name", "description", "entry_url"))
    params = _param_rows(task)
    params_from_script = _uniq(CRAWSHRIMP_PARAM_RE.findall(source_text))
    declared_ids = {item["id"] for item in params}
    for param_id in params_from_script:
        if param_id not in declared_ids:
            params.append({"id": param_id, "type": "text", "label": param_id, "required": False})
            declared_ids.add(param_id)
    actions = _supported_actions(task_manifest_text, source_text)
    runtime = _runtime_actions(source_text)
    aliases = _platform_aliases(adapter, task)
    entities = _supported_entities(params, task_manifest_text, source_text)
    outputs = _output_rows(task, actions, task_manifest_text, source_text)
    browser_workspace = bool(_get(task, "browser_workspace", False))
    browser_concurrency = _json_ready(_get(task, "browser_concurrency", None))
    entry_url = str(_get(task, "entry_url") or _get(adapter, "entry_url") or "").strip()
    profile = {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "capability_id": f"script:{adapter_id}/{task_id}",
        "source": "script",
        "adapter_id": adapter_id,
        "task_id": task_id,
        "label": _get(task, "name") or task_id,
        "purpose_summary": _get(task, "description") or _get(task, "name") or task_id,
        "platform_aliases": aliases,
        "supported_actions": actions,
        "supported_entities": entities,
        "required_inputs": [item for item in params if item.get("required")],
        "optional_inputs": [item for item in params if not item.get("required")],
        "outputs": outputs,
        "runtime_actions": runtime,
        "success_signals": [item for item in runtime if item in {"complete", "download_urls", "download_clicks", "next_phase"}],
        "preconditions": [] if bool(_get(task, "skip_auth", False)) else ["logged_in_browser_session"],
        "browser_requirements": {
            "browser_workspace": browser_workspace,
            "browser_concurrency": browser_concurrency,
            "entry_url": entry_url,
        },
        "side_effects": _side_effects(actions, source_text),
        "risk": _risk(task),
        "limitations": [],
        "examples": _examples(adapter, task, aliases),
        "evidence": [
            {"source": "manifest", "field": "description", "value": _get(task, "description") or ""},
            {"source": "manifest", "field": "params", "value": [item["id"] for item in params]},
            {"source": "script", "field": "runtime_actions", "value": runtime},
            {"source": "script", "field": "params", "value": params_from_script},
        ],
        "fingerprints": {
            "manifest_sha256": str(manifest_sha256 or ""),
            "script_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        },
    }
    return scrub_profile_text(profile)


def compact_capability_profile(profile: dict) -> dict:
    compact = {
        key: profile.get(key)
        for key in (
            "schema_version",
            "capability_id",
            "purpose_summary",
            "platform_aliases",
            "supported_actions",
            "supported_entities",
            "required_inputs",
            "outputs",
            "preconditions",
            "browser_requirements",
            "side_effects",
            "risk",
            "limitations",
            "examples",
        )
        if key in profile
    }
    return scrub_profile_text(compact)


def profile_hash(profile: dict) -> str:
    body = json.dumps(profile, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(body).hexdigest()
