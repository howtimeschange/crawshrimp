#!/usr/bin/env node
import { createInterface } from 'node:readline'
import { GatewayClient } from './gatewayClient.mjs'
import { MESSAGE_TYPES, makeHello, encodeMessage, parseMessage } from './protocol.mjs'
import { configureProviders } from './providerRegistry.mjs'
import { adaptProviderPayload, createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'

let runtime
let gateway
let configuredModels
let writeQueue = Promise.resolve()

function writeMessage(message) {
  writeQueue = writeQueue.then(() => new Promise((resolve, reject) => {
    process.stdout.write(encodeMessage(message), (error) => error ? reject(error) : resolve())
  }))
  writeQueue.catch(() => {})
  return writeQueue
}

function publicErrorMessage(error) {
  return String(error?.message || error || 'Worker error')
    .replace(/Bearer\s+[^\s]+/gi, 'Bearer [redacted]')
    .replace(/(api[_-]?key|token|authorization)([=:]\s*)[^\s,;]+/gi, '$1$2[redacted]')
}

function makeTestProvider(bootstrap) {
  if (process.env.NODE_ENV !== 'test') return undefined
  if (process.env.AGENT_WORKER_TEST_FAUX_PROVIDER !== 'tool-hang') return undefined
  if (bootstrap.provider.id !== 'faux-test') return undefined
  return {
    async *stream({ toolResults }) {
      if (toolResults.length === 0) {
        yield { type: 'tool_call', id: 'faux-call-1', name: 'scripts_search', arguments: { query: 'hang' } }
        return
      }
      yield { type: 'done' }
    },
  }
}

function makeProviderFromModels(bootstrap) {
  const testProvider = makeTestProvider(bootstrap)
  if (testProvider) return testProvider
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
    const provider = makeTestProvider(bootstrap)
    if (!provider) {
      configuredModels = configureProviders([{ ...bootstrap.provider, credential: bootstrap.selectedCredential }])
    }
    runtime = createWorkerRuntime({ bootstrap, provider: provider || makeProviderFromModels(bootstrap), gateway })
    await writeMessage(makeHello({ tools: bootstrap.tools }))
  }
  const result = await runtime.startTurn({ turnId, messages })
  await writeMessage({ type: MESSAGE_TYPES.TURN_SETTLED, ...result })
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
    provider: { id: 'faux', model: 'faux-model' },
    credentials: [],
    tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
  })
  await writeMessage(makeHello({ tools: bootstrap.tools }))
}

async function main() {
  if (process.argv.includes('--self-test')) {
    await selfTest()
    await writeQueue
    return
  }

  const baseUrl = process.env.AGENT_WORKER_GATEWAY_URL
  const workerToken = process.env.AGENT_WORKER_TOKEN
  gateway = new GatewayClient({ baseUrl, workerToken })
  const activeTurns = new Map()
  const rl = createInterface({ input: process.stdin })

  function runTurn(message) {
    const turnId = message.turnId
    if (!turnId) {
      void writeMessage({ type: MESSAGE_TYPES.START_REJECTED, status: 'error', error: 'turnId is required' })
      return
    }
    if (activeTurns.has(turnId)) {
      void writeMessage({ type: MESSAGE_TYPES.START_REJECTED, turnId, status: 'duplicate' })
      return
    }
    const promise = startTurn({ turnId, messages: message.messages || [] })
      .catch((error) => writeMessage({ type: MESSAGE_TYPES.TURN_SETTLED, turnId, status: 'error', error: publicErrorMessage(error) }))
      .finally(() => activeTurns.delete(turnId))
    activeTurns.set(turnId, promise)
  }

  async function acknowledgeAbort(turnId) {
    const result = await abortTurn(turnId)
    const status = result.status === 'accepted' ? 'accepted' : 'not_found'
    await writeMessage({ type: MESSAGE_TYPES.ABORT_ACK, turnId, status })
  }

  for await (const line of rl) {
    if (!line.trim()) continue
    try {
      const message = parseMessage(line)
      if (message.type === MESSAGE_TYPES.START_TURN) {
        runTurn(message)
      } else if (message.type === MESSAGE_TYPES.ABORT_TURN) {
        void acknowledgeAbort(message.turnId).catch((error) => writeMessage({ type: MESSAGE_TYPES.ABORT_ACK, turnId: message.turnId, status: 'error', error: publicErrorMessage(error) }))
      }
    } catch (error) {
      await writeMessage({ type: MESSAGE_TYPES.PROTOCOL_ERROR, status: 'error', error: publicErrorMessage(error) })
    }
  }

  await Promise.allSettled([...activeTurns.keys()].map((turnId) => abortTurn(turnId)))
  await Promise.allSettled(activeTurns.values())
  await writeQueue
}

if (process.argv[1] && (process.argv[1].endsWith('index.mjs') || process.argv[1].endsWith('index.cjs'))) {
  main().catch((error) => {
    process.stderr.write(`${publicErrorMessage(error)}\n`)
    process.exitCode = 1
  })
}
