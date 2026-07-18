# Crawshrimp General Agent Remaining Platform Verification

## Scope

- Branch: `codex/agent-browser-workspace`
- Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- Frozen starting HEAD requested by Task 12: `43f2f9228d93005d1264b8942f3a487a5e29504b`
- Current verified code HEAD before this documentation commit: `43f2f9228d93005d1264b8942f3a487a5e29504b`
- Verification date: 2026-07-18 Asia/Shanghai
- Product feature changes: none

Protected untracked files were preserved and not staged:

- `docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md`
- `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md`

## Live Preflight Resolution

The stale preflight note listed missing Task 12 test and syntax-check paths. Live files at `43f2f9228d93005d1264b8942f3a487a5e29504b` contained those paths, so the focused commands could run as written.

No other process owned this worktree during the final ownership checks. The only `ps` matches were the one-shot status commands and their `rg` child processes.

## Commands And Results

| Gate | Command | Result | Count |
| --- | --- | --- | --- |
| Focused Python new suites | `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_capability_graph tests.test_agent_onboarding_pipeline tests.test_agent_memory_policy tests.test_agent_workspace_rollback tests.test_agent_hooks_sandbox_recovery tests.test_agent_schedule_planner_heartbeat_review tests.test_agent_composition -v` | PASS | 103 tests, 0 failures, 0 errors |
| Focused Node new suites | `node --test app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/orchestrationState.test.mjs app/agent-worker/src/runtimeAdapter.test.mjs app/src/agentEventDto.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js` | PASS | 126 tests, 0 failures |
| Broad Python baseline plus new suites | `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_trust tests.test_agent_workspace_tools tests.test_agent_shell_tools tests.test_agent_goals_skills_trace tests.test_agent_memory_persona tests.test_agent_schedule_tools tests.test_agent_tool_harness tests.test_agent_store tests.test_agent_api tests.test_agent_author_tools tests.test_agent_browser_binding tests.test_agent_general_p0_contract tests.test_task_schedules_data_sink tests.test_task_schedules_api tests.test_task_schedules_scheduler tests.test_agent_capability_graph tests.test_agent_onboarding_pipeline tests.test_agent_memory_policy tests.test_agent_workspace_rollback tests.test_agent_hooks_sandbox_recovery tests.test_agent_schedule_planner_heartbeat_review tests.test_agent_composition -v` | FAIL | 303 tests, 2 errors |
| Broad Node baseline plus new suites | `node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/orchestrationState.test.mjs app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentPermissionCard.test.js app/src/renderer/components/AgentShellCard.test.js app/src/renderer/components/AgentDiffCard.test.js app/src/agentEventDto.test.js app/src/renderer/views/AgentWorkbench.permission.test.js app/src/renderer/components/AgentThread.source.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js` | PASS | 150 tests, 0 failures |
| Python syntax | `PYTHONPATH=. venv/bin/python -m py_compile core/agent/capability_graph.py core/agent/onboarding.py core/agent/memory.py core/agent/soul_policy.py core/agent/review.py core/agent/workspace.py core/agent/shell.py core/agent/hooks.py core/agent/schedules.py core/agent/heartbeat.py core/agent/store.py core/agent/service.py core/agent/event_dto.py core/api_server.py` | PASS | exit 0 |
| Node syntax | `node --check app/agent-worker/src/capabilityBroker.mjs && node --check app/agent-worker/src/orchestrationState.mjs && node --check app/agent-worker/src/runtimeAdapter.mjs && node --check app/src/agentEventDto.js` | PASS | exit 0 |
| Diff whitespace | `git diff --check` | PASS | exit 0 |
| Plan self-review search | `rg -n 'T[B]D|T[O]DO|implement lat[e]r|fill in deta[i]ls|Similar to Tas[k]' docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-remaining-platform.md` | PASS | no matches, `rg` exit 1 |
| Full Python discovery | `PYTHONPATH=. venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v` | FAIL | 1291 tests, 1 failure, 4 errors, 1 skipped |
| Full app Node suite | `npm --prefix app test` | FAIL | 713 tests, 709 pass, 4 fail |
| Focused app failure capture | `npm --prefix app test 2>&1 \| rg -C 8 'not ok\|failureType\|error:\|# fail'` | PASS as diagnostic filter | captured four Node failures |
| Focused quality failure capture | `node --test app/agent-worker/test/qualityFixes.test.mjs` | FAIL | 11 tests, 10 pass, 1 fail |

## Focused New-Suite Result

Task 12 focused Python and focused Node suites passed with zero failures. This verifies the newly added Task 12 surfaces in isolation:

- Capability graph and onboarding pipeline.
- Memory policy and workspace rollback.
- Hooks, sandbox recovery, schedule planner, heartbeat review, and composition.
- Worker capability/orchestration/runtime adapters.
- Renderer DTO, polling/state reducers, and inline lifecycle cards.

