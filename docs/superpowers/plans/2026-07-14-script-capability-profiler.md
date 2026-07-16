# Script Capability Profiler Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task in the current session. Do not dispatch coding subagents unless the user explicitly asks. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and verify a script capability profiler so the AI can understand every Crawshrimp script from its `manifest.yaml` plus executable script files, and so newly added scripts become understandable without hand-written keyword rules.

**Architecture:** Keep Crawshrimp Gateway as the authority for catalog scan, script files, approvals, execution, Browser Workspace, and result attachments. Add a deterministic, evidence-grounded profiler that turns manifest fields and safe script-code signals into a structured `capability_profile`; then feed that profile into `CapabilityAtom`, `scripts.search`, `scripts.inspect`, and the Worker `Capability Broker`.

**Tech Stack:** Python 3, `unittest`, existing adapter loader and `ScriptCapabilities`; JavaScript ESM Worker modules and Node test runner; existing `manifest.yaml` task schema, execution snapshots, `search_token -> capability_ref`, and full-catalog matrix tests.

## Global Constraints

- Gateway remains the only authority for script catalog, script files, credentials, approvals, browser binding, execution, attachments, and side effects.
- The profiler must never execute script code; it only reads manifest metadata and safe text/AST-like signals from executable files.
- The model must not receive raw script source, cookies, authorization headers, local absolute paths, or full DOM/API dumps.
- New scripts must become profile-able through `adapter_loader.scan_all()` and manifest/script fingerprints; no manual keyword allowlist can be required for discovery.
- `capability_profile` must be deterministic and schema-valid; optional model-assisted summarization can be added later only behind an offline command and schema validation.
- `scripts.search` may return compact profile summaries; `scripts.inspect` may return the fuller safe profile. Neither can expose executable source.
- Existing opaque `search_token` and `capability_ref` semantics must remain intact.
- Keep edits scoped to the Agent capability layer, Worker Broker, tests, and verification script. Do not clean unrelated dirty runtime files in this worktree.

---

## File Structure

Create:

- `core/agent/capabilities/script_profiles.py`
  Deterministic profile schema, safe source scanner, manifest/script evidence extraction, leak scrubber, fingerprint helper, and catalog profile builder.

- `tests/test_agent_script_profiles.py`
  Unit and golden tests for profile extraction, Semir capability understanding, weak-keyword script discovery, cache invalidation, and secret/path scrubbing.

- `scripts/agent-script-capability-profile-matrix.py`
  Standalone verification script that scans the full adapter catalog, builds profiles for every task, checks invariants, and writes a JSON report.

- `docs/superpowers/verification/agent-script-capability-profile-report.schema.json`
  JSON Schema for the standalone profile matrix report.

Modify:

- `core/agent/capabilities/capability_atoms.py`
  Allow profile-aware atom extraction while preserving the current manifest-only fallback.

- `core/agent/capabilities/scripts.py`
  Build profiles from task execution snapshots, attach compact profiles to `scripts.search`, attach full safe profiles to `scripts.inspect`, and bind a profile hash into `capability_ref`.

- `app/agent-worker/src/capabilityBroker.mjs`
  Score and explain capability fit using `capability_profile`, not only `capability_atom` keyword-ish arrays.

- `app/agent-worker/src/capabilityBroker.test.mjs`
  Add regression tests for weak names, Semir profile matching, partial fit explanation, and negative platform claims.

- `core/agent/tool_harness.py`
  Update AI-facing tool guidance so the Worker uses profile summaries and inspect profiles to decide what a script can do.

- `tests/test_agent_full_catalog_matrix.py`
  Extend the existing full-catalog matrix to assert every installed task has a schema-valid safe profile.

---

### Task 1: Define Capability Profile Schema And Static Extractor

**Files:**
- Create: `core/agent/capabilities/script_profiles.py`
- Create: `tests/test_agent_script_profiles.py`

**Interfaces:**
- Produces: `build_script_capability_profile(adapter: object, task: object, executable_files: dict[str, bytes] | None = None, *, manifest_sha256: str = "") -> dict`
- Produces: `compact_capability_profile(profile: dict) -> dict`
- Produces: `scrub_profile_text(value: object) -> object`
- Produces: `profile_hash(profile: dict) -> str`
- Consumes: adapter/task objects from `core.adapter_loader` or dict fixtures.

- [ ] **Step 1: Write failing tests for a synthetic script**

Create `tests/test_agent_script_profiles.py` with:

