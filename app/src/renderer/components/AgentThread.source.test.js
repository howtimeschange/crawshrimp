import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

test('AgentThread imports AgentPermissionCard exactly once', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')
  const matches = source.match(/import AgentPermissionCard from/g) || []

  assert.equal(matches.length, 1)
})

test('AgentThread renders exactly one timeline loop for conversation items', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  assert.equal((source.match(/v-for="item in timelineItems"/g) || []).length, 1)
  assert.equal((source.match(/v-for="message in messages"/g) || []).length, 0)
  assert.equal((source.match(/v-if="steps\.length"/g) || []).length, 0)
})

test('AgentThread uses one compact progress summary per turn for low-signal lifecycle events', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  assert.equal((source.match(/import AgentProgressSummary from/g) || []).length, 1)
  assert.equal((source.match(/<AgentProgressSummary/g) || []).length, 1)
  assert.match(source, /groupTimelineItems/)
  assert.match(source, /\['goal', 'plan', 'trace', 'step', 'ops_review', 'memory'\]/)
  assert.match(source, /item\.turnId \|\| '__session__'/)
  assert.doesNotMatch(source, /import AgentInlineGoalCard from/)
  assert.doesNotMatch(source, /import AgentInlinePlanCard from/)
  assert.doesNotMatch(source, /import AgentInlineTraceCard from/)
  assert.doesNotMatch(source, /AgentInlineOpsReview/)
  assert.doesNotMatch(source, /AgentInlineMemoryNote/)
})

test('AgentThread does not render a generic task-completed banner', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  assert.doesNotMatch(source, /showTaskCompleted/)
  assert.doesNotMatch(source, /任务已完成/)
})

test('AgentThread keeps action-required rows out of progress summaries', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  for (const name of ['AgentApprovalCard', 'AgentInlineScheduleCard', 'AgentInlineHeartbeatCard']) {
    assert.equal((source.match(new RegExp(`import ${name} from`, 'g')) || []).length, 1)
  }
  assert.match(source, /approval_required/)
})

test('AgentThread keeps only the currently pending approval actionable across turns', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  assert.match(source, /:expired="!isCurrentPendingApproval\(item\)"/)
  assert.match(source, /:run-status="runStatus"/)
  assert.match(source, /function isCurrentPendingApproval\(item\)/)
  assert.match(source, /item\.payload\?\.approval_id === props\.pendingApproval\?\.approval_id/)
  assert.doesNotMatch(source, /:expired="isRunTerminal"/)
})

test('AgentThread imports and renders schedule and heartbeat cards once', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  for (const name of ['AgentInlineScheduleCard', 'AgentInlineHeartbeatCard']) {
    assert.equal((source.match(new RegExp(`import ${name} from`, 'g')) || []).length, 1)
    assert.equal((source.match(new RegExp(`<${name}`, 'g')) || []).length, 1)
  }
  assert.match(source, /schedule-card-action/)
  assert.match(source, /heartbeat-card-action/)
})

test('schedule card action is surfaced to the app route handler', () => {
  const thread = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')
  const workbench = readFileSync(new URL('../views/AgentWorkbench.vue', import.meta.url), 'utf8')
  const app = readFileSync(new URL('../App.vue', import.meta.url), 'utf8')

  assert.match(thread, /@schedule-card-action="\$emit\('schedule-card-action', \$event\)"/)
  assert.match(workbench, /@schedule-card-action="handleScheduleCardAction"/)
  assert.match(workbench, /task-center-request/)
  assert.match(app, /'task-center-request': openTaskCenterFromAgent/)
  assert.match(app, /currentView\.value = 'task_center'/)
})

test('AgentThread timeline renderer preserves existing card action emits', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  for (const eventName of [
    'open-result-file',
    'analyze-result-file',
    'decide',
    'update-params',
    'pick-attachment',
    'choose-explore',
    'decide-permission',
  ]) {
    assert.match(source, new RegExp(eventName))
  }
})

test('non-interactive lifecycle cards do not render payload with raw html or turn-control emits', () => {
  for (const file of [
    './AgentProgressSummary.vue',
    './AgentInlineOpsReview.vue',
    './AgentInlineMemoryNote.vue',
  ]) {
    const source = readFileSync(new URL(file, import.meta.url), 'utf8')
    assert.doesNotMatch(source, /v-html/)
    assert.doesNotMatch(source, /\$emit\('(decide|choose-explore|decide-permission|open-result-file|analyze-result-file|retry-connection)'/)
    assert.doesNotMatch(source, /defineEmits/)
  }
})

test('AgentThread filters unsupported status rows before creating timeline wrappers', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')

  assert.match(source, /isVisibleTimelineItem/)
  assert.match(source, /props\.timeline\) \? props\.timeline\.filter\(isVisibleTimelineItem\)/)
  assert.match(source, /function timelineItemClass/)
})
