# Task 6 Report: Replayable Conversation Timeline

Status: DONE

## Summary

- Added `session.timeline` as the renderer's ordered conversation projection while preserving legacy `messages`, `steps`, result files, approval, explore, permission, shell, and diff arrays for compatibility.
- Added event-id-first timeline dedupe, per-turn sequence fallback, sequence-zero local insertion behavior, message delta upsert, localStorage compatibility migration, and `clearTurnProjection(state, turnId)` for terminal replay.
- Added explicit terminal session replay from `after=0` on selection, without changing active polling cursor behavior.
- Reworked `AgentThread` to render one timeline loop and added five display-only inline lifecycle cards:
  - `AgentInlineGoalCard.vue`
  - `AgentInlinePlanCard.vue`
  - `AgentInlineTraceCard.vue`
  - `AgentInlineOpsReview.vue`
  - `AgentInlineMemoryNote.vue`

## TDD / Audit Coverage

- RED observed on the initial Task 6 command before implementation:
  - missing `clearTurnProjection`
  - missing AgentThread timeline loop
  - missing inline lifecycle card imports
- Incorporated audit RED cases for:
  - event_id dedupe
  - same sequence across turns
  - sequence-zero local ordering and cursor preservation
  - message delta merge/idempotence
  - legacy localStorage migration
  - clear one terminal turn only
  - replay `after=0` not coalesced with active polling
  - preserving existing card action emits
  - lifecycle card no raw `v-html` / no turn-control emits

## Verification

- PASS: `node --test app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentThread.source.test.js tests/browser-workspace-ui.test.js`
  - 83 tests passed.
- PASS: `npm --prefix app run vite:build`
  - Vite build completed; existing large chunk warning only.
- PASS: `git diff --check`

## Boundaries

- No services, browser, Electron, L2, push, merge, or PR were used.
- Protected untracked docs remained unmodified and unstaged:
  - `docs/superpowers/plans/2026-07-17-crawshrimp-general-agent-authoritative-lifecycle.md`
  - `docs/superpowers/verification/2026-07-17-crawshrimp-general-agent-spec-gap-handoff.md`

## Follow-up Review Fixes

- Stabilized timeline replay ordering with a persisted sort tuple:
  - `turnKey`
  - `phase`
  - `sequence`
  - `localKey`
  - `tieKey`
- Added permutation coverage proving serialized timelines stay identical when equal-sequence, cross-turn, and local rows arrive in different orders.
- Made terminal replay atomic: the workbench now fetches terminal turn events before clearing the cached projection. If replay fetch fails, the existing cached projection remains visible and the error states that local cache was preserved.
- Added an epoch guard so stale active polling responses cannot commit after terminal replay starts.
- Filtered unsupported timeline/status rows before `AgentThread` creates row wrappers, preventing blank timeline shells for non-renderable lifecycle events.
- Preserved legacy message DTO shape by keeping `turnId` and `timelineId` available on renderer messages as non-enumerable metadata.

## Follow-up RED / GREEN Evidence

- RED: targeted tests failed before fixes for unsupported status row filtering, terminal replay clear-before-fetch behavior, stale active polling commits, deterministic timeline serialization, and enumerable renderer metadata.
- GREEN: `node --test app/src/renderer/utils/agentWorkbenchState.test.js app/src/renderer/utils/agentTurnPolling.test.js app/src/renderer/components/AgentInlineGoalCard.test.js app/src/renderer/components/AgentInlinePlanCard.test.js app/src/renderer/components/AgentInlineTraceCard.test.js app/src/renderer/components/AgentInlineOpsReview.test.js app/src/renderer/components/AgentInlineMemoryNote.test.js app/src/renderer/components/AgentThread.source.test.js app/src/renderer/views/AgentWorkbench.permission.test.js tests/browser-workspace-ui.test.js`
  - 88 tests passed.
- GREEN: `node --test app/src/agentEventDto.test.js app/src/agentEventsMain.test.js`
  - 18 tests passed.
- GREEN: `python3 -m pytest tests/test_agent_event_dto.py`
  - 4 tests passed.
- GREEN: `npm --prefix app run vite:build`
  - Vite build completed; existing large chunk warning only.
- GREEN: `git diff --check`
