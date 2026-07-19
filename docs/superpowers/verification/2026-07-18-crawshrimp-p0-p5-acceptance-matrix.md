# Crawshrimp P0-P5 Acceptance Matrix

## Rule

This matrix is derived from `2026-07-16-crawshrimp-ops-agent-platform-design.md`.
Unit or FakeRuntime evidence proves a contract only. A phase is not ready for
delivery until its listed application-shell scenario is also observed against
the isolated development runtime.

## P0: Onboarding benchmark

| Requirement | Contract evidence | Application-shell scenario | Status |
| --- | --- | --- | --- |
| Goal, plan, skill, capability match and public trace are durable and replayable | `tests.test_agent_goal_plan_review`, `tests.test_agent_goals_skills_trace`, `tests.test_agent_public_trace_projection`; renderer lifecycle tests | Send `这个页面以后要能自动导出`; observe Goal/Plan/Skill/Trace cards | Pending live |
| Observe -> knowledge -> search -> review -> one_off | `tests.test_agent_onboarding_pipeline` | Complete one-off choice with a real embedded page | Passed 2026-07-19 (`turn-fadcc77f1bf44a12ac9b25652e3dd181`) |
| Solidify -> draft -> validate -> install approval | `tests.test_agent_onboarding_pipeline`, `tests.test_agent_author_tools` | Exercise through install-approval pending, without installing an unreviewed adapter | Passed 2026-07-19 (`turn-5de4bfebb3aa4c6488717494e504470f`; approval cancelled, no install) |
| Approval evidence is real and fail-closed | `tests.test_agent_approval_screenshot`; Electron Temu evidence PNG | Run a browser-backed approval and inspect the screenshot/card | Passed 2026-07-18 |
| A general login-page handoff owns a real binding and waits for the operator | `tests.test_agent_onboarding_pipeline`, `tests.test_agent_capability_graph`, Worker intent/runtime tests | Open Temu login without requesting export; keep the embedded page and turn alive for manual control | Partially passed 2026-07-19 (`turn-c6182e306e7b4b579f5b0abdbbb3fc50` is running and the Temu seller login page is visible; login/userInfo and a fresh post-restart capability summary remain pending) |

## P1: Workspace autonomy

| Requirement | Contract evidence | Application-shell scenario | Status |
| --- | --- | --- | --- |
| Trust modes and AllowOnce/Session/Project/Deny | `tests.test_agent_trust` | Send a workspace task in `developer_workspace`, inspect permission card and deny/allow behavior | Pending live |
| Workspace read/write/patch/diff/checkpoint/rollback | `tests.test_agent_workspace_tools`, `tests.test_agent_workspace_rollback` | Apply a harmless patch in a dedicated temporary workspace and roll it back | Pending live |
| Shell foreground/background/output/kill | `tests.test_agent_shell_tools` | Run a harmless workspace-local command and inspect shell card | Pending live |
| Trusted hooks and sandbox recovery | `tests.test_agent_hooks_sandbox_recovery` | Covered by isolated contract; no user filesystem L2 until a disposable workspace is selected | Pending L2 |

## P2: Operations memory

| Requirement | Contract evidence | Application-shell scenario | Status |
| --- | --- | --- | --- |
| Safe remember/search/forget with provenance and confidence | `tests.test_agent_memory_persona`, `tests.test_agent_memory_policy` | Give a safe preference, start a new turn, verify memory note/reuse | Passed 2026-07-19 (write `turn-97f16bcc91b54fdfb8c388fc217a8dea`; reuse `turn-0e02eb37648f4a859341206fa4de8544`) |
| Persona and soul are auditable and cannot weaken policy | `tests.test_agent_goals_skills_trace`, `tests.test_agent_memory_persona` | Inspect rendered goal/review while a permission boundary remains intact | Pending live |

## P3: Schedules and heartbeat

| Requirement | Contract evidence | Application-shell scenario | Status |
| --- | --- | --- | --- |
| Natural-language schedule -> preview -> exact approval -> Task Center schedule | `tests.test_agent_schedule_planner_heartbeat_review`, `tests.test_agent_schedule_tools`, `tests.test_task_schedules_*` | Send a weekly-export request; verify preview and approval before persistence | Pending live |
| Revalidation, skipped/stale/login/blocked review | `tests.test_agent_schedule_planner_heartbeat_review`, `tests.test_task_schedules_*` | Use a disposable short-interval schedule only after explicit live approval | Pending L2 |

