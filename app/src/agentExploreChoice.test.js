'use strict'

const assert = require('node:assert/strict')
const test = require('node:test')

const { continueExploreChoice } = require('./agentExploreChoice')

test('continueExploreChoice persists the choice then resumes the same turn with a fresh worker token', async () => {
  const calls = []
  const starts = []
  const apiCall = async (method, path, body) => {
    calls.push({ method, path, body })
    if (path.endsWith('/explore-choice')) {
      return { review_id: 'review-1', state: 'reviewing_adapter', choice: 'solidify' }
    }
    if (path.endsWith('/worker-token')) return { token: 'worker-token-fresh' }
    throw new Error(`unexpected API call ${method} ${path}`)
  }
  const agentWorkerSupervisor = {
    startTurn: async (turnId, payload) => {
      starts.push({ turnId, payload })
      return { turnId, status: 'running' }
    },
  }

  const result = await continueExploreChoice({
    apiCall,
    agentWorkerSupervisor,
    apiPort: 18865,
    randomUUID: () => 'resume-process-id',
  }, {
    turnId: 'turn-1',
    sessionId: 'session-1',
    reviewId: 'review-1',
    choice: 'solidify',
  })

  assert.equal(result.choice, 'solidify')
  assert.equal(result.worker_status, 'running')
  assert.deepEqual(calls, [
    {
      method: 'POST',
      path: '/agent/turns/turn-1/explore-choice',
      body: { session_id: 'session-1', review_id: 'review-1', choice: 'solidify' },
    },
    {
      method: 'POST',
      path: '/agent/turns/turn-1/worker-token',
      body: { process_id: 'resume-process-id', expires_in: 300 },
    },
  ])
  assert.deepEqual(starts, [{
    turnId: 'turn-1',
    payload: {
      messages: [{ role: 'user', content: '固化为抓虾脚本' }],
      gatewayUrl: 'http://127.0.0.1:18865',
      workerToken: 'worker-token-fresh',
    },
  }])
})

test('continueExploreChoice resumes one-off completion instead of leaving the turn dangling', async () => {
  const starts = []
  const result = await continueExploreChoice({
    apiCall: async (_method, path) => path.endsWith('/worker-token')
      ? { token: 'worker-token-one-off' }
      : { review_id: 'review-2', state: 'one_off_completed', choice: 'one_off' },
    agentWorkerSupervisor: {
      startTurn: async (turnId, payload) => {
        starts.push({ turnId, payload })
        return { turnId, status: 'running' }
      },
    },
    apiPort: 18865,
    randomUUID: () => 'resume-one-off',
  }, {
    turnId: 'turn-2',
    sessionId: 'session-1',
    reviewId: 'review-2',
    choice: 'one_off',
  })

  assert.equal(result.state, 'one_off_completed')
  assert.equal(starts[0].payload.messages[0].content, '本次任务结束')
})
