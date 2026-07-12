'use strict'

function buildAgentWorkerEnv({ baseEnv = process.env, gatewayUrl }) {
  const env = { ...baseEnv }
  delete env.AGENT_WORKER_TOKEN
  env.ELECTRON_RUN_AS_NODE = '1'
  env.AGENT_WORKER_GATEWAY_URL = String(gatewayUrl || '')
  return env
}

module.exports = {
  buildAgentWorkerEnv,
}