```python
import unittest

from core.agent.capabilities.script_profiles import (
    build_script_capability_profile,
    compact_capability_profile,
    profile_hash,
)


class ScriptCapabilityProfileTests(unittest.TestCase):
    def test_profile_extracts_manifest_and_script_runtime_signals(self):
        adapter = {
            "id": "weak-adapter",
            "name": "运营助手",
            "description": "内部运营自动化",
            "entry_url": "https://fmp.semirapp.com/web/index#/home/file",
        }
        task = {
            "id": "task_01",
            "name": "执行任务",
            "description": "按款号下载云盘图片并导出结果",
            "script": "task.js",
            "skip_auth": False,
            "browser_workspace": True,
            "params": [
                {"id": "cloud_path", "type": "text", "required": True, "label": "云盘路径"},
                {"id": "item_codes", "type": "textarea", "required": True, "label": "款号"},
            ],
            "output": [{"type": "excel", "filename": "下载结果_{timestamp}.xlsx"}],
            "risk": {"level": "L2"},
        }
        script = b"""
        const params = window.__CRAWSHRIMP_PARAMS__ || {}
        const cloudPath = params.cloud_path
        const codes = String(params.item_codes || '').split(/\\n+/)
        return { action: 'download_urls', items: urls, next_phase: 'finalize' }
        return { action: 'complete', data: rows }
        """

        profile = build_script_capability_profile(
            adapter,
            task,
            executable_files={"task.js": script},
            manifest_sha256="sha256-manifest",
        )

        self.assertEqual(profile["capability_id"], "script:weak-adapter/task_01")
        self.assertIn("download", profile["supported_actions"])
        self.assertIn("item_code", profile["supported_entities"])
        self.assertIn("cloud_path", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("item_codes", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("download_urls", profile["runtime_actions"])
        self.assertIn("complete", profile["success_signals"])
        self.assertIn("file_folder", [item["type"] for item in profile["outputs"]])
        self.assertIn("spreadsheet", [item["type"] for item in profile["outputs"]])
        self.assertIn("logged_in_browser_session", profile["preconditions"])
        self.assertTrue(profile["evidence"])
        self.assertEqual(profile["fingerprints"]["manifest_sha256"], "sha256-manifest")
        self.assertTrue(profile_hash(profile))

    def test_compact_profile_keeps_ai_useful_fields_without_raw_source(self):
        profile = build_script_capability_profile(
            {"id": "a", "name": "A"},
            {
                "id": "t",
                "name": "下载图片",
                "description": "按款号下载图片",
                "script": "task.js",
                "params": [{"id": "item_codes", "required": True}],
                "output": [],
            },
            executable_files={"task.js": b"const secret='authorization: Bearer abc'; return { action: 'download_urls' }"},
        )

        compact = compact_capability_profile(profile)

        self.assertIn("purpose_summary", compact)
        self.assertIn("supported_actions", compact)
        self.assertNotIn("raw_source", compact)
        self.assertNotIn("Bearer abc", str(compact))
        self.assertNotIn("authorization", str(compact).lower())
```

- [ ] **Step 2: Run the tests and confirm they fail because the module is missing**

Run:

```bash
python -m pytest tests/test_agent_script_profiles.py -q
```

Expected: FAIL with `ModuleNotFoundError: No module named 'core.agent.capabilities.script_profiles'`.

- [ ] **Step 3: Implement the minimal deterministic profiler**

Create `core/agent/capabilities/script_profiles.py` with these responsibilities:

