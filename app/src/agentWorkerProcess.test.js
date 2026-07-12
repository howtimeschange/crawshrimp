'use strict'

const assert = require('node:assert/strict')
const { test } = require('node:test')

const { buildAgentWorkerEnv } = require('./agentWorkerProcess')

test('agent worker child env carries gateway URL but no bearer token', () => {
  const env = buildAgentWorkerEnv({
    baseEnv: {
      PATH: '/bin',
      AGENT_WORKER_TOKEN: 'inherited-secret',
      ELECTRON_RUN_AS_NODE: '',
    },
    gatewayUrl: 'http://127.0.0.1:18765',
  })

  assert.equal(env.AGENT_WORKER_GATEWAY_URL, 'http://127.0.0.1:18765')
  assert.equal(env.ELECTRON_RUN_AS_NODE, '1')
  assert.equal(env.AGENT_WORKER_TOKEN, undefined)
  assert.equal(env.PATH, '/bin')
})
