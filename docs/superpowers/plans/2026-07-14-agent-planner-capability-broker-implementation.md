# Agent Planner Capability Broker Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first working Plan-first agent path so Crawshrimp can understand a user goal, match existing script capability atoms, preserve pending input/approval context, execute through Gateway, and surface the real approval/browser/result flow.

**Architecture:** Keep Pi as the model/tool loop and Crawshrimp Gateway as the only authority for scripts, browser bindings, approvals, credentials, attachments, and result files. Add deterministic Planner/Broker modules around the existing Worker fallback path, enrich Gateway script search with capability atoms, and add narrow Worker-scoped approval continuation APIs so natural-language follow-ups can update or approve the current pending intent instead of starting a new search.

**Tech Stack:** JavaScript ESM Worker modules and Node test runner; Python 3 FastAPI/Gateway services and `unittest`; Vue 3 renderer state reducer tests; existing SQLite-backed AgentStore, `scripts.search -> scripts.inspect -> scripts.run`, prepared approval, and Browser Workspace events.

## Global Constraints

- `pi-agent-core + pi-ai` continue to handle model loops and Provider routing only.
- Crawshrimp Gateway remains the only authority for approval, credentials, browser binding, task execution, attachments, data analysis, audit, and side effects.
- Do not copy Pi monorepo source into Crawshrimp.
- Do not enable Pi builtin read, write, edit, bash, shell, or file tools.
- Do not let the model start scripts from raw `adapter_id/task_id`; script execution still requires Gateway-issued opaque `search_token` and `capability_ref`.
- If a session has `awaiting_input` or `awaiting_approval`, the next natural-language message must route through pending continuation before new search.
- Browser execution must use the built-in Browser Workspace binding path, not an independent user CDP browser.
- Result files must be surfaced through Gateway attachments/data tools, not arbitrary local paths.
- L2 real Electron/Chrome smoke remains opt-in and must be run only after safe account, allowlist, active session, binding, and Electron window identity are confirmed.

---

## File Structure

Create:

- `app/agent-worker/src/intentPlanner.mjs`  
  Pure deterministic planner helpers for current first-stage intents. Exports `collectUserText`, `parseTaskIntent`, `parseContinuationDecision`, and `mergeIntentParams`.

- `app/agent-worker/src/intentPlanner.test.mjs`  
  Node tests for Semir, Temu, missing-action, pending-input, and pending-approval parsing.

- `app/agent-worker/src/capabilityBroker.mjs`  
  Pure capability-fit helpers that score `TaskIntent` against Gateway-provided `capability_atom` fields on script search hits.

- `app/agent-worker/src/capabilityBroker.test.mjs`  
  Node tests proving Broker picks Semir over higher keyword-score irrelevant hits and returns `partially_satisfies` or `no_match` when required atoms are absent.

- `core/agent/capabilities/capability_atoms.py`  
  Gateway-side atom extraction for installed adapter tasks.

- `tests/test_agent_capability_atoms.py`  
  Python tests for Semir/Temu atom extraction and full-catalog minimum atom coverage.

Modify:

- `core/agent/capabilities/scripts.py`  
  Attach `capability_atom` to `top_hits` and visible `results` from `scripts.search`.

- `core/agent/service.py`  
  Add pending-intent summary to `worker_bootstrap`; add Worker-scoped `update_pending_approval_params` and `decide_approval` wrappers.

- `core/api_server.py`  
  Add Worker token protected routes for current-turn approval params and approval decisions.

- `tests/test_agent_api.py`  
  Cover worker bootstrap pending intent summary and Worker-scoped approval route authorization.

- `app/agent-worker/src/gatewayClient.mjs`  
  Add `updateApprovalParamsForTurn` and `decideApprovalForTurn`.

- `app/agent-worker/src/runtimeAdapter.mjs`  
  Use Planner/Broker before auto-chain fallback; route pending continuations before model stream; emit `intent_plan` and `capability_match` events.

- `app/agent-worker/src/runtimeAdapter.test.mjs`  
  Add regression tests for Semir plan-first selection and pending continuation.

- `app/src/renderer/utils/agentWorkbenchState.js`  
  Humanize and store `intent_plan` and `capability_match` steps.

- `app/src/renderer/utils/agentWorkbenchState.test.js`  
  Verify the new steps render as task progress before script search/approval.

- `scripts/agent-l2-experience-smoke.py`  
  Add an opt-in Semir Plan-first scenario flag that asserts `intent_plan`, `capability_match`, real `approval_required`, Browser Workspace binding, and result file events.

---

### Task 1: Deterministic Task Planner

**Files:**
- Create: `app/agent-worker/src/intentPlanner.mjs`
- Create: `app/agent-worker/src/intentPlanner.test.mjs`

**Interfaces:**
- Produces: `collectUserText(messages: Array|String): string`
- Produces: `parseTaskIntent(messages: Array|String, options?: { pendingIntent?: object }): TaskIntent`
- Produces: `parseContinuationDecision(text: string, pendingIntent: object): { action: string, decision?: string, params?: object, reason: string }`
- Produces: `mergeIntentParams(intent: object, params: object): object`
- Consumes: no project runtime state; this task is pure and can be tested without Gateway.

- [ ] **Step 1: Write the failing planner tests**

Create `app/agent-worker/src/intentPlanner.test.mjs` with:

```js
import test from 'node:test'
import assert from 'node:assert/strict'

import {
  collectUserText,
  parseContinuationDecision,
  parseTaskIntent,
} from './intentPlanner.mjs'

test('parseTaskIntent extracts Semir cloud-drive download intent', () => {
  const intent = parseTaskIntent([
    { role: 'user', content: '帮我在森马云盘找款号 208326102205，下载这个款的模拍原图和平拍原图两个文件夹' },
  ])

  assert.equal(intent.goal, '下载森马云盘中指定款号的图片文件夹')
  assert.deepEqual(intent.platforms, ['semir-cloud-drive'])
  assert.deepEqual(intent.actions, ['search', 'download'])
  assert.deepEqual(intent.inputs.item_codes, ['208326102205'])
  assert.deepEqual(intent.inputs.folder_targets, ['模拍原图', '平拍原图'])
  assert.deepEqual(intent.missing_inputs, ['cloud_path'])
  assert.equal(intent.risk.side_effect, 'read_download')
  assert.equal(intent.requires_clarification, false)
})

test('parseTaskIntent asks for action when user only sends an item code', () => {
  const intent = parseTaskIntent([{ role: 'user', content: '208326102205 这个款号' }])

  assert.equal(intent.requires_clarification, true)
  assert.deepEqual(intent.platforms, [])
  assert.deepEqual(intent.actions, [])
  assert.deepEqual(intent.entities[0], { type: 'item_code', values: ['208326102205'], confidence: 0.9 })
  assert.deepEqual(intent.missing_inputs, ['action'])
})

test('parseTaskIntent extracts Temu goods export intent', () => {
  const intent = parseTaskIntent('导出 Temu 近7天商品数据，mode=current')

  assert.deepEqual(intent.platforms, ['temu'])
  assert.deepEqual(intent.actions, ['export'])
  assert.equal(intent.inputs.time_range, '近7日')
  assert.equal(intent.inputs.mode, 'current')
  assert.equal(intent.outputs[0].type, 'spreadsheet')
})

test('parseContinuationDecision turns pending input text into params', () => {
  const decision = parseContinuationDecision('款号是 208326102205', {
    state: 'awaiting_input',
    missing_inputs: ['item_codes'],
  })

  assert.equal(decision.action, 'update_params')
  assert.deepEqual(decision.params, { item_codes: '208326102205' })
})

test('parseContinuationDecision turns continue text into approval', () => {
  const decision = parseContinuationDecision('继续执行', {
    state: 'awaiting_approval',
    approval_id: 'ap-1',
  })

  assert.equal(decision.action, 'decide_approval')
  assert.equal(decision.decision, 'allow_once')
})

test('collectUserText accepts mixed message content blocks', () => {
  const text = collectUserText([
    { role: 'system', content: 'ignored' },
    { role: 'user', content: [{ text: '下载' }, { text: '森马云盘' }] },
  ])

  assert.equal(text, '下载\n森马云盘')
})
```

