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
