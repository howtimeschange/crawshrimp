'use strict'

const assert = require('node:assert/strict')
const { test } = require('node:test')

const { startAgentTurn } = require('./agentStartTurn')

function harness({ failToken = false, failWorker = false } = {}) {
  const calls = []
  const supervisor = {
    abortTurn: async (turnId) => calls.push(['abortTurn', turnId]),
    startTurn: async (turnId) => {
      calls.push(['startTurn', turnId])
      if (failWorker) throw new Error('spawn secret-token-12345678901234567890 failed')
      return { ok: true }
    },
  }
  const apiCall = async (method, path, body) => {
    calls.push([method, path, body])
    if (path === '/agent/turns') {
      return {
        turn_id: 'turn-public',
        session_id: body.session_id,
        content: body.content,
        status: 'queued',
        mode: body.mode,
        model_ref: body.model,
        attachment_refs: [{ read: { endpoint: '/secret', token_ref: 'turn_worker_token' } }],
        token_ref: 'secret-token',
        checkpoint: { secret: true },
      }
    }
    if (path.endsWith('/worker-token')) {
      if (failToken) throw new Error('token service failed')
      return { token: 'worker-secret-token', token_ref: 'secret-token' }
    }
    return { ok: true }
  }
  return { apiCall, supervisor, calls }
}

function cleanupHarness({ abortErrors = [], interruptErrors = [], startError = new Error('worker start failed') } = {}) {
  const calls = []
  const supervisor = {
    abortTurn: async (turnId) => {
      calls.push(['abortTurn', turnId])
      const error = abortErrors.shift()
      if (error) throw error
      return { ok: true }
    },
    startTurn: async (turnId) => {
      calls.push(['startTurn', turnId])
      throw startError
    },
  }
  const apiCall = async (method, path, body) => {
    calls.push([method, path, body])
    if (path === '/agent/turns') {
      return {
        turn_id: 'turn-cleanup',
        session_id: body.session_id,
        content: body.content,
        status: 'queued',
        mode: body.mode,
        model_ref: body.model,
      }
    }
    if (path.endsWith('/worker-token')) return { token: 'worker-secret-token' }
    if (path.endsWith('/interrupted')) {
      const error = interruptErrors.shift()
      if (error) throw error
      return { status: 'interrupted' }
    }
    return { ok: true }
  }
  return { apiCall, supervisor, calls }
}

test('startAgentTurn compensates gateway turn when worker token issuance fails and preserves original error', async () => {
  const fake = harness({ failToken: true })

  await assert.rejects(
    startAgentTurn({
      apiCall: fake.apiCall,
      agentWorkerSupervisor: fake.supervisor,
      apiPort: 18765,
      randomUUID: () => 'process-1',
    }, 'session-1', { content: 'hello', model: { provider_id: '1xm', model_id: 'gpt' } }),
    /token service failed/,
  )

  assert.deepEqual(fake.calls.at(-1), ['POST', '/agent/turns/turn-public/interrupted', { reason: 'start_turn_failed' }])
  assert.equal(fake.calls.some(call => call[0] === 'startTurn'), false)
})

test('startAgentTurn compensates gateway turn when worker start fails without leaking diagnostics', async () => {
  const fake = harness({ failWorker: true })

  await assert.rejects(
    startAgentTurn({
      apiCall: fake.apiCall,
      agentWorkerSupervisor: fake.supervisor,
      apiPort: 18765,
      randomUUID: () => 'process-1',
    }, 'session-1', { content: '', attachment_ids: ['att_123'], model: { provider_id: '1xm', model_id: 'gpt' } }),
    /spawn \[redacted\] failed/,
  )

  assert.deepEqual(fake.calls.slice(-2), [
    ['abortTurn', 'turn-public'],
    ['POST', '/agent/turns/turn-public/interrupted', { reason: 'start_turn_failed' }],
  ])
})

test('startAgentTurn returns only public renderer fields and keeps attachment-only content empty', async () => {
  const fake = harness()

  const turn = await startAgentTurn({
    apiCall: fake.apiCall,
    agentWorkerSupervisor: fake.supervisor,
    apiPort: 18765,
    randomUUID: () => 'process-1',
  }, 'session-1', { content: '', attachment_ids: ['att_123'], model: { provider_id: '1xm', model_id: 'gpt' } })

  assert.deepEqual(turn, {
    turn_id: 'turn-public',
    session_id: 'session-1',
    status: 'queued',
    mode: 'auto',
    model_ref: { provider_id: '1xm', model_id: 'gpt' },
    attachment_summary: { count: 1 },
  })
  assert.equal(fake.calls[0][2].content, '')
  assert.doesNotMatch(JSON.stringify(turn), /attachment_refs|token_ref|checkpoint|secret|endpoint/)
})