- [ ] **Step 2: Run the tests and confirm the missing module failure**

Run:

```bash
node --test app/agent-worker/src/intentPlanner.test.mjs
```

Expected:

```text
not ok
Error [ERR_MODULE_NOT_FOUND]: Cannot find module
```

- [ ] **Step 3: Add the planner implementation**

Create `app/agent-worker/src/intentPlanner.mjs` with:

```js
const ITEM_CODE_RE = /\b[A-Za-z0-9][A-Za-z0-9-]{4,}\b/g

function asTextPart(part) {
  if (typeof part === 'string') return part
  if (part && typeof part === 'object') return String(part.text || '')
  return ''
}

export function collectUserText(messages) {
  if (typeof messages === 'string') return messages
  return (Array.isArray(messages) ? messages : [])
    .filter(message => String(message?.role || '').toLowerCase() === 'user')
    .map((message) => {
      if (typeof message.content === 'string') return message.content
      if (Array.isArray(message.content)) return message.content.map(asTextPart).filter(Boolean).join('\n')
      return String(message.content || '')
    })
    .filter(Boolean)
    .join('\n')
}

function unique(values) {
  return [...new Set(values.map(value => String(value || '').trim()).filter(Boolean))]
}

function includesAny(text, patterns) {
  return patterns.some(pattern => pattern.test(text))
}

function extractItemCodes(text) {
  const codes = []
  const explicit = /(?:款号|款色(?:编码)?|货号|style\s*code|item\s*codes?)\s*[：:=是为]?\s*((?:[A-Za-z0-9][A-Za-z0-9-]{4,})(?:[\s,，、;；\n]+[A-Za-z0-9][A-Za-z0-9-]{4,}){0,30})/gi
  let match
  while ((match = explicit.exec(text))) {
    for (const token of String(match[1] || '').split(/[\s,，、;；\n]+/)) {
      if (/^[A-Za-z0-9][A-Za-z0-9-]{4,}$/.test(token)) codes.push(token)
    }
  }
  if (!codes.length) {
    for (const token of text.match(ITEM_CODE_RE) || []) {
      if (!/^(mode|new|current|http|https)$/i.test(token)) codes.push(token)
    }
  }
  return unique(codes)
}

function extractFolderTargets(text) {
  const targets = []
  if (/模拍原图|模特图|模拍/.test(text)) targets.push('模拍原图')
  if (/平拍原图|静物图|平拍/.test(text)) targets.push('平拍原图')
  return unique(targets)
}

function extractParams(text) {
  const params = {}
  const pairRe = /([a-zA-Z_][\w]*)\s*[=：:]\s*([^\s,，、;；。．.!！?？]+)/g
  let match
  while ((match = pairRe.exec(text))) params[match[1]] = match[2]
  if (/近\s*7\s*日|近7天/.test(text)) params.time_range = '近7日'
  if (/近\s*30\s*日|近30天/.test(text)) params.time_range = '近30日'
  if (/(mode\s*=\s*current|当前页面|已登录)/i.test(text)) params.mode = 'current'
  if (/(mode\s*=\s*new|全新页面)/i.test(text)) params.mode = 'new'
  return params
}

function classifyPlatform(text) {
  if (/(森马云盘|semir|fmp\.semirapp|云盘)/i.test(text)) return ['semir-cloud-drive']
  if (/(temu|特穆|商品数据|商品流量)/i.test(text)) return ['temu']
  return []
}

function classifyActions(text) {
  const actions = []
  if (/(搜索|检索|查找|找款号|找款|查询|search)/i.test(text)) actions.push('search')
  if (/(下载|打包|保存|download)/i.test(text)) actions.push('download')
  if (/(导出|export|报表|excel|xlsx)/i.test(text)) actions.push('export')
  if (/(分析|汇总|报告|诊断)/i.test(text)) actions.push('analyze')
  return unique(actions)
}

function buildGoal(platforms, actions) {
  if (platforms.includes('semir-cloud-drive') && actions.includes('download')) return '下载森马云盘中指定款号的图片文件夹'
  if (platforms.includes('temu') && actions.includes('export')) return '导出 Temu 商品数据'
  if (actions.includes('analyze')) return '分析脚本结果文件'
  return actions.length ? '执行用户描述的运营自动化任务' : '澄清款号的目标操作'
}

export function parseTaskIntent(messages, options = {}) {
  const text = collectUserText(messages)
  const platforms = classifyPlatform(text)
  const actions = classifyActions(text)
  const itemCodes = extractItemCodes(text)
  const folderTargets = extractFolderTargets(text)
  const inputs = extractParams(text)
  if (itemCodes.length) inputs.item_codes = itemCodes
  if (folderTargets.length) inputs.folder_targets = folderTargets

  const missing = []
  if (itemCodes.length && !actions.length) missing.push('action')
  if (platforms.includes('semir-cloud-drive') && actions.includes('download') && !inputs.cloud_path) missing.push('cloud_path')
  if (platforms.includes('semir-cloud-drive') && actions.includes('download') && !itemCodes.length) missing.push('item_codes')

  const outputs = actions.includes('download')
    ? [{ type: 'file_folder', delivery: 'chat_attachment' }]
    : actions.includes('export')
      ? [{ type: 'spreadsheet', delivery: 'chat_attachment' }]
      : actions.includes('analyze')
        ? [{ type: 'report', delivery: 'message' }]
        : []

  const entities = []
  if (itemCodes.length) entities.push({ type: 'item_code', values: itemCodes, confidence: 0.9 })
  if (folderTargets.length) entities.push({ type: 'folder_name', values: folderTargets, confidence: 0.8 })

  return {
    goal: buildGoal(platforms, actions),
    continuation: Boolean(options.pendingIntent && itemCodes.length),
    platforms,
    actions,
    entities,
    inputs,
    outputs,
    constraints: platforms.includes('semir-cloud-drive') ? ['使用当前已登录的森马云盘会话'] : [],
    missing_inputs: missing,
    risk: {
      side_effect: actions.includes('download') ? 'read_download' : actions.includes('export') ? 'read_download' : 'read_only',
      egress: actions.some(action => ['download', 'export'].includes(action)) ? 'local_file' : 'none',
    },
    requires_clarification: missing.includes('action') || (!platforms.length && !actions.length),
    source_text: text,
  }
}

export function parseContinuationDecision(text, pendingIntent = {}) {
  const source = String(text || '')
  const state = String(pendingIntent?.state || '')
  if (!state) return { action: 'new_intent', reason: 'no pending intent' }
  if (/(取消|拒绝|不要了|停止)/.test(source)) return { action: 'decide_approval', decision: 'reject', reason: 'user rejected pending intent' }
  if (state === 'awaiting_approval' && /(继续|确认|执行|开始|可以)/.test(source)) {
    return { action: 'decide_approval', decision: 'allow_once', reason: 'user allowed pending intent' }
  }
  if (state === 'awaiting_approval' && /(本会话|一直允许|都允许)/.test(source)) {
    return { action: 'decide_approval', decision: 'allow_session', reason: 'user allowed this session' }
  }
  if (state === 'awaiting_input') {
    const params = extractParams(source)
    const itemCodes = extractItemCodes(source)
    if (itemCodes.length) params.item_codes = itemCodes.join('\n')
    if (Object.keys(params).length) return { action: 'update_params', params, reason: 'user supplied pending params' }
    if (/(默认|当前登录|当前页面)/.test(source)) return { action: 'update_params', params, reason: 'user accepted defaults' }
  }
  return { action: 'new_intent', reason: 'message changes or clarifies a different goal' }
}

export function mergeIntentParams(intent, params = {}) {
  return {
    ...(intent || {}),
    inputs: {
      ...((intent || {}).inputs || {}),
      ...(params || {}),
    },
  }
}
```

