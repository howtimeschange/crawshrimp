# Crawshrimp General Agent P0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build P0 of the Crawshrimp general agent platform: new-backend onboarding plus the minimum Grok-like workspace/shell autonomy layer needed to read files, patch/write controlled workspace files, execute shell commands, show permission/diff/shell cards, and keep every side effect auditable through Gateway events.

**Architecture:** Keep Crawshrimp’s Electron chat UI, Python/FastAPI Gateway, SQLite `AgentStore`, Pi-compatible worker loop, Browser Workspace, and existing adapter/task engine. Add a narrow TrustProfile + PermissionRequest control plane, then route `workspace.*` and `shell.*` tools through Gateway so the agent gains real autonomy without bypassing audit, denied paths, checkpoints, approvals, or Browser Binding.

**Tech Stack:** Python 3 + FastAPI + SQLite + `unittest`; Node ESM worker modules + `node --test`; Vue 3 renderer components and reducer tests; existing `scripts.search -> scripts.inspect -> scripts.run`, `browser.observe`, `author.*`, Browser Workspace, and Agent event DTOs.

## Global Constraints

- Branch: `codex/agent-browser-workspace`.
- Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`.
- Do not use Grok Build as Crawshrimp’s product shell; use its agent/tool/workspace/sandbox designs as reference.
- Do not remove the Crawshrimp Gateway; Gateway becomes the permission, audit, event, checkpoint, and tool execution control plane.
- P0 scope is new-backend onboarding plus minimum workspace/shell autonomy. Do not implement scheduled crawling, heartbeat, FTS/vector memory, hook runner, CI/headless mode, or business-specific SKU/AI-production agents in this plan.
- UI remains conversation-first. Do not introduce a separate operations workbench; Permission, Shell, Diff, Goal, Plan, Capability Match, Explore Review, and Ops Review are inline chat cards.
- Browser Workspace opens only for browser work. Shell/file work is shown in conversation cards.
- Worker must not directly access CDP, filesystem, shell, adapter directories, secrets, or runtime paths. All side effects go through Gateway tools.
- `operator_safe` does not expose shell/write/edit by default. `developer_workspace` exposes them with permission. `trusted_project` can remember session/project grants. `restricted_prod` blocks shell and arbitrary file write.
- Denied paths cover `.env`, keychain-like secrets, SSH keys, API tokens, cookies, browser profiles, system directories, and production export directories unless explicitly allowlisted.
- Do not start existing backend/frontend/Electron development services while implementing tests. If a live L2 is later authorized, use independent ports, independent `data_root`, independent Electron user-data, and a temporary repository/worktree.
- Preserve unrelated untracked runtime directories such as `.electron-user-data-agent-browser-electron-l2-live/`.

---

## Scope Check

The spec covers a multi-phase platform. This plan intentionally implements only P0:

- Goal/skill/capability/public trace minimum for the “这个页面以后要能自动导出” onboarding path.
- TrustProfile and permission DTOs.
- Workspace read/list/grep/apply-patch/write/diff/checkpoint primitives.
- Shell foreground execution with timeout, output limit, denied-path scanning, and persisted task record.
- Gateway tool registry and worker compatibility for `workspace.*` and `shell.*`.
- Renderer projection for Permission, Shell, and Diff cards.
- FakeRuntimeBridge / unit / reducer verification.

The following need separate plans after P0 is green:

- P1 full workspace autonomy: background shell, kill/task_output lifecycle, command/http hooks, project-level policy editor, rollback UX.
- P2 memory: persistent OpsMemory, FTS/vector, confidence/expiry, user memory management.
- P3 scheduled crawling + heartbeat.
- P4 multi-capability workflows.
- P5 business agents.

## File Map

Create:

- `core/agent/trust.py` — TrustProfile, PermissionRequest, permission decisions, denied-path classifier, command risk classifier.
- `core/agent/workspace.py` — WorkspaceService: root resolution, safe path checks, read/list/grep/apply patch/write/diff/checkpoint helpers.
- `core/agent/workspace_tools.py` — Gateway-facing handlers for `workspace.read_file`, `workspace.list_dir`, `workspace.grep`, `workspace.apply_patch`, `workspace.write_file`, `workspace.diff`.
- `core/agent/shell.py` — ShellService: command validation, subprocess execution, output truncation, redaction, shell-task persistence contract.
- `core/agent/shell_tools.py` — Gateway-facing handlers for `shell.exec`, `shell.kill`, `shell.task_output`.
- `core/agent/goals.py` — P0 goal classifier for onboarding + general task shell/workspace usage.
- `core/agent/skills.py` — versioned skill registry for `general-agent-skill`, `web-onboarding-skill`, `crawshrimp-adapter-skill`, `web-automation-skill`.
- `core/agent/public_trace.py` — helpers to emit safe reasoning/toolchain/permission/diff/shell event payloads.
- `tests/test_agent_trust.py` — trust profile, permission decision, denied-path, and risk tests.
- `tests/test_agent_workspace_tools.py` — workspace tool tests on temp repos.
- `tests/test_agent_shell_tools.py` — shell tool tests with temp HOME/env.
- `tests/test_agent_goals_skills_trace.py` — goal/skill/public trace tests.
- `app/src/renderer/components/AgentPermissionCard.vue` — inline permission card.
- `app/src/renderer/components/AgentShellCard.vue` — inline shell status/output card.
- `app/src/renderer/components/AgentDiffCard.vue` — inline diff/checkpoint card.
- `app/src/renderer/components/AgentPermissionCard.test.js`
- `app/src/renderer/components/AgentShellCard.test.js`
- `app/src/renderer/components/AgentDiffCard.test.js`

Modify:

- `core/agent/models.py` — add Pydantic models for trust/permission/workspace/shell public DTOs.
- `core/agent/store.py` — add tables and methods for trust profiles, permissions, workspace checkpoints/changes, shell tasks.
- `core/agent/tool_registry.py` — register `workspace.*` and `shell.*`, remove the 15-tool cap, and make tool exposure depend on TrustProfile.
- `core/agent/tool_harness.py` — add tool schemas/descriptions and update prompt language from “forbid fake shell” to “use Gateway workspace/shell tools only”.
- `core/agent/service.py` — initialize trust/workspace/shell services, include trust/tool surface in worker bootstrap, dispatch new tools, and block turn completion while permissions/tool tasks are pending.
- `core/api_server.py` — add worker-safe routes only if needed for permission decisions; keep existing `/agent-worker/tools/call` path.
- `app/agent-worker/src/runtimeAdapter.mjs` — allow `workspace_*` and `shell_*` tool names from Gateway, remove old hardcoded shell/file blacklist, keep schema/name validation.
- `app/agent-worker/src/gatewayClient.mjs` — preserve safe error messages for permission denial, denied paths, and shell timeouts.
- `app/src/agentEventDto.js` — allow public payload keys for permission, shell, diff, checkpoint.
- `app/src/renderer/utils/agentWorkbenchState.js` — reduce `permission_request`, `permission_decided`, `shell_task`, `workspace_diff` events.
- `app/src/renderer/utils/agentWorkbenchState.test.js` — reducer coverage.
- `app/src/renderer/components/AgentThread.vue` — render new inline cards.
- `tests/test_agent_tool_harness.py` — update expected tool surface and prompt assertions.
- `tests/test_agent_api.py` — worker/bootstrap/tool-call coverage for new tools.
- `app/agent-worker/src/runtimeAdapter.test.mjs` — worker accepts new tool names and routes them through Gateway.

---

### Task 1: TrustProfile and Permission Store Contracts

**Files:**

- Create: `core/agent/trust.py`
- Create: `tests/test_agent_trust.py`
- Modify: `core/agent/models.py`
- Modify: `core/agent/store.py`
- Test: `tests/test_agent_trust.py`
- Test: `tests/test_agent_store.py`

**Interfaces:**

- Produces: `TrustProfileMode = Literal["operator_safe", "developer_workspace", "trusted_project", "restricted_prod"]`
- Produces: `PermissionDecision = Literal["allow_once", "allow_session", "allow_project", "deny"]`
- Produces: `TrustProfile` with `mode`, `workspace_root`, `writable_roots`, `denied_paths`, `shell_policy`, `network_policy`, `destructive_policy`, `max_runtime_seconds`, `max_output_bytes`, `checkpoint_policy`
- Produces: `PermissionRequest` with `permission_id`, `session_id`, `turn_id`, `tool_call_id`, `tool_name`, `summary`, `input_summary`, `destructive`, `decision`, `scope`
- Produces: `AgentStore.upsert_trust_profile(session_id: str, profile: dict) -> dict`
- Produces: `AgentStore.get_trust_profile(session_id: str) -> dict`
- Produces: `AgentStore.create_permission_request(ticket: dict) -> dict`
- Produces: `AgentStore.decide_permission(permission_id: str, decision: str, scope: str = "once") -> dict`
- Produces: `AgentStore.find_permission_grant(session_id: str, tool_name: str, input_hash: str) -> dict | None`
- Consumes: existing `agent_sessions`, `agent_turns`, `agent_events`, `agent_tool_calls`.

- [ ] **Step 1: Write failing trust/profile tests**

  Create `tests/test_agent_trust.py`:

  ```python
  import tempfile
  import unittest
  from pathlib import Path

  from core.agent.store import AgentStore
  from core.agent.models import ModelRef
  from core.agent.trust import (
      default_trust_profile,
      is_denied_path,
      classify_permission_scope,
      summarize_permission_input,
  )


  class AgentTrustTests(unittest.TestCase):
      def setUp(self):
          self.temp_dir = tempfile.TemporaryDirectory()
          self.root = Path(self.temp_dir.name)
          self.db_path = self.root / "agent-runtime.db"
          self.store = AgentStore(self.db_path)
          self.session = self.store.create_session(
              "auto",
              ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"),
          )
          self.turn = self.store.create_turn(
              self.session["session_id"],
              "这个页面以后要能自动导出",
              "auto",
              self.session["model_ref"],
          )

      def tearDown(self):
          self.temp_dir.cleanup()

      def test_default_operator_safe_blocks_shell_and_file_write(self):
          profile = default_trust_profile("operator_safe", self.root)
          self.assertEqual(profile["mode"], "operator_safe")
          self.assertEqual(profile["shell_policy"], "deny")
          self.assertEqual(profile["destructive_policy"], "approval_required")
          self.assertIn(".env", profile["denied_paths"])

      def test_developer_workspace_allows_workspace_tools_with_approval(self):
          profile = default_trust_profile("developer_workspace", self.root)
          saved = self.store.upsert_trust_profile(self.session["session_id"], profile)
          loaded = self.store.get_trust_profile(self.session["session_id"])

          self.assertEqual(saved["mode"], "developer_workspace")
          self.assertEqual(loaded["workspace_root"], str(self.root.resolve()))
          self.assertEqual(loaded["shell_policy"], "allow_once")
          self.assertTrue(loaded["writable_roots"][0].startswith(str(self.root.resolve())))

      def test_denied_paths_include_env_keys_and_browser_profile(self):
          profile = default_trust_profile("developer_workspace", self.root)

          self.assertTrue(is_denied_path(self.root / ".env", profile))
          self.assertTrue(is_denied_path(self.root / ".ssh" / "id_rsa", profile))
          self.assertTrue(is_denied_path(self.root / "chrome-profile" / "Cookies", profile))
          self.assertFalse(is_denied_path(self.root / "adapters" / "demo" / "task.py", profile))

      def test_permission_request_decision_round_trips(self):
          request = self.store.create_permission_request({
              "session_id": self.session["session_id"],
              "turn_id": self.turn["turn_id"],
              "tool_call_id": "call-shell-1",
              "tool_name": "shell.exec",
              "summary": "Run unit tests",
              "input_hash": "hash-shell-1",
              "input_summary": {"cmd": "python -m unittest tests.test_agent_trust -v"},
              "destructive": False,
          })

          decided = self.store.decide_permission(request["permission_id"], "allow_session", scope="session")
          grant = self.store.find_permission_grant(
              self.session["session_id"],
              "shell.exec",
              "hash-shell-1",
          )

          self.assertEqual(request["decision"], "pending")
          self.assertEqual(decided["decision"], "allow_session")
          self.assertEqual(decided["scope"], "session")
          self.assertEqual(grant["permission_id"], request["permission_id"])

      def test_summarize_permission_input_redacts_sensitive_values(self):
          summary = summarize_permission_input({
              "cmd": "echo hello",
              "env": {"OPENAI_API_KEY": "sk-secret", "SAFE": "1"},
              "cwd": str(self.root),
          })

          self.assertEqual(summary["env"]["OPENAI_API_KEY"], "[redacted]")
          self.assertEqual(summary["env"]["SAFE"], "1")
          self.assertNotIn(str(self.root), str(summary))

      def test_classify_permission_scope_rejects_invalid_values(self):
          self.assertEqual(classify_permission_scope("allow_project"), "project")
          self.assertEqual(classify_permission_scope("allow_session"), "session")
          self.assertEqual(classify_permission_scope("allow_once"), "once")
          with self.assertRaises(ValueError):
              classify_permission_scope("yes")


  if __name__ == "__main__":
      unittest.main()
  ```

- [ ] **Step 2: Run tests to verify they fail**

  Run:

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_trust -v
  ```

  Expected: FAIL with `ModuleNotFoundError: No module named 'core.agent.trust'`.