```python
from __future__ import annotations

import hashlib
import json
import re
from typing import Any


SECRET_RE = re.compile(r"(authorization|bearer\s+[a-z0-9._-]+|cookie|set-cookie|token\s*[:=])", re.I)
ABS_PATH_RE = re.compile(r"(/Users/[^\\s'\"`]+|[A-Za-z]:\\\\[^\\s'\"`]+)")


def _get(obj: object, key: str, default: Any = "") -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _uniq(values: list[str]) -> list[str]:
    out: list[str] = []
    for value in values:
        item = str(value or "").strip()
        if item and item not in out:
            out.append(item)
    return out


def scrub_profile_text(value: object) -> object:
    if isinstance(value, dict):
        return {str(k): scrub_profile_text(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_profile_text(v) for v in value]
    text = str(value or "")
    text = SECRET_RE.sub("[redacted-secret]", text)
    text = ABS_PATH_RE.sub("[redacted-path]", text)
    return text[:500]


def _safe_source_text(executable_files: dict[str, bytes] | None) -> str:
    chunks: list[str] = []
    for path, content in sorted((executable_files or {}).items()):
        if not str(path).endswith((".js", ".mjs", ".cjs")):
            continue
        text = bytes(content).decode("utf-8", errors="ignore")
        if len(text) > 250_000:
            text = text[:250_000]
        chunks.append(text)
    return "\\n".join(chunks)


def _param_rows(task: object) -> list[dict]:
    rows: list[dict] = []
    for item in _get(task, "params", []) or []:
        row = item if isinstance(item, dict) else getattr(item, "model_dump", lambda **_: {})()
        param_id = str(row.get("id") or "").strip()
        if param_id:
            rows.append({
                "id": param_id,
                "type": str(row.get("type") or "text"),
                "label": scrub_profile_text(row.get("label") or param_id),
                "required": bool(row.get("required")),
                **({"default": row.get("default")} if "default" in row else {}),
            })
    return rows


def _supported_actions(text: str, manifest_text: str) -> list[str]:
    source = f"{manifest_text}\\n{text}".lower()
    actions: list[str] = []
    if re.search(r"search|查询|搜索|检索|find|match", source):
        actions.append("search")
    if re.search(r"download_urls|download_clicks|下载|打包|zip|保存", source):
        actions.append("download")
    if re.search(r"excel|xlsx|csv|导出|报表", source):
        actions.append("export")
    if re.search(r"upload|上传|发布", source):
        actions.append("upload")
    if re.search(r"analysis|analyze|分析|报告|评分", source):
        actions.append("analyze")
    return _uniq(actions or ["operate"])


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
    manifest_text = " ".join(str(_get(obj, key) or "") for obj in (adapter, task) for key in ("id", "name", "description", "entry_url"))
    params = _param_rows(task)
    actions = _supported_actions(source_text, manifest_text)
    runtime_actions = _uniq(re.findall(r"action\\s*:\\s*['\\\"]([a-zA-Z0-9_]+)['\\\"]", source_text))
    outputs = []
    output_text = str(_get(task, "output", []) or "")
    if "download" in actions:
        outputs.append({"type": "file_folder", "delivery": ["chat_attachment", "local_path"]})
    if re.search(r"excel|xlsx|csv", output_text, re.I):
        outputs.append({"type": "spreadsheet", "delivery": ["chat_attachment", "data_tool"]})
    profile = {
        "schema_version": "script-capability-profile/v1",
        "capability_id": f"script:{adapter_id}/{task_id}",
        "source": "script",
        "adapter_id": adapter_id,
        "task_id": task_id,
        "label": scrub_profile_text(_get(task, "name") or task_id),
        "purpose_summary": scrub_profile_text(_get(task, "description") or _get(task, "name") or task_id),
        "platform_aliases": _uniq([adapter_id, str(_get(adapter, "name") or "")]),
        "supported_actions": actions,
        "supported_entities": _uniq(["item_code" for p in params if p["id"] in {"item_codes", "skc_codes", "spu_codes"}]),
        "required_inputs": [p for p in params if p.get("required")],
        "optional_inputs": [p for p in params if not p.get("required")],
        "outputs": outputs or [{"type": "task_result", "delivery": ["message"]}],
        "runtime_actions": runtime_actions,
        "success_signals": [item for item in runtime_actions if item in {"complete", "download_urls", "download_clicks", "next_phase"}],
        "preconditions": [] if bool(_get(task, "skip_auth", False)) else ["logged_in_browser_session"],
        "browser_requirements": {
            "browser_workspace": bool(_get(task, "browser_workspace", False)),
            "entry_url": scrub_profile_text(_get(task, "entry_url") or _get(adapter, "entry_url") or ""),
        },
        "side_effects": ["read_remote", "download_local"] if "download" in actions else ["read_remote"],
        "risk": str((_get(task, "risk", {}) or {}).get("level") if isinstance(_get(task, "risk", {}), dict) else _get(task, "risk", "L2") or "L2"),
        "limitations": [],
        "examples": _uniq([str(_get(task, "name") or ""), str(_get(task, "description") or "")]),
        "evidence": [
            {"source": "manifest", "field": "description", "value": scrub_profile_text(_get(task, "description") or "")},
            {"source": "script", "field": "runtime_actions", "value": runtime_actions},
        ],
        "fingerprints": {
            "manifest_sha256": str(manifest_sha256 or ""),
            "script_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        },
    }
    return scrub_profile_text(profile)


def compact_capability_profile(profile: dict) -> dict:
    return {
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


def profile_hash(profile: dict) -> str:
    body = json.dumps(profile, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(body).hexdigest()
```

- [ ] **Step 4: Run the profile unit tests**

Run:

```bash
python -m pytest tests/test_agent_script_profiles.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit the schema/extractor slice**

Run:

```bash
git add core/agent/capabilities/script_profiles.py tests/test_agent_script_profiles.py
git commit -m "Add script capability profiler"
```

Expected: one local commit containing only the profiler and tests.

---

### Task 2: Add Semir Golden Profile And Safety Tests

**Files:**
- Modify: `tests/test_agent_script_profiles.py`

**Interfaces:**
- Consumes: `build_script_capability_profile(...)`
- Consumes: real adapter files under `adapters/semir-cloud-drive/`
- Produces: coverage for the user's Semir cloud-drive acceptance target.

- [ ] **Step 1: Add real Semir golden tests**

Append to `tests/test_agent_script_profiles.py`:

```python
from pathlib import Path
from core import adapter_loader


class SemirGoldenProfileTests(unittest.TestCase):
    def test_semir_batch_image_download_profile_explains_actual_capability(self):
        adapter = next(item for item in adapter_loader.scan_all() if getattr(item, "id", "") == "semir-cloud-drive")
        task = next(item for item in adapter.tasks if item.id == "batch_image_download")
        adapter_dir = adapter_loader.get_adapter_dir("semir-cloud-drive")
        script_bytes = (Path(adapter_dir) / "batch-image-download.js").read_bytes()

        profile = build_script_capability_profile(
            adapter,
            task,
            executable_files={"batch-image-download.js": script_bytes},
        )

        joined = str(profile)
        self.assertIn("script:semir-cloud-drive/batch_image_download", profile["capability_id"])
        self.assertIn("search", profile["supported_actions"])
        self.assertIn("download", profile["supported_actions"])
        self.assertIn("item_code", profile["supported_entities"])
        self.assertIn("cloud_path", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("item_codes", [item["id"] for item in profile["required_inputs"]])
        self.assertIn("download_urls", profile["runtime_actions"])
        self.assertIn("next_phase", profile["runtime_actions"])
        self.assertIn("complete", profile["runtime_actions"])
        self.assertTrue(profile["browser_requirements"]["browser_workspace"])
        self.assertIn("file_folder", [item["type"] for item in profile["outputs"]])
        self.assertIn("spreadsheet", [item["type"] for item in profile["outputs"]])
        self.assertIn("logged_in_browser_session", profile["preconditions"])
        self.assertNotIn("/Users/", joined)
        self.assertNotIn("authorization", joined.lower())

    def test_mop_cloud_folder_profile_does_not_claim_semir_platform(self):
        adapter = next(item for item in adapter_loader.scan_all() if getattr(item, "id", "") == "mop-ops-assistant")
        task = next(item for item in adapter.tasks if item.id == "cloud_folder_download")
        profile = build_script_capability_profile(adapter, task, executable_files={})

        self.assertNotIn("semir-cloud-drive", profile["platform_aliases"])
        self.assertNotIn("森马云盘", str(profile["platform_aliases"]))
```

- [ ] **Step 2: Run the Semir golden tests**

Run:

```bash
python -m pytest tests/test_agent_script_profiles.py::SemirGoldenProfileTests -q
```

Expected: PASS, and the profile explicitly describes Semir download by `cloud_path` and `item_codes`.

- [ ] **Step 3: Commit the golden tests**

Run:

```bash
git add tests/test_agent_script_profiles.py
git commit -m "Cover Semir script capability profile"
```

Expected: one local commit containing only the golden profile tests.

---

### Task 3: Feed Profiles Into Capability Atoms And Gateway Search/Inspect

**Files:**
- Modify: `core/agent/capabilities/capability_atoms.py`
- Modify: `core/agent/capabilities/scripts.py`
- Modify: `tests/test_agent_capability_atoms.py`
- Modify: `tests/test_agent_script_catalog.py`
- Modify: `tests/test_agent_search_truncation.py`

**Interfaces:**
- Produces: `task_to_capability_atom(adapter, task, profile: dict | None = None) -> dict`
- Produces: `ScriptCapabilities.search(...).top_hits[*].capability_profile`
- Produces: `ScriptCapabilities.inspect(...).capability_profile`
- Consumes: `build_script_capability_profile`, `compact_capability_profile`, and `profile_hash`.

- [ ] **Step 1: Write failing tests for profile-aware atoms and tool payloads**

Update `tests/test_agent_capability_atoms.py`:

```python
def test_atom_uses_profile_actions_outputs_and_examples(self):
    adapter, task = find_task("semir-cloud-drive", "batch_image_download")
    profile = {
        "capability_id": "script:semir-cloud-drive/batch_image_download",
        "platform_aliases": ["semir-cloud-drive", "森马云盘"],
        "supported_actions": ["search", "download"],
        "supported_entities": ["item_code", "image_folder"],
        "required_inputs": [{"id": "item_codes", "type": "textarea", "required": True}],
        "optional_inputs": [{"id": "mode", "type": "radio", "required": False, "default": "current"}],
        "outputs": [{"type": "file_folder", "delivery": ["chat_attachment"]}],
        "preconditions": ["logged_in_browser_session"],
        "side_effects": ["read_remote", "download_local"],
        "risk": "L2",
        "examples": ["下载款号 208326102205 的模拍原图和平拍原图"],
    }

    atom = task_to_capability_atom(adapter, task, profile=profile)

    self.assertIn("download", atom["action_atoms"])
    self.assertIn("item_code", atom["object_atoms"])
    self.assertIn("item_codes", [item["id"] for item in atom["input_atoms"]])
    self.assertIn("file_folder", [item["type"] for item in atom["output_atoms"]])
    self.assertIn("208326102205", " ".join(atom["examples"]))
```

Update `tests/test_agent_script_catalog.py`:

```python
def test_search_top_hits_include_compact_capability_profile(self):
    with tempfile.TemporaryDirectory() as tmp:
        store = AgentStore(Path(tmp) / "agent.db")
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        scripts = ScriptCapabilities(
            store,
            catalog_provider=adapter_loader.scan_all,
            execution_snapshot_provider=lambda adapter, task: scripts_module.capture_installed_task_execution_snapshot(adapter, task),
        )
        result = scripts.search(session["session_id"], "森马云盘 下载 款号")
        semir = next(item for item in result["top_hits"] if item["adapter_id"] == "semir-cloud-drive" and item["task_id"] == "batch_image_download")

        self.assertIn("capability_profile", semir)
        self.assertIn("purpose_summary", semir["capability_profile"])
        self.assertIn("download", semir["capability_profile"]["supported_actions"])
        self.assertNotIn("raw_source", semir["capability_profile"])
```

Add an inspect assertion in the same file:

```python
def test_inspect_returns_full_safe_capability_profile(self):
    with tempfile.TemporaryDirectory() as tmp:
        store = AgentStore(Path(tmp) / "agent.db")
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)
        search = scripts.search(session["session_id"], "semir-cloud-drive batch_image_download")
        inspected = scripts.inspect(session["session_id"], search["search_token"], "semir-cloud-drive", "batch_image_download")

        self.assertIn("capability_profile", inspected)
        self.assertIn("profile_hash", inspected)
        self.assertIn("download_urls", inspected["capability_profile"]["runtime_actions"])
        self.assertNotIn("/Users/", str(inspected["capability_profile"]))
```

- [ ] **Step 2: Run targeted tests and confirm failures**

Run:

```bash
python -m pytest tests/test_agent_capability_atoms.py tests/test_agent_script_catalog.py::AgentScriptCatalogTests -q
```

Expected: FAIL because `task_to_capability_atom(..., profile=...)`, `capability_profile`, and `profile_hash` are not wired.

- [ ] **Step 3: Modify atom extraction**

In `core/agent/capabilities/capability_atoms.py`:

- Change `task_to_capability_atom(adapter, task)` to `task_to_capability_atom(adapter, task, profile: dict | None = None)`.
- If `profile` exists, prefer:
  - `platform_atoms` from `profile["platform_aliases"]`
  - `action_atoms` from `profile["supported_actions"]`
  - `object_atoms` from `profile["supported_entities"]`
  - `input_atoms` from `required_inputs + optional_inputs`
  - `output_atoms` from `profile["outputs"]`
  - `preconditions`, `side_effects`, `risk`, `examples` from profile
- Keep current regex fallback when profile is absent.

- [ ] **Step 4: Modify `ScriptCapabilities` profile construction**

In `core/agent/capabilities/scripts.py`:

- Import `build_script_capability_profile`, `compact_capability_profile`, and `profile_hash`.
- Add helper `_profile_from_snapshot(adapter, task, snapshot) -> dict`.
- In `search`, after `_capture_catalog`, build the profile from `snapshots[(adapter_id, task_id)]`.
- Call `task_to_capability_atom(adapter, task, profile=profile)`.
- Add `capability_profile: compact_capability_profile(profile)` to visible `results` and `top_hits`.
- In `inspect`, rebuild the same profile, add full safe `capability_profile` and `profile_hash` to the returned payload, and save `profile_hash` in `capability_ref.payload`.

- [ ] **Step 5: Keep public DTO safe**

Update `tests/test_agent_search_truncation.py` so the public event keeps compact profile fields but still drops raw `result`:

```python
self.assertIn("capability_profile", payload["top_hits"][0])
self.assertNotIn("raw_source", str(payload["top_hits"][0]["capability_profile"]))
```

If this fails, update `core/agent/event_dto.py` to pass through only `capability_profile` safe fields from `top_hits`.

- [ ] **Step 6: Run Gateway profile payload tests**

Run:

```bash
python -m pytest tests/test_agent_capability_atoms.py tests/test_agent_script_catalog.py tests/test_agent_search_truncation.py -q
```

Expected: PASS.

- [ ] **Step 7: Commit Gateway profile wiring**

Run:

```bash
git add core/agent/capabilities/capability_atoms.py core/agent/capabilities/scripts.py core/agent/event_dto.py tests/test_agent_capability_atoms.py tests/test_agent_script_catalog.py tests/test_agent_search_truncation.py
git commit -m "Expose safe script capability profiles"
```

Expected: one local commit containing profile-aware search/inspect behavior.

---

### Task 4: Teach Capability Broker To Use Profiles Instead Of Keyword Scores

**Files:**
- Modify: `app/agent-worker/src/capabilityBroker.mjs`
- Modify: `app/agent-worker/src/capabilityBroker.test.mjs`

**Interfaces:**
- Consumes: `hit.capability_profile`
- Preserves: `resolveCapabilityFit(intent, searchResult) -> CapabilityFit`
- Preserves: `pickHitFromFit(searchResult, fit) -> hit | null`

- [ ] **Step 1: Add Broker tests for profile-first matching**

Append to `app/agent-worker/src/capabilityBroker.test.mjs`:

```js
test('resolveCapabilityFit can match a weakly named script through capability_profile', () => {
  const intent = parseTaskIntent('帮我在森马云盘下载款号 208326102205 的模拍原图')
  const searchResult = {
    top_hits: [{
      adapter_id: 'weak-adapter',
      task_id: 'task_01',
      score: 1,
      capability_atom: {
        capability_id: 'script:weak-adapter/task_01',
        platform_atoms: [],
        action_atoms: [],
        object_atoms: [],
        output_atoms: [],
        risk: 'L2',
      },
      capability_profile: {
        capability_id: 'script:weak-adapter/task_01',
        purpose_summary: '按款号在森马云盘下载图片文件夹',
        platform_aliases: ['semir-cloud-drive', '森马云盘'],
        supported_actions: ['search', 'download'],
        supported_entities: ['item_code', 'image_folder'],
        outputs: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
        required_inputs: [{ id: 'cloud_path', required: true }, { id: 'item_codes', required: true }],
        risk: 'L2',
      },
    }],
  }

  const fit = resolveCapabilityFit(intent, searchResult)

  assert.equal(fit.fit, 'fully_satisfies')
  assert.equal(fit.capability_id, 'script:weak-adapter/task_01')
  assert.match(fit.reason, /能力画像|profile|森马云盘/)
})

test('resolveCapabilityFit explains missing analyze capability from profile', () => {
  const intent = parseTaskIntent('下载森马云盘款号 208326102205 的模拍原图，并自动生成主图评分报告')
  const fit = resolveCapabilityFit(intent, {
    top_hits: [{
      adapter_id: 'semir-cloud-drive',
      task_id: 'batch_image_download',
      capability_profile: {
        capability_id: 'script:semir-cloud-drive/batch_image_download',
        platform_aliases: ['semir-cloud-drive', '森马云盘'],
        supported_actions: ['search', 'download'],
        supported_entities: ['item_code', 'image_folder'],
        outputs: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
        risk: 'L2',
      },
    }],
  })

  assert.equal(fit.fit, 'partially_satisfies')
  assert.deepEqual(fit.missing_capabilities, ['analyze'])
  assert.equal(fit.next_action, 'ask_user')
})
```

- [ ] **Step 2: Run Broker tests and confirm failure**

Run:

```bash
node --test app/agent-worker/src/capabilityBroker.test.mjs
```

Expected: FAIL because Broker ignores `capability_profile`.

- [ ] **Step 3: Implement profile-aware scoring**

In `app/agent-worker/src/capabilityBroker.mjs`:

- Add `profileFromHit(hit)` to read `hit.capability_profile || hit.capabilityProfile || {}`.
- Merge atom/profile fields in scoring:
  - platform candidates: `atom.platform_atoms + profile.platform_aliases`
  - action candidates: `atom.action_atoms + profile.supported_actions`
  - object candidates: `atom.object_atoms + profile.supported_entities`
  - output candidates: `atom.output_atoms + profile.outputs`
  - risk: `profile.risk || atom.risk || 'L2'`
- Keep the existing `fully_satisfies / partially_satisfies / no_match` semantics.
- In `reason`, mention `能力画像` when profile fields materially contributed to the match.

- [ ] **Step 4: Run Broker tests**

Run:

```bash
node --test app/agent-worker/src/capabilityBroker.test.mjs
```

Expected: PASS.

- [ ] **Step 5: Commit Broker profile matching**

Run:

```bash
git add app/agent-worker/src/capabilityBroker.mjs app/agent-worker/src/capabilityBroker.test.mjs
git commit -m "Use script profiles in capability broker"
```

Expected: one local commit containing only Worker Broker profile matching.

---

### Task 5: Add Full-Catalog Standalone Profile Matrix

**Files:**
- Create: `scripts/agent-script-capability-profile-matrix.py`
- Create: `docs/superpowers/verification/agent-script-capability-profile-report.schema.json`
- Modify: `tests/test_agent_full_catalog_matrix.py`

**Interfaces:**
- Produces CLI: `python scripts/agent-script-capability-profile-matrix.py --write-report docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json`
- Produces report fields: `generated_at`, `total_tasks`, `profile_ok`, `failures`, `weak_profiles`, `profiles`
- Consumes: `adapter_loader.scan_all()`, `capture_installed_task_execution_snapshot`, `build_script_capability_profile`.

- [ ] **Step 1: Write the report schema**

Create `docs/superpowers/verification/agent-script-capability-profile-report.schema.json`:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["generated_at", "total_tasks", "profile_ok", "failures", "profiles"],
  "properties": {
    "generated_at": { "type": "string" },
    "total_tasks": { "type": "integer", "minimum": 1 },
    "profile_ok": { "type": "boolean" },
    "failures": { "type": "array", "items": { "type": "string" } },
    "weak_profiles": { "type": "array", "items": { "type": "string" } },
    "profiles": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["adapter_id", "task_id", "capability_id", "profile_hash", "supported_actions", "outputs"],
        "properties": {
          "adapter_id": { "type": "string" },
          "task_id": { "type": "string" },
          "capability_id": { "type": "string" },
          "profile_hash": { "type": "string" },
          "purpose_summary": { "type": "string" },
          "supported_actions": { "type": "array", "items": { "type": "string" } },
          "supported_entities": { "type": "array", "items": { "type": "string" } },
          "outputs": { "type": "array" },
          "preconditions": { "type": "array", "items": { "type": "string" } }
        }
      }
    }
  }
}
```

- [ ] **Step 2: Write the standalone matrix script**

Create `scripts/agent-script-capability-profile-matrix.py` with:

```python
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from core import adapter_loader
from core.agent.capabilities.script_profiles import build_script_capability_profile, profile_hash
from core.agent.capabilities.scripts import capture_installed_task_execution_snapshot


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def build_report() -> dict:
    rows = []
    failures = []
    weak = []
    for adapter in adapter_loader.scan_all() or []:
        adapter_id = str(_get(adapter, "id") or "")
        for task in _get(adapter, "tasks", []) or []:
            task_id = str(_get(task, "id") or "")
            try:
                snapshot = capture_installed_task_execution_snapshot(adapter, task)
                profile = build_script_capability_profile(
                    adapter,
                    task,
                    executable_files=dict(snapshot.executable_files),
                    manifest_sha256=snapshot.manifest_sha256,
                )
                row = {
                    "adapter_id": adapter_id,
                    "task_id": task_id,
                    "capability_id": profile["capability_id"],
                    "profile_hash": profile_hash(profile),
                    "purpose_summary": profile.get("purpose_summary") or "",
                    "supported_actions": profile.get("supported_actions") or [],
                    "supported_entities": profile.get("supported_entities") or [],
                    "outputs": profile.get("outputs") or [],
                    "preconditions": profile.get("preconditions") or [],
                }
                if not row["supported_actions"] or not row["outputs"]:
                    weak.append(f"{adapter_id}/{task_id}")
                text = json.dumps(row, ensure_ascii=False)
                if "/Users/" in text or "authorization" in text.lower() or "cookie" in text.lower():
                    failures.append(f"{adapter_id}/{task_id}: profile leaked sensitive text")
                rows.append(row)
            except Exception as exc:  # noqa: BLE001 - matrix must collect every failure
                failures.append(f"{adapter_id}/{task_id}: {exc}")
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_tasks": len(rows) + len([f for f in failures if ": " in f]),
        "profile_ok": not failures,
        "failures": failures,
        "weak_profiles": weak,
        "profiles": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write-report", default="")
    args = parser.parse_args()
    report = build_report()
    body = json.dumps(report, ensure_ascii=False, indent=2)
    if args.write_report:
        path = Path(args.write_report)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
    print(body)
    return 0 if report["profile_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 3: Add catalog matrix assertions**

In `tests/test_agent_full_catalog_matrix.py`, extend the matrix record to include `capability_profile_ok` and assert:

```python
profile = build_script_capability_profile(adapter, task)
record["capability_profile_ok"] = bool(
    profile.get("purpose_summary")
    and profile.get("supported_actions")
    and profile.get("outputs")
)
self.assertNotIn("/Users/", json.dumps(profile, ensure_ascii=False))
```

Import `build_script_capability_profile` from `core.agent.capabilities.script_profiles`.

- [ ] **Step 4: Run the standalone profile matrix**

Run:

```bash
python scripts/agent-script-capability-profile-matrix.py --write-report docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json
```

Expected:

- exit code `0`
- `profile_ok: true`
- `total_tasks >= 60`
- Semir `batch_image_download` row contains `download` action and `file_folder` output
- no `/Users/`, `authorization`, or `cookie` leaks in the report

- [ ] **Step 5: Validate matrix tests**

Run:

```bash
python -m pytest tests/test_agent_full_catalog_matrix.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit the matrix verification slice**

Run:

```bash
git add scripts/agent-script-capability-profile-matrix.py docs/superpowers/verification/agent-script-capability-profile-report.schema.json tests/test_agent_full_catalog_matrix.py docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json
git commit -m "Add script capability profile matrix"
```

Expected: one local commit containing the standalone verifier, schema, report, and matrix test extension.

---

### Task 6: Update AI-Facing Guidance For Manifest+Script Understanding

**Files:**
- Modify: `core/agent/tool_harness.py`
- Modify: `tests/test_agent_full_catalog_matrix.py`

**Interfaces:**
- Consumes: `capability_profile` from `scripts.search` and `scripts.inspect`
- Produces: system/tool guidance that tells the AI to use profiles as capability evidence before choosing or rejecting a script.

- [ ] **Step 1: Add guidance assertions**

In `tests/test_agent_full_catalog_matrix.py`, extend `DualCapabilitySolidificationTests.test_script_orchestration_surface_and_prompt_closed_loop`:

```python
self.assertIn("capability_profile", prompt)
self.assertIn("manifest", prompt.lower())
self.assertIn("脚本文件", prompt)
self.assertIn("不要只按脚本名称关键词", prompt)
```

- [ ] **Step 2: Run the prompt test and confirm failure**

Run:

```bash
python -m pytest tests/test_agent_full_catalog_matrix.py::DualCapabilitySolidificationTests::test_script_orchestration_surface_and_prompt_closed_loop -q
```

Expected: FAIL until the prompt guidance is updated.

- [ ] **Step 3: Update `core/agent/tool_harness.py` guidance**

Add the following policy to the script catalog/orchestration prompt text:

```text
脚本能力判断必须优先读取 Gateway 返回的 capability_profile：
1. scripts_search 的 top_hits 只用于候选召回，不等于可执行结论。
2. 执行前必须 scripts_inspect，读取 manifest+脚本文件生成的 capability_profile。
3. 判断脚本是否满足用户目标时，比较 supported_actions、supported_entities、required_inputs、outputs、preconditions、side_effects、limitations。
4. 不要只按脚本名称关键词选脚本；如果 profile 只能部分满足，必须说明差距并询问用户是否执行可完成部分或进入探查/编写。
5. 不要要求模型读取原始脚本源码；Gateway 已经把安全摘要放入 capability_profile。
```

- [ ] **Step 4: Run prompt and catalog tests**

Run:

```bash
python -m pytest tests/test_agent_full_catalog_matrix.py::DualCapabilitySolidificationTests -q
```

Expected: PASS.

- [ ] **Step 5: Commit AI guidance update**

Run:

```bash
git add core/agent/tool_harness.py tests/test_agent_full_catalog_matrix.py
git commit -m "Guide agent to use script capability profiles"
```

Expected: one local commit containing only prompt/test changes.

---

### Task 7: Final Verification And L2 Readiness

**Files:**
- Read: `docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json`
- Optional modify only if a verified bug appears in earlier tasks.

**Interfaces:**
- Consumes all previous task outputs.
- Produces final local verification evidence.

- [ ] **Step 1: Run Python profile and catalog tests**

Run:

```bash
python -m pytest tests/test_agent_script_profiles.py tests/test_agent_capability_atoms.py tests/test_agent_script_catalog.py tests/test_agent_search_truncation.py tests/test_agent_full_catalog_matrix.py -q
```

Expected: PASS.

- [ ] **Step 2: Run Worker Broker tests**

Run:

```bash
node --test app/agent-worker/src/capabilityBroker.test.mjs
```

Expected: PASS.

- [ ] **Step 3: Regenerate standalone report**

Run:

```bash
python scripts/agent-script-capability-profile-matrix.py --write-report docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json
```

Expected: PASS exit code and `profile_ok: true`.

- [ ] **Step 4: Spot-check the Semir profile row**

Run:

```bash
python - <<'PY'
import json
from pathlib import Path
report = json.loads(Path("docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json").read_text())
row = next(item for item in report["profiles"] if item["adapter_id"] == "semir-cloud-drive" and item["task_id"] == "batch_image_download")
assert "download" in row["supported_actions"], row
assert any(out["type"] == "file_folder" for out in row["outputs"]), row
assert "script:semir-cloud-drive/batch_image_download" == row["capability_id"], row
print(json.dumps(row, ensure_ascii=False, indent=2))
PY
```

Expected: printed row proves AI-visible profile says the script downloads Semir cloud-drive image folders and returns files/spreadsheets.

- [ ] **Step 5: Record L2 readiness, not L2 completion**

Only after the profile work passes L0/L1, run real Electron L2 separately if the safe account, allowlist target, active Agent session, browser binding, and Electron window identity are confirmed. Until then, report: profile L0/L1 passed; L2 real Browser Workspace not run in this plan.

- [ ] **Step 6: Commit final verification artifacts if changed**

Run:

```bash
git add docs/superpowers/verification/2026-07-14-agent-script-capability-profiles.json
git commit -m "Record script capability profile verification"
```

Expected: commit only if the report changed after final verification.

---

## Self-Review Checklist

- [ ] The plan makes the AI understand scripts through `manifest.yaml` plus script files, not through script-name keyword matching.
- [ ] New scripts are covered by full-catalog scanning and fingerprint-based profile regeneration.
- [ ] Gateway remains the only component reading script files and exposing safe summaries.
- [ ] Search returns compact profile evidence; inspect returns fuller safe profile evidence.
- [ ] Broker can match weakly named scripts from profile fields.
- [ ] Semir `208326102205`-style download flow has a golden profile test.
- [ ] Negative platform claims are tested so MOP cloud folder does not become Semir.
- [ ] The standalone matrix provides a repeatable script for full-repo experiments.
- [ ] No step requires subagents.
- [ ] No step claims L2 real Electron completion without running the gated L2 acceptance.
