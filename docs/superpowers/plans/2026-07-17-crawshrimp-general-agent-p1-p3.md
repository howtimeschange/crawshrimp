# Crawshrimp General Agent P1-P3 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend P0 from “controlled workspace/shell autonomy” into a product-grade general agent substrate: background shell lifecycle, durable memory/persona/soul, and agent-facing scheduled crawl/heartbeat tools.

**Architecture:** Keep the current conversation-first UI, Python/FastAPI Gateway, SQLite `AgentStore`, existing task scheduler, and existing task heartbeat as the authorities. Add narrow Gateway tools and public events so the agent can plan, execute, remember, schedule, monitor, and review without bypassing Crawshrimp’s adapter/task/browser ecosystem.

**Tech Stack:** Python 3 + FastAPI + SQLite + `unittest`; existing `core/scheduler.py`, `core/data_sink.py`, `core/agent/service.py`, `core/agent/tool_registry.py`, `core/agent/tool_harness.py`; Node renderer DTO/reducer tests where public event shapes change.

## Global Constraints

- Branch: `codex/agent-browser-workspace`.
- Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`.
- No subagents. Execute inline in this session.
- Do not start existing frontend/backend/Electron dev environments. If live runtime is needed later, use isolated ports, `data_root`, and Electron user-data.
- Preserve unrelated runtime noise such as `.electron-user-data-agent-browser-electron-l2-live/`.
- UI stays conversation-first. Browser preview opens only for browser work; shell/file/schedule/memory status appears as inline cards/events.
- Gateway remains the only side-effect authority. Worker may call tools but must not directly access filesystem, shell, scheduler, browser internals, or local paths.
- Trust profile and permission controls from P0 continue to apply to shell/write tools.
- P3 must reuse `core/scheduler.py`, `task_schedules`, `task_runs.last_seen_at`, and `data_sink.heartbeat_run`; do not create a parallel scheduler.

---

## File Map

Modify:

- `core/agent/store.py` — extend shell task records, add memory/persona/soul tables, add agent schedule review records.
- `core/agent/shell.py` — add background process manager, `shell.kill`, and `shell.task_output`.
- `core/agent/shell_tools.py` — route background lifecycle commands.
- `core/agent/tool_registry.py` — expose memory/persona/schedule tools in the Gateway tool surface.
- `core/agent/tool_harness.py` — add tool schemas and prompt rules for background shell, memory, persona/soul, and schedules.
- `core/agent/service.py` — dispatch new tools, inject memory/persona/soul into bootstrap, and emit public events.
- `core/agent/event_dto.py` and `app/src/agentEventDto.js` — allow safe public fields for memory/schedule/heartbeat events.
- `tests/test_agent_shell_tools.py` — background shell lifecycle tests.
- `tests/test_agent_trust.py` / `tests/test_agent_store.py` — store migration/round-trip tests as needed.
- `tests/test_agent_tool_harness.py` — tool surface/schema/prompt assertions.
- `tests/test_agent_api.py` — service/API dispatch contract tests.
- `tests/test_agent_goals_skills_trace.py` — memory/persona/skill trace coverage.
- `tests/test_task_schedules_data_sink.py` / `tests/test_task_schedules_api.py` — schedule heartbeat/readiness coverage if data_sink/API helpers change.
- `app/src/agentEventDto.test.js` — public DTO alignment tests.

Create:

- `core/agent/memory.py` — OpsMemory service: remember/search/forget with source, confidence, expiry, and evidence ref fields.
- `core/agent/persona.py` — default persona and soul policy service.
- `core/agent/schedule_tools.py` — agent-facing schedule/heartbeat wrappers over existing `data_sink` and `scheduler`.
- `tests/test_agent_memory_persona.py` — durable memory/persona/soul behavior.
- `tests/test_agent_schedule_tools.py` — schedule creation/list/review/heartbeat behavior without starting dev services.

---

## Task 1: P0 Review Closeout Fixes

**Files:**

- Modify: `core/agent/event_dto.py`
- Modify: `app/src/agentEventDto.js`
- Modify: `core/agent/store.py`
- Modify: `core/agent/service.py`
- Modify: `tests/test_agent_api.py`
- Modify: `tests/test_agent_trust.py`
- Modify: `tests/test_agent_general_p0_contract.py`
- Modify: `app/src/agentEventDto.test.js`

**Interfaces:**

- Preserve P0 public event behavior.
- Add `agent_permissions.consumed_at`.
- `allow_once` grant is consumed once by matching `session_id + tool_name + input_hash`.
- `deny` blocks the same turn/tool/input without reopening a duplicate pending request.

- [x] Review P0 side-effect tools, permission flow, public DTOs, shell env, and workspace write boundaries.
- [x] Fix `workspace_diff` path sanitizer to allow safe generic workspace paths while filtering secrets/absolute paths/traversal.
- [x] Fix `allow_once` to work across model retry tool IDs and consume exactly once.
- [x] Fix same-turn denied permission loops.
- [x] Validate with targeted Python/Node suites.

## Task 2: P1 Background Shell Lifecycle

**Files:**

- Modify: `core/agent/store.py`
- Modify: `core/agent/shell.py`
- Modify: `core/agent/shell_tools.py`
- Modify: `core/agent/tool_harness.py`
- Modify: `tests/test_agent_shell_tools.py`
- Modify: `tests/test_agent_tool_harness.py`

**Interfaces:**

- Extend `shell.exec` args with `background: boolean = false`.
- Implement `shell.task_output(shell_task_id, output_limit=20000) -> {shell_task_id,status,exit_code,cwd,output,truncated}`.
- Implement `shell.kill(shell_task_id) -> {shell_task_id,status,exit_code,output,truncated}`.
- Store shell output incrementally in `agent_shell_tasks.output_json`.
- Status values: `running`, `completed`, `failed`, `timeout`, `killed`.

- [x] Add failing tests:
  - background `shell.exec` returns quickly with `status="running"`;
  - `shell.task_output` shows running output and then completed output;
  - `shell.kill` terminates a long-running process and persists `status="killed"`;
  - existing foreground shell tests still pass.
- [x] Implement store helpers:
  - `update_shell_task_output(shell_task_id, output, truncated, status="", exit_code=None)`;
  - allow `finish_shell_task(..., status="killed")`;
  - keep old rows migratable.
- [x] Implement in-process background manager in `core/agent/shell.py`:
  - spawn via the same safe env/cwd/command policy as foreground;
  - capture stdout/stderr into redacted bounded output;
  - finish task asynchronously;
  - kill only tasks from the same process registry; if missing, return current persisted status or controlled error.
- [x] Wire `shell.kill` and `shell.task_output` in `ShellTools`.
- [x] Update tool schema/prompt copy so the agent knows when to use foreground vs background.
- [x] Run `tests.test_agent_shell_tools tests.test_agent_tool_harness`.

## Task 3: P2 Durable Memory, Persona, Soul, and Skill Expansion

**Files:**

- Create: `core/agent/memory.py`
- Create: `core/agent/persona.py`
- Create: `tests/test_agent_memory_persona.py`
- Modify: `core/agent/store.py`
- Modify: `core/agent/skills.py`
- Modify: `core/agent/public_trace.py`
- Modify: `core/agent/tool_registry.py`
- Modify: `core/agent/tool_harness.py`
- Modify: `core/agent/service.py`
- Modify: `tests/test_agent_goals_skills_trace.py`
- Modify: `tests/test_agent_tool_harness.py`
- Modify: `tests/test_agent_api.py`

**Interfaces:**

- `memory.remember(content, kind="note", scope="project", source_ref="", confidence=0.8, expires_at="")`.
- `memory.search(query, limit=5, kind="")`.
- `memory.forget(memory_id)`.
- Bootstrap includes:
  - `persona`: display name, tone, interaction rules;
  - `soul_policy`: evidence-first/no-fake-success/approval-respect/distill-capability principles;
  - bounded `memories` retrieved from current turn text.
- Extend skills with `data-analysis-skill` and `scheduled-data-crawl-skill`.

- [x] Add failing memory/persona tests:
  - default persona/soul loads for a new session;
  - remember/search returns scoped memories with confidence/source/evidence fields;
  - forget marks memory deleted and hides it from search;
  - bootstrap injects bounded memory/persona/soul without local paths or secrets.
- [x] Add store schema:
  - `agent_memories(memory_id, session_id, scope, kind, content, summary, source_ref, confidence, expires_at, deleted_at, created_at, updated_at)`;
  - `agent_personas(session_id, display_name, tone, interaction_rules_json, user_preferences_json, updated_at)`;
  - `agent_soul_policies(session_id, principles_json, refusal_rules_json, escalation_rules_json, review_rules_json, updated_at)`.
- [x] Implement `OpsMemoryService` with simple deterministic keyword scoring first; keep fields compatible with later FTS/vector.
- [x] Implement `PersonaService` defaults and safe public DTOs.
- [x] Expose memory tools via Gateway for developer/trusted profiles.
- [x] Inject persona/soul/relevant memories into worker bootstrap and system prompt.
- [x] Extend skill registry and public trace so selected skill names are visible.
- [x] Run `tests.test_agent_memory_persona tests.test_agent_goals_skills_trace tests.test_agent_api tests.test_agent_tool_harness`.

## Task 4: P3 Agent-Facing Schedule and Heartbeat Tools

**Files:**

- Create: `core/agent/schedule_tools.py`
- Create: `tests/test_agent_schedule_tools.py`
- Modify: `core/agent/tool_registry.py`
- Modify: `core/agent/tool_harness.py`
- Modify: `core/agent/service.py`
- Modify: `core/agent/event_dto.py`
- Modify: `app/src/agentEventDto.js`
- Modify: `tests/test_agent_api.py`
- Modify: `tests/test_task_schedules_data_sink.py`
- Modify: `app/src/agentEventDto.test.js`

**Interfaces:**

- `schedules.list(adapter_id="", task_id="", enabled=null, keyword="", limit=20)`.
- `schedules.create(adapter_id, task_id, title, frequency, time_of_day, weekday=null, params={}, notify_channel="none")`.
- `schedules.run_now(schedule_uid)`.
- `schedules.review(schedule_uid) -> {schedule, last_run, health, heartbeat_age_seconds, recommendation}`.
- `heartbeat.check(run_id="", adapter_id="", task_id="", stale_after_seconds=900)`.
- Public events: `schedule_review`, `heartbeat_status`.

- [x] Add failing schedule tool tests using temporary `data_root`:
  - create/list schedule through agent tool without touching live scheduler services;
  - review reports `never_run`, `healthy`, and `stale` states from `task_runs.last_seen_at`;
  - heartbeat check returns safe public fields only.
- [x] Implement `AgentScheduleTools` as a wrapper over existing `data_sink` and `scheduler` helpers.
- [x] Register schedule tools in Gateway; only expose for developer/trusted profiles.
- [x] Dispatch schedule tools in `AgentService` and emit `schedule_review` / `heartbeat_status`.
- [x] Public DTO allows safe schedule ids/status/timestamps but not local output paths.
- [x] Run `tests.test_agent_schedule_tools tests.test_task_schedules_data_sink tests.test_agent_api app/src/agentEventDto.test.js`.

## Inline Review Findings Fixed

- [x] P0 shell now rewrites `HOME` to the workspace root and blocks literal parent-directory traversal or obvious local-machine absolute paths outside the workspace.
- [x] P1 background shell timeout now covers the entire process lifetime, including commands that close stdout/stderr before sleeping.
- [x] P1 `shell.kill` no longer reports `killed` when the in-process handle is unavailable; it returns a controlled failed status instead.
- [x] P3 `schedules.create` now validates `adapter_id`, `task_id`, `frequency`, `time_of_day`, and weekly `weekday` before persisting.
- [x] P3 `schedules.run_now` no longer awaits user callbacks while the temporary `data_root` monkeypatch is active.
- [x] Public Python/JS agent event DTOs now redact local paths and token/API-key assignments inside ordinary string values, not only forbidden key names.
- [x] Inline permission card exposes `allow_project` when the backend includes it in `decision_options`.
- [x] Tool wire-name round-trip now explicitly covers memory and schedule tools, so `schedules_run_now` resolves to `schedules.run_now` instead of `schedules.run.now`.
- [x] Permission replay now checks completed idempotent tool calls before consuming an `allow_once` grant; pending retries reuse the existing request instead of creating duplicate cards.
- [x] Gateway shell now redirects `TMPDIR`/`TMP`/`TEMP` into a workspace-local ignored temp directory instead of inheriting host temp paths.
- [x] JS renderer event DTO allowlists are now in parity with Python for `analysis_source` and explore review events/fields.
- [x] Schedule side-effect permission requests are marked destructive, and the permission reducer default includes `allow_project`.
- [x] Worktree-local Electron runtime directories with the agent-browser prefix are ignored without deleting existing runtime state.

## Task 5: Final Inline Review, Validation, and Commit

**Files:**

- All changed files.

**Interfaces:**

- No new external services.
- Local commit on `codex/agent-browser-workspace`.

- [x] Run scoped Python validation:
  - `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_trust tests.test_agent_workspace_tools tests.test_agent_shell_tools tests.test_agent_goals_skills_trace tests.test_agent_memory_persona tests.test_agent_schedule_tools tests.test_agent_tool_harness tests.test_agent_store tests.test_agent_api tests.test_agent_author_tools tests.test_agent_browser_binding tests.test_agent_general_p0_contract tests.test_task_schedules_data_sink tests.test_task_schedules_api tests.test_task_schedules_scheduler -v`
- [x] Run scoped Node validation:
  - `node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/intentPlanner.test.mjs app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentPermissionCard.test.js app/src/renderer/components/AgentShellCard.test.js app/src/renderer/components/AgentDiffCard.test.js app/src/agentEventDto.test.js app/src/renderer/views/AgentWorkbench.permission.test.js app/src/renderer/components/AgentThread.source.test.js`
- [x] Run syntax/format guards:
  - `PYTHONPATH=. venv/bin/python -m py_compile core/agent/workspace.py core/agent/shell.py core/agent/store.py core/agent/service.py core/api_server.py core/agent/event_dto.py core/agent/memory.py core/agent/persona.py core/agent/schedule_tools.py`
  - `node --check app/src/main.js`
  - `node --check app/src/agentEventDto.js`
  - `git diff --check`
- [x] Inline code review:
  - permission scope and one-shot grant;
  - background shell process ownership and redaction;
  - memory path/secret redaction;
  - schedule/heartbeat wrappers do not bypass existing scheduler/data_sink;
  - public DTO parity Python/JS.
- [x] Fix any findings.
- [x] `git status --short --branch`.
- [x] Commit staged tracked changes only; preserve unrelated untracked runtime directories.