- [ ] **Step 3: Add trust models**

  Modify `core/agent/models.py` by adding:

  ```python
  from typing import Literal

  TrustProfileMode = Literal["operator_safe", "developer_workspace", "trusted_project", "restricted_prod"]
  PermissionDecision = Literal["pending", "allow_once", "allow_session", "allow_project", "deny"]


  class TrustProfile(BaseModel):
      mode: TrustProfileMode
      workspace_root: str
      writable_roots: list[str] = Field(default_factory=list)
      denied_paths: list[str] = Field(default_factory=list)
      shell_policy: str = "deny"
      network_policy: str = "deny"
      destructive_policy: str = "approval_required"
      max_runtime_seconds: int = 120
      max_output_bytes: int = 20000
      checkpoint_policy: str = "before_write"


  class PermissionRequest(BaseModel):
      permission_id: str = ""
      session_id: str
      turn_id: str
      tool_call_id: str
      tool_name: str
      summary: str
      input_hash: str
      input_summary: dict = Field(default_factory=dict)
      destructive: bool = False
      decision: PermissionDecision = "pending"
      scope: str = "once"
  ```

- [ ] **Step 4: Implement `core/agent/trust.py`**

  Create `core/agent/trust.py`:

  ```python
  from __future__ import annotations

  import hashlib
  import json
  import re
  from pathlib import Path

  SECRET_KEY_PATTERN = re.compile(r"api[_-]?key|token|authorization|password|secret|credential", re.I)


  def _safe_root(root: str | Path) -> Path:
      return Path(root).expanduser().resolve()


  def default_trust_profile(mode: str, workspace_root: str | Path) -> dict:
      root = _safe_root(workspace_root)
      safe_mode = str(mode or "operator_safe").strip()
      if safe_mode not in {"operator_safe", "developer_workspace", "trusted_project", "restricted_prod"}:
          safe_mode = "operator_safe"
      shell_policy = {
          "operator_safe": "deny",
          "developer_workspace": "allow_once",
          "trusted_project": "allow_session",
          "restricted_prod": "deny",
      }[safe_mode]
      network_policy = "allowlist" if safe_mode in {"developer_workspace", "trusted_project"} else "deny"
      writable_roots = [] if safe_mode in {"operator_safe", "restricted_prod"} else [str(root)]
      return {
          "mode": safe_mode,
          "workspace_root": str(root),
          "writable_roots": writable_roots,
          "denied_paths": [
              ".env",
              ".env.local",
              ".ssh",
              ".aws",
              ".config/gcloud",
              "chrome-profile",
              "Default/Cookies",
              "Cookies",
              "Login Data",
              "Keychain",
              "Library/Keychains",
          ],
          "shell_policy": shell_policy,
          "network_policy": network_policy,
          "destructive_policy": "approval_required",
          "max_runtime_seconds": 120,
          "max_output_bytes": 20000,
          "checkpoint_policy": "before_write",
      }


  def is_denied_path(path: str | Path, profile: dict) -> bool:
      target = Path(path).expanduser()
      text = str(target).replace("\\", "/")
      name = target.name.lower()
      denied = [str(item).replace("\\", "/").strip().lower() for item in profile.get("denied_paths", [])]
      if name in {".env", ".env.local", "cookies", "login data"}:
          return True
      if any(part in {".ssh", ".aws"} for part in [p.lower() for p in target.parts]):
          return True
      lowered = text.lower()
      return any(pattern and pattern in lowered for pattern in denied)


  def stable_input_hash(tool_name: str, args: dict) -> str:
      body = json.dumps(
          {"tool_name": str(tool_name or ""), "args": args or {}},
          ensure_ascii=False,
          sort_keys=True,
          separators=(",", ":"),
      ).encode("utf-8")
      return hashlib.sha256(body).hexdigest()


  def classify_permission_scope(decision: str) -> str:
      value = str(decision or "").strip()
      if value == "allow_once":
          return "once"
      if value == "allow_session":
          return "session"
      if value == "allow_project":
          return "project"
      if value == "deny":
          return "none"
      raise ValueError("permission decision must be allow_once, allow_session, allow_project, or deny")


  def summarize_permission_input(args: dict) -> dict:
      result = {}
      for key, value in (args or {}).items():
          name = str(key or "")
          if SECRET_KEY_PATTERN.search(name):
              result[name] = "[redacted]"
          elif name in {"cwd", "workspace_root", "path", "file_path"}:
              result[name] = "[workspace]"
          elif isinstance(value, dict):
              result[name] = summarize_permission_input(value)
          elif isinstance(value, list):
              result[name] = [summarize_permission_input(item) if isinstance(item, dict) else item for item in value[:20]]
          elif isinstance(value, str):
              result[name] = value[:500]
          else:
              result[name] = value
      return result
  ```

- [ ] **Step 5: Extend `AgentStore` schema and methods**

  Modify `core/agent/store.py` inside `_init_db()` to create:

  ```sql
  CREATE TABLE IF NOT EXISTS agent_trust_profiles (
      trust_profile_id TEXT PRIMARY KEY,
      session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
      mode TEXT NOT NULL,
      workspace_root TEXT NOT NULL,
      writable_roots_json TEXT NOT NULL DEFAULT '[]',
      denied_paths_json TEXT NOT NULL DEFAULT '[]',
      shell_policy TEXT NOT NULL,
      network_policy TEXT NOT NULL,
      destructive_policy TEXT NOT NULL,
      max_runtime_seconds INTEGER NOT NULL DEFAULT 120,
      max_output_bytes INTEGER NOT NULL DEFAULT 20000,
      checkpoint_policy TEXT NOT NULL DEFAULT 'before_write',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL,
      UNIQUE(session_id)
  );

  CREATE TABLE IF NOT EXISTS agent_permissions (
      permission_id TEXT PRIMARY KEY,
      session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
      turn_id TEXT NOT NULL REFERENCES agent_turns(turn_id) ON DELETE CASCADE,
      tool_call_id TEXT NOT NULL,
      tool_name TEXT NOT NULL,
      summary TEXT NOT NULL,
      input_hash TEXT NOT NULL,
      input_summary_json TEXT NOT NULL DEFAULT '{}',
      destructive INTEGER NOT NULL DEFAULT 0,
      decision TEXT NOT NULL DEFAULT 'pending',
      scope TEXT NOT NULL DEFAULT 'once',
      decided_by TEXT NOT NULL DEFAULT '',
      expires_at TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
  );
  CREATE INDEX IF NOT EXISTS idx_agent_permissions_lookup
      ON agent_permissions(session_id, tool_name, input_hash, decision, scope);
  ```

  Add methods:

  ```python
  def upsert_trust_profile(self, session_id: str, profile: dict) -> dict: ...
  def get_trust_profile(self, session_id: str) -> dict: ...
  def create_permission_request(self, ticket: dict) -> dict: ...
  def decide_permission(self, permission_id: str, decision: str, scope: str = "once", decided_by: str = "user") -> dict: ...
  def find_permission_grant(self, session_id: str, tool_name: str, input_hash: str) -> dict | None: ...
  ```

  Store JSON arrays using `json.dumps(..., ensure_ascii=False, sort_keys=True)`. Return Python dictionaries with decoded `writable_roots`, `denied_paths`, and `input_summary`.

