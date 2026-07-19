from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from typing import Any

from core import adapter_loader
from core.agent.capabilities.script_profiles import (
    build_script_capability_profile,
    profile_hash as script_profile_hash,
    scrub_profile_text,
)
from core.agent.capabilities.scripts import (
    build_task_execution_snapshot,
    capture_installed_task_execution_snapshot,
    task_execution_fingerprint,
)
from core.agent.models import CapabilityNode
from core.agent.policy import task_risk
from core.agent.tool_harness import harness_for_tool
from core.agent.tool_registry import ToolSpec, execution_tool_ids, wire_name_for


def _get(value: object, key: str, default: Any = "") -> Any:
    if isinstance(value, dict):
        return value.get(key, default)
    return getattr(value, key, default)


def _json_ready(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value


def _unique(values: Iterable[object]) -> list[str]:
    result: list[str] = []
    for value in values:
        item = str(value or "").strip()
        if item and item not in result:
            result.append(item)
    return result


def _norm(value: object) -> str:
    return str(value or "").strip().lower()


def _goal_text(goal: dict | str) -> str:
    if isinstance(goal, str):
        return goal
    return " ".join(
        str(goal.get(key) or "")
        for key in ("user_text", "desired_outcome", "summary", "content", "goal")
    )


def _goal_list(goal: dict | str, key: str) -> list[str]:
    if not isinstance(goal, dict):
        return []
    value = goal.get(key)
    if isinstance(value, list):
        return _unique(value)
    return _unique([value]) if value else []


def _operation_classification_text(text: str) -> str:
    source = str(text or "")
    patterns = (
        r"(?:不要|别|不必|不用|无需|禁止|不)\s*(?:继续|执行|开始|运行)[^,，;；。．.!！?？\n]*",
        r"(?:不要|别|不必|不用|无需|禁止)\s*(?:导出|export|下载|download|上传|upload|发布|publish|生成|分析|汇总)[^,，;；。．.!！?？\n]*",
    )
    for pattern in patterns:
        source = re.sub(pattern, "", source, flags=re.IGNORECASE)
    return source


def _infer_actions(text: str) -> list[str]:
    rules = [
        ("download", r"下载|download"),
        ("export", r"导出|导表|报表|export"),
        ("analyze", r"分析|报告|评分|汇总|analy[sz]e|report"),
        ("generate", r"生成|创建|generate|create"),
        ("upload", r"上传|发布|upload"),
        ("search", r"搜索|查找|找|检索|search|find"),
        ("write", r"修改|写入|保存|更新|write|update|patch"),
        ("read", r"读取|查看|列表|列出|read|list"),
    ]
    return [name for name, pattern in rules if re.search(pattern, text, re.IGNORECASE)]


def _infer_objects(text: str) -> list[str]:
    rules = [
        ("image_folder", r"图片|原图|模拍|平拍|image|photo"),
        ("file_folder", r"文件夹|folder"),
        ("spreadsheet", r"表格|xlsx|excel|csv|spreadsheet"),
        ("product", r"商品|产品|product|goods"),
        ("item_code", r"款号|款色|货号|style|item"),
        ("web_page", r"页面|网页|page"),
    ]
    return [name for name, pattern in rules if re.search(pattern, text, re.IGNORECASE)]


def _infer_outputs(text: str) -> list[str]:
    outputs = []
    if re.search(r"文件夹|图片|原图|folder|image|photo", text, re.IGNORECASE):
        outputs.append("file_folder")
    if re.search(r"表格|xlsx|excel|csv|spreadsheet|导出", text, re.IGNORECASE):
        outputs.append("spreadsheet")
    if re.search(r"报告|分析|report", text, re.IGNORECASE):
        outputs.append("report")
    return outputs


def _infer_topics(text: str, *, default_goods_traffic_list: bool = False) -> list[str]:
    lowered = _norm(text)
    if "goods_traffic_detail" in lowered or ("商品流量" in lowered and "详情" in lowered):
        return ["goods_traffic_detail"]
    if "goods_traffic_list" in lowered or ("商品流量" in lowered and ("列表" in lowered or "商品明细" in lowered)):
        return ["goods_traffic_list"]
    if default_goods_traffic_list and "商品流量" in lowered:
        return ["goods_traffic_list"]
    return []


def _intersections(left: Iterable[object], right: Iterable[object]) -> list[str]:
    right_norm = {_norm(item) for item in right if _norm(item)}
    return [item for item in _unique(left) if _norm(item) in right_norm]


def _node_hash(node: dict, revision_material: str = "") -> str:
    public_profile = {
        "node": {
            key: value
            for key, value in node.items()
            if key not in {
                "execution_fingerprint",
                "node_hash",
                "profile_hash",
                "reliability_score",
                "updated_at",
            }
        },
        "revision_material": str(revision_material or ""),
    }
    encoded = json.dumps(
        public_profile,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _input_schema_from_task(task: object) -> dict:
    properties: dict[str, dict] = {}
    required: list[str] = []
    for raw_item in _get(task, "params", []) or []:
        raw_row = _json_ready(raw_item)
        if not isinstance(raw_row, dict):
            continue
        param_id = str(raw_row.get("id") or "").strip()
        if not param_id:
            continue
        product_type = str(raw_row.get("type") or "text")
        json_type = (
            "number"
            if product_type == "number"
            else "object"
            if product_type in {"date_range", "file_images", "file_pdf", "file_zip"}
            else "array"
            if product_type == "checkbox"
            else "string"
        )
        prop = {"type": json_type, "title": str(raw_row.get("label") or param_id)}
        if product_type not in {"text", "number"}:
            prop["x-crawshrimp-param-type"] = product_type
        if product_type == "date_range":
            prop.update({
                "properties": {
                    "start": {"type": "string"},
                    "end": {"type": "string"},
                },
                "required": ["start", "end"],
                "additionalProperties": False,
            })
        elif product_type in {"file_images", "file_pdf", "file_zip"}:
            prop.update({
                "properties": {
                    "paths": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["paths"],
                "additionalProperties": False,
            })
        elif json_type == "array":
            prop["items"] = {"type": "string"}
        if product_type in {"file", "file_csv", "file_excel"}:
            prop["x-crawshrimp-gateway-value"] = "attachment_id"
        options = raw_row.get("options")
        if isinstance(options, list) and options:
            values = [
                item.get("value") if isinstance(item, dict) else item
                for item in options
            ]
            prop["items" if json_type == "array" else "enum"] = (
                {"type": "string", "enum": values} if json_type == "array" else values
            )
        for source_key, schema_key in (("min", "minimum"), ("max", "maximum"), ("step", "multipleOf")):
            if product_type == "number" and raw_row.get(source_key) is not None:
                prop[schema_key] = raw_row[source_key]
        if raw_row.get("visible_when") is not None:
            prop["x-crawshrimp-visible-when"] = raw_row["visible_when"]
        if bool(raw_row.get("hidden")):
            prop["x-crawshrimp-hidden"] = True
        properties[param_id] = prop
        if bool(raw_row.get("required")):
            required.append(param_id)
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _script_risk_profile(task: object, profile: dict) -> dict:
    raw = task_risk(task).model_dump(mode="json")
    level = (
        "L3"
        if raw["effect_level"] in {"remote_mutate", "irreversible"}
        else str(profile.get("risk") or "L2").upper()
    )
    return {"level": level, **raw}


_TOOL_SOURCE = {
    "scripts": "orchestration_tool",
    "browser": "browser_tool",
    "chrome": "browser_tool",
    "data": "data_tool",
    "author": "author_tool",
    "workspace": "workspace_tool",
    "shell": "shell_tool",
    "knowledge": "knowledge",
    "memory": "knowledge",
    "schedules": "schedule_tool",
    "heartbeat": "schedule_tool",
}

_TOOL_OBJECT_TYPES = {
    "scripts": ["adapter_task"],
    "browser": ["web_page", "browser_session"],
    "chrome": ["browser_session"],
    "data": ["output_ref", "spreadsheet"],
    "knowledge": ["knowledge_card"],
    "author": ["adapter_artifact"],
    "workspace": ["workspace_file"],
    "shell": ["process"],
    "memory": ["operational_memory"],
    "schedules": ["task_schedule"],
    "heartbeat": ["task_schedule", "task_run"],
}

_TOOL_RISK: dict[str, tuple[str, str, bool]] = {
    "scripts.search": ("local_read", "metadata", False),
    "scripts.inspect": ("local_read", "business_summary", False),
    "scripts.run": ("remote_mutate", "business_detail", True),
    "scripts.get_run": ("local_read", "business_summary", False),
    "scripts.control": ("remote_mutate", "none", True),
    "chrome.health": ("local_read", "metadata", False),
    "chrome.ensure_open": ("local_write", "none", False),
    "chrome.list_tabs": ("local_read", "metadata", False),
    "data.list_outputs": ("local_read", "metadata", False),
    "data.preview_table": ("local_read", "business_detail", True),
    "data.summarize_output": ("local_read", "business_detail", True),
    "browser.observe": ("local_read", "business_detail", True),
    "knowledge.search": ("local_read", "business_summary", False),
    "author.draft_adapter": ("local_write", "none", False),
    "author.validate_adapter": ("local_read", "none", False),
    "author.install_adapter": ("local_write", "none", True),
    "workspace.read_file": ("local_read", "sensitive_forbidden", True),
    "workspace.list_dir": ("local_read", "metadata", False),
    "workspace.grep": ("local_read", "sensitive_forbidden", True),
    "workspace.diff": ("local_read", "sensitive_forbidden", True),
    "workspace.apply_patch": ("local_write", "sensitive_forbidden", True),
    "workspace.write_file": ("local_write", "sensitive_forbidden", True),
    "workspace.rollback": ("local_write", "sensitive_forbidden", True),
    "shell.exec": ("local_write", "sensitive_forbidden", True),
    "shell.kill": ("local_write", "none", True),
    "shell.task_output": ("local_read", "sensitive_forbidden", True),
    "memory.remember": ("local_write", "business_summary", True),
    "memory.search": ("local_read", "business_summary", False),
    "memory.forget": ("local_write", "none", True),
    "schedules.list": ("local_read", "business_summary", False),
    "schedules.create": ("remote_mutate", "business_detail", True),
    "schedules.run_now": ("remote_mutate", "business_detail", True),
    "schedules.review": ("local_read", "business_summary", False),
    "heartbeat.check": ("local_read", "business_summary", False),
}


def _tool_actions(canonical_id: str) -> list[str]:
    verb = canonical_id.split(".", 1)[1] if "." in canonical_id else canonical_id
    aliases = [verb]
    if verb in {"search", "inspect", "list", "list_tabs", "list_outputs", "read_file", "list_dir", "grep", "get_run", "task_output"}:
        aliases.append("read")
    if verb in {"preview_table", "summarize_output", "review", "check"}:
        aliases.append("analyze")
    if verb in {"run", "run_now", "exec", "control"}:
        aliases.append("execute")
    if verb in {"apply_patch", "write_file", "draft_adapter", "install_adapter", "remember", "forget", "create"}:
        aliases.append("write")
    return _unique(aliases)


def _tool_risk_profile(canonical_id: str) -> dict:
    effect, egress, requires_approval = _TOOL_RISK.get(
        canonical_id,
        ("irreversible", "sensitive_forbidden", True),
    )
    return {
        "level": "L3" if effect in {"remote_mutate", "irreversible"} else "L2",
        "effect_level": effect,
        "egress_level": egress,
        "requires_approval": requires_approval,
    }


def _tool_input_schema(canonical_id: str, raw_spec: object) -> dict:
    if isinstance(raw_spec, dict) and isinstance(raw_spec.get("parameters"), dict):
        return _json_ready(raw_spec["parameters"])
    return _json_ready(harness_for_tool(canonical_id)["parameters"])


class CapabilityGraph:
    def __init__(self, store, adapters=None, tool_specs=None):
        self.store = store
        self.adapters = adapters
        self.tool_specs = tool_specs

    def refresh(self) -> list[dict]:
        nodes = self._build_script_nodes() + self._build_platform_tool_nodes()
        nodes.sort(key=lambda item: item["capability_id"])
        self.store.replace_capability_catalog(nodes)
        return self.store.list_capabilities(limit=max(1, len(nodes)))

    def list_nodes(self, source: str = "", limit: int = 500) -> list[dict]:
        return self.store.list_capabilities(source=source, limit=limit)

    def get_node(self, capability_id: str) -> dict | None:
        return self.store.get_capability(capability_id)

    def catalog_revision(self) -> str:
        rows = self.store.list_capabilities(limit=5000)
        body = [
            {
                "capability_id": row["capability_id"],
                "profile_hash": row["profile_hash"],
                "node_hash": row["node_hash"],
                "available": row["available"],
                "reliability_score": row["reliability_score"],
            }
            for row in rows
        ]
        return hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def match(self, goal: dict | str, limit: int = 8) -> dict:
        nodes = self.store.list_capabilities(limit=5000)
        revision = self.catalog_revision()
        text = _goal_text(goal)
        operation_text = _operation_classification_text(text)
        platforms = _goal_list(goal, "target_platforms")
        topics = _unique([*_goal_list(goal, "target_topics"), *_infer_topics(text, default_goods_traffic_list=True)])
        actions = _unique([*_goal_list(goal, "actions"), *_infer_actions(operation_text)])
        objects = _unique([*_goal_list(goal, "target_objects"), *_infer_objects(text)])
        outputs = _infer_outputs(" ".join([
            operation_text,
            *(_goal_list(goal, "success_criteria")),
        ]))
        if (
            isinstance(goal, dict)
            and str(goal.get("domain") or "") == "onboarding"
            and not platforms
            and not topics
        ):
            return {
                "fit": "no_match",
                "confidence": 0,
                "matches": [],
                "missing_capabilities": ["verified_page_identity"],
                "requires_approval": False,
                "summary": "当前页面身份尚未由页面观察确认，不能仅凭通用导出动作复用跨平台能力。",
                "catalog_revision": revision,
            }
        if not platforms and not topics and not actions and not objects and not outputs:
            return {
                "fit": "no_match",
                "confidence": 0,
                "matches": [],
                "missing_capabilities": [],
                "requires_approval": False,
                "summary": "目标缺少可匹配的平台、动作、对象或输出线索，暂不选择能力。",
                "catalog_revision": revision,
            }

        ranked = []
        missing_platforms = set(_norm(item) for item in platforms if _norm(item))
        for node in nodes:
            if not node.get("available", True):
                continue
            node_platforms = _unique([
                node.get("platform"),
                node.get("adapter_id"),
                node.get("title"),
                *(node.get("platform_aliases") or []),
            ])
            platform_matches = _intersections(platforms, node_platforms)
            if platforms and not platform_matches:
                continue
            missing_platforms.difference_update(_norm(item) for item in platform_matches)
            node_topics = _infer_topics(" ".join([
                str(node.get("task_id") or ""),
                str(node.get("title") or ""),
                *(str(item or "") for item in (node.get("evidence_examples") or [])),
            ]))
            topic_matches = _intersections(topics, node_topics)

            node_actions = node.get("actions") or []
            action_matches = _intersections(actions, node_actions)
            node_objects = node.get("object_types") or []
            object_matches = _intersections(objects, node_objects)
            raw_outputs = node.get("output_schema") or {}
            node_outputs = raw_outputs.get("outputs") if isinstance(raw_outputs, dict) else []
            output_types = [
                item.get("type") if isinstance(item, dict) else item
                for item in (node_outputs if isinstance(node_outputs, list) else [])
            ]
            output_matches = _intersections(outputs, output_types)

            missing_actions = [
                action for action in actions
                if _norm(action) not in {_norm(item) for item in node_actions}
            ]
            missing_objects = [
                item for item in objects
                if _norm(item) not in {_norm(value) for value in node_objects}
            ]
            missing_outputs = [
                item for item in outputs
                if _norm(item) not in {_norm(value) for value in output_types}
            ]
            missing_topics = [
                topic for topic in topics
                if _norm(topic) not in {_norm(item) for item in node_topics}
            ]
            matched_dimension_count = sum(
                1
                for requested, matched in (
                    (platforms, platform_matches),
                    (topics, topic_matches),
                    (actions, action_matches),
                    (objects, object_matches),
                    (outputs, output_matches),
                )
                if requested and matched
            )
            score = (
                len(platform_matches) * 100
                + len(topic_matches) * 60
                + len(action_matches) * 30
                + len(object_matches) * 12
                + len(output_matches) * 8
            )
            if actions and not action_matches:
                score -= 40
            if not node.get("browser_required"):
                score += 1
            score += float(node.get("reliability_score") or 0) / 100
            if score <= 0 or matched_dimension_count == 0:
                continue
            risk = dict(node.get("risk_profile") or {})
            risk_level = str(risk.get("level") or "L3").upper()
            requires_approval = bool(risk.get("requires_approval", risk_level == "L3"))
            missing_for_node = [*missing_topics, *missing_actions, *missing_objects, *missing_outputs]
            fit = (
                "fully_satisfies"
                if not missing_for_node
                else "partially_satisfies"
            )
            ranked.append({
                "sort": (
                    1 if platform_matches or not platforms else 0,
                    len(topic_matches),
                    len(action_matches),
                    len(object_matches),
                    len(output_matches),
                    float(node.get("reliability_score") or 0),
                    score,
                ),
                "fit": fit,
                "missing": missing_for_node,
                "public": {
                    "capability_id": str(node["capability_id"]),
                    "label": str(node.get("title") or node["capability_id"]),
                    "reason": self._match_reason(node, platform_matches, topic_matches, action_matches, object_matches, output_matches),
                    "confidence": min(0.99, max(0.0, score / 160)),
                    "matched_platforms": platform_matches,
                    "matched_actions": action_matches,
                    "matched_objects": object_matches,
                    "matched_outputs": output_matches,
                    "risk_summary": {
                        "level": risk_level,
                        "effect_level": str(risk.get("effect_level") or ""),
                        "requires_approval": requires_approval,
                    },
                    "requires_approval": requires_approval,
                },
            })
        ranked.sort(key=lambda item: item["sort"], reverse=True)
        public_matches = [item["public"] for item in ranked[: max(1, min(int(limit or 8), 8))]]
        best = ranked[0] if ranked else None
        fit = best["fit"] if best else "no_match"
        confidence = public_matches[0]["confidence"] if public_matches else 0
        missing = _unique([
            *(best["missing"] if best else actions),
            *sorted(item for item in missing_platforms if item),
        ])
        summary = (
            public_matches[0]["reason"]
            if public_matches
            else "现有能力目录没有找到与目标平台和动作一致的可用能力。"
        )
        return {
            "fit": fit,
            "confidence": confidence,
            "matches": public_matches,
            "missing_capabilities": missing,
            "requires_approval": any(match.get("requires_approval") for match in public_matches),
            "summary": summary,
            "catalog_revision": revision,
        }

    def _match_reason(
        self,
        node: dict,
        platform_matches: list[str],
        topic_matches: list[str],
        action_matches: list[str],
        object_matches: list[str],
        output_matches: list[str],
    ) -> str:
        parts = []
        if platform_matches:
            parts.append(f"平台匹配 {', '.join(platform_matches)}")
        if topic_matches:
            parts.append(f"任务匹配 {', '.join(topic_matches)}")
        if action_matches:
            parts.append(f"动作匹配 {', '.join(action_matches)}")
        if object_matches:
            parts.append(f"对象匹配 {', '.join(object_matches)}")
        if output_matches:
            parts.append(f"输出匹配 {', '.join(output_matches)}")
        return "；".join(parts) or f"能力 {node.get('title') or node.get('capability_id')} 可作为候选。"

    def _adapter_rows(self) -> list:
        if self.adapters is None:
            return list(adapter_loader.scan_all() or [])
        source = self.adapters() if callable(self.adapters) else self.adapters
        return list(source or [])

    def _tool_rows(self) -> list:
        if self.tool_specs is None:
            return [
                ToolSpec(canonical_id=canonical_id, wire_name=wire_name_for(canonical_id))
                for canonical_id in sorted(execution_tool_ids())
            ]
        source = self.tool_specs() if callable(self.tool_specs) else self.tool_specs
        return list(source or [])

    def _validated_node(
        self,
        raw_node: dict,
        *,
        profile_hash: str = "",
        execution_fingerprint: str = "",
        revision_material: str = "",
    ) -> dict:
        scrubbed = scrub_profile_text(raw_node)
        if not isinstance(scrubbed, dict):
            raise TypeError("capability node must be an object")
        scrubbed["node_hash"] = _node_hash(scrubbed, revision_material)
        scrubbed["profile_hash"] = str(profile_hash or scrubbed["node_hash"])
        scrubbed["execution_fingerprint"] = str(execution_fingerprint or "")
        return CapabilityNode.model_validate(scrubbed).model_dump(mode="json")

    def _build_script_nodes(self) -> list[dict]:
        nodes: list[dict] = []
        for adapter in self._adapter_rows():
            adapter_id = str(_get(adapter, "id") or "").strip()
            for task in _get(adapter, "tasks", []) or []:
                task_id = str(_get(task, "id") or "").strip()
                if not adapter_id or not task_id:
                    continue
                installed_dir = adapter_loader.get_adapter_dir(adapter_id)
                if installed_dir:
                    snapshot = capture_installed_task_execution_snapshot(adapter, task)
                else:
                    snapshot = build_task_execution_snapshot(adapter, task)
                executable_files = {
                    str(path): bytes(content)
                    for path, content in snapshot.executable_files
                }
                profile = build_script_capability_profile(
                    adapter,
                    task,
                    executable_files=executable_files,
                    manifest_sha256=snapshot.manifest_sha256,
                )
                browser_requirements = profile.get("browser_requirements") or {}
                aliases = _unique(profile.get("platform_aliases") or [adapter_id])
                actions = _unique(profile.get("supported_actions") or ["operate"])
                domains = ["web_automation"]
                if any(action in {"download", "export"} for action in actions):
                    domains.append("data_export")
                if "analyze" in actions:
                    domains.append("data_analysis")
                if "generate" in actions:
                    domains.append("ai_generation")
                available = adapter_loader.is_enabled(adapter_id) if installed_dir else True
                prerequisites = _unique(profile.get("preconditions") or [])
                prerequisites.append("installed_adapter_enabled" if available else "adapter_disabled")
                node = {
                    "capability_id": f"script:{adapter_id}/{task_id}",
                    "source": "adapter_task",
                    "adapter_id": adapter_id,
                    "task_id": task_id,
                    "title": str(_get(task, "name") or task_id),
                    "platform": adapter_id,
                    "platform_aliases": aliases,
                    "domains": _unique(domains),
                    "object_types": _unique(profile.get("supported_entities") or []),
                    "actions": actions,
                    "input_schema": _input_schema_from_task(task),
                    "output_schema": {"outputs": list(profile.get("outputs") or [])},
                    "browser_required": bool(
                        browser_requirements.get("browser_workspace")
                        or browser_requirements.get("entry_url")
                        or "logged_in_browser_session" in (profile.get("preconditions") or [])
                    ),
                    "risk_profile": _script_risk_profile(task, profile),
                    "prerequisites": prerequisites,
                    "evidence_examples": _unique(
                        [profile.get("purpose_summary"), *(profile.get("examples") or [])]
                    ),
                    "profile_hash": "",
                    "node_hash": "",
                    "execution_fingerprint": "",
                    "available": available,
                    "availability_reason": "" if available else "adapter_disabled",
                    "reliability_score": 0.5,
                    "updated_at": "",
                }
                nodes.append(self._validated_node(
                    node,
                    profile_hash=script_profile_hash(profile),
                    execution_fingerprint=snapshot.fingerprint or task_execution_fingerprint(adapter, task),
                ))
        return nodes

    def _build_platform_tool_nodes(self) -> list[dict]:
        nodes: list[dict] = []
        for raw_spec in self._tool_rows():
            if isinstance(raw_spec, str):
                canonical_id = raw_spec
            else:
                canonical_id = str(_get(raw_spec, "canonical_id") or "").strip()
            if not canonical_id:
                continue
            schema_version = int(_get(raw_spec, "schema_version", 1) or 1)
            domain = canonical_id.split(".", 1)[0]
            public_domain = "browser" if domain == "chrome" else "schedule" if domain in {"schedules", "heartbeat"} else domain
            prerequisites: list[str] = []
            if domain in {"browser", "chrome"}:
                prerequisites.append("active_browser_binding")
            if canonical_id == "scripts.run":
                prerequisites.extend(["installed_adapter", "active_browser_binding"])
            if domain == "author":
                prerequisites.append("development_zone")
            node = {
                "capability_id": f"tool:{canonical_id}",
                "source": _TOOL_SOURCE.get(domain, "platform_tool"),
                "adapter_id": "",
                "task_id": "",
                "title": canonical_id,
                "platform": public_domain,
                "platform_aliases": [public_domain],
                "domains": [public_domain],
                "object_types": _TOOL_OBJECT_TYPES.get(domain, ["platform_state"]),
                "actions": _tool_actions(canonical_id),
                "input_schema": _tool_input_schema(canonical_id, raw_spec),
                "output_schema": {"type": "object", "public_summary_only": True},
                "browser_required": domain in {"browser", "chrome"} or canonical_id in {"scripts.run", "scripts.control"},
                "risk_profile": _tool_risk_profile(canonical_id),
                "prerequisites": _unique(prerequisites),
                "evidence_examples": [f"Gateway tool {canonical_id}"],
                "profile_hash": "",
                "node_hash": "",
                "execution_fingerprint": "",
                "available": True,
                "availability_reason": "",
                "reliability_score": 1.0,
                "updated_at": "",
            }
            nodes.append(self._validated_node(
                node,
                revision_material=f"tool-schema-v{schema_version}",
            ))
        return nodes
