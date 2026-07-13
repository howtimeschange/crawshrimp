import test from 'node:test'
import assert from 'node:assert/strict'

import { createApprovalDecisionState } from './approvalDecisionState.js'

function timerHarness() {
  const timers = new Map()
  let nextId = 1
  return {
    setTimeout(callback, delay) {
      const id = nextId++
      timers.set(id, { callback, delay })
      return id
    },
    clearTimeout(id) {
      timers.delete(id)
    },
    fire(id) {
      const timer = timers.get(id)
      if (!timer) return false
      timers.delete(id)
      timer.callback()
      return true
    },
    timers,
  }
}

test('approval decision state emits only one in-flight decision across buttons', () => {
  const timer = timerHarness()
  const pendingStates = []
  const decisions = []
  const state = createApprovalDecisionState({
    timeoutMs: 8000,
    setTimeout: timer.setTimeout,
    clearTimeout: timer.clearTimeout,
    onPendingChange: pending => pendingStates.push(pending),
  })

  assert.equal(state.run('allow_once', decision => decisions.push(decision), { approvalId: 'ap-1' }), true)
  assert.equal(state.run('reject', decision => decisions.push(decision), { approvalId: 'ap-1' }), false)
  assert.equal(state.run('allow_session', decision => decisions.push(decision), { approvalId: 'ap-1' }), false)

  assert.deepEqual(decisions, ['allow_once'])
  assert.deepEqual(pendingStates, [true])
})

test('approval decision state resets after no-id success, error, timeout, or approval change', () => {
  const timer = timerHarness()
  const state = createApprovalDecisionState({
    timeoutMs: 8000,
    setTimeout: timer.setTimeout,
    clearTimeout: timer.clearTimeout,
  })
  const decisions = []

  assert.equal(state.run('reject', decision => decisions.push(decision), { approvalId: '' }), true)
  assert.equal(state.pending, false)
  assert.throws(() => {
    state.run('allow_once', () => { throw new Error('backend failed') }, { approvalId: 'ap-err' })
  }, /backend failed/)
  assert.equal(state.pending, false)

  assert.equal(state.run('allow_once', decision => decisions.push(decision), { approvalId: 'ap-timeout' }), true)
  const [timeoutId] = timer.timers.keys()
  assert.equal(state.pending, true)
  assert.equal(timer.fire(timeoutId), true)
  assert.equal(state.pending, false)

  assert.equal(state.run('allow_session', decision => decisions.push(decision), { approvalId: 'ap-next' }), true)
  assert.equal(state.pending, true)
  state.resetForApprovalChange()
  assert.equal(state.pending, false)
  assert.equal(state.run('reject', decision => decisions.push(decision), { approvalId: 'ap-next' }), true)

  assert.deepEqual(decisions, ['reject', 'allow_once', 'allow_session', 'reject'])
})
