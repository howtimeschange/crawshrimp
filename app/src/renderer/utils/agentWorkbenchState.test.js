import test from 'node:test'
import assert from 'node:assert/strict'

import {
  emptyAgentWorkbenchState,
  reduceAgentEvents,
  selectAgentSession,
} from './agentWorkbenchState.js'

test('event reducer de-duplicates sequence and keeps approval pending', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    { sequence: 1, type: 'message_delta', payload: { text: '正在' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
  ])

  assert.equal(state.lastSequence, 2)
  assert.equal(state.pendingApproval.approval_id, 'ap-1')
  assert.equal(state.messages.length, 1)
})

test('event reducer keeps sessions and turns isolated while sharing provider selection', () => {
  let state = emptyAgentWorkbenchState()
  state = selectAgentSession(state, 'session-a')
  state = reduceAgentEvents(state, [
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-a', type: 'message_delta', payload: { text: 'A' } },
    { sequence: 2, session_id: 'session-a', turn_id: 'turn-a', type: 'run_status', payload: { status: 'running' } },
  ])
  state = selectAgentSession(state, 'session-b')
  state = reduceAgentEvents(state, [
    { sequence: 1, session_id: 'session-b', turn_id: 'turn-b', type: 'message_delta', payload: { text: 'B' } },
    { sequence: 2, session_id: 'session-b', turn_id: 'turn-b', type: 'approval_required', payload: { approval_id: 'ap-b' } },
  ])

  assert.equal(state.sessions['session-a'].messages[0].text, 'A')
  assert.equal(state.sessions['session-a'].runStatus, 'running')
  assert.equal(state.sessions['session-a'].pendingApproval, null)
  assert.equal(state.sessions['session-b'].messages[0].text, 'B')
  assert.equal(state.sessions['session-b'].pendingApproval.approval_id, 'ap-b')
  assert.equal(state.selectedSessionId, 'session-b')
  assert.equal(state.mode, 'auto')
  assert.deepEqual(state.model, { provider_id: '1xm', model_id: 'gpt-5.6-terra' })
})

test('approval decision events clear approval without erasing run status', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    { sequence: 1, type: 'run_status', payload: { status: 'awaiting_approval' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
    { sequence: 3, type: 'approval_decided', payload: { approval_id: 'ap-1', decision: 'reject' } },
  ])

  assert.equal(state.pendingApproval, null)
  assert.equal(state.runStatus, 'awaiting_approval')
})