test('startAgentTurn preserves original start error and exposes sanitized cleanup diagnostics when all cleanup fails', async () => {
  const fake = cleanupHarness({
    abortErrors: [new Error('abort failed /Users/private/profile token=abort-secret-12345678901234567890')],
    interruptErrors: [
      new Error('interrupt failed /Users/private/runtime token=interrupt-secret-12345678901234567890'),
      new Error('interrupt failed again /Users/private/runtime token=interrupt-secret-12345678901234567890'),
    ],
  })

  let thrown
  try {
    await startAgentTurn({
      apiCall: fake.apiCall,
      agentWorkerSupervisor: fake.supervisor,
      apiPort: 18765,
      randomUUID: () => 'process-1',
      cleanupRetryDelayMs: 0,
    }, 'session-1', { content: 'hello', model: { provider_id: '1xm', model_id: 'gpt' } })
  } catch (error) {
    thrown = error
  }

  assert.equal(thrown.message, 'worker start failed; cleanup incomplete: abortTurn,gatewayInterrupt')
  assert.equal(thrown.cleanupFailed, true)
  assert.equal(thrown.cleanupDiagnostics.length, 3)
  assert.deepEqual(fake.calls.filter(call => call[1] === '/agent/turns/turn-cleanup/interrupted').length, 2)
  const serialized = JSON.stringify(thrown.cleanupDiagnostics)
  assert.match(serialized, /abortTurn/)
  assert.match(serialized, /gatewayInterrupt/)
  assert.doesNotMatch(serialized, /\/Users|abort-secret|interrupt-secret|runtime|profile/)
})

test('startAgentTurn keeps cleanup failure visible after structured clone drops custom error props', async () => {
  const fake = cleanupHarness({
    abortErrors: [new Error('abort failed /Users/private/profile token=abort-secret-12345678901234567890')],
    interruptErrors: [
      new Error('interrupt failed /Users/private/runtime token=interrupt-secret-12345678901234567890'),
      new Error('interrupt failed again /Users/private/runtime token=interrupt-secret-12345678901234567890'),
    ],
  })

  let thrown
  try {
    await startAgentTurn({
      apiCall: fake.apiCall,
      agentWorkerSupervisor: fake.supervisor,
      apiPort: 18765,
      randomUUID: () => 'process-1',
      cleanupRetryDelayMs: 0,
    }, 'session-1', { content: 'hello', model: { provider_id: '1xm', model_id: 'gpt' } })
  } catch (error) {
    thrown = error
  }

  const cloned = structuredClone(thrown)
  assert.equal(cloned.cleanupFailed, undefined)
  assert.equal(cloned.cleanupDiagnostics, undefined)
  assert.match(cloned.message, /worker start failed/)
  assert.match(cloned.message, /cleanup incomplete: abortTurn,gatewayInterrupt/)
  assert.doesNotMatch(cloned.message, /\/Users|abort-secret|interrupt-secret|runtime|profile|failed again/)
})

test('startAgentTurn structured clone contains no raw path or token in message cause stack or enumerable props', async () => {
  const rawSecret = 'raw-secret-token-12345678901234567890'
  const rawPosixPath = '/Users/private/profile/agent-state.json'
  const rawWindowsPath = 'C:\\Users\\Alice\\AppData\\agent-state.json'
  const fake = cleanupHarness({
    startError: new Error(`spawn failed at ${rawPosixPath} and ${rawWindowsPath} token=${rawSecret}`),
    abortErrors: [new Error(`abort failed at ${rawPosixPath} token=${rawSecret}`)],
    interruptErrors: [
      new Error(`interrupt failed at ${rawWindowsPath} token=${rawSecret}`),
      new Error(`interrupt failed again at ${rawWindowsPath} token=${rawSecret}`),
    ],
  })

  let thrown
  try {
    await startAgentTurn({
      apiCall: fake.apiCall,
      agentWorkerSupervisor: fake.supervisor,
      apiPort: 18765,
      randomUUID: () => 'process-1',
      cleanupRetryDelayMs: 0,
    }, 'session-1', { content: 'hello', model: { provider_id: '1xm', model_id: 'gpt' } })
  } catch (error) {
    thrown = error
  }

  const cloned = structuredClone(thrown)
  assert.match(cloned.message, /spawn failed at \[path\] and \[path\] token=\[redacted\]/)
  assert.match(cloned.message, /cleanup incomplete: abortTurn,gatewayInterrupt/)
  const serialized = [
    cloned.message,
    cloned.stack,
    cloned.cause?.message,
    cloned.cause?.stack,
    JSON.stringify(cloned),
    JSON.stringify(Object.fromEntries(Object.entries(cloned))),
  ].join('\n')
  assert.doesNotMatch(serialized, /raw-secret-token|\/Users\/private|C:\\Users\\Alice|agent-state\.json/)
})

test('startAgentTurn retries transient gateway interrupt cleanup and keeps original start error', async () => {
  const fake = cleanupHarness({
    interruptErrors: [new Error('transient gateway failure token=secret-12345678901234567890')],
  })

  await assert.rejects(
    startAgentTurn({
      apiCall: fake.apiCall,
      agentWorkerSupervisor: fake.supervisor,
      apiPort: 18765,
      randomUUID: () => 'process-1',
      cleanupRetryDelayMs: 0,
    }, 'session-1', { content: 'hello', model: { provider_id: '1xm', model_id: 'gpt' } }),
    (error) => {
      assert.equal(error.message, 'worker start failed')
      assert.equal(error.cleanupFailed, false)
      assert.equal(error.cleanupDiagnostics.length, 1)
      assert.doesNotMatch(JSON.stringify(error.cleanupDiagnostics), /secret/)
      return true
    },
  )

  assert.deepEqual(fake.calls.filter(call => call[1] === '/agent/turns/turn-cleanup/interrupted').map(call => call[2]), [
    { reason: 'start_turn_failed' },
    { reason: 'start_turn_failed' },
  ])
})
