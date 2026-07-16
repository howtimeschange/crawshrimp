from __future__ import annotations

import re
from typing import Any

from core import adapter_loader


def _get(obj: object, key: str, default: Any = "") -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _text(*parts: object) -> str:
    return " ".join(str(part or "") for part in parts).lower()


def _uniq(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        item = str(value or "").strip().lower()
        if item and item not in result:
            result.append(item)
    return result


def _risk(task: object) -> str:
    raw = _get(task, "risk", {}) or {}
    if isinstance(raw, dict):
        level = str(raw.get("level") or raw.get("risk") or "").upper()
    else:
        level = str(raw or "").upper()
    return level if level in {"L0", "L1", "L2", "L3"} else "L2"


def _platform_atoms(adapter: object, task: object) -> list[str]:
    adapter_id = str(_get(adapter, "id") or "").strip().lower()
    adapter_name = str(_get(adapter, "name") or "").strip().lower()
    text = _text(adapter_id, adapter_name, _get(adapter, "description"), _get(task, "entry_url"))
    atoms = [adapter_id]
    if adapter_id == "semir-cloud-drive":
        atoms.extend(["semir-cloud-drive", "semir", "森马云盘", "yunpan", "cloud-drive"])
    elif "云盘" in text or "fmp.semirapp" in text or "cloud" in text:
        atoms.extend(["yunpan", "cloud-drive"])
    if "temu" in text:
        atoms.extend(["temu", "temu-seller"])
    if "tmall" in text or "天猫" in text:
        atoms.extend(["tmall", "天猫"])
    if adapter_name:
        atoms.append(adapter_name)
    return _uniq(atoms)


def _action_atoms(adapter: object, task: object) -> list[str]:
    text = _text(_get(adapter, "name"), _get(adapter, "description"), _get(task, "id"), _get(task, "name"), _get(task, "description"))
    atoms: list[str] = []
    if re.search(r"搜索|检索|查询|查找|search|match|素材", text):
        atoms.append("search")
    if re.search(r"下载|打包|保存|download|package|zip|导出图片", text):
        atoms.append("download")
    if re.search(r"导出|export|excel|xlsx|数据|报表", text):
        atoms.append("export")
    if re.search(r"上传|upload|发布", text):
        atoms.append("upload")
    if re.search(r"分析|汇总|诊断|analysis|report", text):
        atoms.append("analyze")
    if re.search(r"生成|生图|generate|ai", text):
        atoms.append("generate")
    if not atoms:
        atoms.append("operate")
    return _uniq(atoms)


def _object_atoms(task: object) -> list[str]:
    text = _text(_get(task, "id"), _get(task, "name"), _get(task, "description"), _get(task, "params"))
    atoms: list[str] = []
    if re.search(r"款号|款色|skc|spu|item|style|货号", text):
        atoms.append("item_code")
    if re.search(r"图片|素材|模拍|平拍|静物|image|folder|文件夹", text):
        atoms.append("image_folder")
    if re.search(r"excel|xlsx|csv|表格|数据|报表", text):
        atoms.append("spreadsheet")
    if re.search(r"sku|商品|goods|product", text):
        atoms.append("product")
    if not atoms:
        atoms.append("web_task")
    return _uniq(atoms)


def _input_atoms(task: object) -> list[dict]:
    atoms = []
    for item in _get(task, "params", []) or []:
        param_id = str(_get(item, "id") or "").strip()
        if not param_id:
            continue
        has_default = isinstance(item, dict) and "default" in item or hasattr(item, "default")
        atoms.append({
            "id": param_id,
            "type": str(_get(item, "type") or "text"),
            "required": bool(_get(item, "required", False)),
            **({"default": _get(item, "default")} if has_default else {}),
        })
    return atoms


def _output_atoms(task: object) -> list[dict]:
    outputs = _get(task, "output", []) or []
    text = _text(_get(task, "id"), _get(task, "name"), _get(task, "description"), outputs)
    result: list[dict] = []
    if re.search(r"excel|xlsx|csv|表格|数据", text):
        result.append({"type": "spreadsheet", "delivery": ["chat_attachment", "data_tool"]})
    if re.search(r"图片|文件夹|打包|zip|download|下载", text):
        result.append({"type": "file_folder", "delivery": ["chat_attachment", "local_path"]})
    if not result:
        result.append({"type": "task_result", "delivery": ["message"]})
    return result


def _catalog_revision(adapter: object, task: object) -> str:
    adapter_id = str(_get(adapter, "id") or "").strip()
    adapter_version = str(_get(adapter, "version") or "unversioned").strip()
    task_id = str(_get(task, "id") or "").strip()
    script = str(_get(task, "script") or "").strip()
    return ":".join(part for part in [adapter_id, adapter_version, task_id, script] if part)


def _examples(adapter: object, task: object) -> list[str]:
    adapter_id = str(_get(adapter, "id") or "").strip()
    task_id = str(_get(task, "id") or "").strip()
    examples: list[str] = []
    if adapter_id == "semir-cloud-drive" and task_id == "batch_image_download":
        examples.append("下载款号 208326102205 的模拍原图和平拍原图")
    name = str(_get(task, "name") or "").strip()
    description = str(_get(task, "description") or "").strip()
    if name:
        examples.append(name)
    if description:
        examples.append(description)
    return _uniq(examples)


def _profile_input_atoms(profile: dict) -> list[dict]:
    atoms: list[dict] = []
    for item in list(profile.get("required_inputs") or []) + list(profile.get("optional_inputs") or []):
        if not isinstance(item, dict):
            continue
        param_id = str(item.get("id") or "").strip()
        if not param_id:
            continue
        atom = {
            "id": param_id,
            "type": str(item.get("type") or "text"),
            "required": bool(item.get("required")),
        }
        if "default" in item:
            atom["default"] = item.get("default")
        atoms.append(atom)
    return atoms


def task_to_capability_atom(adapter: object, task: object, profile: dict | None = None) -> dict:
    adapter_id = str(_get(adapter, "id") or "").strip()
    task_id = str(_get(task, "id") or "").strip()
    profile = profile if isinstance(profile, dict) else {}
    return {
        "capability_id": f"script:{adapter_id}/{task_id}",
        "source": "script",
        "adapter_id": adapter_id,
        "task_id": task_id,
        "label": str(_get(task, "name") or task_id),
        "platform_atoms": _uniq(list(profile.get("platform_aliases") or []) + _platform_atoms(adapter, task)),
        "action_atoms": _uniq(list(profile.get("supported_actions") or []) + _action_atoms(adapter, task)),
        "object_atoms": _uniq(list(profile.get("supported_entities") or []) + _object_atoms(task)),
        "input_atoms": _profile_input_atoms(profile) or _input_atoms(task),
        "output_atoms": list(profile.get("outputs") or []) or _output_atoms(task),
        "preconditions": list(profile.get("preconditions") or []) or (["logged_in_browser_session"] if not bool(_get(task, "skip_auth", False)) else []),
        "side_effects": list(profile.get("side_effects") or []) or (["read_remote", "download_local"] if "download" in _action_atoms(adapter, task) else ["read_remote"]),
        "risk": str(profile.get("risk") or _risk(task)),
        "examples": _uniq(list(profile.get("examples") or []) + _examples(adapter, task)),
        "catalog_revision": _catalog_revision(adapter, task),
    }


def catalog_capability_atoms(adapters: list | None = None) -> list[dict]:
    source = list(adapters if adapters is not None else (adapter_loader.scan_all() or []))
    atoms: list[dict] = []
    for adapter in source:
        for task in _get(adapter, "tasks", []) or []:
            atoms.append(task_to_capability_atom(adapter, task))
    return atoms
