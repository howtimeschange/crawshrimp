# Crawshrimp General Agent Remaining Platform Verification

## Scope

- Branch: `codex/agent-browser-workspace`
- Worktree: `/Users/xingyicheng/Documents/crawshrimp/.worktrees/agent-browser-workspace`
- Frozen starting HEAD requested by Task 12: `43f2f9228d93005d1264b8942f3a487a5e29504b`
- Prior verification-only docs commit: `b50cf356918e917c6feea5bc23909cc225751a00`
- Verification date: 2026-07-18 Asia/Shanghai
- Product feature changes: none

Protected untracked files were preserved and not staged:

- `docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md`
- `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md`

## Live Preflight Resolution

The stale preflight note listed missing Task 12 test and syntax-check paths. Live files at `43f2f9228d93005d1264b8942f3a487a5e29504b` contained those paths, so the focused commands could run as written.

No other process owned this worktree during the final ownership checks. The only `ps` matches were the one-shot status commands and their `rg` child processes.

## Remediation Summary

The previous verification pass found six local automated failures. This remediation fixed those root causes without weakening the Task 8 or Task 4 safety contracts:

- `tests/test_agent_general_p0_contract.py`: the P0 contract test now exercises non-network shell behavior under a deny-network profile instead of reopening allowlist shell execution.
- `tests/test_agent_full_catalog_matrix.py`: the author draft/validate catalog test now enters the same Gateway-owned solidify/onboarding state required by production authoring.
- `sdk/manifest.schema.json`: the manifest schema now includes the existing core `date` param type.
- `app/agent-worker/src/runtimeAdapter.mjs`: bootstrap tool validation now rejects underscore shell/file aliases and enforces the supplied-tool cap before provider validation.
- `app/src/renderer/components/AgentThread.resultFiles.test.js`: the stale assertion now matches the current grounded-source payload contract.

## Commands And Results

