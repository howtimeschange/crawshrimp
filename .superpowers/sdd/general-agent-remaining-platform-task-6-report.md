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
