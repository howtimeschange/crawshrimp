"""Agent tool harness: rich schemas + orchestration teaching for Pi Worker.

Tools stay a thin Crawshrimp Gateway surface (≤15). Script discovery is via
scripts.search over the full adapter catalog — no per-script tool registration.
"""

from __future__ import annotations

from core.agent.tool_registry import ToolSpec, build_tool_specs, wire_name_for

# JSON Schema objects (OpenAI tools parameters). Keep additionalProperties false
# so models do not invent free-form shell args.
_TOOL_HARNESS: dict[str, dict] = {
    "scripts.search": {
        "description": (
            "Search ALL installed Crawshrimp adapter scripts/tasks by natural language. "
            "ALWAYS call this first when the user asks to export, scrape, crawl, 抓取, 导出, "
            "or run marketplace/ops automation (Temu, 森马云盘, 天猫, 拼多多, etc.). "
            "Empty query lists the full catalog."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keywords in Chinese or English, e.g. 'Temu 商品数据 近7日' or '森马 云盘 图片下载'",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "scripts.inspect": {
        "description": (
            "Inspect one script from a prior scripts.search result. Returns capability_ref, "
            "params schema, and risk. You MUST inspect before scripts.run."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "search_token": {"type": "string", "description": "search_token from scripts.search"},
                "adapter_id": {"type": "string", "description": "Adapter id e.g. temu"},
                "task_id": {"type": "string", "description": "Task id e.g. goods_data"},
            },
            "required": ["search_token", "adapter_id", "task_id"],
            "additionalProperties": False,
        },
    },
    "scripts.run": {
        "description": (
            "Run a script via the existing Crawshrimp task engine. Requires capability_ref from "
            "scripts.inspect and params matching the schema. May pause for human approval. "
            "This is the ONLY way to start business scripts — never invent shell/file tools."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "capability_ref": {"type": "string", "description": "Opaque ref from scripts.inspect"},
                "params": {
                    "type": "object",
                    "description": "Task parameters (e.g. time_range: 近7日, mode: new)",
                    "additionalProperties": True,
                },
            },
            "required": ["capability_ref", "params"],
            "additionalProperties": False,
        },
    },
    "scripts.get_run": {
        "description": "Get status/logs for a prior scripts.run using run_ref.",
        "parameters": {
            "type": "object",
            "properties": {
                "run_ref": {"type": "string", "description": "run_ref from scripts.run"},
            },
            "required": ["run_ref"],
            "additionalProperties": False,
        },
    },
    "scripts.control": {
        "description": "Pause, resume, or stop a running script.",
        "parameters": {
            "type": "object",
            "properties": {
                "run_ref": {"type": "string"},
                "action": {"type": "string", "enum": ["pause", "resume", "stop"]},
            },
            "required": ["run_ref", "action"],
            "additionalProperties": False,
        },
    },
    "chrome.health": {
        "description": "Check whether the desktop managed Chrome (CDP) is connected.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    "chrome.ensure_open": {
        "description": (
            "Ensure the built-in managed Chrome workspace is ready and ask the UI to expand the "
            "browser preview panel. Call this when the user says 打开浏览器 / 打开页面 / 看一下页面. "
            "NEVER suggest shell commands like open, xdg-open, or start."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Optional target URL hint for the user/session (does not force navigation alone)",
                }
            },
            "additionalProperties": False,
        },
    },
    "chrome.list_tabs": {
        "description": "List open pages in the managed Chrome (no private CDP ids).",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    "data.list_outputs": {
        "description": "List recent task output artifacts available for analysis.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "additionalProperties": False,
        },
    },
    "data.preview_table": {
        "description": "Preview rows from a prior export (may require approval for business detail).",
        "parameters": {
            "type": "object",
            "properties": {
                "output_ref": {"type": "string"},
                "max_rows": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "required": ["output_ref"],
            "additionalProperties": False,
        },
    },
    "data.summarize_output": {
        "description": "Summarize fields/row counts of an export (egress policy applies).",
        "parameters": {
            "type": "object",
            "properties": {"output_ref": {"type": "string"}},
            "required": ["output_ref"],
            "additionalProperties": False,
        },
    },
    "browser.observe": {
        "description": (
            "Read-only page observation on a bound browser tab when no existing script fits. "
            "Use after scripts.search finds nothing suitable."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "browser_binding_id": {"type": "string"},
                "run_uid": {"type": "string"},
                "current_tab_id": {"type": "string"},
            },
            "additionalProperties": False,
        },
    },
    "knowledge.search": {
        "description": "Search local knowledge / notes about adapters and sites.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "adapter_id": {"type": "string"},
                "task_id": {"type": "string"},
                "url": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "author.draft_adapter": {
        "description": "Draft a new adapter under the session sandbox (development zone only).",
        "parameters": {
            "type": "object",
            "properties": {
                "files": {
                    "type": "object",
                    "description": "Map of relative path → file content",
                    "additionalProperties": {"type": "string"},
                }
            },
            "required": ["files"],
            "additionalProperties": False,
        },
    },
    "author.validate_adapter": {
        "description": "Static-validate a drafted adapter artifact (no execute).",
        "parameters": {
            "type": "object",
            "properties": {"artifact_ref": {"type": "string"}},
            "required": ["artifact_ref"],
            "additionalProperties": False,
        },
    },
    "author.install_adapter": {
        "description": "Install a validated adapter via copy+hash after human allow_once approval.",
        "parameters": {
            "type": "object",
            "properties": {
                "artifact_ref": {"type": "string"},
                "install_mode": {"type": "string", "enum": ["copy"], "default": "copy"},
            },
            "required": ["artifact_ref"],
            "additionalProperties": False,
        },
    },
}