| Gate | Command | Result | Count |
| --- | --- | --- | --- |
| Focused Python remediation | `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_general_p0_contract tests.test_agent_full_catalog_matrix.FullCatalogMatrixTests.test_author_draft_validate_in_development_zone tests.test_temu_manifest.TemuManifestTests.test_manifest_schema_param_types_match_core_param_type_enum -v` | PASS | 6 tests, 0 failures, 0 errors |
| Focused Node remediation | `node --test app/agent-worker/test/qualityFixes.test.mjs app/agent-worker/test/runtimeAdapter.test.mjs app/src/renderer/components/AgentThread.resultFiles.test.js` | PASS | 25 tests, 0 failures |
| Broad Python baseline plus new suites | `PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_trust tests.test_agent_workspace_tools tests.test_agent_shell_tools tests.test_agent_goals_skills_trace tests.test_agent_memory_persona tests.test_agent_schedule_tools tests.test_agent_tool_harness tests.test_agent_store tests.test_agent_api tests.test_agent_author_tools tests.test_agent_browser_binding tests.test_agent_general_p0_contract tests.test_task_schedules_data_sink tests.test_task_schedules_api tests.test_task_schedules_scheduler tests.test_agent_capability_graph tests.test_agent_onboarding_pipeline tests.test_agent_memory_policy tests.test_agent_workspace_rollback tests.test_agent_hooks_sandbox_recovery tests.test_agent_schedule_planner_heartbeat_review tests.test_agent_composition -v` | PASS | 303 tests, 0 failures, 0 errors |
| Broad Node baseline plus new suites | `node --test app/agent-worker/src/runtimeAdapter.test.mjs app/agent-worker/src/capabilityBroker.test.mjs app/agent-worker/src/intentPlanner.test.mjs app/agent-worker/src/orchestrationState.test.mjs app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentPermissionCard.test.js app/src/renderer/components/AgentShellCard.test.js app/src/renderer/components/AgentDiffCard.test.js app/src/agentEventDto.test.js app/src/renderer/views/AgentWorkbench.permission.test.js app/src/renderer/components/AgentThread.source.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js` | PASS | 150 tests, 0 failures |
| Full app Node suite | `npm --prefix app test` | PASS | 713 tests, 0 failures |
| Python syntax | `PYTHONPATH=. venv/bin/python -m py_compile core/agent/capability_graph.py core/agent/onboarding.py core/agent/memory.py core/agent/soul_policy.py core/agent/review.py core/agent/workspace.py core/agent/shell.py core/agent/hooks.py core/agent/schedules.py core/agent/heartbeat.py core/agent/store.py core/agent/service.py core/agent/event_dto.py core/api_server.py` | PASS | exit 0 |
| Node syntax | `node --check app/agent-worker/src/capabilityBroker.mjs && node --check app/agent-worker/src/orchestrationState.mjs && node --check app/agent-worker/src/runtimeAdapter.mjs && node --check app/src/agentEventDto.js` | PASS | exit 0 |
| Diff whitespace | `git diff --check` | PASS | exit 0 |
| Pytest dependency metadata | `rg --files -g 'requirements*.txt' -g 'pyproject.toml' -g 'setup.cfg' -g 'tox.ini' -g 'Pipfile' -g 'poetry.lock' -g 'uv.lock' && rg -n "pytest" core/requirements.txt skills/crawshrimp-skill/requirements.txt pyproject.toml setup.cfg tox.ini Pipfile poetry.lock uv.lock 2>/dev/null || true` | LIMITATION | only `core/requirements.txt` and `skills/crawshrimp-skill/requirements.txt` exist; neither declares `pytest` |
| Local pytest environment | `venv/bin/python -m pip show pytest` | PASS | local venv has `pytest` 9.1.1; no repository metadata was changed |
| Full Python discovery | `PYTHONPATH=. venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v` | PASS | 1290 tests, 0 failures, 0 errors, 1 skipped; log: `.superpowers/sdd/gate-logs/2026-07-18-task12-python-discover-final.log` |

## Automated Regression Result

The focused Python remediation gate, focused Node remediation gate, broad Python baseline, broad Node baseline, full app Node suite, and full Python discovery all passed after the fixes above.

Full Python discovery required local environment setup because `test_bala_ai_video_review` imports `pytest`. The local venv now contains `pytest` 9.1.1. No repository dependency metadata was changed, and live metadata inspection still found only `core/requirements.txt` and `skills/crawshrimp-skill/requirements.txt`; neither declares `pytest`. A fresh environment will need an explicit local setup step or a future metadata change before running the same discovery command.

## Syntax, Diff, And Self-Review Result

The Python syntax check, Node syntax checks, and `git diff --check` passed.

The full Python discovery test `test_agent_full_catalog_matrix.FullCatalogMatrixTests.test_full_catalog_l0_l1_matrix_and_write_report` rewrote `docs/superpowers/verification/2026-07-14-agent-full-catalog-matrix.json` as a side effect. That generated diff was discarded with a targeted reverse patch because it was outside Task 12's allowed edit set.

## Warnings

- Node emitted repeated `[MODULE_TYPELESS_PACKAGE_JSON]` warnings for ES module-style renderer test files under `app/src/renderer/...`. These warnings did not fail the passing focused, broad, or full app Node commands.
- Python async debug output reported several tasks taking more than the debug threshold; those warnings did not fail the passing Python checks.

## Limitations And Deviations

- No browser, Electron, live service, schedule execution, shell/workspace L2, or account-backed validation was run.
- Full Python discovery is closed only for this prepared local venv; `pytest` 9.1.1 is installed locally but remains undeclared in repo metadata.
- The final full Python discovery log was persisted at `.superpowers/sdd/gate-logs/2026-07-18-task12-python-discover-final.log`.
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

Task 12 remains stopped at this gate. No independent L2 was performed.
