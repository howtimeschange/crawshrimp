import test from 'node:test'
import assert from 'node:assert/strict'

import {
  buildTerminalTurnReplayTarget,
  createTurnPollCoordinator,
  listActiveTurnPollingTargets,
} from './agentTurnPolling.js'

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

test('lists every active turn in session order with its own cursor', () => {
  const targets = listActiveTurnPollingTargets({
    selectedSessionId: 'session-a',
    sessionOrder: ['session-a', 'session-b', 'session-done'],
    sessions: {
      'session-a': { turnId: 'turn-a', runStatus: 'running', turnCursors: { 'turn-a': 4 } },
      'session-b': { turnId: 'turn-b', runStatus: 'awaiting_approval', turnCursors: { 'turn-b': 8 } },
      'session-done': { turnId: 'turn-c', runStatus: 'completed', turnCursors: { 'turn-c': 12 } },
    },
  })

  assert.deepEqual(targets, [
    { sessionId: 'session-a', turnId: 'turn-a', after: 4 },
    { sessionId: 'session-b', turnId: 'turn-b', after: 8 },
  ])
})

test('terminal session selection requests replay from after zero', () => {
  const target = buildTerminalTurnReplayTarget({
    selectedSessionId: 'session-a',
    sessions: {
      'session-a': { turnId: 'turn-a', runStatus: 'completed', turnCursors: { 'turn-a': 19 } },
    },
  }, 'session-a')

  assert.deepEqual(target, { sessionId: 'session-a', turnId: 'turn-a', after: 0 })
})

test('active polling cursor remains unchanged for active turns', () => {
  const state = {
    selectedSessionId: 'session-a',
    sessionOrder: ['session-a'],
    sessions: {
      'session-a': { turnId: 'turn-a', runStatus: 'running', turnCursors: { 'turn-a': 7 } },
    },
  }

  assert.equal(buildTerminalTurnReplayTarget(state, 'session-a'), null)
  assert.deepEqual(listActiveTurnPollingTargets(state), [
    { sessionId: 'session-a', turnId: 'turn-a', after: 7 },
  ])
})

test('terminal replay after zero is not coalesced with active cursor poll for same turn', async () => {
  const calls = []
  const coordinator = createTurnPollCoordinator(async (target) => {
    calls.push(target.after)
    await Promise.resolve()
    return []
  })

  await Promise.all([
    coordinator.poll([{ sessionId: 's', turnId: 't', after: 9, mode: 'active' }]),
    coordinator.poll([{ sessionId: 's', turnId: 't', after: 0, mode: 'replay' }]),
  ])

  assert.deepEqual(calls.sort((a, b) => a - b), [0, 9])
})

test('excludes local/missing/duplicate turns and appends unordered active sessions', () => {
  const targets = listActiveTurnPollingTargets({
    sessionOrder: ['session-a', 'session-a', 'local-draft', 'session-missing'],
    sessions: {
      'session-a': { turnId: 'turn-a', runStatus: 'queued', turnCursors: {} },
      'local-draft': { turnId: 'turn-local', runStatus: 'running', turnCursors: { 'turn-local': 99 } },
      'session-missing': { turnId: '', runStatus: 'running', turnCursors: {} },
      'session-copy': { turnId: 'turn-a', runStatus: 'awaiting_input', turnCursors: { 'turn-a': 7 } },
      'session-b': { turnId: 'turn-b', runStatus: 'awaiting_input', turnCursors: { 'turn-b': 3 } },
    },
  })

  assert.deepEqual(targets, [
    { sessionId: 'session-a', turnId: 'turn-a', after: 0 },
    { sessionId: 'session-b', turnId: 'turn-b', after: 3 },
  ])
})

test('poll coordinator settles sibling turns independently', async () => {
  const gates = new Map([
    ['turn-a', deferred()],
    ['turn-b', deferred()],
  ])
  const calls = []
  const coordinator = createTurnPollCoordinator(async (target) => {
    calls.push(target.turnId)
    return gates.get(target.turnId).promise
  })

  const polling = coordinator.poll([
    { sessionId: 'session-a', turnId: 'turn-a', after: 1 },
    { sessionId: 'session-b', turnId: 'turn-b', after: 2 },
  ])
  await Promise.resolve()

  assert.deepEqual(calls, ['turn-a', 'turn-b'])
  assert.equal(coordinator.inFlightCount(), 2)
  gates.get('turn-a').resolve('events-a')
  gates.get('turn-b').reject(new Error('events-b unavailable'))

  const results = await polling
  assert.deepEqual(results.map(result => result.status), ['fulfilled', 'rejected'])
  assert.equal(results[0].value, 'events-a')
  assert.match(results[1].reason.message, /unavailable/)
  assert.equal(coordinator.inFlightCount(), 0)
})

test('overlapping polls share one request for the same turn', async () => {
  const gate = deferred()
  let calls = 0
  const coordinator = createTurnPollCoordinator(async () => {
    calls += 1
    return gate.promise
  })
  const target = { sessionId: 'session-a', turnId: 'turn-a', after: 5 }

  const first = coordinator.poll([target])
  const second = coordinator.poll([target])
  await Promise.resolve()

  assert.equal(calls, 1)
  assert.equal(coordinator.inFlightCount(), 1)
  gate.resolve('events')
  assert.equal((await first)[0].status, 'fulfilled')
  assert.equal((await second)[0].status, 'fulfilled')
  assert.equal(coordinator.inFlightCount(), 0)
})
