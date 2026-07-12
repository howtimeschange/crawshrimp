import test from 'node:test'
import assert from 'node:assert/strict'

import {
  applyTurnQueued,
  currentTurnCursor,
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

test('approval_required normalizes real backend evidence payload for the approval card', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    {
      sequence: 1,
      type: 'approval_required',
      payload: {
        approval_id: 'approval-real',
        canonical_tool: 'scripts.run',
        evidence_hash: 'sha256:evidence-real',
        evidence_url: '/agent/approval-evidence/binding-1/public.png',
        url: 'https://agentseller.temu.com/newon/goods-data',
        captured_at: '2026-07-13T00:00:00+00:00',
      },
    },
  ])

  assert.equal(state.pendingApproval.approval_id, 'approval-real')
  assert.deepEqual(state.pendingApproval.evidence, {
    artifact_hash: 'sha256:evidence-real',
    artifact_url: '/agent/approval-evidence/binding-1/public.png',
    url: 'https://agentseller.temu.com/newon/goods-data',
    captured_at: '2026-07-13T00:00:00+00:00',
  })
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

test('event reducer de-duplicates by turn and sequence inside one session', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-a', type: 'message_delta', payload: { message_id: 'msg-a', text: 'A' } },
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b', text: 'B' } },
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b-dupe', text: 'B duplicate' } },
  ])

  assert.deepEqual(state.messages.map(item => item.text), ['A', 'B'])
  assert.equal(state.sessions['session-a'].turnCursors['turn-a'], 1)
  assert.equal(state.sessions['session-a'].turnCursors['turn-b'], 1)
  assert.equal(currentTurnCursor(state), 1)
})

test('event reducer keeps the polling cursor scoped to the selected turn', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    { sequence: 4, session_id: 'session-a', turn_id: 'turn-a', type: 'message_delta', payload: { message_id: 'msg-a', text: 'A' } },
    { sequence: 2, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b', text: 'B' } },
  ])

  assert.equal(state.sessions['session-a'].lastSequence, 4)
  assert.equal(state.sessions['session-a'].turnId, 'turn-b')
  assert.equal(currentTurnCursor(state), 2)

  state = reduceAgentEvents(state, [
    { sequence: 3, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b2', text: 'B2' } },
  ])

  assert.equal(state.sessions['session-a'].turnCursors['turn-a'], 4)
  assert.equal(state.sessions['session-a'].turnCursors['turn-b'], 3)
  assert.equal(currentTurnCursor(state), 3)
})

test('queued turn update projects selected session busy state before polling events', () => {
  const state = selectAgentSession(emptyAgentWorkbenchState(), 'session-a')

  const next = applyTurnQueued(state, 'session-a', { turn_id: 'turn-a', status: 'queued' })

  assert.equal(next.selectedSessionId, 'session-a')
  assert.equal(next.sessions['session-a'].turnId, 'turn-a')
  assert.equal(next.sessions['session-a'].runStatus, 'queued')
  assert.equal(next.runStatus, 'queued')
})
