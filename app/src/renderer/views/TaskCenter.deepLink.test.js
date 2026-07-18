import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const taskCenter = readFileSync(new URL('./TaskCenter.vue', import.meta.url), 'utf8')
const app = readFileSync(new URL('../App.vue', import.meta.url), 'utf8')
const workbench = readFileSync(new URL('./AgentWorkbench.vue', import.meta.url), 'utf8')

test('TaskCenter accepts a target schedule uid and highlights the matching schedule row', () => {
  assert.match(taskCenter, /targetScheduleUid/)
  assert.match(taskCenter, /data-schedule-uid/)
  assert.match(taskCenter, /isTargetSchedule\(item\)/)
  assert.match(taskCenter, /scrollIntoView/)
  assert.match(taskCenter, /tc-row-target/)
})

test('App carries schedule card target uid into the existing TaskCenter route', () => {
  assert.match(workbench, /schedule_uid: String\(payload\.schedule_uid \|\| ''\)/)
  assert.match(app, /taskCenterTargetScheduleUid/)
  assert.match(app, /:target-schedule-uid="taskCenterTargetScheduleUid"/)
  assert.match(app, /taskCenterTargetScheduleUid\.value = String\(payload\?\.schedule_uid \|\| ''\)/)
  assert.match(app, /currentView\.value = 'task_center'/)
})
