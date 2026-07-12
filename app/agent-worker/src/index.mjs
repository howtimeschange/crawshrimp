#!/usr/bin/env node
import { createInterface } from 'node:readline'
import { GatewayClient } from './gatewayClient.mjs'
import { makeHello, encodeMessage, parseMessage } from './protocol.mjs'
import { configureProviders } from './providerRegistry.mjs'
import { adaptProviderPayload, createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'

let runtime
let gateway
let configuredModels

function writeMessage(message) {
  process.stdout.write(encodeMessage(message))
}

function publicErrorMessage(error) {
  return String(error?.message || error || 'Worker error')
    .replace(/Bearer\s+[^\s]+/gi, 'Bearer [redacted]')
    .replace(/(api[_-]?key|token|authorization)([=:]\s*)[^\s,;]+/gi, '$1$2[redacted]')
}

function makeProviderFromModels(bootstrap) {
  const model = configuredModels.getModel(bootstrap.provider.id, bootstrap.provider.model)
  if (!model) throw new Error('Selected model is not configured')
  return {
    async *stream({ messages, tools, toolResults, signal }) {
      const context = { messages: [...messages, ...toolResults.map((result) => ({ role: 'toolResult', ...result }))] }
      for await (const event of configuredModels.streamSimple(model, context, {
        signal,
        tools,
        onPayload: (payload) => adaptProviderPayload(model.provider, payload),
      })) {
        yield event
      }
    },
  }
}

export { configureProviders }
export { adaptProviderPayload, createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'
export { PROTOCOL_VERSION } from './protocol.mjs'

export async function startTurn({ turnId, messages = [] }) {
  if (!runtime) {
    const bootstrap = validateBootstrap(await gateway.bootstrap(turnId))
    configuredModels = configureProviders([{ ...bootstrap.provider, credential: bootstrap.credentials[0] }])
    runtime = createWorkerRuntime({ bootstrap, provider: makeProviderFromModels(bootstrap), gateway })
    writeMessage(makeHello({ tools: bootstrap.tools }))
  }
  const result = await runtime.startTurn({ turnId, messages })
  writeMessage({ type: 'turn_settled', ...result })
  return result
}

export async function abortTurn(turnId) {
  if (!runtime) return { turnId, status: 'not_found' }
  return runtime.abortTurn(turnId)
}

async function selfTest() {
  const bootstrap = validateBootstrap({
    turnId: 'self-test',
    workerToken: 'self-test-token',
    provider: { id: 'faux', model: 'faux-model', credentialRef: 'self-test-credential' },
    credentials: [{ id: 'self-test-credential' }],
    tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
  })
  writeMessage(makeHello({ tools: bootstrap.tools }))
}

async function main() {
  if (process.argv.includes('--self-test')) {
    await selfTest()
    return
  }

  const baseUrl = process.env.AGENT_WORKER_GATEWAY_URL
  const workerToken = process.env.AGENT_WORKER_TOKEN
  gateway = new GatewayClient({ baseUrl, workerToken })
  const rl = createInterface({ input: process.stdin })
  for await (const line of rl) {
    if (!line.trim()) continue
    try {
      const message = parseMessage(line)
      if (message.type === 'start_turn') {
        await startTurn({ turnId: message.turnId, messages: message.messages || [] })
      } else if (message.type === 'abort_turn') {
        await abortTurn(message.turnId)
      }
    } catch (error) {
      writeMessage({ type: 'turn_settled', status: 'error', error: publicErrorMessage(error) })
    }
  }
}

if (process.argv[1] && (process.argv[1].endsWith('index.mjs') || process.argv[1].endsWith('index.cjs'))) {
  main().catch((error) => {
    process.stderr.write(`${publicErrorMessage(error)}\n`)
    process.exitCode = 1
  })
}