## P4: Composition and recovery

| Requirement | Contract evidence | Application-shell scenario | Status |
| --- | --- | --- | --- |
| One goal combines export, output analysis and evidence-backed review | `tests.test_agent_composition`, `tests.test_agent_result_files_ux`, worker runtime tests | Use a same-session output and send an analysis request; verify no raw path is accepted | Pending live |
| Blocked continuation does not rerun completed export | `tests.test_agent_composition`, worker runtime tests | Resume an intentionally blocked safe run after an output exists | Pending live |

## P5: Business agents

| Scenario family | Capability evidence | Application-shell scenario | Status |
| --- | --- | --- | --- |
| Product/SKU diagnostics | catalog matrix and `temu/goods_traffic_*` profiles | Send a Temu product/SKU diagnosis request; verify capability match and required-input/approval boundary | Pending live |
| Material/cloud-drive/AI production | catalog matrix and `bala-ai-video-assistant/semir_video_material_prepare` | Send a material-preparation request using a non-sensitive sample style code; verify match and approval boundary | Pending live |
| Review/after-sales analysis | catalog matrix and `shein-helper/product_feedback` | Send a feedback review request; verify match and login/input boundary | Pending live |
| Monitoring/reporting | catalog matrix and monitored task profiles | Send a monitoring/report request; verify composition or schedule preview and evidence contract | Pending live |

## Commands already run in this continuation

```bash
PYTHONPATH=. venv/bin/python -m unittest -q \
  tests.test_agent_goal_plan_review \
  tests.test_agent_onboarding_pipeline \
  tests.test_agent_author_tools

PYTHONPATH=. venv/bin/python -m unittest -q \
  tests.test_agent_trust \
  tests.test_agent_workspace_tools \
  tests.test_agent_workspace_rollback \
  tests.test_agent_shell_tools \
  tests.test_agent_hooks_sandbox_recovery \
  tests.test_agent_memory_persona \
  tests.test_agent_memory_policy \
  tests.test_agent_schedule_planner_heartbeat_review \
  tests.test_agent_schedule_tools \
  tests.test_task_schedules_scheduler \
  tests.test_task_schedules_data_sink \
  tests.test_task_schedules_api \
  tests.test_agent_c1_tools \
  tests.test_agent_result_files_ux

node --test app/agent-worker/src/runtimeAdapter.test.mjs \
  app/agent-worker/src/capabilityBroker.test.mjs \
  app/agent-worker/src/intentPlanner.test.mjs \
  app/src/agentEventDto.test.js \
  app/src/renderer/utils/agentWorkbenchState.test.js \
  app/src/renderer/components/AgentInlineGoalCard.test.js \
  app/src/renderer/components/AgentInlinePlanCard.test.js \
  app/src/renderer/components/AgentInlineTraceCard.test.js \
  app/src/renderer/components/AgentInlineOpsReview.test.js \
  app/src/renderer/components/AgentInlineMemoryNote.test.js \
  app/src/renderer/components/AgentInlineScheduleCard.test.js \
  app/src/renderer/components/AgentInlineHeartbeatCard.test.js \
  app/src/renderer/components/AgentThread.source.test.js
```

## 2026-07-19 checkpoint verification

The latest continuation also proved the explicit browser-handoff contract and
fixed negative operation phrases such as `不要执行数据导出` at both the Worker
intent layer and the Gateway capability-match layer. This is contract evidence;
the already-running turn keeps its historical pre-fix capability event, so a
fresh application-shell turn after the next full desktop restart is still
required before marking the summary itself live-passed.

```bash
node --test tests/*.test.js
# 986 passed, 0 failed

cd app && npm test
# 803 passed, 0 failed

cd .. && PYTHONPATH=. venv/bin/python -m unittest discover -s tests -p 'test*.py' -q
# Ran 1343 tests, OK, skipped=1

cd app && npm run vite:build
# exit 0

npm run agent-worker:build
# exit 0, dist/agent-worker/index.cjs 730706 bytes

cd .. && node --test integrations/bailianCLI/test/*.test.js
# 13 passed, 0 failed
```

Temu login success and a real Excel export remain unverified and must not be
reported as complete.