- [ ] **Step 4: Run the planner tests and verify pass**

Run:

```bash
node --test app/agent-worker/src/intentPlanner.test.mjs
```

Expected:

```text
ok
```

- [ ] **Step 5: Commit Task 1**

Run:

```bash
git add app/agent-worker/src/intentPlanner.mjs app/agent-worker/src/intentPlanner.test.mjs
git commit -m "feat(agent): add deterministic task intent planner"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] feat(agent): add deterministic task intent planner
```

---

### Task 2: Gateway Capability Atoms

**Files:**
- Create: `core/agent/capabilities/capability_atoms.py`
- Create: `tests/test_agent_capability_atoms.py`
- Modify: `core/agent/capabilities/scripts.py`

**Interfaces:**
- Produces: `task_to_capability_atom(adapter: object, task: object) -> dict`
- Produces: `catalog_capability_atoms(adapters: list | None = None) -> list[dict]`
- Consumes: existing adapter manifest objects from `adapter_loader.scan_all()`
- Produces for Task 3: `capability_atom` field on each `scripts.search` visible hit.

- [ ] **Step 1: Write failing capability atom tests**

Create `tests/test_agent_capability_atoms.py` with:

```python
import unittest

from core import adapter_loader
from core.agent.capabilities.capability_atoms import catalog_capability_atoms, task_to_capability_atom


def find_task(adapter_id: str, task_id: str):
    for adapter in adapter_loader.scan_all() or []:
        if str(adapter.get("id") or "") != adapter_id:
            continue
        for task in adapter.get("tasks") or []:
            if str(task.get("id") or "") == task_id:
                return adapter, task
    raise AssertionError(f"missing task {adapter_id}/{task_id}")


class CapabilityAtomTests(unittest.TestCase):
    def test_semir_download_atom_has_platform_actions_objects_and_inputs(self):
        adapter, task = find_task("semir-cloud-drive", "batch_image_download")
        atom = task_to_capability_atom(adapter, task)

        self.assertEqual(atom["capability_id"], "script:semir-cloud-drive/batch_image_download")
        self.assertIn("semir-cloud-drive", atom["platform_atoms"])
        self.assertIn("search", atom["action_atoms"])
        self.assertIn("download", atom["action_atoms"])
        self.assertIn("item_code", atom["object_atoms"])
        self.assertIn("image_folder", atom["object_atoms"])
        required = {item["id"] for item in atom["input_atoms"] if item["required"]}
        self.assertIn("cloud_path", required)
        self.assertIn("item_codes", required)
        self.assertIn("file_folder", [item["type"] for item in atom["output_atoms"]])

    def test_temu_goods_atom_has_export_spreadsheet_shape(self):
        atoms = catalog_capability_atoms()
        temu_atoms = [item for item in atoms if item["adapter_id"] == "temu" and item["task_id"] == "goods_data"]
        self.assertEqual(len(temu_atoms), 1)
        atom = temu_atoms[0]
        self.assertIn("temu", atom["platform_atoms"])
        self.assertIn("export", atom["action_atoms"])
        self.assertIn("spreadsheet", [item["type"] for item in atom["output_atoms"]])

    def test_catalog_atoms_cover_every_installed_task(self):
        atoms = catalog_capability_atoms()
        self.assertGreaterEqual(len(atoms), 60)
        for atom in atoms:
            self.assertTrue(atom["capability_id"].startswith("script:"))
            self.assertTrue(atom["platform_atoms"], atom["capability_id"])
            self.assertTrue(atom["action_atoms"], atom["capability_id"])
            self.assertIn(atom["risk"], {"L0", "L1", "L2", "L3"})


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run the atom tests and confirm missing module failure**

Run:

```bash
python -m unittest tests.test_agent_capability_atoms
```

Expected:

```text
ModuleNotFoundError: No module named 'core.agent.capabilities.capability_atoms'
```

- [ ] **Step 3: Add capability atom extraction**

Create `core/agent/capabilities/capability_atoms.py` with:

```python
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
    if "semir" in text or "森马" in text or "云盘" in text or "fmp.semirapp" in text:
        atoms.extend(["semir-cloud-drive", "semir", "森马云盘", "yunpan", "cloud-drive"])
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
        if not isinstance(item, dict):
            continue
        param_id = str(item.get("id") or "").strip()
        if not param_id:
            continue
        atoms.append({
            "id": param_id,
            "type": str(item.get("type") or "text"),
            "required": bool(item.get("required")),
            **({"default": item.get("default")} if "default" in item else {}),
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


def task_to_capability_atom(adapter: object, task: object) -> dict:
    adapter_id = str(_get(adapter, "id") or "").strip()
    task_id = str(_get(task, "id") or "").strip()
    return {
        "capability_id": f"script:{adapter_id}/{task_id}",
        "source": "script",
        "adapter_id": adapter_id,
        "task_id": task_id,
        "label": str(_get(task, "name") or task_id),
        "platform_atoms": _platform_atoms(adapter, task),
        "action_atoms": _action_atoms(adapter, task),
        "object_atoms": _object_atoms(task),
        "input_atoms": _input_atoms(task),
        "output_atoms": _output_atoms(task),
        "preconditions": ["logged_in_browser_session"] if not bool(_get(task, "skip_auth", False)) else [],
        "side_effects": ["read_remote", "download_local"] if "download" in _action_atoms(adapter, task) else ["read_remote"],
        "risk": _risk(task),
    }


def catalog_capability_atoms(adapters: list | None = None) -> list[dict]:
    source = list(adapters if adapters is not None else (adapter_loader.scan_all() or []))
    atoms: list[dict] = []
    for adapter in source:
        for task in _get(adapter, "tasks", []) or []:
            atoms.append(task_to_capability_atom(adapter, task))
    return atoms
```

- [ ] **Step 4: Add atoms to script search results**

Modify `core/agent/capabilities/scripts.py`:

```python
from core.agent.capabilities.capability_atoms import task_to_capability_atom
```

Inside the `search()` loop where each scored item is appended, add `capability_atom`:

```python
atom = task_to_capability_atom(adapter, task)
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
        },
    )
)
```

Inside the `top_hits` list comprehension, keep the atom visible:

```python
"capability_atom": item.get("capability_atom") or {},
```

- [ ] **Step 5: Run capability atom and catalog tests**

Run:

```bash
python -m unittest tests.test_agent_capability_atoms tests.test_agent_full_catalog_matrix
```

Expected:

```text
OK
```

- [ ] **Step 6: Commit Task 2**

Run:

```bash
git add core/agent/capabilities/capability_atoms.py core/agent/capabilities/scripts.py tests/test_agent_capability_atoms.py
git commit -m "feat(agent): expose script capability atoms"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] feat(agent): expose script capability atoms
```

---

### Task 3: Worker Capability Broker

**Files:**
- Create: `app/agent-worker/src/capabilityBroker.mjs`
- Create: `app/agent-worker/src/capabilityBroker.test.mjs`

**Interfaces:**
- Consumes: `TaskIntent` from Task 1.
- Consumes: `capability_atom` fields attached to search hits by Task 2.
- Produces: `resolveCapabilityFit(intent: object, searchResult: object): CapabilityFit`
- Produces: `pickHitFromFit(searchResult: object, fit: object): object | null`

- [ ] **Step 1: Write failing Broker tests**

Create `app/agent-worker/src/capabilityBroker.test.mjs` with:

```js
import test from 'node:test'
import assert from 'node:assert/strict'

