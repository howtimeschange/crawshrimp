import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlineScheduleCard.vue', import.meta.url), 'utf8')

test('schedule card renders preview confirmed enabled disabled and next run states', () => {
  for (const token of ['requires_confirmation', 'enabled', 'disabled', 'next_run', 'next_run_source']) {
    assert.match(source, new RegExp(token))
  }
})

test('schedule card uses existing Task Center APIs for actions', () => {
  for (const token of ['updateTaskSchedule', 'runTaskScheduleNow', 'schedule-card-action']) {
    assert.match(source, new RegExp(token))
  }
  assert.doesNotMatch(source, /openTaskCenter/)
  assert.doesNotMatch(source, /params_json|browser_binding_id|credential|token/i)
})
