'use strict'

const AGENT_WORKER_INHERITED_ENV_KEYS = [
  'PATH',
  'Path',
  'SystemRoot',
  'WINDIR',
  'ComSpec',
  'PATHEXT',
  'TEMP',
  'TMP',
  'LANG',
  'LC_ALL',
  'LC_CTYPE',
]

function buildAgentWorkerEnv({ baseEnv = process.env, gatewayUrl }) {
  const env = {}
  for (const key of AGENT_WORKER_INHERITED_ENV_KEYS) {
    if (Object.prototype.hasOwnProperty.call(baseEnv, key)) {
      env[key] = baseEnv[key]
    }
  }
  env.ELECTRON_RUN_AS_NODE = '1'
  env.AGENT_WORKER_GATEWAY_URL = String(gatewayUrl || '')
  return env
}

module.exports = {
  AGENT_WORKER_INHERITED_ENV_KEYS,
  buildAgentWorkerEnv,
}