import { parseTaskIntent } from './intentPlanner.mjs'
import { pickHitFromFit, resolveCapabilityFit } from './capabilityBroker.mjs'

const semirHit = {
  adapter_id: 'semir-cloud-drive',
  task_id: 'batch_image_download',
  score: 10,
  capability_atom: {
    capability_id: 'script:semir-cloud-drive/batch_image_download',
    platform_atoms: ['semir-cloud-drive', '森马云盘'],
    action_atoms: ['search', 'download'],
    object_atoms: ['item_code', 'image_folder'],
    input_atoms: [{ id: 'cloud_path', required: true }, { id: 'item_codes', required: true }],
    output_atoms: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
    risk: 'L2',
  },
}

test('resolveCapabilityFit prefers Semir atom over higher keyword score irrelevant hit', () => {
  const intent = parseTaskIntent('帮我在森马云盘找款号 208326102205，下载模拍原图和平拍原图')
  const searchResult = {
    top_hits: [
      {
        adapter_id: 'tmall-ops-assistant',
        task_id: 'tmall_packaging_upload',
        score: 1000,
        capability_atom: {
          capability_id: 'script:tmall-ops-assistant/tmall_packaging_upload',
          platform_atoms: ['tmall'],
          action_atoms: ['upload'],
          object_atoms: ['image_folder'],
          input_atoms: [],
          output_atoms: [{ type: 'task_result' }],
          risk: 'L3',
        },
      },
      semirHit,
    ],
  }

  const fit = resolveCapabilityFit(intent, searchResult)
  assert.equal(fit.fit, 'fully_satisfies')
  assert.equal(fit.capability_id, 'script:semir-cloud-drive/batch_image_download')
  assert.match(fit.reason, /森马云盘|semir-cloud-drive/)
  assert.equal(pickHitFromFit(searchResult, fit).task_id, 'batch_image_download')
})

test('resolveCapabilityFit returns partially_satisfies when one action is missing', () => {
  const intent = parseTaskIntent('下载森马云盘款号 208326102205 的模拍原图，并自动生成主图评分报告')
  const fit = resolveCapabilityFit(intent, { top_hits: [semirHit] })

  assert.equal(fit.fit, 'partially_satisfies')
  assert.deepEqual(fit.missing_capabilities, ['analyze'])
})

test('resolveCapabilityFit returns no_match when platform does not match', () => {
  const intent = parseTaskIntent('导出 Temu 近7天商品数据')
  const fit = resolveCapabilityFit(intent, { top_hits: [semirHit] })

  assert.equal(fit.fit, 'no_match')
  assert.equal(fit.capability_id, '')
})
```

- [ ] **Step 2: Run the Broker tests and confirm missing module failure**

Run:

```bash
node --test app/agent-worker/src/capabilityBroker.test.mjs
```

Expected:

```text
not ok
Error [ERR_MODULE_NOT_FOUND]: Cannot find module
```

- [ ] **Step 3: Add Broker implementation**

Create `app/agent-worker/src/capabilityBroker.mjs` with:

```js
function listHits(searchResult = {}) {
  const nested = searchResult.output && typeof searchResult.output === 'object' ? searchResult.output : searchResult
  return Array.isArray(nested.top_hits)
    ? nested.top_hits
    : (Array.isArray(nested.results) ? nested.results : [])
}

function normalize(values) {
  return (Array.isArray(values) ? values : [])
    .map(value => String(value || '').trim().toLowerCase())
    .filter(Boolean)
}

function atomFromHit(hit = {}) {
  return hit.capability_atom || hit.capabilityAtom || {}
}

function intersection(left, right) {
  const rightSet = new Set(normalize(right))
  return normalize(left).filter(value => rightSet.has(value))
}

function missingActions(intentActions, atomActions) {
  const available = new Set(normalize(atomActions))
  return normalize(intentActions).filter(action => !available.has(action))
}

function scoreHit(intent = {}, hit = {}) {
  const atom = atomFromHit(hit)
  const platformMatches = intersection(intent.platforms, atom.platform_atoms)
  const actionMatches = intersection(intent.actions, atom.action_atoms)
  const objectMatches = intersection((intent.entities || []).map(item => item.type), atom.object_atoms)
  const outputTypes = normalize((atom.output_atoms || []).map(item => item.type))
  let score = 0
  score += platformMatches.length * 45
  score += actionMatches.length * 25
  score += objectMatches.length * 15
  if ((intent.outputs || []).some(item => outputTypes.includes(String(item.type || '').toLowerCase()))) score += 10
  if (!platformMatches.length && normalize(intent.platforms).length) score -= 60
  if (!actionMatches.length && normalize(intent.actions).length) score -= 30
  return { score, platformMatches, actionMatches, objectMatches, missing: missingActions(intent.actions, atom.action_atoms), atom }
}

export function resolveCapabilityFit(intent = {}, searchResult = {}) {
  const hits = listHits(searchResult)
  if (!hits.length || intent.requires_clarification) {
    return {
      fit: 'no_match',
      capability_id: '',
      confidence: 0,
      matched_atoms: {},
      missing_inputs: intent.missing_inputs || [],
      missing_capabilities: intent.actions || [],
      requires_approval: false,
      reason: '需要先澄清目标操作，暂不选择脚本。',
      next_action: 'ask_user',
    }
  }
  const ranked = hits
    .map(hit => ({ hit, ...scoreHit(intent, hit) }))
    .sort((a, b) => b.score - a.score)
  const best = ranked[0]
  const capabilityId = String(best.atom.capability_id || '')
  const confidence = Math.max(0, Math.min(0.99, best.score / 100))
  const hasPlatform = best.platformMatches.length > 0 || !normalize(intent.platforms).length
  const hasAction = best.actionMatches.length >= normalize(intent.actions).filter(action => action !== 'analyze').length
  const fit = hasPlatform && hasAction && best.missing.length === 0
    ? 'fully_satisfies'
    : hasPlatform && best.actionMatches.length > 0
      ? 'partially_satisfies'
      : 'no_match'
  return {
    fit,
    capability_id: fit === 'no_match' ? '' : capabilityId,
    confidence,
    matched_atoms: {
      platform: best.platformMatches,
      actions: best.actionMatches,
      objects: best.objectMatches,
    },
    missing_inputs: intent.missing_inputs || [],
    missing_capabilities: best.missing,
    requires_approval: String(best.atom.risk || 'L2') !== 'L0',
    reason: fit === 'no_match'
      ? '现有搜索命中与任务平台或动作不匹配。'
      : `已匹配 ${capabilityId || `${best.hit.adapter_id}/${best.hit.task_id}`}，平台和动作与用户目标一致。`,
    next_action: fit === 'no_match' ? 'enter_observe_author_mode' : 'inspect_script',
  }
}