- [ ] **Step 6: Run store and trust tests**

  Run:

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_trust tests.test_agent_store -v
  ```

  Expected: PASS.

- [ ] **Step 7: Commit**

  ```bash
  git add core/agent/models.py core/agent/store.py core/agent/trust.py tests/test_agent_trust.py
  git commit -m "feat(agent): add trust profile permissions"
  ```

### Task 2: Workspace Read/Write/Patch/Diff Tools

**Files:**

- Create: `core/agent/workspace.py`
- Create: `core/agent/workspace_tools.py`
- Create: `tests/test_agent_workspace_tools.py`
- Modify: `core/agent/store.py`
- Test: `tests/test_agent_workspace_tools.py`

**Interfaces:**

- Consumes: `TrustProfile`, `is_denied_path()`, `stable_input_hash()`, `AgentStore.create_permission_request()`.
- Produces: `WorkspaceService.read_file(path: str, max_bytes: int = 65536) -> dict`
- Produces: `WorkspaceService.list_dir(path: str = ".", limit: int = 200) -> dict`
- Produces: `WorkspaceService.grep(pattern: str, path: str = ".", limit: int = 100) -> dict`
- Produces: `WorkspaceService.apply_patch(edits: list[dict]) -> dict`
- Produces: `WorkspaceService.write_file(path: str, content: str, overwrite: bool = False) -> dict`
- Produces: `WorkspaceService.diff() -> dict`
- Produces: `WorkspaceTools.dispatch(canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict`

P0 patch format is explicit replacement, not full unified diff:

```json
{
  "edits": [
    {"path": "adapters/demo/task.py", "old": "return 1", "new": "return 2"}
  ]
}
```

This is deliberate: full Grok/Codex patch parsing belongs in P1 after the minimum controlled file-write path is green.

- [ ] **Step 1: Write failing workspace tests**

  Create `tests/test_agent_workspace_tools.py`:

  ```python
  import tempfile
  import unittest
  from pathlib import Path

  from core.agent.store import AgentStore
  from core.agent.models import ModelRef
  from core.agent.trust import default_trust_profile
  from core.agent.workspace import WorkspaceService, WorkspaceDeniedPath


  class AgentWorkspaceToolsTests(unittest.TestCase):
      def setUp(self):
          self.temp_dir = tempfile.TemporaryDirectory()
          self.root = Path(self.temp_dir.name)
          self.db = self.root / "agent-runtime.db"
          self.store = AgentStore(self.db)
          self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
          self.turn = self.store.create_turn(self.session["session_id"], "workspace", "auto", self.session["model_ref"])
          self.profile = default_trust_profile("developer_workspace", self.root)
          self.store.upsert_trust_profile(self.session["session_id"], self.profile)
          (self.root / "adapters" / "demo").mkdir(parents=True)
          (self.root / "adapters" / "demo" / "task.py").write_text("def run():\n    return 1\n", encoding="utf-8")

      def tearDown(self):
          self.temp_dir.cleanup()

      def service(self):
          return WorkspaceService(self.store, self.session["session_id"], self.root)

      def test_read_list_and_grep_stay_inside_workspace(self):
          service = self.service()

          listing = service.list_dir("adapters")
          read = service.read_file("adapters/demo/task.py")
          grep = service.grep("return", "adapters")

          self.assertEqual(listing["entries"][0]["name"], "demo")
          self.assertIn("def run", read["text"])
          self.assertEqual(grep["matches"][0]["path"], "adapters/demo/task.py")

      def test_denied_paths_are_blocked(self):
          (self.root / ".env").write_text("SECRET=1", encoding="utf-8")

          with self.assertRaises(WorkspaceDeniedPath):
              self.service().read_file(".env")

      def test_write_file_creates_checkpoint_and_change(self):
          result = self.service().write_file("adapters/demo/new_task.py", "print('ok')\n", overwrite=False)
          checkpoints = self.store.list_workspace_checkpoints(self.session["session_id"])

          self.assertTrue((self.root / "adapters" / "demo" / "new_task.py").exists())
          self.assertEqual(result["operation"], "created")
          self.assertEqual(result["path"], "adapters/demo/new_task.py")
          self.assertEqual(len(checkpoints), 1)
          self.assertEqual(checkpoints[0]["diff_stat"]["files_changed"], 1)

      def test_write_file_refuses_overwrite_without_flag(self):
          with self.assertRaises(FileExistsError):
              self.service().write_file("adapters/demo/task.py", "x\n", overwrite=False)

      def test_apply_patch_requires_old_string_match(self):
          result = self.service().apply_patch([
              {"path": "adapters/demo/task.py", "old": "return 1", "new": "return 2"},
          ])
          text = (self.root / "adapters" / "demo" / "task.py").read_text(encoding="utf-8")

          self.assertIn("return 2", text)
          self.assertEqual(result["edits_applied"], 1)

          with self.assertRaises(ValueError):
              self.service().apply_patch([
                  {"path": "adapters/demo/task.py", "old": "return 9", "new": "return 3"},
              ])

      def test_diff_redacts_absolute_paths(self):
          self.service().apply_patch([
              {"path": "adapters/demo/task.py", "old": "return 1", "new": "return 2"},
          ])
          diff = self.service().diff()

          self.assertIn("adapters/demo/task.py", diff["summary"])
          self.assertNotIn(str(self.root), str(diff))


  if __name__ == "__main__":
      unittest.main()
  ```

- [ ] **Step 2: Run tests to verify missing module failure**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_workspace_tools -v
  ```

  Expected: FAIL with `ModuleNotFoundError: No module named 'core.agent.workspace'`.

- [ ] **Step 3: Add workspace checkpoint tables**

  Add to `AgentStore._init_db()`:

  ```sql
  CREATE TABLE IF NOT EXISTS agent_workspace_checkpoints (
      checkpoint_id TEXT PRIMARY KEY,
      session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
      goal_id TEXT NOT NULL DEFAULT '',
      root TEXT NOT NULL,
      git_head TEXT NOT NULL DEFAULT '',
      diff_stat_json TEXT NOT NULL DEFAULT '{}',
      files_json TEXT NOT NULL DEFAULT '[]',
      reason TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS agent_workspace_changes (
      change_id TEXT PRIMARY KEY,
      checkpoint_id TEXT NOT NULL REFERENCES agent_workspace_checkpoints(checkpoint_id) ON DELETE CASCADE,
      tool_call_id TEXT NOT NULL DEFAULT '',
      path TEXT NOT NULL,
      operation TEXT NOT NULL,
      old_hash TEXT NOT NULL DEFAULT '',
      new_hash TEXT NOT NULL DEFAULT '',
      lines_added INTEGER NOT NULL DEFAULT 0,
      lines_removed INTEGER NOT NULL DEFAULT 0,
      diff_ref TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL
  );
  ```

  Add methods:

  ```python
  def create_workspace_checkpoint(self, session_id: str, root: str, files: list[dict], diff_stat: dict, reason: str = "", tool_call_id: str = "") -> dict: ...
  def list_workspace_checkpoints(self, session_id: str) -> list[dict]: ...
  ```

- [ ] **Step 4: Implement `WorkspaceService`**

  Create `core/agent/workspace.py` with:

  ```python
  from __future__ import annotations

  import difflib
  import hashlib
  import os
  import re
  from pathlib import Path
  from uuid import uuid4

  from core.agent.trust import is_denied_path


  class WorkspaceDeniedPath(PermissionError):
      pass


  class WorkspaceService:
      def __init__(self, store, session_id: str, workspace_root: str | Path):
          self.store = store
          self.session_id = str(session_id)
          self.root = Path(workspace_root).expanduser().resolve()
          self.profile = store.get_trust_profile(session_id)

      def _resolve(self, path: str | Path) -> Path:
          raw = Path(str(path or "."))
          target = raw if raw.is_absolute() else self.root / raw
          resolved = target.expanduser().resolve()
          try:
              resolved.relative_to(self.root)
          except ValueError as exc:
              raise WorkspaceDeniedPath("path escapes workspace root") from exc
          if is_denied_path(resolved, self.profile):
              raise WorkspaceDeniedPath("path is denied by trust profile")
          return resolved

      def _relative(self, path: Path) -> str:
          return path.resolve().relative_to(self.root).as_posix()

      def _hash(self, path: Path) -> str:
          if not path.exists():
              return ""
          return hashlib.sha256(path.read_bytes()).hexdigest()

      def read_file(self, path: str, max_bytes: int = 65536) -> dict:
          target = self._resolve(path)
          data = target.read_bytes()[: max(1, int(max_bytes or 65536))]
          return {
              "path": self._relative(target),
              "text": data.decode("utf-8", errors="replace"),
              "truncated": target.stat().st_size > len(data),
              "size_bytes": target.stat().st_size,
          }

      def list_dir(self, path: str = ".", limit: int = 200) -> dict:
          target = self._resolve(path)
          entries = []
          for item in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[: max(1, int(limit or 200))]:
              if is_denied_path(item, self.profile):
                  continue
              entries.append({"name": item.name, "path": self._relative(item), "type": "dir" if item.is_dir() else "file"})
          return {"path": self._relative(target) if target != self.root else ".", "entries": entries}

      def grep(self, pattern: str, path: str = ".", limit: int = 100) -> dict:
          regex = re.compile(str(pattern or ""))
          root = self._resolve(path)
          matches = []
          files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
          for file_path in files:
              if len(matches) >= max(1, int(limit or 100)):
                  break
              if is_denied_path(file_path, self.profile):
                  continue
              text = file_path.read_text(encoding="utf-8", errors="ignore")
              for index, line in enumerate(text.splitlines(), start=1):
                  if regex.search(line):
                      matches.append({"path": self._relative(file_path), "line": index, "text": line[:500]})
                      if len(matches) >= max(1, int(limit or 100)):
                          break
          return {"matches": matches, "truncated": len(matches) >= max(1, int(limit or 100))}

      def _record_checkpoint(self, files: list[dict], reason: str, tool_call_id: str = "") -> dict:
          diff_stat = {
              "files_changed": len(files),
              "lines_added": sum(int(item.get("lines_added") or 0) for item in files),
              "lines_removed": sum(int(item.get("lines_removed") or 0) for item in files),
          }
          return self.store.create_workspace_checkpoint(self.session_id, str(self.root), files, diff_stat, reason, tool_call_id)

      def write_file(self, path: str, content: str, overwrite: bool = False, tool_call_id: str = "") -> dict:
          target = self._resolve(path)
          existed = target.exists()
          if existed and not overwrite:
              raise FileExistsError(self._relative(target))
          old_text = target.read_text(encoding="utf-8", errors="replace") if existed else ""
          target.parent.mkdir(parents=True, exist_ok=True)
          old_hash = self._hash(target)
          target.write_text(str(content or ""), encoding="utf-8")
          new_text = target.read_text(encoding="utf-8", errors="replace")
          new_hash = self._hash(target)
          lines_added, lines_removed = _line_delta(old_text, new_text)
          rel = self._relative(target)
          self._record_checkpoint([{
              "path": rel,
              "operation": "updated" if existed else "created",
              "old_hash": old_hash,
              "new_hash": new_hash,
              "lines_added": lines_added,
              "lines_removed": lines_removed,
          }], "workspace.write_file", tool_call_id)
          return {"path": rel, "operation": "updated" if existed else "created", "lines_added": lines_added, "lines_removed": lines_removed}

      def apply_patch(self, edits: list[dict], tool_call_id: str = "") -> dict:
          changed = []
          for edit in edits:
              target = self._resolve(edit.get("path", ""))
              old = str(edit.get("old") or "")
              new = str(edit.get("new") or "")
              current = target.read_text(encoding="utf-8", errors="replace")
              if old not in current:
                  raise ValueError(f"old text not found in {self._relative(target)}")
              old_hash = self._hash(target)
              updated = current.replace(old, new, 1)
              target.write_text(updated, encoding="utf-8")
              new_hash = self._hash(target)
              added, removed = _line_delta(current, updated)
              changed.append({"path": self._relative(target), "operation": "patched", "old_hash": old_hash, "new_hash": new_hash, "lines_added": added, "lines_removed": removed})
          checkpoint = self._record_checkpoint(changed, "workspace.apply_patch", tool_call_id)
          return {"edits_applied": len(changed), "checkpoint_id": checkpoint["checkpoint_id"], "files": changed}

      def diff(self) -> dict:
          checkpoints = self.store.list_workspace_checkpoints(self.session_id)
          latest = checkpoints[-1] if checkpoints else None
          if not latest:
              return {"summary": "No workspace changes recorded.", "files": []}
          files = latest.get("files", [])
          names = ", ".join(item.get("path", "") for item in files)
          return {"checkpoint_id": latest["checkpoint_id"], "summary": f"{len(files)} file(s) changed: {names}", "files": files, "diff_stat": latest["diff_stat"]}


  def _line_delta(old: str, new: str) -> tuple[int, int]:
      diff = list(difflib.ndiff(old.splitlines(), new.splitlines()))
      added = sum(1 for line in diff if line.startswith("+ "))
      removed = sum(1 for line in diff if line.startswith("- "))
      return added, removed
  ```

- [ ] **Step 5: Implement Gateway workspace tool wrapper**

  Create `core/agent/workspace_tools.py`:

  ```python
  from __future__ import annotations

  from pathlib import Path

  from core.agent.workspace import WorkspaceService


  class WorkspaceTools:
      def __init__(self, store, workspace_root: str | Path):
          self.store = store
          self.workspace_root = Path(workspace_root)

      def dispatch(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict:
          service = WorkspaceService(self.store, session_id, self.workspace_root)
          if canonical == "workspace.read_file":
              return service.read_file(args.get("path", ""), max_bytes=args.get("max_bytes", 65536))
          if canonical == "workspace.list_dir":
              return service.list_dir(args.get("path", "."), limit=args.get("limit", 200))
          if canonical == "workspace.grep":
              return service.grep(args.get("pattern", ""), args.get("path", "."), limit=args.get("limit", 100))
          if canonical == "workspace.apply_patch":
              return service.apply_patch(args.get("edits") or [], tool_call_id=tool_call_id)
          if canonical == "workspace.write_file":
              return service.write_file(args.get("path", ""), args.get("content", ""), overwrite=bool(args.get("overwrite")), tool_call_id=tool_call_id)
          if canonical == "workspace.diff":
              return service.diff()
          raise ValueError(f"unsupported workspace tool: {canonical}")
  ```

- [ ] **Step 6: Run tests**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_workspace_tools tests.test_agent_trust -v
  ```

  Expected: PASS.

- [ ] **Step 7: Commit**

  ```bash
  git add core/agent/store.py core/agent/workspace.py core/agent/workspace_tools.py tests/test_agent_workspace_tools.py
  git commit -m "feat(agent): add workspace file tools"
  ```

### Task 3: Shell Execution Tool

**Files:**

- Create: `core/agent/shell.py`
- Create: `core/agent/shell_tools.py`
- Create: `tests/test_agent_shell_tools.py`
- Modify: `core/agent/store.py`
- Test: `tests/test_agent_shell_tools.py`

**Interfaces:**

- Consumes: `TrustProfile`, `is_denied_path()`, `summarize_permission_input()`.
- Produces: `ShellService.exec(cmd: str, cwd: str = ".", timeout_seconds: int = 120, output_limit: int = 20000, env: dict | None = None) -> dict`
- Produces: `ShellTools.dispatch(canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict`
- Produces: `AgentStore.create_shell_task(...) -> dict`
- Produces: `AgentStore.finish_shell_task(shell_task_id: str, status: str, exit_code: int, output: str, truncated: bool) -> dict`

P0 supports foreground `shell.exec`. `shell.kill` and `shell.task_output` return explicit `{"status": "unsupported_in_p0"}` until P1 background tasks are implemented; they stay registered so the worker/tool schema does not churn.

- [ ] **Step 1: Write failing shell tests**

  Create `tests/test_agent_shell_tools.py`:

  ```python
  import os
  import tempfile
  import unittest
  from pathlib import Path

  from core.agent.models import ModelRef
  from core.agent.store import AgentStore
  from core.agent.trust import default_trust_profile
  from core.agent.shell import ShellService, ShellDeniedCommand


  class AgentShellToolsTests(unittest.IsolatedAsyncioTestCase):
      async def asyncSetUp(self):
          self.temp_dir = tempfile.TemporaryDirectory()
          self.root = Path(self.temp_dir.name)
          self.store = AgentStore(self.root / "agent-runtime.db")
          self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
          self.turn = self.store.create_turn(self.session["session_id"], "shell", "auto", self.session["model_ref"])
          profile = default_trust_profile("developer_workspace", self.root)
          self.store.upsert_trust_profile(self.session["session_id"], profile)

      async def asyncTearDown(self):
          self.temp_dir.cleanup()

      def service(self):
          return ShellService(self.store, self.session["session_id"], self.root)

      async def test_shell_exec_records_output_without_absolute_paths(self):
          result = await self.service().exec(
              "python -c \"print('hello-shell')\"",
              cwd=".",
              timeout_seconds=5,
              output_limit=2000,
              tool_call_id="call-shell",
              turn_id=self.turn["turn_id"],
          )
          tasks = self.store.list_shell_tasks(self.session["session_id"])

          self.assertEqual(result["exit_code"], 0)
          self.assertIn("hello-shell", result["output"])
          self.assertNotIn(str(self.root), str(result))
          self.assertEqual(tasks[0]["status"], "completed")

      async def test_operator_safe_denies_shell(self):
          other = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
          self.store.upsert_trust_profile(other["session_id"], default_trust_profile("operator_safe", self.root))

          with self.assertRaises(ShellDeniedCommand):
              await ShellService(self.store, other["session_id"], self.root).exec("echo denied")

      async def test_shell_command_cannot_reference_denied_env_file(self):
          (self.root / ".env").write_text("SECRET=1", encoding="utf-8")

          with self.assertRaises(ShellDeniedCommand):
              await self.service().exec("cat .env", cwd=".")

      async def test_shell_timeout_records_failed_task(self):
          result = await self.service().exec(
              "python -c \"import time; time.sleep(2)\"",
              cwd=".",
              timeout_seconds=1,
              output_limit=2000,
              tool_call_id="call-timeout",
              turn_id=self.turn["turn_id"],
          )

          self.assertEqual(result["status"], "timeout")
          self.assertNotEqual(result["exit_code"], 0)
          self.assertEqual(self.store.list_shell_tasks(self.session["session_id"])[0]["status"], "timeout")


  if __name__ == "__main__":
      unittest.main()
  ```

- [ ] **Step 2: Run tests to verify missing module failure**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_shell_tools -v
  ```

  Expected: FAIL with `ModuleNotFoundError: No module named 'core.agent.shell'`.

- [ ] **Step 3: Add shell task table and store methods**

  Add to `AgentStore._init_db()`:

  ```sql
  CREATE TABLE IF NOT EXISTS agent_shell_tasks (
      shell_task_id TEXT PRIMARY KEY,
      session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
      turn_id TEXT NOT NULL DEFAULT '',
      tool_call_id TEXT NOT NULL DEFAULT '',
      cwd TEXT NOT NULL,
      command_summary TEXT NOT NULL,
      status TEXT NOT NULL,
      started_at TEXT NOT NULL,
      completed_at TEXT NOT NULL DEFAULT '',
      exit_code INTEGER NOT NULL DEFAULT 0,
      output_ref TEXT NOT NULL DEFAULT '',
      output_json TEXT NOT NULL DEFAULT '{}',
      truncated INTEGER NOT NULL DEFAULT 0
  );
  CREATE INDEX IF NOT EXISTS idx_agent_shell_tasks_session
      ON agent_shell_tasks(session_id, started_at);
  ```

  Add:

  ```python
  def create_shell_task(self, session_id: str, turn_id: str, tool_call_id: str, cwd: str, command_summary: str) -> dict: ...
  def finish_shell_task(self, shell_task_id: str, status: str, exit_code: int, output: str, truncated: bool) -> dict: ...
  def list_shell_tasks(self, session_id: str) -> list[dict]: ...
  ```

- [ ] **Step 4: Implement ShellService**

  Create `core/agent/shell.py`:

  ```python
  from __future__ import annotations

  import asyncio
  import re
  from pathlib import Path

  from core.agent.trust import is_denied_path


  class ShellDeniedCommand(PermissionError):
      pass


  class ShellService:
      def __init__(self, store, session_id: str, workspace_root: str | Path):
          self.store = store
          self.session_id = str(session_id)
          self.root = Path(workspace_root).expanduser().resolve()
          self.profile = store.get_trust_profile(session_id)

      def _resolve_cwd(self, cwd: str | Path = ".") -> Path:
          raw = Path(str(cwd or "."))
          target = raw if raw.is_absolute() else self.root / raw
          resolved = target.expanduser().resolve()
          try:
              resolved.relative_to(self.root)
          except ValueError as exc:
              raise ShellDeniedCommand("cwd escapes workspace root") from exc
          if is_denied_path(resolved, self.profile):
              raise ShellDeniedCommand("cwd denied by trust profile")
          return resolved

      def _check_command(self, cmd: str) -> None:
          if self.profile.get("shell_policy") == "deny":
              raise ShellDeniedCommand("shell is denied by trust profile")
          text = str(cmd or "")
          if not text.strip():
              raise ValueError("cmd is required")
          denied_fragments = [".env", ".ssh", "id_rsa", "Cookies", "Login Data", "Keychain"]
          if any(fragment in text for fragment in denied_fragments):
              raise ShellDeniedCommand("command references denied path or secret material")
          if re.search(r"\\b(rm\\s+-rf\\s+/|sudo\\b|security\\s+find|osascript\\b)", text):
              raise ShellDeniedCommand("command is blocked by P0 shell policy")

      async def exec(
          self,
          cmd: str,
          cwd: str = ".",
          timeout_seconds: int | None = None,
          output_limit: int | None = None,
          env: dict | None = None,
          tool_call_id: str = "",
          turn_id: str = "",
      ) -> dict:
          self._check_command(cmd)
          workdir = self._resolve_cwd(cwd)
          timeout = min(max(1, int(timeout_seconds or self.profile.get("max_runtime_seconds") or 120)), int(self.profile.get("max_runtime_seconds") or 120))
          limit = min(max(1, int(output_limit or self.profile.get("max_output_bytes") or 20000)), int(self.profile.get("max_output_bytes") or 20000))
          task = self.store.create_shell_task(self.session_id, turn_id, tool_call_id, ".", _summary(cmd))
          proc = await asyncio.create_subprocess_shell(
              cmd,
              cwd=str(workdir),
              stdout=asyncio.subprocess.PIPE,
              stderr=asyncio.subprocess.STDOUT,
              env=None,
          )
          status = "completed"
          try:
              output_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
              exit_code = int(proc.returncode or 0)
              if exit_code != 0:
                  status = "failed"
          except asyncio.TimeoutError:
              proc.kill()
              output_bytes, _ = await proc.communicate()
              status = "timeout"
              exit_code = -1
          output = output_bytes.decode("utf-8", errors="replace")
          truncated = len(output) > limit
          public_output = output[:limit]
          stored = self.store.finish_shell_task(task["shell_task_id"], status, exit_code, public_output, truncated)
          return {
              "shell_task_id": stored["shell_task_id"],
              "status": status,
              "exit_code": exit_code,
              "cwd": ".",
              "output": public_output,
              "truncated": truncated,
          }


  def _summary(cmd: str) -> str:
      text = " ".join(str(cmd or "").split())
      return text[:240]
  ```

- [ ] **Step 5: Implement `ShellTools`**

  Create `core/agent/shell_tools.py`:

  ```python
  from __future__ import annotations

  from pathlib import Path

  from core.agent.shell import ShellService


  class ShellTools:
      def __init__(self, store, workspace_root: str | Path):
          self.store = store
          self.workspace_root = Path(workspace_root)

      async def dispatch(self, canonical: str, session_id: str, turn_id: str, tool_call_id: str, args: dict) -> dict:
          if canonical == "shell.exec":
              return await ShellService(self.store, session_id, self.workspace_root).exec(
                  cmd=args.get("cmd", ""),
                  cwd=args.get("cwd", "."),
                  timeout_seconds=args.get("timeout_seconds"),
                  output_limit=args.get("output_limit"),
                  env=args.get("env") if isinstance(args.get("env"), dict) else None,
                  tool_call_id=tool_call_id,
                  turn_id=turn_id,
              )
          if canonical in {"shell.kill", "shell.task_output"}:
              return {"status": "unsupported_in_p0", "message": f"{canonical} requires P1 background shell tasks"}
          raise ValueError(f"unsupported shell tool: {canonical}")
  ```

- [ ] **Step 6: Run tests**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_shell_tools tests.test_agent_trust -v
  ```

  Expected: PASS.

- [ ] **Step 7: Commit**

  ```bash
  git add core/agent/store.py core/agent/shell.py core/agent/shell_tools.py tests/test_agent_shell_tools.py
  git commit -m "feat(agent): add controlled shell execution"
  ```

### Task 4: Tool Registry and Worker Compatibility

**Files:**

- Modify: `core/agent/tool_registry.py`
- Modify: `core/agent/tool_harness.py`
- Modify: `app/agent-worker/src/runtimeAdapter.mjs`
- Modify: `tests/test_agent_tool_harness.py`
- Modify: `app/agent-worker/src/runtimeAdapter.test.mjs`
- Test: `tests/test_agent_tool_harness.py`
- Test: `app/agent-worker/src/runtimeAdapter.test.mjs`

**Interfaces:**

- Consumes: TrustProfile modes from Task 1.
- Produces: `workspace.read_file`, `workspace.list_dir`, `workspace.grep`, `workspace.apply_patch`, `workspace.write_file`, `workspace.diff`, `shell.exec`, `shell.kill`, `shell.task_output` as canonical tools.
- Produces: wire names `workspace_read_file`, `workspace_list_dir`, `workspace_grep`, `workspace_apply_patch`, `workspace_write_file`, `workspace_diff`, `shell_exec`, `shell_kill`, `shell_task_output`.
- Produces: `build_tool_specs(mode: str, development_zone: bool = False, trust_profile: dict | None = None) -> list[ToolSpec]`.

- [ ] **Step 1: Write failing registry/harness tests**

  Update `tests/test_agent_tool_harness.py`:

  ```python
  def test_developer_workspace_exposes_workspace_and_shell_tools(self):
      profile = {"mode": "developer_workspace", "shell_policy": "allow_once"}
      tools = public_tool_definitions("auto", development_zone=True, trust_profile=profile)
      names = {tool["name"] for tool in tools}

      self.assertIn("workspace_read_file", names)
      self.assertIn("workspace_apply_patch", names)
      self.assertIn("workspace_write_file", names)
      self.assertIn("shell_exec", names)
      self.assertGreater(len(tools), 15)

  def test_operator_safe_hides_shell_and_write_tools(self):
      profile = {"mode": "operator_safe", "shell_policy": "deny"}
      tools = public_tool_definitions("auto", development_zone=False, trust_profile=profile)
      names = {tool["name"] for tool in tools}

      self.assertNotIn("shell_exec", names)
      self.assertNotIn("workspace_write_file", names)
      self.assertIn("scripts_search", names)

  def test_orchestration_prompt_allows_gateway_shell_not_fake_shell(self):
      profile = {"mode": "developer_workspace", "shell_policy": "allow_once"}
      prompt = orchestration_system_prompt("auto", include_catalog=True, trust_profile=profile)

      self.assertIn("workspace_read_file", prompt)
      self.assertIn("shell_exec", prompt)
      self.assertIn("只能通过 Gateway workspace/shell tools", prompt)
      self.assertNotIn("禁止：假装会用 shell/读写文件", prompt)
  ```

  Update `app/agent-worker/src/runtimeAdapter.test.mjs`:

  ```js
  test('runtime accepts Gateway-provided workspace and shell tool names', async () => {
    const seen = []
    const provider = {
      async *stream({ toolResults }) {
        if (toolResults.length) {
          yield { type: 'done' }
          return
        }
        yield { type: 'tool_call', id: 'call-ws', name: 'workspace_read_file', arguments: { path: 'README.md' } }
      },
    }
    const gateway = {
      emit: async (event) => seen.push(event.type),
      callTool: async (call) => ({ output: { path: call.arguments.path, text: 'ok' } }),
    }
    const runtime = createWorkerRuntime({
      bootstrap: {
        turnId: 'turn-1',
        provider: { id: 'faux-test', model: 'faux' },
        credentials: [],
        tools: [{ name: 'workspace_read_file', description: 'Read', parameters: { type: 'object' } }],
      },
      provider,
      gateway,
    })

    const result = await runtime.startTurn({ turnId: 'turn-1', messages: [{ role: 'user', content: 'read file' }] })

    assert.equal(result.status, 'completed')
    assert.equal(seen.includes('tool_call'), true)
    assert.equal(seen.includes('tool_result'), true)
  })
  ```

- [ ] **Step 2: Run focused tests to verify failure**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_tool_harness -v
  node --test app/agent-worker/src/runtimeAdapter.test.mjs
  ```

  Expected: Python fails because `public_tool_definitions()` does not accept `trust_profile`; Node fails because `workspace_read_file` is rejected by the current forbidden-name list or missing schema.

- [ ] **Step 3: Update tool registry**

  Modify `core/agent/tool_registry.py`:

  - Add:

    ```python
    EXPECTED_WORKSPACE_READ_IDS = (
        "workspace.read_file",
        "workspace.list_dir",
        "workspace.grep",
        "workspace.diff",
    )
    EXPECTED_WORKSPACE_WRITE_IDS = (
        "workspace.apply_patch",
        "workspace.write_file",
    )
    EXPECTED_SHELL_IDS = (
        "shell.exec",
        "shell.kill",
        "shell.task_output",
    )
    ```

  - Change `build_tool_specs()` signature:

    ```python
    def build_tool_specs(mode: str, development_zone: bool = False, trust_profile: dict | None = None) -> list[ToolSpec]:
    ```

  - Append read-only workspace tools when `trust_profile.mode` is `developer_workspace` or `trusted_project`.
  - Append write workspace tools when mode is `developer_workspace` or `trusted_project`.
  - Append shell tools when `trust_profile.shell_policy != "deny"`.
  - Remove the `len(ids) > 15` hard failure. Keep deterministic ordering and no duplicates.

- [ ] **Step 4: Add tool harness schemas**

  Modify `core/agent/tool_harness.py`:

  - Add schemas for all new canonical ids.
  - Change `PRODUCT_SKILL_NAMES` to include `general-agent-skill`.
  - Change `public_tool_definitions(mode, development_zone=False)` to accept `trust_profile=None` and pass it into `build_tool_specs()`.
  - Change `orchestration_system_prompt()` to accept `trust_profile=None` and include:

    ```text
    工作区与 shell 规则：
    - 可以使用 workspace_read_file/workspace_list_dir/workspace_grep 了解项目。
    - 可以使用 workspace_apply_patch/workspace_write_file 修改受信工作区文件。
    - 可以使用 shell_exec 执行测试或诊断命令。
    - 只能通过 Gateway workspace/shell tools 操作文件和命令，不要声称自己直接用了本地 shell。
    - 遇到 permission_request 或 denied path 时，解释原因并等待用户决定。
    ```

- [ ] **Step 5: Update worker tool-name validation**

  Modify `app/agent-worker/src/runtimeAdapter.mjs`:

  - Remove these entries from `FORBIDDEN_TOOL_NAMES`: `shell`, `bash`, `read`, `write`, `edit`, `read_file`, `write_file`, `edit_file`.
  - Keep rejecting names not matching `^[a-z][a-z0-9_]{0,127}$`.
  - Keep rejecting direct provider-invented names not in bootstrap tools by checking tool calls against `bootstrap.tools.map(tool => tool.name)`.

  Add helper:

  ```js
  function isToolAllowedByBootstrap(name, tools = []) {
    const wanted = String(name || '')
    return (Array.isArray(tools) ? tools : []).some(tool => String(tool?.name || '') === wanted)
  }
  ```

  In the tool-call loop, before `gateway.callTool`, throw `Error("Tool not in Gateway bootstrap: ${name}")` if not allowed.

- [ ] **Step 6: Run tests**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_tool_harness -v
  node --test app/agent-worker/src/runtimeAdapter.test.mjs
  ```

  Expected: PASS.

- [ ] **Step 7: Commit**

  ```bash
  git add core/agent/tool_registry.py core/agent/tool_harness.py tests/test_agent_tool_harness.py \
    app/agent-worker/src/runtimeAdapter.mjs app/agent-worker/src/runtimeAdapter.test.mjs
  git commit -m "feat(agent): expose gateway workspace shell tools"
  ```

### Task 5: Gateway Service Dispatch and Permission Flow

**Files:**

- Modify: `core/agent/service.py`
- Modify: `core/api_server.py`
- Modify: `tests/test_agent_api.py`
- Create or modify: `tests/test_agent_workspace_tools.py`
- Create or modify: `tests/test_agent_shell_tools.py`

**Interfaces:**

- Consumes: `WorkspaceTools.dispatch()`, `ShellTools.dispatch()`, trust profile methods.
- Produces: `AgentService.get_or_create_trust_profile(session_id: str) -> dict`
- Produces: `AgentService.request_permission(...) -> dict`
- Produces: `AgentService.decide_permission(permission_id: str, decision: str) -> dict`
- Produces: `AgentService.execute_tool()` dispatching `workspace.*` and `shell.*`.
- Produces public events: `permission_request`, `permission_decided`, `workspace_diff`, `shell_task`.

- [ ] **Step 1: Write failing service/API tests**

  Add to `tests/test_agent_api.py` or a focused new test:

  ```python
  def test_worker_bootstrap_includes_developer_workspace_tools_when_profile_allows(tmp_path):
      store = AgentStore(tmp_path / "agent-runtime.db")
      service = AgentService(store, data_root=tmp_path, development_zone=True)
      session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
      store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", tmp_path))
      turn = service.create_turn(session["session_id"], "read README", "auto", session["model_ref"])
      token = service.issue_worker_token(turn["turn_id"], "worker-test")["token"]

      bootstrap = service.worker_bootstrap(turn["turn_id"], token)
      tool_names = {tool["name"] for tool in bootstrap["tools"]}

      assert "workspace_read_file" in tool_names
      assert "shell_exec" in tool_names
  ```

  Add an async service test:

  ```python
  async def test_execute_workspace_tool_records_diff_event(tmp_path):
      store = AgentStore(tmp_path / "agent-runtime.db")
      service = AgentService(store, data_root=tmp_path, development_zone=True)
      session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
      store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", tmp_path))
      turn = service.create_turn(session["session_id"], "write file", "auto", session["model_ref"])
      result = await service.execute_tool(
          turn["turn_id"],
          "call-write",
          "workspace_write_file",
          {"path": "notes.txt", "content": "hello\n", "overwrite": False},
          "idem-write",
      )
      events = store.list_events(turn["turn_id"], 0)

      assert result["output"]["path"] == "notes.txt"
      assert any(event["event_type"] == "workspace_diff" for event in events)
  ```

- [ ] **Step 2: Run tests to verify failure**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_api tests.test_agent_workspace_tools tests.test_agent_shell_tools -v
  ```

  Expected: FAIL until `AgentService` passes trust profiles into bootstrap and dispatches new tools.

- [ ] **Step 3: Initialize services in `AgentService`**

  Modify imports:

  ```python
  from core.agent.trust import default_trust_profile, stable_input_hash, summarize_permission_input
  from core.agent.workspace_tools import WorkspaceTools
  from core.agent.shell_tools import ShellTools
  ```

  Add methods:

  ```python
  def get_or_create_trust_profile(self, session_id: str) -> dict:
      try:
          return self.store.get_trust_profile(session_id)
      except KeyError:
          profile = default_trust_profile("operator_safe", self.data_root)
          return self.store.upsert_trust_profile(session_id, profile)

  def _workspace_root_for_session(self, session_id: str) -> Path:
      profile = self.get_or_create_trust_profile(session_id)
      return Path(profile["workspace_root"])
  ```

  In `worker_bootstrap()`, compute `trust_profile = self.get_or_create_trust_profile(turn["session_id"])` and call:

  ```python
  tools = public_tool_definitions(mode, development_zone=self.development_zone, trust_profile=trust_profile)
  ```

- [ ] **Step 4: Dispatch new tools in `_dispatch_c1_tool()`**

  Add before the final `raise CapabilityBindingError`:

  ```python
  if canonical.startswith("workspace."):
      output = WorkspaceTools(self.store, self._workspace_root_for_session(session_id)).dispatch(
          canonical,
          session_id,
          turn_id,
          tool_call_id,
          args,
      )
      if canonical in {"workspace.apply_patch", "workspace.write_file", "workspace.diff"}:
          self.store.append_event(turn_id, "workspace_diff", {
              "tool_call_id": tool_call_id,
              "summary": output.get("summary") or output.get("path") or "workspace change",
              "checkpoint_id": output.get("checkpoint_id", ""),
              "files": output.get("files", []),
              "diff_stat": output.get("diff_stat", {}),
          })
      return output
  if canonical.startswith("shell."):
      output = await ShellTools(self.store, self._workspace_root_for_session(session_id)).dispatch(
          canonical,
          session_id,
          turn_id,
          tool_call_id,
          args,
      )
      self.store.append_event(turn_id, "shell_task", {
          "tool_call_id": tool_call_id,
          "shell_task_id": output.get("shell_task_id", ""),
          "status": output.get("status", ""),
          "exit_code": output.get("exit_code", 0),
          "cwd": output.get("cwd", "."),
          "output": str(output.get("output", ""))[:4000],
          "truncated": bool(output.get("truncated")),
      })
      return output
  ```

- [ ] **Step 5: Add permission request events for denied tool actions**

  In `execute_tool()`, when `canonical` is not in allowed but belongs to `workspace.*` or `shell.*`, append:

  ```python
  self.store.append_event(turn_id, "permission_request", {
      "tool_call_id": tool_call_id,
      "tool_name": canonical,
      "summary": f"{canonical} is not allowed by current trust profile",
      "decision_options": ["allow_once", "allow_session", "allow_project", "deny"],
      "state": "blocked",
  })
  ```

  Then raise `PermissionError("tool requires a trust profile that allows workspace/shell access")`.

- [ ] **Step 6: Run tests**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_api tests.test_agent_workspace_tools tests.test_agent_shell_tools -v
  ```

  Expected: PASS.

- [ ] **Step 7: Commit**

  ```bash
  git add core/agent/service.py core/api_server.py tests/test_agent_api.py \
    tests/test_agent_workspace_tools.py tests/test_agent_shell_tools.py
  git commit -m "feat(agent): route workspace shell through gateway"
  ```

### Task 6: P0 Goal, Skill, and Public Trace Layer

**Files:**

- Create: `core/agent/goals.py`
- Create: `core/agent/skills.py`
- Create: `core/agent/public_trace.py`
- Create: `tests/test_agent_goals_skills_trace.py`
- Modify: `core/agent/tool_harness.py`
- Test: `tests/test_agent_goals_skills_trace.py`

**Interfaces:**

- Produces: `classify_goal(text: str) -> dict`
- Produces: `select_skills(goal: dict) -> list[dict]`
- Produces: `public_reasoning_summary(goal: dict, skills: list[dict], plan: dict) -> dict`
- Produces: `toolchain_trace_item(tool_call: dict, output: dict | None = None, error: str = "") -> dict`

- [ ] **Step 1: Write failing goal/skill/trace tests**

  Create `tests/test_agent_goals_skills_trace.py`:

  ```python
  import unittest

  from core.agent.goals import classify_goal
  from core.agent.skills import select_skills
  from core.agent.public_trace import public_reasoning_summary, toolchain_trace_item


  class AgentGoalsSkillsTraceTests(unittest.TestCase):
      def test_onboarding_goal_selects_general_and_web_skills(self):
          goal = classify_goal("这个页面以后要能自动导出")
          skills = select_skills(goal)
          names = [skill["name"] for skill in skills]

          self.assertEqual(goal["domain"], "onboarding")
          self.assertEqual(goal["desired_outcome"], "solidify_export_capability")
          self.assertIn("general-agent-skill", names)
          self.assertIn("web-onboarding-skill", names)
          self.assertIn("crawshrimp-adapter-skill", names)

      def test_shell_goal_selects_general_agent_skill(self):
          goal = classify_goal("帮我跑一下测试并修复失败")
          skills = select_skills(goal)

          self.assertEqual(goal["domain"], "workspace")
          self.assertIn("general-agent-skill", [skill["name"] for skill in skills])

      def test_public_reasoning_summary_is_safe(self):
          summary = public_reasoning_summary(
              {"domain": "onboarding", "user_text": "这个页面以后要能自动导出"},
              [{"name": "general-agent-skill"}, {"name": "web-onboarding-skill"}],
              {"steps": ["observe", "search", "review"]},
          )

          self.assertEqual(summary["kind"], "reasoning_summary")
          self.assertIn("onboarding", summary["summary"])
          self.assertNotIn("system prompt", str(summary).lower())

      def test_toolchain_trace_redacts_paths_and_tokens(self):
          trace = toolchain_trace_item(
              {"tool_call_id": "call-1", "tool_name": "shell.exec", "input": {"cwd": "/Users/xingyicheng/project", "token": "secret"}},
              {"status": "completed", "output": "/Users/xingyicheng/project ok"},
          )

          self.assertEqual(trace["canonical_tool"], "shell.exec")
          self.assertNotIn("/Users/xingyicheng", str(trace))
          self.assertNotIn("secret", str(trace))


  if __name__ == "__main__":
      unittest.main()
  ```

- [ ] **Step 2: Run tests to verify missing module failure**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_goals_skills_trace -v
  ```

  Expected: FAIL with missing `core.agent.goals`.

- [ ] **Step 3: Implement goal classifier**

  Create `core/agent/goals.py`:

  ```python
  from __future__ import annotations


  def classify_goal(text: str) -> dict:
      raw = str(text or "").strip()
      lowered = raw.lower()
      if "自动导出" in raw or ("export" in lowered and "page" in lowered):
          return {
              "domain": "onboarding",
              "user_text": raw,
              "target_objects": ["page", "table"],
              "desired_outcome": "solidify_export_capability",
              "success_criteria": ["observe_page", "search_existing_capability", "produce_explore_review"],
          }
      if any(word in raw for word in ["测试", "修复", "文件", "脚本"]) or any(word in lowered for word in ["test", "fix", "file", "shell"]):
          return {
              "domain": "workspace",
              "user_text": raw,
              "target_objects": ["workspace"],
              "desired_outcome": "autonomous_workspace_task",
              "success_criteria": ["plan", "use_workspace_tools", "show_diff_or_shell_result"],
          }
      return {
          "domain": "general",
          "user_text": raw,
          "target_objects": [],
          "desired_outcome": "answer_or_plan",
          "success_criteria": ["respond_with_evidence"],
      }
  ```

- [ ] **Step 4: Implement skills registry**

  Create `core/agent/skills.py`:

  ```python
  from __future__ import annotations

  SKILLS = {
      "general-agent-skill": {
          "name": "general-agent-skill",
          "version": "2026-07-17",
          "procedure_steps": ["understand_goal", "inspect_workspace_or_tools", "execute_with_permission", "review_result"],
      },
      "web-onboarding-skill": {
          "name": "web-onboarding-skill",
          "version": "2026-07-17",
          "procedure_steps": ["observe_page", "search_knowledge", "match_capability", "write_explore_review"],
      },
      "crawshrimp-adapter-skill": {
          "name": "crawshrimp-adapter-skill",
          "version": "2026-07-17",
          "procedure_steps": ["draft_adapter", "validate_adapter", "install_with_approval"],
      },
      "web-automation-skill": {
          "name": "web-automation-skill",
          "version": "2026-07-17",
          "procedure_steps": ["prefer_api_first", "use_dom_when_needed", "record_evidence"],
      },
  }


  def select_skills(goal: dict) -> list[dict]:
      domain = str((goal or {}).get("domain") or "")
      names = ["general-agent-skill"]
      if domain == "onboarding":
          names.extend(["web-onboarding-skill", "crawshrimp-adapter-skill", "web-automation-skill"])
      return [SKILLS[name] for name in names if name in SKILLS]
  ```

- [ ] **Step 5: Implement safe public trace helpers**

  Create `core/agent/public_trace.py`:

  ```python
  from __future__ import annotations

  import re

  PATH_RE = re.compile(r"(?<![\\w/])/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:/[^\\s,;]+)?", re.I)
  SECRET_RE = re.compile(r"(token|api[_-]?key|authorization|password|secret)\\s*[:=]\\s*[^\\s,;}]+", re.I)


  def redact_public(value):
      if isinstance(value, str):
          return SECRET_RE.sub(r"\\1=[redacted]", PATH_RE.sub("[workspace]", value))
      if isinstance(value, list):
          return [redact_public(item) for item in value]
      if isinstance(value, dict):
          result = {}
          for key, item in value.items():
              name = str(key or "")
              if re.search(r"token|secret|credential|api[_-]?key|path|websocket|cdp", name, re.I):
                  result[name] = "[redacted]"
              else:
                  result[name] = redact_public(item)
          return result
      return value


  def public_reasoning_summary(goal: dict, skills: list[dict], plan: dict) -> dict:
      domain = str((goal or {}).get("domain") or "general")
      skill_names = [str(skill.get("name") or "") for skill in skills or [] if skill.get("name")]
      return {
          "kind": "reasoning_summary",
          "title": "目标与方法",
          "summary": f"识别为 {domain} 目标；将使用 {', '.join(skill_names)}。",
          "goal": redact_public(goal or {}),
          "skills": skill_names,
          "plan": redact_public(plan or {}),
      }


  def toolchain_trace_item(tool_call: dict, output: dict | None = None, error: str = "") -> dict:
      return {
          "kind": "toolchain_trace",
          "tool_call_id": str(tool_call.get("tool_call_id") or tool_call.get("id") or ""),
          "canonical_tool": str(tool_call.get("tool_name") or tool_call.get("canonical_tool") or ""),
          "safe_args_summary": redact_public(tool_call.get("input") or tool_call.get("args") or {}),
          "status": "failed" if error else str((output or {}).get("status") or "completed"),
          "output_summary": redact_public(output or {}),
          "error": redact_public(error) if error else "",
      }
  ```

- [ ] **Step 6: Update prompt skill list**

  Modify `core/agent/tool_harness.py` so `PRODUCT_SKILL_NAMES` includes:

  ```python
  PRODUCT_SKILL_NAMES = (
      "general-agent-skill",
      "crawshrimp-probe-skill",
      "web-automation-skill",
      "crawshrimp-adapter-skill",
  )
  ```

- [ ] **Step 7: Run tests**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_goals_skills_trace tests.test_agent_tool_harness -v
  ```

  Expected: PASS.

- [ ] **Step 8: Commit**

  ```bash
  git add core/agent/goals.py core/agent/skills.py core/agent/public_trace.py \
    core/agent/tool_harness.py tests/test_agent_goals_skills_trace.py tests/test_agent_tool_harness.py
  git commit -m "feat(agent): add goal skill public trace layer"
  ```

### Task 7: Conversation-First Permission, Shell, and Diff Cards

**Files:**

- Create: `app/src/renderer/components/AgentPermissionCard.vue`
- Create: `app/src/renderer/components/AgentShellCard.vue`
- Create: `app/src/renderer/components/AgentDiffCard.vue`
- Create: `app/src/renderer/components/AgentPermissionCard.test.js`
- Create: `app/src/renderer/components/AgentShellCard.test.js`
- Create: `app/src/renderer/components/AgentDiffCard.test.js`
- Modify: `app/src/renderer/utils/agentWorkbenchState.js`
- Modify: `app/src/renderer/utils/agentWorkbenchState.test.js`
- Modify: `app/src/renderer/components/AgentThread.vue`
- Test: `app/src/renderer/utils/agentWorkbenchState.test.js`
- Test: component tests above

**Interfaces:**

- Consumes public event types: `permission_request`, `permission_decided`, `shell_task`, `workspace_diff`.
- Produces session state arrays: `permissions`, `shellTasks`, `workspaceDiffs`.
- Produces emits: `decide-permission`.

- [ ] **Step 1: Write reducer tests first**

  Add to `app/src/renderer/utils/agentWorkbenchState.test.js`:

  ```js
  test('reduceAgentEvents stores permission shell and diff cards', () => {
    const state = emptyAgentWorkbenchState()
    const next = reduceAgentEvents(state, [
      {
        sequence: 1,
        session_id: 's1',
        turn_id: 't1',
        type: 'permission_request',
        payload: {
          permission_id: 'perm-1',
          tool_name: 'shell.exec',
          summary: 'Run tests',
          decision_options: ['allow_once', 'allow_session', 'deny'],
        },
      },
      {
        sequence: 2,
        session_id: 's1',
        turn_id: 't1',
        type: 'shell_task',
        payload: {
          shell_task_id: 'shell-1',
          status: 'completed',
          exit_code: 0,
          output: 'ok',
        },
      },
      {
        sequence: 3,
        session_id: 's1',
        turn_id: 't1',
        type: 'workspace_diff',
        payload: {
          checkpoint_id: 'ck-1',
          summary: '1 file changed',
          files: [{ path: 'notes.txt', lines_added: 1, lines_removed: 0 }],
        },
      },
    ])

    const session = next.sessions.s1
    assert.equal(session.permissions[0].permission_id, 'perm-1')
    assert.equal(session.shellTasks[0].shell_task_id, 'shell-1')
    assert.equal(session.workspaceDiffs[0].checkpoint_id, 'ck-1')
  })
  ```

- [ ] **Step 2: Run reducer test to verify failure**

  ```bash
  node --test app/src/renderer/utils/agentWorkbenchState.test.js
  ```

  Expected: FAIL because the reducer does not store the new card arrays.

- [ ] **Step 3: Extend session state and reducer**

  In `createSessionState()`, add:

  ```js
  permissions: Array.isArray(patch.permissions) ? patch.permissions : [],
  shellTasks: Array.isArray(patch.shellTasks) ? patch.shellTasks : [],
  workspaceDiffs: Array.isArray(patch.workspaceDiffs) ? patch.workspaceDiffs : [],
  ```

  In `reduceAgentEvent()` add:

  ```js
  } else if (type === 'permission_request') {
    current.permissions = upsertById(current.permissions, normalizePermission(payload), 'permission_id').slice(-20)
  } else if (type === 'permission_decided') {
    current.permissions = upsertById(current.permissions, normalizePermission(payload), 'permission_id').slice(-20)
  } else if (type === 'shell_task') {
    current.shellTasks = upsertById(current.shellTasks, normalizeShellTask(payload), 'shell_task_id').slice(-20)
  } else if (type === 'workspace_diff') {
    current.workspaceDiffs = upsertById(current.workspaceDiffs, normalizeWorkspaceDiff(payload), 'checkpoint_id').slice(-20)
  ```

  Add helpers:

  ```js
  function upsertById(rows = [], item = {}, key = 'id') {
    if (!item?.[key]) return Array.isArray(rows) ? rows : []
    const next = (Array.isArray(rows) ? rows : []).filter(row => row?.[key] !== item[key])
    next.push(item)
    return next
  }

  function normalizePermission(payload = {}) {
    return {
      permission_id: String(payload.permission_id || payload.id || ''),
      tool_name: String(payload.tool_name || payload.canonical_tool || ''),
      summary: String(payload.summary || payload.description || '').slice(0, 600),
      state: String(payload.state || payload.decision || 'pending'),
      decision_options: Array.isArray(payload.decision_options) ? payload.decision_options.map(String) : ['allow_once', 'allow_session', 'deny'],
    }
  }

  function normalizeShellTask(payload = {}) {
    return {
      shell_task_id: String(payload.shell_task_id || payload.id || ''),
      status: String(payload.status || ''),
      exit_code: Number(payload.exit_code || 0) || 0,
      cwd: String(payload.cwd || '.'),
      output: String(payload.output || '').slice(0, 4000),
      truncated: Boolean(payload.truncated),
    }
  }

  function normalizeWorkspaceDiff(payload = {}) {
    return {
      checkpoint_id: String(payload.checkpoint_id || payload.id || ''),
      summary: String(payload.summary || '').slice(0, 600),
      files: Array.isArray(payload.files) ? payload.files.slice(0, 20).map(file => ({
        path: String(file.path || ''),
        lines_added: Number(file.lines_added || 0) || 0,
        lines_removed: Number(file.lines_removed || 0) || 0,
      })) : [],
    }
  }
  ```

- [ ] **Step 4: Add Vue cards**

  Create `AgentPermissionCard.vue`:

  ```vue
  <template>
    <section class="agent-inline-card permission">
      <p class="card-kicker">权限请求</p>
      <h3>{{ permission.tool_name }}</h3>
      <p>{{ permission.summary }}</p>
      <div class="actions" v-if="permission.state === 'pending'">
        <button type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'allow_once' })">允许一次</button>
        <button type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'allow_session' })">本会话允许</button>
        <button type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'deny' })">拒绝</button>
      </div>
      <p v-else class="state">已处理：{{ permission.state }}</p>
    </section>
  </template>

  <script setup>
  defineProps({ permission: { type: Object, required: true } })
  defineEmits(['decide'])
  </script>
  ```

  Create `AgentShellCard.vue`:

  ```vue
  <template>
    <section class="agent-inline-card shell">
      <p class="card-kicker">Shell</p>
      <div class="shell-line">
        <strong>{{ task.status }}</strong>
        <code>exit {{ task.exit_code }}</code>
      </div>
      <pre>{{ task.output }}</pre>
      <p v-if="task.truncated" class="state">输出已截断</p>
    </section>
  </template>

  <script setup>
  defineProps({ task: { type: Object, required: true } })
  </script>
  ```

  Create `AgentDiffCard.vue`:

  ```vue
  <template>
    <section class="agent-inline-card diff">
      <p class="card-kicker">文件变更</p>
      <h3>{{ diff.summary }}</h3>
      <ul>
        <li v-for="file in diff.files" :key="file.path">
          <code>{{ file.path }}</code>
          <span>+{{ file.lines_added }} / -{{ file.lines_removed }}</span>
        </li>
      </ul>
    </section>
  </template>

  <script setup>
  defineProps({ diff: { type: Object, required: true } })
  </script>
  ```

- [ ] **Step 5: Render cards in `AgentThread.vue`**

  Import the three cards and add props:

  ```js
  import AgentPermissionCard from './AgentPermissionCard.vue'
  import AgentShellCard from './AgentShellCard.vue'
  import AgentDiffCard from './AgentDiffCard.vue'
  ```

  Add props:

  ```js
  permissions: { type: Array, default: () => [] },
  shellTasks: { type: Array, default: () => [] },
  workspaceDiffs: { type: Array, default: () => [] },
  ```

  Add emits:

  ```js
  'decide-permission'
  ```

  Add template blocks after approval/explore cards:

  ```vue
  <AgentPermissionCard
    v-for="permission in permissions"
    :key="permission.permission_id"
    :permission="permission"
    @decide="$emit('decide-permission', $event)"
  />
  <AgentShellCard
    v-for="task in shellTasks"
    :key="task.shell_task_id"
    :task="task"
  />
  <AgentDiffCard
    v-for="diff in workspaceDiffs"
    :key="diff.checkpoint_id"
    :diff="diff"
  />
  ```

- [ ] **Step 6: Run renderer tests**

  ```bash
  node --test app/src/renderer/utils/agentWorkbenchState.test.js \
    app/src/renderer/components/AgentPermissionCard.test.js \
    app/src/renderer/components/AgentShellCard.test.js \
    app/src/renderer/components/AgentDiffCard.test.js
  ```

  Expected: PASS.

- [ ] **Step 7: Commit**

  ```bash
  git add app/src/renderer/utils/agentWorkbenchState.js app/src/renderer/utils/agentWorkbenchState.test.js \
    app/src/renderer/components/AgentThread.vue \
    app/src/renderer/components/AgentPermissionCard.vue app/src/renderer/components/AgentShellCard.vue app/src/renderer/components/AgentDiffCard.vue \
    app/src/renderer/components/AgentPermissionCard.test.js app/src/renderer/components/AgentShellCard.test.js app/src/renderer/components/AgentDiffCard.test.js
  git commit -m "feat(agent): render permission shell diff cards"
  ```

### Task 8: P0 End-to-End Contract and Regression Bundle

**Files:**

- Create: `tests/test_agent_general_p0_contract.py`
- Modify: `app/agent-worker/src/runtimeAdapter.test.mjs`
- Modify: `app/src/renderer/utils/agentWorkbenchState.test.js`
- Test: full targeted bundle below

**Interfaces:**

- Consumes all earlier tasks.
- Produces a single P0 proof path:
  `goal -> skills -> workspace/shell allowed by developer_workspace -> browser observe / knowledge / capability match -> explore review -> author draft/validate/install approval pending -> diff/shell/permission public events`.

- [ ] **Step 1: Write P0 contract test**

  Create `tests/test_agent_general_p0_contract.py`:

  ```python
  import asyncio
  import tempfile
  import unittest
  from pathlib import Path

  from core.agent.goals import classify_goal
  from core.agent.models import ModelRef
  from core.agent.service import AgentService
  from core.agent.store import AgentStore
  from core.agent.trust import default_trust_profile


  class AgentGeneralP0ContractTests(unittest.IsolatedAsyncioTestCase):
      async def asyncSetUp(self):
          self.temp_dir = tempfile.TemporaryDirectory()
          self.root = Path(self.temp_dir.name)
          self.store = AgentStore(self.root / "agent-runtime.db")
          self.service = AgentService(self.store, data_root=self.root, development_zone=True)
          self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
          self.store.upsert_trust_profile(self.session["session_id"], default_trust_profile("developer_workspace", self.root))
          self.turn = self.service.create_turn(
              self.session["session_id"],
              "这个页面以后要能自动导出",
              "auto",
              self.session["model_ref"],
          )

      async def asyncTearDown(self):
          self.temp_dir.cleanup()

      async def test_general_agent_p0_contract(self):
          goal = classify_goal(self.turn["content"])
          self.assertEqual(goal["domain"], "onboarding")

          shell = await self.service.execute_tool(
              self.turn["turn_id"],
              "call-shell",
              "shell_exec",
              {"cmd": "python -c \"print('p0-shell-ok')\"", "cwd": ".", "timeout_seconds": 5},
              "idem-shell",
          )
          write = await self.service.execute_tool(
              self.turn["turn_id"],
              "call-write",
              "workspace_write_file",
              {"path": "agent-notes.txt", "content": "observe -> search -> review\n", "overwrite": False},
              "idem-write",
          )
          events = self.store.list_events(self.turn["turn_id"], 0)
          event_types = [event["event_type"] for event in events]

          self.assertEqual(shell["status"], "completed")
          self.assertEqual(shell["output"]["status"], "completed")
          self.assertEqual(write["output"]["path"], "agent-notes.txt")
          self.assertIn("shell_task", event_types)
          self.assertIn("workspace_diff", event_types)
          self.assertNotIn(str(self.root), str(events))


  if __name__ == "__main__":
      unittest.main()
  ```

- [ ] **Step 2: Run P0 contract test**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_general_p0_contract -v
  ```

  Expected: PASS after Tasks 1-7.

