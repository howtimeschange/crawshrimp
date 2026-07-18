# Task 10 Report: Persist Heartbeat Reviews and Render Schedule State

## Scope

- Added immutable `agent_heartbeat_reviews` persistence in `core/data_sink.py`.
- Added `core/agent/heartbeat.py` as the Gateway-owned review/classification service.
- Routed `schedules.review` and `heartbeat.check` through persisted reviews while preserving legacy response aliases.
- Recorded skipped reviews in scheduled-run conflict branches and orphaned reviews during backend startup recovery.
- Expanded Python/JS event DTO allowlists with schedule/heartbeat-specific nested summary sanitizers.
- Added renderer schedule/heartbeat card state, timeline reconstruction, and inline transcript cards.

## Requirement Checks

- Stale active runs persist a `stale` review with `action=blocked`; `task_runs.status` remains active.
- Same-task active conflict records `skipped` review before browser/task allocation proceeds.
- `require_login`, `blocked`-style phases, failed, completed, skipped, orphaned, healthy, slow, and stale are classified by review data, not task-run mutation.
- Completed reviews expose only opaque `outref-*` output refs; local output paths are stripped.
- Idempotency keys return the original review row on exact replay and raise on changed payload.
- Schedule summaries use `next_run=""` plus `next_run_source="scheduler_projection_unavailable"` when APScheduler projection is unavailable; no writable `next_run_at` was added.
- Public event/card payloads drop paths, credentials, websocket/generation ids, raw params JSON, and browser binding details.
- Renderer stays conversation-first: cards are timeline items in `AgentThread.vue`, not a dashboard.
- No service, Electron, or L2/browser verification was started.

## RED Evidence

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review -v
```

Initial result: failed because `core.agent.heartbeat` did not exist.

```bash
node --test app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js
```

Initial result: failed because the inline card components and reducer card state did not exist.

## GREEN Evidence

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review tests.test_task_schedules_data_sink tests.test_task_schedules_scheduler -v
```

Result: 42 tests passed.

```bash
node --test app/src/agentEventDto.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentThread.source.test.js
```

Result: 72 tests passed.

Node emitted existing module-type warnings for ESM test files under `app/`; tests still passed.

## Self-Review

- Data model is append-only; helper methods do not update existing review rows.
- Stale review path does not call `finish_run`, `stop_run`, or `mark_run_terminal`.
- Gateway conflict hook records reviews in both pre-lock and in-lock skip branches.
- Orphan review hook records from the pre-stop snapshot after `stop_orphaned_active_runs()`.
- DTO redaction was tightened for nested `heartbeat_summary`, `schedule_summary`, and `task_run_summary`.
- Existing Task 9 schedule planner tests were preserved; Task 10 tests were appended as a separate class.

## Commit

Committed with subject: `feat(agent): review scheduled run health`.

Final commit SHA is intentionally reported from `git rev-parse HEAD` in the handoff because amending this report changes the SHA.

## Review Fixes

Addressed four follow-up findings:

- Exact idempotency now compares every persisted semantic review field, including reason, heartbeat age, stale threshold, output ref, and output refs JSON.
- Explicit `blocked` classification now covers `site_blocked` and manual intervention markers before the normal healthy/slow path. This remains review-only and does not mutate `task_runs` terminal state.
- Schedule card Task Center navigation now routes through `AgentThread.vue` -> `AgentWorkbench.vue` -> `App.vue`, where `currentView` is set to the existing `task_center` view. The card no longer calls nonexistent `window.cs.openTaskCenter`; run-now and enable/disable still use existing schedule APIs.
- Schedule summaries now read APScheduler projection through `core.scheduler.list_jobs()` and only use `scheduler_projection_unavailable` when the projection is absent or unavailable. No `next_run_at` was persisted.

Review-fix RED checks:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review.HeartbeatReviewPersistenceTests -v
```

Initial review-fix result: failed on semantic idempotency conflicts, blocked/manual markers, and missing APScheduler projection hook.

```bash
node --test app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentThread.source.test.js
```

Initial review-fix result: failed on nonexistent `openTaskCenter` usage and missing parent Task Center route handler.

Review-fix GREEN checks:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review.HeartbeatReviewPersistenceTests -v
```

Result: 10 tests passed.

```bash
node --test app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentThread.source.test.js
```

Result: 10 tests passed.

Full Task 10 matrix after review fixes:

```bash
PYTHONPATH=. venv/bin/python -m unittest tests.test_agent_schedule_planner_heartbeat_review tests.test_task_schedules_data_sink tests.test_task_schedules_scheduler -v
```

Result: 45 tests passed.

```bash
node --test app/src/agentEventDto.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentThread.source.test.js
```

Result: 73 tests passed.

## Final Residual Deep-Link Fix

Closed the remaining schedule-card route gap: `App.vue` now preserves the schedule card `schedule_uid` when opening the existing Task Center view, and `TaskCenter.vue` accepts that target uid, marks the matching schedule row, switches back to the current schedule list when needed, and scrolls the loaded row into view. This does not add a backend API or dashboard path; schedule actions still use the existing `updateTaskSchedule` and `runTaskScheduleNow` APIs.

RED check:

```bash
node --test app/src/renderer/views/TaskCenter.deepLink.test.js
```

Initial result: failed before implementation because Task Center had no target schedule prop/row marker/scroll behavior and App dropped the `schedule_uid`.

GREEN checks:

```bash
node --test app/src/renderer/views/TaskCenter.deepLink.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentThread.source.test.js
```

Result: 12 tests passed.

```bash
node --test app/src/agentEventDto.test.js app/src/renderer/components/AgentInlineScheduleCard.test.js app/src/renderer/components/AgentInlineHeartbeatCard.test.js app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/components/AgentThread.source.test.js app/src/renderer/views/TaskCenter.deepLink.test.js
```

Result: 75 tests passed.

```bash
git diff --check
```

Result: passed.