export function pickHitFromFit(searchResult = {}, fit = {}) {
  const wanted = String(fit.capability_id || '')
  if (!wanted) return null
  return listHits(searchResult).find((hit) => {
    const atom = atomFromHit(hit)
    return String(atom.capability_id || '') === wanted
  }) || null
}
```

- [ ] **Step 4: Run Broker tests**

Run:

```bash
node --test app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/capabilityBroker.test.mjs
```

Expected:

```text
ok
```

- [ ] **Step 5: Commit Task 3**

Run:

```bash
git add app/agent-worker/src/capabilityBroker.mjs app/agent-worker/src/capabilityBroker.test.mjs
git commit -m "feat(agent): add capability broker scoring"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] feat(agent): add capability broker scoring
```

---

### Task 4: Plan-first Worker Auto-chain

**Files:**
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`
- Modify: `app/agent-worker/src/runtimeAdapter.test.mjs`

**Interfaces:**
- Consumes: `parseTaskIntent` from Task 1.
- Consumes: `resolveCapabilityFit` and `pickHitFromFit` from Task 3.
- Produces: Worker events `intent_plan` and `capability_match`.
- Produces: auto-chain selection that uses Broker hit when confidence and fit allow it, otherwise falls back to existing `pickPreferredSearchHit`.

- [ ] **Step 1: Add failing runtime tests for plan-first Semir selection**

Append to `app/agent-worker/src/runtimeAdapter.test.mjs`:

```js
test('plan-first broker selects Semir download hit over higher keyword-score upload hit', async () => {
  const emits = []
  const callNames = []
  const inspected = []
  const provider = {
    async *stream({ toolResults }) {
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-search', name: 'scripts_search', arguments: { query: '森马云盘 款号 下载 图片' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-plan-first-semir',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-plan',
            result_count: 2,
            returned_count: 2,
            top_hits: [
              {
                adapter_id: 'tmall-ops-assistant',
                task_id: 'tmall_packaging_upload',
                score: 1000,
                capability_atom: {
                  capability_id: 'script:tmall-ops-assistant/tmall_packaging_upload',
                  platform_atoms: ['tmall'],
                  action_atoms: ['upload'],
                  object_atoms: ['image_folder'],
                  input_atoms: [],
                  output_atoms: [{ type: 'task_result' }],
                  risk: 'L3',
                },
              },
              {
                adapter_id: 'semir-cloud-drive',
                task_id: 'batch_image_download',
                score: 10,
                capability_atom: {
                  capability_id: 'script:semir-cloud-drive/batch_image_download',
                  platform_atoms: ['semir-cloud-drive', '森马云盘'],
                  action_atoms: ['search', 'download'],
                  object_atoms: ['item_code', 'image_folder'],
                  input_atoms: [{ id: 'cloud_path', required: true }, { id: 'item_codes', required: true }],
                  output_atoms: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
                  risk: 'L2',
                },
              },
            ],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          inspected.push(toolCall.arguments)
          assert.equal(toolCall.arguments.adapter_id, 'semir-cloud-drive')
          assert.equal(toolCall.arguments.task_id, 'batch_image_download')
          return {
            capability_ref: 'cap-plan-semir',
            params: [
              { id: 'mode', type: 'radio', default: 'current' },
              { id: 'cloud_path', type: 'text', required: true, label: '云盘路径' },
              { id: 'item_codes', type: 'textarea', required: true, label: '款号或款色编码' },
            ],
          }
        }
        if (toolCall.name === 'scripts_run') {
          assert.equal(toolCall.arguments.capability_ref, 'cap-plan-semir')
          assert.equal(toolCall.arguments.params.item_codes, '208326102205')
          return { status: 'awaiting_input', input_state: 'awaiting_input', missing_required: ['cloud_path'] }
        }
        throw new Error(`unexpected tool call ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-plan-first-semir',
    messages: [{ role: 'user', content: '帮我在森马云盘找款号 208326102205，下载模拍原图和平拍原图两个文件夹' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
  assert.equal(inspected.length, 1)
  assert.equal(emits.some(event => event.type === 'intent_plan'), true)
  assert.equal(emits.some(event => event.type === 'capability_match'), true)
})
```

- [ ] **Step 2: Run the runtime test and confirm it fails by inspecting the wrong hit**

Run:

```bash
node --test app/agent-worker/src/runtimeAdapter.test.mjs --test-name-pattern "plan-first broker selects"
```

Expected:

```text
not ok
AssertionError
```

- [ ] **Step 3: Import Planner/Broker and compute intent once per turn**

Modify the imports at the top of `app/agent-worker/src/runtimeAdapter.mjs`:

```js
import { parseTaskIntent } from './intentPlanner.mjs'
import { pickHitFromFit, resolveCapabilityFit } from './capabilityBroker.mjs'
```

Inside `startTurn`, after `const executeIntent = isExecuteIntent(messages)`, add:

```js
const taskIntent = parseTaskIntent(messages)
let lastCapabilityFit = null
```

- [ ] **Step 4: Emit intent and capability events**

Inside `startTurn`, before the first provider stream call, emit the plan for executable or clarification intents:

```js
if (taskIntent.goal && !state.aborted) {
  await gateway.emit({
    turnId,
    type: 'intent_plan',
    event_id: `intent-plan-${turnId}`,
    idempotency_key: `intent-plan:${turnId}`,
    payload: {
      label: '理解任务',
      code: 'intent.plan',
      status: taskIntent.requires_clarification ? 'needs_input' : 'completed',
      intent: taskIntent,
      summary: taskIntent.goal,
    },
  }, { signal: controller.signal })
}
```

After `lastSearchResult` is set in `runGatewayTool`, compute and emit the match:

```js
if (isScriptsSearchToolName(name)) {
  lastCapabilityFit = resolveCapabilityFit(taskIntent, result)
  await gateway.emit({
    turnId,
    type: 'capability_match',
    event_id: `capability-match-${toolCallId}`,
    idempotency_key: `capability-match:${toolCallId}`,
    payload: {
      label: '匹配可用能力',
      code: 'capability.match',
      status: lastCapabilityFit.fit,
      fit: lastCapabilityFit,
      summary: lastCapabilityFit.reason,
    },
  }, { signal: controller.signal })
}
```

- [ ] **Step 5: Use Broker hit before keyword fallback**

In `autoContinueExecuteChain`, replace the preferred-hit line with:

```js
const brokerPreferred = lastCapabilityFit && ['fully_satisfies', 'partially_satisfies'].includes(lastCapabilityFit.fit)
  ? pickHitFromFit(lastSearchResult, lastCapabilityFit)
  : null
const preferred = brokerPreferred || pickPreferredSearchHit(lastSearchResult, messages)
```

Keep the existing fallback intact so this task cannot break search-only and low-confidence cases.

- [ ] **Step 6: Run focused Worker tests**

Run:

```bash
node --test app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs --test-name-pattern "plan-first|auto execute|semir style-code|execute intent after search"
```

Expected:

```text
ok
```

- [ ] **Step 7: Commit Task 4**

Run:

```bash
git add app/agent-worker/src/runtimeAdapter.mjs app/agent-worker/src/runtimeAdapter.test.mjs
git commit -m "feat(agent): route script execution through capability broker"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] feat(agent): route script execution through capability broker
```

---

### Task 5: Pending Intent Continuation

**Files:**
- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `tests/test_agent_api.py`
- Modify: `app/agent-worker/src/gatewayClient.mjs`
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`
- Modify: `app/agent-worker/src/runtimeAdapter.test.mjs`