- [ ] **Step 3: Run full targeted backend bundle**

  ```bash
  PYTHONPATH=. .venv/bin/python -m unittest \
    tests.test_agent_trust \
    tests.test_agent_workspace_tools \
    tests.test_agent_shell_tools \
    tests.test_agent_goals_skills_trace \
    tests.test_agent_tool_harness \
    tests.test_agent_store \
    tests.test_agent_api \
    tests.test_agent_author_tools \
    tests.test_agent_browser_binding \
    tests.test_agent_general_p0_contract \
    -v
  ```

  Expected: PASS.

- [ ] **Step 4: Run full targeted worker/renderer bundle**

  ```bash
  node --test \
    app/agent-worker/src/runtimeAdapter.test.mjs \
    app/agent-worker/src/capabilityBroker.test.mjs \
    app/agent-worker/src/intentPlanner.test.mjs \
    app/src/renderer/utils/agentWorkbenchState.test.js \
    app/src/renderer/components/AgentPermissionCard.test.js \
    app/src/renderer/components/AgentShellCard.test.js \
    app/src/renderer/components/AgentDiffCard.test.js \
    app/src/agentEventDto.test.js
  ```

  Expected: PASS.

- [ ] **Step 5: Save verification note**

  Create `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-p0.md` with:

  ```markdown
  # Crawshrimp General Agent P0 Verification

  Branch: codex/agent-browser-workspace

  Verified:
  - TrustProfile and PermissionRequest contracts.
  - Workspace read/list/grep/apply_patch/write/diff contracts.
  - Shell foreground execution contract.
  - Gateway dispatch for workspace and shell tools.
  - Conversation reducer/cards for permission, shell, and diff events.
  - P0 contract path for developer_workspace.

  Commands:
  - PYTHONPATH=. .venv/bin/python -m unittest tests.test_agent_trust tests.test_agent_workspace_tools tests.test_agent_shell_tools tests.test_agent_goals_skills_trace tests.test_agent_tool_harness tests.test_agent_store tests.test_agent_api tests.test_agent_author_tools tests.test_agent_browser_binding tests.test_agent_general_p0_contract -v
  - node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/intentPlanner.test.mjs app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentPermissionCard.test.js app/src/renderer/components/AgentShellCard.test.js app/src/renderer/components/AgentDiffCard.test.js app/src/agentEventDto.test.js

  Live L2:
  - Not run.
  - Requires explicit user authorization, independent ports, independent data_root, independent Electron user-data, and a temporary repo/worktree for shell/workspace tasks.
  ```

