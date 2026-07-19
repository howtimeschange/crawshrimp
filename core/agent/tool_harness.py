"""Agent tool harness: rich schemas + orchestration teaching for Pi Worker.

Tools stay a thin Crawshrimp Gateway surface. Script discovery is via
scripts.search over the full adapter catalog — no per-script tool registration.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from core.agent.tool_registry import ToolSpec, build_tool_specs, wire_name_for


logger = logging.getLogger(__name__)

PRODUCT_SKILL_NAMES = (
    "general-agent-skill",
    "crawshrimp-probe-skill",
    "web-automation-skill",
    "crawshrimp-adapter-skill",
)

# JSON Schema objects (OpenAI tools parameters). Keep additionalProperties false
# so models do not invent free-form shell args.
_TOOL_HARNESS: dict[str, dict] = {
    "scripts.search": {
        "description": (
            "Search ALL installed Crawshrimp adapter scripts/tasks by natural language. "
            "ALWAYS call this first when the user asks to export, scrape, crawl, 抓取, 导出, "
            "or run marketplace/ops automation (Temu, 森马云盘, 天猫, 拼多多, etc.). "
            "Returns top hits only (result_count + top_hits); full catalog is not dumped. "
            "AFTER search: (1) if user only wants discovery → write top hits in chat; "
            "(2) if user wants to run/export → immediately scripts_inspect then scripts_run. "
            "Never stop after search with no text and no follow-up tool."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keywords in Chinese or English, e.g. 'Temu 商品数据 近7日' or '森马 云盘 图片下载'",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 12,
                    "default": 10,
                    "description": "Max hits to return in results/top_hits (1-12). result_count is always total matches.",
                },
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
            "Run a script via the existing Crawshrimp task engine (inject into managed Chrome). "
            "Requires capability_ref from scripts.inspect and params matching the schema. "
            "If params need data tables/config the user has not confirmed, first ask in chat and "
            "wait for confirmation before calling run. May pause for human approval. "
            "On success expands the built-in browser preview and attaches result files to chat. "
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
        "description": (
            "List recent script result files (output_ref) for analysis. Call this when the user "
            "asks to 分析/汇总/对比 exports, or after scripts_run if you need an output_ref."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "additionalProperties": False,
        },
    },
    "data.preview_table": {
        "description": (
            "Preview rows from a result file (output_ref). Use as analysis context, then write "
            "findings in chat as 文案 or structured 分析报告 per user request. May require egress approval."
        ),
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
        "description": (
            "Summarize fields/row counts of an export (egress policy applies). Good first step "
            "before a full narrative analysis report in chat."
        ),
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
            "Enter 探查模式: call chrome_ensure_open first, observe, then either one-shot guide "
            "the user or draft an adapter with author_* tools for solidification."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "browser_binding_id": {"type": "string"},
                "run_uid": {"type": "string"},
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
        "description": (
            "Draft a new adapter under the session sandbox (development zone only). "
            "files MUST include root manifest.yaml and at least one scripts/<task>.js referenced by the manifest. "
            "Top-level README.md and documentation-only placeholders are rejected. The manifest needs a unique "
            "lowercase adapter id, name, version, entry_url, and at least one manual task with id/name/script/trigger."
        ),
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
    "workspace.read_file": {
        "description": "Read a UTF-8 text file from the trusted workspace through Gateway path policy.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Workspace-relative file path."},
                "max_bytes": {"type": "integer", "minimum": 1, "maximum": 262144, "default": 65536},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    "workspace.list_dir": {
        "description": "List files/directories under the trusted workspace through Gateway path policy.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "default": ".", "description": "Workspace-relative directory path."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
            },
            "additionalProperties": False,
        },
    },
    "workspace.grep": {
        "description": "Search text in workspace files using a bounded Gateway grep.",
        "parameters": {
            "type": "object",
            "properties": {
                "pattern": {"type": "string", "description": "Regular expression pattern."},
                "path": {"type": "string", "default": ".", "description": "Workspace-relative file or directory."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 100},
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
    "workspace.apply_patch": {
        "description": "Apply explicit old/new replacements to trusted workspace files with checkpoint recording.",
        "parameters": {
            "type": "object",
            "properties": {
                "edits": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string"},
                            "old": {"type": "string"},
                            "new": {"type": "string"},
                        },
                        "required": ["path", "old", "new"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["edits"],
            "additionalProperties": False,
        },
    },
    "workspace.write_file": {
        "description": "Create or overwrite a trusted workspace text file after Gateway permission checks.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "overwrite": {"type": "boolean", "default": False},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
    "workspace.rollback": {
        "description": "Restore unchanged files from an owned workspace checkpoint after permission checks.",
        "parameters": {
            "type": "object",
            "properties": {"checkpoint_id": {"type": "string"}},
            "required": ["checkpoint_id"],
            "additionalProperties": False,
        },
    },
    "workspace.diff": {
        "description": "Return the latest recorded workspace checkpoint/diff summary for the session.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    "shell.exec": {
        "description": "Run a foreground diagnostic/test command through Gateway shell policy and audit.",
        "parameters": {
            "type": "object",
            "properties": {
                "cmd": {"type": "string", "description": "Command to execute."},
                "cwd": {"type": "string", "default": ".", "description": "Workspace-relative working directory."},
                "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 600, "default": 120},
                "output_limit": {"type": "integer", "minimum": 1, "maximum": 200000, "default": 20000},
                "env": {"type": "object", "additionalProperties": {"type": "string"}},
                "background": {"type": "boolean", "default": False, "description": "Run long commands in background and poll with shell.task_output."},
            },
            "required": ["cmd"],
            "additionalProperties": False,
        },
    },
    "shell.kill": {
        "description": "Kill a running background shell task started by shell.exec(background=true).",
        "parameters": {
            "type": "object",
            "properties": {"shell_task_id": {"type": "string"}},
            "required": ["shell_task_id"],
            "additionalProperties": False,
        },
    },
    "shell.task_output": {
        "description": "Poll persisted output and status for a foreground or background shell task.",
        "parameters": {
            "type": "object",
            "properties": {
                "shell_task_id": {"type": "string"},
                "output_limit": {"type": "integer", "minimum": 1, "maximum": 200000, "default": 20000},
            },
            "required": ["shell_task_id"],
            "additionalProperties": False,
        },
    },
    "memory.remember": {
        "description": "Persist a safe public operational memory for this agent session after policy validation.",
        "parameters": {
            "type": "object",
            "properties": {
                "content": {"type": "string"},
                "kind": {"type": "string", "enum": ["preference", "field_knowledge", "workflow", "page_pattern", "failure_pattern"], "default": "workflow"},
                "memory_type": {"type": "string", "enum": ["preference", "field_knowledge", "workflow", "page_pattern", "failure_pattern"], "default": "workflow"},
                "scope": {"type": "string", "enum": ["user", "platform", "adapter", "task", "page", "field", "workflow"], "default": "workflow"},
                "source_ref": {"type": "string", "default": ""},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1, "default": 0.8},
                "expires_at": {"type": "string", "default": ""},
            },
            "required": ["content"],
            "additionalProperties": False,
        },
    },
    "memory.search": {
        "description": "Search durable operational memories relevant to the current user goal.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
                "kind": {"type": "string", "enum": ["", "preference", "field_knowledge", "workflow", "page_pattern", "failure_pattern"], "default": ""},
                "memory_type": {"type": "string", "enum": ["", "preference", "field_knowledge", "workflow", "page_pattern", "failure_pattern"], "default": ""},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "memory.forget": {
        "description": "Soft-delete one operational memory by memory_id.",
        "parameters": {
            "type": "object",
            "properties": {"memory_id": {"type": "string"}},
            "required": ["memory_id"],
            "additionalProperties": False,
        },
    },
    "schedules.list": {
        "description": "List persisted Crawshrimp task schedules through the existing Task Center data store.",
        "parameters": {
            "type": "object",
            "properties": {
                "adapter_id": {"type": "string", "default": ""},
                "task_id": {"type": "string", "default": ""},
                "enabled": {"type": "boolean"},
                "keyword": {"type": "string", "default": ""},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
            "additionalProperties": False,
        },
    },
    "schedules.create": {
        "description": "Low-level manual Task Center schedule creation for a verified adapter/task. Schedule goals must use preview and confirm. Requires permission.",
        "parameters": {
            "type": "object",
            "properties": {
                "adapter_id": {"type": "string"},
                "task_id": {"type": "string"},
                "title": {"type": "string"},
                "frequency": {"type": "string", "enum": ["daily", "weekly"]},
                "time_of_day": {"type": "string", "description": "HH:MM in UTC+8 product time."},
                "weekday": {"type": "integer", "minimum": 1, "maximum": 7},
                "params": {"type": "object", "additionalProperties": True},
                "notify_channel": {"type": "string", "default": "none"},
            },
            "required": ["adapter_id", "task_id", "title", "frequency", "time_of_day"],
            "additionalProperties": False,
        },
    },
    "schedules.preview": {
        "description": "Preview a schedule goal for a stable installed adapter/task capability without mutating Task Center or registering APScheduler.",
        "parameters": {
            "type": "object",
            "properties": {
                "goal_id": {"type": "string"},
                "plan_id": {"type": "string"},
                "capability_id": {"type": "string"},
                "title": {"type": "string"},
                "frequency": {"type": "string", "enum": ["daily", "weekly"]},
                "time_of_day": {"type": "string", "description": "HH:MM in Asia/Shanghai product time."},
                "weekday": {"type": "integer", "minimum": 1, "maximum": 7},
                "params": {"type": "object", "additionalProperties": True},
                "notify_channel": {"type": "string", "default": "none"},
                "heartbeat_policy": {"type": "object", "additionalProperties": True},
            },
            "required": ["goal_id", "plan_id", "capability_id", "title", "frequency", "time_of_day"],
            "additionalProperties": False,
        },
    },
    "schedules.confirm": {
        "description": "Persist a previously approved schedule preview through Task Center and bind it to the agent goal. Requires allow-once permission.",
        "parameters": {
            "type": "object",
            "properties": {
                "preview_id": {"type": "string"},
                "approval_id": {"type": "string"},
            },
            "required": ["preview_id", "approval_id"],
            "additionalProperties": False,
        },
    },
    "schedules.patch_confirmed": {
        "description": "Patch an existing agent-created schedule from a preview. Omit approval_id to request the exact allow-once patch approval; include approval_id after approval to apply the mutation.",
        "parameters": {
            "type": "object",
            "properties": {
                "preview_id": {"type": "string"},
                "approval_id": {"type": "string"},
                "schedule_uid": {"type": "string"},
            },
            "required": ["preview_id", "schedule_uid"],
            "additionalProperties": False,
        },
    },
    "schedules.enable": {
        "description": "Enable an agent-created schedule after rebinding and capability drift checks. Requires permission.",
        "parameters": {
            "type": "object",
            "properties": {
                "schedule_uid": {"type": "string"},
                "approval_id": {"type": "string"},
            },
            "required": ["schedule_uid"],
            "additionalProperties": False,
        },
    },
    "schedules.disable": {
        "description": "Disable an agent-created schedule after rebinding and capability drift checks. Requires permission.",
        "parameters": {
            "type": "object",
            "properties": {
                "schedule_uid": {"type": "string"},
                "approval_id": {"type": "string"},
            },
            "required": ["schedule_uid"],
            "additionalProperties": False,
        },
    },
    "schedules.run_now": {
        "description": "Run one persisted schedule immediately using the backend's existing task schedule runner. Requires permission.",
        "parameters": {
            "type": "object",
            "properties": {"schedule_uid": {"type": "string"}},
            "required": ["schedule_uid"],
            "additionalProperties": False,
        },
    },
    "schedules.review": {
        "description": "Review schedule health, latest run, heartbeat age, and recommended next action.",
        "parameters": {
            "type": "object",
            "properties": {
                "schedule_uid": {"type": "string"},
                "stale_after_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 900},
            },
            "required": ["schedule_uid"],
            "additionalProperties": False,
        },
    },
    "heartbeat.check": {
        "description": "Check task run heartbeat freshness using existing task_runs.last_seen_at.",
        "parameters": {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "default": ""},
                "adapter_id": {"type": "string", "default": ""},
                "task_id": {"type": "string", "default": ""},
                "stale_after_seconds": {"type": "integer", "minimum": 1, "maximum": 86400, "default": 900},
            },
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


def public_tool_definitions(mode: str, development_zone: bool = False, trust_profile: dict | None = None) -> list[dict]:
    """Pi-compatible tool list: name + description + JSON Schema parameters."""
    tools: list[dict] = []
    for tool in build_tool_specs(mode, development_zone=development_zone, trust_profile=trust_profile):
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
        "禁止：绕过 Gateway 假装直接操作本地文件或命令；禁止在未 search/inspect 时直接 run。",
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


def build_explore_author_skill(max_chars: int = 6000) -> str:
    """Package in-repo 抓虾 probe/adapter/web-automation skills for the agent loop.

    Reads skills/*/SKILL.md from the project tree and compresses them into a
    product-facing playbook that uses Agent tools (not shell harness commands).
    """
    roots = _skill_search_roots()
    sections: list[str] = [
        "## 探查/编写模式（打包 skill）",
        "当 scripts_search 无合适命中，或用户明确要「探查 / 写脚本 / 固化 Adapter」时进入本模式。",
        "交互全程自然语言；用户审查结果后可选择：",
        "- **单次任务**：完成探查/说明后结束，不安装；",
        "- **固化为抓虾脚本**：author_draft_adapter → author_validate_adapter → author_install_adapter（需审批）。",
        "探查工具：chrome_ensure_open → chrome_list_tabs → browser_observe → knowledge_search。",
        "禁止建议 shell/open/xdg-open；禁止伪造已执行。",
    ]
    skill_names = PRODUCT_SKILL_NAMES
    budget = max(800, int(max_chars or 6000))
    used = sum(len(line) + 1 for line in sections)
    for name in skill_names:
        body = _load_skill_markdown(roots, name)
        if not body:
            continue
        excerpt = _skill_excerpt_for_agent(name, body, max_chars=max(400, (budget - used) // 3))
        if not excerpt:
            continue
        sections.append(excerpt)
        used += len(excerpt) + 1
        if used >= budget:
            break
    if used <= sum(len(line) + 1 for line in sections[:6]):
        sections.append(
            "（仓库 skills 摘要未加载到全文时仍须：先 observe/knowledge，再 draft→validate→install。）"
        )
    return "\n".join(sections)


def packaged_skill_catalog(resource_root: Path | str) -> dict[str, Path]:
    """Return only complete product skills from a packaged python-scripts root."""
    try:
        skills_root = Path(resource_root).expanduser().resolve() / "skills"
    except (OSError, RuntimeError, TypeError):
        return {}
    if not skills_root.is_dir():
        return {}
    return {
        name: skill_path
        for name in PRODUCT_SKILL_NAMES
        if (skill_path := skills_root / name / "SKILL.md").is_file()
    }


def _packaged_skill_search_roots() -> list[Path] | None:
    raw_root = str(os.environ.get("CRAWSHRIMP_PYTHON_SCRIPTS_ROOT") or "").strip()
    if not raw_root:
        return None
    try:
        resource_root = Path(raw_root).expanduser().resolve()
    except (OSError, RuntimeError):
        logger.warning("agent packaged skill root is invalid")
        return []
    catalog = packaged_skill_catalog(resource_root)
    missing = [name for name in PRODUCT_SKILL_NAMES if name not in catalog]
    if missing:
        logger.warning("agent packaged product skills missing: %s", ", ".join(missing))
    skills_root = resource_root / "skills"
    return [skills_root] if skills_root.is_dir() else []


def _skill_search_roots() -> list[Path]:
    packaged_roots = _packaged_skill_search_roots()
    if packaged_roots is not None:
        return packaged_roots
    here = Path(__file__).resolve()
    candidates = [
        here.parents[2] / "skills",  # repo_root/skills from core/agent/
        Path.cwd() / "skills",
    ]
    roots = []
    seen = set()
    for root in candidates:
        try:
            resolved = root.resolve()
        except Exception:
            continue
        if resolved in seen or not resolved.is_dir():
            continue
        seen.add(resolved)
        roots.append(resolved)
    return roots


def _load_skill_markdown(roots: list, skill_name: str) -> str:
    from pathlib import Path

    for root in roots:
        path = Path(root) / skill_name / "SKILL.md"
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8")
        except OSError:
            continue
    return ""


def _skill_excerpt_for_agent(skill_name: str, markdown: str, max_chars: int = 1800) -> str:
    """Turn a SKILL.md into agent-facing guidance without shell-first noise."""
    text = str(markdown or "")
    # Drop YAML front matter.
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            text = parts[2]
    lines_out = [f"### skill:{skill_name}"]
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        # Prefer product tools over bash harness snippets.
        if stripped.startswith("```"):
            continue
        if "./venv/" in stripped or "crawshrimp_dev_harness.py" in stripped or "crawshrimp_probe.py" in stripped:
            continue
        if stripped.startswith("#"):
            lines_out.append(stripped.lstrip("# ").strip())
        elif stripped.startswith(("-", "*", "1.", "2.", "3.", "4.", "5.", "6.", "7.", "8.", "9.")):
            lines_out.append(stripped)
        elif len(stripped) < 160:
            lines_out.append(stripped)
        if sum(len(item) + 1 for item in lines_out) >= max_chars:
            break
    body = "\n".join(lines_out)
    return body[:max_chars]


def orchestration_system_prompt(
    mode: str,
    *,
    include_catalog: bool = True,
    include_explore_skills: bool = True,
    trust_profile: dict | None = None,
) -> str:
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
        "",
        "## 硬性工具闭环（违反即失败）",
        "- 禁止：只调 scripts_search 后静默结束、无文字、无 inspect/run。",
        "- 用户说「执行/导出/抓取/跑脚本」→ search 后**必须** scripts_inspect，参数齐则 scripts_run（除非用户明确禁止 run）。",
        "- 用户说「只搜索/列出脚本/有没有脚本」→ search 后**必须**用文字列出 top 命中（adapter_id/task_id/名称）。",
        "- 每一轮若调用了 tool，结束后仍要用简短中文向用户汇报结果；不要空完成。",
        "- 脚本能力判断必须优先读取 Gateway 返回的 capability_profile：它由 manifest + 脚本文件生成，用来说明 supported_actions、supported_entities、required_inputs、outputs、preconditions、side_effects、limitations。",
        "- 不要只按脚本名称关键词选脚本；scripts_search 的 top_hits 只用于候选召回，执行前必须 scripts_inspect 读取更完整的 capability_profile。",
        "- 如果 capability_profile 只能部分满足用户目标，必须说明差距，并询问用户是否执行可完成部分或进入探查/编写。",
        "- 不要要求模型读取原始脚本文件源码；Gateway 已把安全摘要放入 capability_profile。",
        "",
        "## 三条用户体验流程（必须按判断执行）",
        "### 流程1 · 已有脚本执行",
        "1. 用户指令 → 立刻 scripts_search；命中则 **立即** scripts_inspect 读 params schema。",
        "2. 若 schema 含必填数据表/配置项且用户未提供：在聊天中列出字段请用户确认，**确认后再** scripts_run。",
        "3. scripts_run 会在**应用内置浏览器预览**中注入执行（不要建议独立 9222/手动 open Chrome）。",
        "4. 执行完成后结果文件会作为聊天附件下发；向用户说明可打开附件，并可继续流程3分析。",
        "### 流程2 · 探查/编写（无脚本能力时）",
        "1. scripts_search 无合适结果 → 进入探查：chrome_ensure_open → browser_observe / knowledge_search。",
        "2. 用自然语言汇报发现，请用户审查。",
        "3. 用户选**单次任务**则结束；选**固化脚本**则 author_draft_adapter → validate → install（审批后安装）。",
        "### 流程3 · 数据分析",
        "1. 用户点「分析此结果」会携带当前会话的 opaque output_ref；先 data_list_outputs 确认该 ref，再 data_preview_table 或 data_summarize_output。",
        "2. 只有拿到预览/摘要证据后，才能在聊天输出分析文案或结构化报告；没有表格预览时不得编造行级结论。",
        "",
        "绝对不要：建议用户手写 shell、输出 open/xdg-open/start 命令、或声称会用通用爬虫而不调用 tools。",
        "若用户问「你会不会用脚本」，回答你会通过 scripts_search 调用项目内 Adapter，然后立即 search。",
        "成功标准：tools 返回可核对结果（run_ref / result_files / observe 摘要）或明确文字命中列表，而不是空口承诺。",
    ]
    profile = trust_profile if isinstance(trust_profile, dict) else {}
    if profile.get("mode") in {"developer_workspace", "trusted_project"}:
        parts.extend([
            "",
            "## 工作区与 shell 规则",
            "- 可以使用 workspace_read_file/workspace_list_dir/workspace_grep 了解项目。",
            "- 可以使用 workspace_apply_patch/workspace_write_file 修改受信工作区文件。",
            "- 可以使用 shell_exec 执行测试或诊断命令。",
            "- 长时间命令用 shell_exec(background=true)，再用 shell_task_output 轮询；需要停止时用 shell_kill。",
            "- 可以使用 memory_search 复用运营记忆；确认值得沉淀时用 memory_remember。",
            "- 可以使用 schedules_list/schedules_create/schedules_review/heartbeat_check 管理定时抓取；创建和立即运行必须先获得权限。",
            "- 只能通过 Gateway workspace/shell tools 操作文件和命令，不要声称自己直接用了本地 shell。",
            "- 遇到 permission_request 或 denied path 时，解释原因并等待用户决定。",
        ])
    if include_catalog:
        catalog = build_script_catalog_skill()
        if catalog:
            parts.append(catalog)
    if include_explore_skills:
        explore = build_explore_author_skill()
        if explore:
            parts.append(explore)
    return "\n".join(parts)