**Interfaces:**
- Produces: `bootstrap["pending_intent"]` with `state`, `approval_id`, `params`, `missing_inputs`, `adapter_id`, `task_id`, `browser_binding_id`.
- Produces: `POST /agent/worker/turns/{turn_id}/approvals/{approval_id}/params`.
- Produces: `POST /agent/worker/turns/{turn_id}/approvals/{approval_id}/decision`.
- Produces: `GatewayClient.updateApprovalParamsForTurn(turnId, approvalId, params)`.
- Produces: `GatewayClient.decideApprovalForTurn(turnId, approvalId, decision)`.
- Consumes: `parseContinuationDecision` from Task 1.

- [ ] **Step 1: Add failing API tests for bootstrap pending summary and Worker approval scope**

Append to `tests/test_agent_api.py` in the Agent API test class that already owns `self.service`, `self.store`, `self.turn`, and `_api_request`:

```python
    def test_worker_bootstrap_includes_pending_intent_summary(self):
        approval = self.store.create_approval({
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "tc-pending",
            "tool_name": "scripts.run",
            "canonical_tool": "scripts.run",
            "schema_version": 1,
            "args_json": "{}",
            "args_hash": "args-hash",
            "artifact_hash": "sha256:input",
            "evidence_hash": "sha256:input",
            "risk_level": "L2",
            "risk_effect_level": "local_write",
            "task_execution_fingerprint": "fingerprint",
            "approval_scope": "tool_call",
            "approval_nonce": "nonce",
            "browser_generation": 0,
            "browser_binding_id": "",
            "runtime_generation": "",
            "target_generation": 0,
            "state": "pending",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "created_at": "2026-07-14T00:00:00+00:00",
            "updated_at": "2026-07-14T00:00:00+00:00",
            "consumed_at": None,
        })
        self.store.create_prepared_intent({
            "process_generation": self.service.process_generation,
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "tc-pending",
            "run_ref": "run-pending",
            "capability_ref": "cap-pending",
            "adapter_id": "semir-cloud-drive",
            "task_id": "batch_image_download",
            "task_execution_fingerprint": "fingerprint",
            "canonical_args": {"params": {"mode": "current"}},
            "input_schema": [{"id": "item_codes", "required": True}, {"id": "cloud_path", "required": True}],
            "input_schema_hash": "schema-hash",
            "permitted_attachment_ids": [],
            "args_hash": "args-hash",
            "prepared_id": "",
            "approval_id": approval["approval_id"],
            "state": "awaiting_input",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "created_at": "2026-07-14T00:00:00+00:00",
            "updated_at": "2026-07-14T00:00:00+00:00",
        })

        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-pending")["token"]
        bootstrap = self.service.worker_bootstrap(self.turn["turn_id"], token)

        self.assertEqual(bootstrap["pending_intent"]["approval_id"], approval["approval_id"])
        self.assertEqual(bootstrap["pending_intent"]["state"], "awaiting_input")
        self.assertEqual(bootstrap["pending_intent"]["adapter_id"], "semir-cloud-drive")
        self.assertEqual(bootstrap["pending_intent"]["missing_inputs"], ["item_codes", "cloud_path"])
        self.assertNotIn("cap-pending", json.dumps(bootstrap["pending_intent"], ensure_ascii=False))
```

- [ ] **Step 2: Run the API test and confirm missing pending summary**

Run:

```bash
python -m unittest tests.test_agent_api.AgentWorkerApiTests.test_worker_bootstrap_includes_pending_intent_summary
```

Expected:

```text
KeyError: 'pending_intent'
```

- [ ] **Step 3: Add pending summary helper to AgentService**

Modify `core/agent/service.py` by adding:

```python
    def _worker_pending_intent_summary(self, turn_id: str) -> dict | None:
        intents = self.store.list_prepared_intents_for_turn(turn_id, {"awaiting_input", "awaiting_approval"})
        if not intents:
            return None
        intent = intents[-1]
        args = intent.get("canonical_args") or {}
        params = dict(args.get("params") or {})
        schema = list(intent.get("input_schema") or [])
        required = [
            str(item.get("id") or "")
            for item in schema
            if isinstance(item, dict) and item.get("required") and not params.get(str(item.get("id") or ""))
        ]
        return {
            "pending_intent_id": intent["intent_id"],
            "session_id": intent["session_id"],
            "turn_id": intent["turn_id"],
            "approval_id": intent["approval_id"],
            "state": intent["state"],
            "adapter_id": intent["adapter_id"],
            "task_id": intent["task_id"],
            "params": params,
            "missing_inputs": required,
            "browser_binding_id": intent.get("browser_binding_id") or "",
            "expires_at": intent["expires_at"],
        }
```

In `worker_bootstrap`, add this key to the returned dict:

```python
"pending_intent": self._worker_pending_intent_summary(turn_id),
```

- [ ] **Step 4: Add Worker-scoped approval service methods and routes**

In `core/agent/service.py`, add:

```python
    def _validate_worker_approval_binding(self, turn_id: str, token: str, approval_id: str) -> dict:
        self.store.validate_worker_token(token, turn_id)
        intent = self.store.get_prepared_intent_by_approval(approval_id)
        if intent is None or intent["turn_id"] != turn_id:
            raise PermissionError("approval is not bound to this worker turn")
        return intent

    async def update_pending_approval_params_for_worker(self, turn_id: str, token: str, approval_id: str, params: dict) -> dict:
        self._validate_worker_approval_binding(turn_id, token, approval_id)
        return await self.update_pending_approval_params(approval_id, params)

    async def decide_approval_for_worker(self, turn_id: str, token: str, approval_id: str, decision: str) -> dict:
        self._validate_worker_approval_binding(turn_id, token, approval_id)
        return await self.decide_approval(approval_id, decision)
```

In `core/api_server.py`, below the Worker event/attachment routes, add:

```python
@app.post("/agent/worker/turns/{turn_id}/approvals/{approval_id}/params")
async def update_worker_agent_approval_params(turn_id: str, approval_id: str, req: AgentApprovalParamsRequest, request: Request):
    try:
        return await _get_agent_service().update_pending_approval_params_for_worker(
            turn_id,
            _worker_token_from_request(request),
            approval_id,
            req.params,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="agent approval not found") from exc
    except (PermissionError, TimeoutError) as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ApprovalStateConflict, AgentStateConflict) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/agent/worker/turns/{turn_id}/approvals/{approval_id}/decision")
async def decide_worker_agent_approval(turn_id: str, approval_id: str, req: AgentApprovalDecisionRequest, request: Request):
    try:
        return await _get_agent_service().decide_approval_for_worker(
            turn_id,
            _worker_token_from_request(request),
            approval_id,
            req.decision,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="agent approval not found") from exc
    except (PermissionError, TimeoutError) as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ApprovalStateConflict, AgentStateConflict) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
```

- [ ] **Step 5: Add GatewayClient methods**

Modify `app/agent-worker/src/gatewayClient.mjs`:

```js
  async updateApprovalParamsForTurn(turnId, approvalId, params = {}, { signal } = {}) {
    return this.#request(
      `/agent/worker/turns/${encodeURIComponent(turnId)}/approvals/${encodeURIComponent(approvalId)}/params`,
      {
        method: 'POST',
        body: JSON.stringify({ params }),
        signal,
      },
      { timeoutMs: this.toolTimeoutMs },
    )
  }

  async decideApprovalForTurn(turnId, approvalId, decision, { signal } = {}) {
    return this.#request(
      `/agent/worker/turns/${encodeURIComponent(turnId)}/approvals/${encodeURIComponent(approvalId)}/decision`,
      {
        method: 'POST',
        body: JSON.stringify({ decision }),
        signal,
      },
      { timeoutMs: this.toolTimeoutMs },
    )
  }
```

- [ ] **Step 6: Route pending continuation before provider stream**

Modify `app/agent-worker/src/runtimeAdapter.mjs` imports:

```js
import { parseContinuationDecision, parseTaskIntent } from './intentPlanner.mjs'
```

Inside `startTurn`, before materializing attachments and starting the provider stream, add:

```js
const pendingIntent = safeBootstrap.pending_intent || safeBootstrap.pendingIntent || null
if (pendingIntent && pendingIntent.approval_id) {
  const decision = parseContinuationDecision(collectUserText(messages), pendingIntent)
  if (decision.action === 'update_params') {
    const updated = await gateway.updateApprovalParamsForTurn(turnId, pendingIntent.approval_id, decision.params || {}, { signal: controller.signal })
    await emitAssistantText(updated?.message || '参数已更新，正在准备执行确认。')
    return { turnId, status: 'completed', toolRounds: 0 }
  }
  if (decision.action === 'decide_approval') {
    const decided = await gateway.decideApprovalForTurn(turnId, pendingIntent.approval_id, decision.decision, { signal: controller.signal })
    await emitAssistantText(decided?.message || '已提交确认，任务将继续执行。')
    return { turnId, status: 'completed', toolRounds: 0 }
  }
}
```

- [ ] **Step 7: Add Worker pending continuation tests**

Append to `app/agent-worker/src/runtimeAdapter.test.mjs`:

```js
test('pending awaiting_input routes item code to approval params without scripts_search', async () => {
  const calls = []
  const emits = []
  const provider = {
    async *stream() {
      throw new Error('provider must not be called for pending input continuation')
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-pending-input',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
      pending_intent: {
        state: 'awaiting_input',
        approval_id: 'ap-pending-input',
        missing_inputs: ['item_codes'],
      },
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      updateApprovalParamsForTurn: async (turnId, approvalId, params) => {
        calls.push({ turnId, approvalId, params })
        return { message: '参数已更新' }
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-pending-input',
    messages: [{ role: 'user', content: '208326102205' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(calls, [{
    turnId: 'turn-pending-input',
    approvalId: 'ap-pending-input',
    params: { item_codes: '208326102205' },
  }])
  assert.equal(emits.some(event => event.type === 'message_delta'), true)
})

test('pending awaiting_approval routes continue to approval decision without scripts_search', async () => {
  const decisions = []
  const provider = {
    async *stream() {
      throw new Error('provider must not be called for pending approval continuation')
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-pending-approval',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
      pending_intent: {
        state: 'awaiting_approval',
        approval_id: 'ap-pending-approval',
      },
    },
    provider,
    gateway: {
      emit: async () => {},
      decideApprovalForTurn: async (turnId, approvalId, decision) => {
        decisions.push({ turnId, approvalId, decision })
        return { message: '已提交确认' }
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-pending-approval',
    messages: [{ role: 'user', content: '继续执行' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(decisions, [{
    turnId: 'turn-pending-approval',
    approvalId: 'ap-pending-approval',
    decision: 'allow_once',
  }])
})
```

- [ ] **Step 8: Run pending tests**

Run:

```bash
python -m unittest tests.test_agent_api.AgentWorkerApiTests.test_worker_bootstrap_includes_pending_intent_summary
node --test app/agent-worker/src/runtimeAdapter.test.mjs --test-name-pattern "pending awaiting"
```

Expected:

```text
OK
ok
```

- [ ] **Step 9: Commit Task 5**

Run:

```bash
git add core/agent/service.py core/api_server.py tests/test_agent_api.py app/agent-worker/src/gatewayClient.mjs app/agent-worker/src/runtimeAdapter.mjs app/agent-worker/src/runtimeAdapter.test.mjs
git commit -m "feat(agent): continue pending approvals from chat"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] feat(agent): continue pending approvals from chat
```

---

### Task 6: Renderer Plan/Broker Progress Steps

**Files:**
- Modify: `app/src/renderer/utils/agentWorkbenchState.js`
- Modify: `app/src/renderer/utils/agentWorkbenchState.test.js`

**Interfaces:**
- Consumes: Worker/Gateway events `intent_plan` and `capability_match`.
- Produces: visible steps with labels `理解任务` and `匹配可用能力`.

- [ ] **Step 1: Add failing reducer test**

Append to `app/src/renderer/utils/agentWorkbenchState.test.js`:

```js
test('intent_plan and capability_match events appear as task progress steps', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-plan'), [
    {
      sequence: 1,
      session_id: 'session-plan',
      turn_id: 'turn-plan',
      type: 'intent_plan',
      payload: {
        step_id: 'intent-plan-turn-plan',
        label: '理解任务',
        code: 'intent.plan',
        status: 'completed',
        summary: '下载森马云盘中指定款号的图片文件夹',
      },
    },
    {
      sequence: 2,
      session_id: 'session-plan',
      turn_id: 'turn-plan',
      type: 'capability_match',
      payload: {
        step_id: 'capability-match-call-search',
        label: '匹配可用能力',
        code: 'capability.match',
        status: 'fully_satisfies',
        summary: '已匹配 script:semir-cloud-drive/batch_image_download',
      },
    },
  ])

  assert.equal(state.steps[0].label, '理解任务')
  assert.equal(state.steps[0].code, 'intent.plan')
  assert.equal(state.steps[0].detail, '下载森马云盘中指定款号的图片文件夹')
  assert.equal(state.steps[1].label, '匹配可用能力')
  assert.equal(state.steps[1].code, 'capability.match')
  assert.equal(state.steps[1].status, 'fully_satisfies')
})
```

- [ ] **Step 2: Run reducer test and confirm missing step behavior**

Run:

```bash
node --test app/src/renderer/utils/agentWorkbenchState.test.js --test-name-pattern "intent_plan"
```

Expected:

```text
not ok
```

- [ ] **Step 3: Add labels and reducer event routing**

In `app/src/renderer/utils/agentWorkbenchState.js`, add to `TOOL_STEP_LABELS`:

```js
'intent.plan': '理解任务',
'intent_plan': '理解任务',
'capability.match': '匹配可用能力',
'capability_match': '匹配可用能力',
```

In the event reducer branch that currently calls `appendStep` for tool events, include the two new event types:

```js
  } else if (type === 'tool_call' || type === 'tool_result' || type === 'tool_finished' || type === 'intent_plan' || type === 'capability_match') {
    appendStep(current, event, payload, type)
```

- [ ] **Step 4: Run reducer tests**

Run:

```bash
node --test app/src/renderer/utils/agentWorkbenchState.test.js --test-name-pattern "intent_plan|humanizeToolStepLabel|tool_call steps"
```

Expected:

```text
ok
```

- [ ] **Step 5: Commit Task 6**

Run:

```bash
git add app/src/renderer/utils/agentWorkbenchState.js app/src/renderer/utils/agentWorkbenchState.test.js
git commit -m "feat(agent-ui): show plan and capability progress"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] feat(agent-ui): show plan and capability progress
```

---

### Task 7: Semir Gold Path Regression And L2 Gate

