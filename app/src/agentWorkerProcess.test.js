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

test('agent worker child env only inherits cross-platform execution and locale essentials', () => {
  const env = buildAgentWorkerEnv({
    baseEnv: {
      PATH: '/usr/bin:/bin',
      Path: 'C:\\Windows\\System32',
      SystemRoot: 'C:\\Windows',
      WINDIR: 'C:\\Windows',
      ComSpec: 'C:\\Windows\\System32\\cmd.exe',
      PATHEXT: '.COM;.EXE;.BAT;.CMD',
      TEMP: 'C:\\Temp',
      TMP: 'C:\\Temp',
      LANG: 'en_US.UTF-8',
      LC_ALL: 'en_US.UTF-8',
      LC_CTYPE: 'UTF-8',
      CRAWSHRIMP_API_TOKEN: 'api-secret',
      CRAWSHRIMP_MAIN_TOKEN: 'main-secret',
      AGENT_WORKER_TOKEN: 'worker-secret',
      HTTP_PROXY: 'http://proxy.invalid:8080',
      HTTPS_PROXY: 'http://proxy.invalid:8443',
      NO_PROXY: 'localhost,127.0.0.1',
      http_proxy: 'http://lower-proxy.invalid:8080',
      https_proxy: 'http://lower-proxy.invalid:8443',
      no_proxy: 'localhost',
      OPENAI_API_KEY: 'provider-secret',
      ANTHROPIC_AUTH_TOKEN: 'provider-secret',
      GEMINI_API_KEY: 'provider-secret',
      ELECTRON_RUN_AS_NODE: '',
      AGENT_WORKER_GATEWAY_URL: 'http://poisoned.invalid',
      UNRELATED_SETTING: 'drop-me',
    },
    gatewayUrl: 'http://127.0.0.1:18765',
  })

  assert.deepEqual(env, {
    PATH: '/usr/bin:/bin',
    Path: 'C:\\Windows\\System32',
    SystemRoot: 'C:\\Windows',
    WINDIR: 'C:\\Windows',
    ComSpec: 'C:\\Windows\\System32\\cmd.exe',
    PATHEXT: '.COM;.EXE;.BAT;.CMD',
    TEMP: 'C:\\Temp',
    TMP: 'C:\\Temp',
    LANG: 'en_US.UTF-8',
    LC_ALL: 'en_US.UTF-8',
    LC_CTYPE: 'UTF-8',
    ELECTRON_RUN_AS_NODE: '1',
    AGENT_WORKER_GATEWAY_URL: 'http://127.0.0.1:18765',
  })
})