## Broad Baseline Result

The broad Node baseline passed at 150 tests.

The broad Python baseline did not pass. Both errors came from `tests.test_agent_general_p0_contract.AgentGeneralP0ContractTests`:

- `test_general_agent_p0_contract`
- `test_allow_once_idempotent_replay_does_not_request_permission_again`

Both fail while executing `shell_exec` after permission approval. `default_trust_profile("developer_workspace", ...)` sets `network_policy` to `allowlist`, while `core/agent/shell.py` currently fails closed for allowlist shell execution with `ShellDeniedCommand: shell host allowlist cannot be enforced by the selected launcher`.

## Repository-Level Regression Result

Full Python discovery was run because the branch touched shared store, DTO, scheduler, and runtime surfaces. It did not pass:

- `test_agent_full_catalog_matrix.FullCatalogMatrixTests.test_author_draft_validate_in_development_zone` errored with `PermissionError: adapter authoring requires developer workspace trust`.
- `test_agent_general_p0_contract.AgentGeneralP0ContractTests.test_general_agent_p0_contract` errored with `ShellDeniedCommand: shell host allowlist cannot be enforced by the selected launcher`.
- `test_agent_general_p0_contract.AgentGeneralP0ContractTests.test_allow_once_idempotent_replay_does_not_request_permission_again` errored with the same `ShellDeniedCommand`.
- `test_bala_ai_video_review` failed import because `pytest` is not installed in the active Python environment.
- `test_temu_manifest.TemuManifestTests.test_manifest_schema_param_types_match_core_param_type_enum` failed because the core param type enum contains `date` while the manifest schema type set does not.

Full app Node suite did not pass. The four failures were:

- `app/agent-worker/test/qualityFixes.test.mjs`: `tool names use strict ASCII grammar and reject namespace/confusable shapes` expected an exception that was not thrown.
- `app/agent-worker/test/runtimeAdapter.test.mjs`: `worker bootstrap accepts only supplied safe tools and selected credential` expected `/forbidden tool/i`, but received `Bootstrap provider is required`.
- `app/agent-worker/test/runtimeAdapter.test.mjs`: `bootstrap rejects forbidden tool names case-insensitively` expected `/forbidden tool/i`, but received `Invalid tool name: BASH`.
- `app/src/renderer/components/AgentThread.resultFiles.test.js`: `result file cards expose a separate grounded-analysis action` expected source text matching `message.sourceFile`.

## Syntax, Diff, And Self-Review Result

The Python syntax check, Node syntax checks, `git diff --check`, and plan self-review search all passed.

The full Python discovery test `test_agent_full_catalog_matrix.FullCatalogMatrixTests.test_full_catalog_l0_l1_matrix_and_write_report` rewrote `docs/superpowers/verification/2026-07-14-agent-full-catalog-matrix.json` as a side effect. That generated diff was discarded because it is outside Task 12's allowed edit set.

## Warnings

- Node emitted repeated `[MODULE_TYPELESS_PACKAGE_JSON]` warnings for ES module-style renderer test files under `app/src/renderer/...`. These warnings did not fail the focused or broad Node commands.
- Python async debug output reported several tasks taking more than the debug threshold; those warnings did not fail the passing focused/broad checks.

## Limitations And Deviations

- No browser, Electron, live service, schedule execution, shell/workspace L2, or account-backed validation was run.
- Gate logs were not persisted under `.superpowers/sdd/gate-logs` to avoid creating extra repository files. Counts and failure summaries were recorded in this report from fresh command output.
- Step 2 remains incomplete because required broad regression gates exposed failures.
- This verification pass made no product feature changes and did not weaken coverage.

## Not Verified

- Live browser workspace behavior.
- Electron shell behavior.
- Real scheduled task execution.
- Shell sandbox behavior against a real repository.
- Real account validation.
- Any L2 workflow.
- Push, merge, PR, or release readiness.

## Independent L2 Authorization Checklist

Before any L2 starts, obtain explicit user authorization naming each item below:

- Page/account: exact target page URL or app surface, tenant/shop/account, and login/profile ownership.
- Allowed side effects: whether reading, clicking, exporting, scheduling, file writes, uploads, or account mutations are allowed.
- Isolated ports: frontend, backend, CDP, and any worker/proxy ports.
- Isolated `data_root`: absolute path and cleanup rule.
- Electron user-data: absolute path and cleanup rule.
- Temporary repo/worktree: absolute path, allowed write scope, and cleanup rule.
- Schedule/shell/workspace authority: exact schedule IDs, shell commands, and writable roots if permitted.
- Expected evidence: screenshots, event IDs, exported files, schedule rows, logs, and final pass/fail criteria.

Task 12 stopped at this gate. No independent L2 was performed.