**Files:**
- Modify: `tests/test_agent_full_catalog_matrix.py`
- Modify: `tests/test_semir_cloud_drive_manifest.py`
- Modify: `scripts/agent-l2-experience-smoke.py`
- Create: `docs/superpowers/verification/2026-07-14-agent-planner-capability-broker.md`

**Interfaces:**
- Consumes: Planner/Broker events and pending continuation behavior from Tasks 1-6.
- Produces: automated L0/L1 evidence and an explicit L2 checklist that cannot be marked green without real Electron execution.

- [ ] **Step 1: Add Semir atom expectations to manifest tests**

Append to `tests/test_semir_cloud_drive_manifest.py`:

```python
    def test_batch_image_download_declares_agent_atoms_contract(self):
        from core.agent.capabilities.capability_atoms import task_to_capability_atom

        import yaml

        adapter = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
        task = next(item for item in adapter["tasks"] if item["id"] == "batch_image_download")
        atom = task_to_capability_atom(adapter, task)

        self.assertIn("semir-cloud-drive", atom["platform_atoms"])
        self.assertIn("download", atom["action_atoms"])
        self.assertIn("item_code", atom["object_atoms"])
        self.assertIn("image_folder", atom["object_atoms"])
        self.assertEqual(atom["output_atoms"][0]["type"], "spreadsheet")
        self.assertTrue(any(item["id"] == "cloud_path" and item["required"] for item in atom["input_atoms"]))
        self.assertTrue(any(item["id"] == "item_codes" and item["required"] for item in atom["input_atoms"]))
```

- [ ] **Step 2: Add full-catalog atom coverage to matrix report**

In `tests/test_agent_full_catalog_matrix.py`, inside each matrix row record, add:

```python
from core.agent.capabilities.capability_atoms import task_to_capability_atom
```

For each task row, compute:

```python
atom = task_to_capability_atom(adapter, task)
record["capability_atom_ok"] = bool(atom["platform_atoms"] and atom["action_atoms"] and atom["object_atoms"])
record["capability_id"] = atom["capability_id"]
```

Add this assertion before writing the report:

```python
self.assertFalse([row for row in rows if not row.get("capability_atom_ok")])
```

- [ ] **Step 3: Add L2 smoke flags without auto-running real Chrome**

Modify `scripts/agent-l2-experience-smoke.py` so it accepts:

```python
--scenario semir-planner-broker
--item-code 208326102205
--require-events intent_plan,capability_match,approval_required,browser_workspace,result_files
```

Add a scenario assertion block:

```python
if args.scenario == "semir-planner-broker":
    required = {item.strip() for item in args.require_events.split(",") if item.strip()}
    seen = {event.get("type") for event in events}
    missing = sorted(required - seen)
    if missing:
        raise SystemExit(f"missing required L2 events: {', '.join(missing)}")
```

Keep the existing guard that requires explicit local runtime inputs before real L2 execution.

- [ ] **Step 4: Create verification doc**

Create `docs/superpowers/verification/2026-07-14-agent-planner-capability-broker.md` with:

```markdown
# Agent Planner Capability Broker Verification

| Gate | Status | Evidence |
|---|---|---|
| L0 Planner/Broker unit tests | Pending | `node --test app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/capabilityBroker.test.mjs` |
| L1 Worker Semir plan-first regression | Pending | `node --test app/agent-worker/src/runtimeAdapter.test.mjs --test-name-pattern "plan-first|pending awaiting"` |
| L1 Gateway atom coverage | Pending | `python -m unittest tests.test_agent_capability_atoms tests.test_semir_cloud_drive_manifest tests.test_agent_full_catalog_matrix` |
| L1 UI reducer progress | Pending | `node --test app/src/renderer/utils/agentWorkbenchState.test.js --test-name-pattern "intent_plan"` |
| L2 real Electron Browser Workspace | Blocked until explicit safe account, allowlist, active session, browser binding, and Electron window identity are confirmed | `python scripts/agent-l2-experience-smoke.py --scenario semir-planner-broker --item-code 208326102205 --require-events intent_plan,capability_match,approval_required,browser_workspace,result_files` |

L2 must not be marked green from fake runtime or fixture evidence.
```

- [ ] **Step 5: Run L0/L1 validation**

Run:

```bash
node --test app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/capabilityBroker.test.mjs
node --test app/agent-worker/src/runtimeAdapter.test.mjs --test-name-pattern "plan-first|pending awaiting|auto execute|semir style-code"
node --test app/src/renderer/utils/agentWorkbenchState.test.js --test-name-pattern "intent_plan|tool_call steps"
python -m unittest tests.test_agent_capability_atoms tests.test_semir_cloud_drive_manifest tests.test_agent_full_catalog_matrix
```

Expected:

```text
ok
ok
ok
OK
```

- [ ] **Step 6: Update verification doc with exact outputs**

Edit `docs/superpowers/verification/2026-07-14-agent-planner-capability-broker.md` and replace each L0/L1 `Pending` with `Pass` plus the exact command output summary. Leave L2 as `Blocked` unless the real smoke was run in the live Electron app.

- [ ] **Step 7: Commit Task 7**

Run:

```bash
git add tests/test_agent_full_catalog_matrix.py tests/test_semir_cloud_drive_manifest.py scripts/agent-l2-experience-smoke.py docs/superpowers/verification/2026-07-14-agent-planner-capability-broker.md
git commit -m "test(agent): verify planner broker gold path"
```

Expected:

```text
[codex/agent-browser-workspace <sha>] test(agent): verify planner broker gold path
```

---

## Final Integration Gate

- [ ] **Step 1: Run the complete targeted validation bundle**

Run:

```bash
node --test app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs
node --test app/src/renderer/utils/agentWorkbenchState.test.js
python -m unittest tests.test_agent_capability_atoms tests.test_agent_api tests.test_agent_full_catalog_matrix tests.test_semir_cloud_drive_manifest
```

Expected:

```text
ok
ok
OK
```

- [ ] **Step 2: Run app test bundle if dependencies are installed**

Run:

```bash
npm --prefix app test
```

Expected:

```text
pass
```

- [ ] **Step 3: Run build smoke**

Run:

```bash
npm --prefix app run agent-worker:build
```

Expected:

```text
build completed
```

- [ ] **Step 4: Prepare L2 command but do not claim green without live run**

Use this command only after safe account, allowlist, active Agent session, Browser Workspace binding, and Electron window identity are confirmed:

```bash
python scripts/agent-l2-experience-smoke.py --scenario semir-planner-broker --item-code 208326102205 --require-events intent_plan,capability_match,approval_required,browser_workspace,result_files
```

Expected when real L2 passes:

```text
PASS semir-planner-broker
```

If it is not run, the final report must say:

```text
L0/L1 green; L2 not run.
```

---

## Self-Review Notes

- Spec coverage: Tasks 1-3 implement Plan-first intent and capability matching; Task 5 implements pending context memory; Task 6 moves UI from search-list-first to task-progress-first; Task 7 covers Semir gold path, result events, and L2 gate.
- Scope control: The plan does not copy Pi source, does not add Pi shell/file tools, and does not enable unrestricted author mode.
- Risk control: Gateway remains the only executor; Worker-scoped approval routes validate token, turn, and approval binding before updating params or deciding approval.
- Rollback: Each task has a single commit. If Broker selection is unstable, revert Task 4 while keeping Tasks 1-3 as shadow diagnostics. If pending continuation is unstable, revert Task 5 without removing capability atoms.