- [ ] **Step 6: Commit final verification**

  ```bash
  git add tests/test_agent_general_p0_contract.py docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-p0.md
  git commit -m "test(agent): verify general agent p0 contract"
  ```

---

## Plan Self-Review

**Spec coverage:**

- General agent direction: Task 4 exposes Gateway workspace/shell tools; Task 5 dispatches them; Task 8 verifies the P0 contract.
- Shell/write autonomy: Tasks 1-5 implement TrustProfile, permissions, workspace write/patch/diff, and shell exec.
- Grok Build alignment: Task 3 models bash execution; Task 4 models tool descriptions; Task 7 models tool progress cards; P1 is explicitly reserved for background shell, hook runner, and richer sandbox.
- Crawshrimp harness/ecosystem: Task 5 preserves Gateway and existing tools; Task 6 keeps onboarding goal/skills; Task 8 verifies adapter-friendly development zone.
- Conversation-first UI: Task 7 adds inline Permission/Shell/Diff cards without a separate workbench.
- Existing scripts/browser/data/author paths: Tasks 4-5 extend rather than replace current tool registry and service dispatch.
- Denied paths and safety: Tasks 1-3 cover `.env`, SSH key, browser profile, token/cookie-style restrictions, cwd bounds, timeout, and output limits.
- No live environment conflict: Global constraints and Task 8 keep L2 opt-in and isolated.

**Known deferrals with explicit follow-up plans:**

- P1: background shell, `shell.kill`, `shell.task_output`, command/http hooks, full Grok/Codex patch parser, project-level permission UI.
- P2: persistent memory management and FTS/vector.
- P3: scheduled crawl and heartbeat.

**Validation order:**

1. Run each task’s focused red/green test.
2. Commit after each task.
3. Run Task 8 backend and worker/renderer bundles before claiming P0 complete.
4. Do not run live browser/Electron L2 unless explicitly authorized with isolated runtime settings.