def harness_for_tool(canonical_id: str) -> dict:
    meta = _TOOL_HARNESS.get(canonical_id) or {}
    return {
        "description": str(meta.get("description") or canonical_id),
        "parameters": meta.get("parameters")
        or {"type": "object", "properties": {}, "additionalProperties": False},
    }


def public_tool_definitions(mode: str, development_zone: bool = False) -> list[dict]:
    """Pi-compatible tool list: name + description + JSON Schema parameters."""
    tools: list[dict] = []
    for tool in build_tool_specs(mode, development_zone=development_zone)[:15]:
        meta = harness_for_tool(tool.canonical_id)
        tools.append(
            {
                "name": tool.wire_name,
                "description": meta["description"],
                "parameters": meta["parameters"],
                "canonical_id": tool.canonical_id,
                "schema_version": tool.schema_version,
            }
        )
    return tools


def build_script_catalog_skill(max_adapters: int = 40, max_tasks_per_adapter: int = 12) -> str:
    """Teach the model how to discover any norm-compliant adapter without per-script tools."""
    try:
        from core.agent.capabilities.scripts import list_catalog_task_keys
    except Exception:
        return ""
    rows = list_catalog_task_keys()
    if not rows:
        return "当前脚本目录为空。请提示用户安装 Adapter。"
    by_adapter: dict[str, list[dict]] = {}
    for row in rows:
        by_adapter.setdefault(row["adapter_id"], []).append(row)
    lines = [
        "## 抓虾脚本目录（运行时发现，无需为每个脚本单独注册 tool）",
        f"共 {len(by_adapter)} 个 adapter、{len(rows)} 个 task。",
        "调用约定（必须遵守）：",
        "1. scripts_search(query) — 用自然语言检索；",
        "2. scripts_inspect(search_token, adapter_id, task_id) — 取 capability_ref 与 params；",
        "3. scripts_run(capability_ref, params) — 唯一执行入口，可能触发审批；",
        "4. scripts_get_run(run_ref) — 查询进度。",
        "禁止：假装会用 shell/读写文件；禁止在未 search/inspect 时直接 run。",
        "目录摘要：",
    ]
    for adapter_id in sorted(by_adapter.keys())[: max(1, int(max_adapters))]:
        tasks = by_adapter[adapter_id]
        name = tasks[0].get("adapter_name") or adapter_id
        task_bits = []
        for task in tasks[: max(1, int(max_tasks_per_adapter))]:
            task_bits.append(f"{task['task_id']}（{task.get('task_name') or task['task_id']}）")
        extra = "" if len(tasks) <= max_tasks_per_adapter else f" …+{len(tasks) - max_tasks_per_adapter}"
        lines.append(f"- {adapter_id} / {name}: " + "；".join(task_bits) + extra)
    if len(by_adapter) > max_adapters:
        lines.append(f"… 另有 {len(by_adapter) - max_adapters} 个 adapter，请用 scripts_search 查询。")
    return "\n".join(lines)


def orchestration_system_prompt(mode: str, *, include_catalog: bool = True) -> str:
    from core.agent.policy import normalize_approval_preference

    preference = normalize_approval_preference(mode)
    preference_hint = {
        "auto": "审批偏好：自动（按任务 risk/egress）。",
        "ask": "审批偏好：需确认（更严）。",
        "manual": "审批偏好：手动（几乎所有副作用需确认；无 allow_session）。",
    }.get(preference, "审批偏好：自动。")
    parts = [
        "你是抓虾桌面「智能体」编排器，不是通用编程助手。",
        preference_hint,
        "用户 UI 的 auto/ask/manual 只调整审批松紧，不改变你的工具集。",
        "编排顺序：",
        "1) 运营/导出/抓取类需求 → 立刻 scripts_search，再 inspect + run；",
        "2) 现有脚本不够 → browser_observe / knowledge_search；",
        "3) 只有开发区才考虑 author_* 写新 Adapter。",
        "绝对不要：建议用户手写 shell、输出 open/xdg-open/start 命令、或声称会用通用爬虫而不调用 tools。",
        "打开浏览器 / 看页面 → 先 chrome_ensure_open，再 chrome_list_tabs / browser_observe。",
        "若用户问「你会不会用脚本」，回答你会通过 scripts_search 调用项目内 Adapter，然后立即 search。",
        "成功标准：scripts_run 或 chrome/browser tools 返回可核对结果，而不是空口承诺。",
    ]
    if include_catalog:
        catalog = build_script_catalog_skill()
        if catalog:
            parts.append(catalog)
    return "\n".join(parts)
