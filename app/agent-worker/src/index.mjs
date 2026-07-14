#!/usr/bin/env node
import { GatewayClient } from './gatewayClient.mjs'
import { MAX_MESSAGE_BYTES, MESSAGE_TYPES, makeHello, encodeMessage, parseMessage } from './protocol.mjs'
import { getUnroutedFetch, redactSecret, withProviderFetch } from './providerFetch.mjs'
import { configureProviders } from './providerRegistry.mjs'
import { adaptProviderPayload, createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'

let writeQueue = Promise.resolve()
const activeTurns = new Map()

function writeMessage(message) {
  writeQueue = writeQueue.then(() => new Promise((resolve, reject) => {
    process.stdout.write(encodeMessage(message), (error) => error ? reject(error) : resolve())
  }))
  writeQueue.catch(() => {})
  return writeQueue
}

function publicErrorMessage(error, knownSecrets = []) {
  return String(redactSecret(error?.message || error || 'Worker error', knownSecrets))
}

function isAbortError(error) {
  return error?.name === 'AbortError' || /aborted|abort/i.test(String(error?.message || error))
}

function makeTestProvider(bootstrap) {
  if (process.env.NODE_ENV !== 'test') return undefined
  if (bootstrap.provider.id !== 'faux-test') return undefined
  const mode = process.env.AGENT_WORKER_TEST_FAUX_PROVIDER
  if (mode !== 'tool-hang' && mode !== 'complete') return undefined
  return {
    async *stream({ toolResults, tools }) {
      if (toolResults.length === 0) {
        yield { type: 'tool_call', id: 'faux-call-1', name: tools[0]?.name || 'scripts_search', arguments: { query: mode } }
        return
      }
      yield { type: 'done' }
    },
  }
}

function makeProviderFromModels(configuredModels, bootstrap) {
  const testProvider = makeTestProvider(bootstrap)
  if (testProvider) return testProvider
  const model = configuredModels.getModel(bootstrap.provider.id, bootstrap.provider.model)
  if (!model) throw new Error('Selected model is not configured')
  return {
    async *stream({ messages, tools, toolResults, signal, systemPrompt, toolChoice }) {
      // pi-ai only sends tools/systemPrompt from *context*, not from options.
      const context = {
        systemPrompt: String(systemPrompt || '').trim() || undefined,
        messages: [
          ...(Array.isArray(messages) ? messages : []),
          ...(Array.isArray(toolResults)
            ? toolResults.map((result) => ({ role: 'toolResult', ...result }))
            : []),
        ],
        tools: Array.isArray(tools) ? tools : [],
      }
      const choice = toolChoice
        || (context.tools.length > 0 ? 'auto' : undefined)
      for await (const event of configuredModels.streamSimple(model, context, {
        signal,
        toolChoice: choice,
        onPayload: (payload) => adaptProviderPayload(model, payload),
      })) {
        yield event
      }
    },
  }
}

export { configureProviders }
export { adaptProviderPayload, createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'
export { PROTOCOL_VERSION } from './protocol.mjs'

export async function startTurn({ turnId, messages = [], gateway: gatewayConfig = {} }) {
  if (activeTurns.has(turnId)) throw new Error(`Turn already active: ${turnId}`)
  const controller = new AbortController()
  const turnGateway = new GatewayClient({
    baseUrl: gatewayConfig.baseUrl || process.env.AGENT_WORKER_GATEWAY_URL,
    workerToken: gatewayConfig.workerToken,
    fetchImpl: getUnroutedFetch(),
  })
  const state = { controller, runtime: undefined, aborted: false, gateway: turnGateway, knownSecrets: [] }
  activeTurns.set(turnId, state)

  try {
    const bootstrap = validateBootstrap(await turnGateway.bootstrap(turnId, { signal: controller.signal }))
    state.knownSecrets = [
      bootstrap.selectedCredential?.apiKey,
      ...(Array.isArray(bootstrap.credentials) ? bootstrap.credentials.map(credential => credential?.apiKey) : []),
    ].filter(Boolean)
    if (state.aborted || controller.signal.aborted) return await settleAborted(turnId)

    const testProvider = makeTestProvider(bootstrap)
    const configuredModels = testProvider ? undefined : configureProviders([{ ...bootstrap.provider, credential: bootstrap.selectedCredential }])
    const provider = testProvider || makeProviderFromModels(configuredModels, bootstrap)
    const runtime = createWorkerRuntime({ bootstrap, provider, gateway: turnGateway })
    state.runtime = runtime
    await writeMessage(makeHello({ tools: bootstrap.tools }))
    if (state.aborted || controller.signal.aborted) return await settleAborted(turnId)

    const runTurn = () => runtime.startTurn({ turnId, messages })
    const result = testProvider ? await runTurn() : await withProviderFetch(bootstrap.provider.networkRoute, runTurn)
    await writeMessage({ type: MESSAGE_TYPES.TURN_SETTLED, ...result })
    return result
  } catch (error) {
    if (state.aborted || controller.signal.aborted || isAbortError(error)) {
      return await settleAborted(turnId)
    }
    throw new Error(publicErrorMessage(error, state.knownSecrets))
  } finally {
    activeTurns.delete(turnId)
  }
}

async function settleAborted(turnId) {
  const result = { turnId, status: 'aborted' }
  await writeMessage({ type: MESSAGE_TYPES.TURN_SETTLED, ...result })
  return result
}

export async function abortTurn(turnId) {
  const turn = activeTurns.get(turnId)
  if (!turn) return { turnId, status: 'not_found' }
  turn.aborted = true
  turn.controller.abort()
  if (turn.runtime) await turn.runtime.abortTurn(turnId)
  return { turnId, status: 'accepted' }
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

async function handleMessage(message) {
  if (message.type === MESSAGE_TYPES.START_TURN) {
    if (activeTurns.has(message.turnId)) {
      await writeMessage({ type: MESSAGE_TYPES.START_REJECTED, turnId: message.turnId, status: 'duplicate' })
      return
    }
    const promise = startTurn({ turnId: message.turnId, messages: message.messages || [], gateway: message.gateway || {} })
      .catch((error) => writeMessage({ type: MESSAGE_TYPES.TURN_SETTLED, turnId: message.turnId, status: 'error', error: publicErrorMessage(error) }))
    const state = activeTurns.get(message.turnId)
    if (state) state.promise = promise
    return
  }
  if (message.type === MESSAGE_TYPES.ABORT_TURN) {
    const result = await abortTurn(message.turnId)
    const status = result.status === 'accepted' ? 'accepted' : 'not_found'
    await writeMessage({ type: MESSAGE_TYPES.ABORT_ACK, turnId: message.turnId, status })
  }
}

async function handleFrame(frame) {
  let line
  try {
    line = new TextDecoder('utf-8', { fatal: true }).decode(frame)
    const message = parseMessage(line)
    await handleMessage(message)
  } catch (error) {
    await writeMessage({ type: MESSAGE_TYPES.PROTOCOL_ERROR, status: 'error', error: publicErrorMessage(error) })
  }
}

async function readNdjson(stream) {
  let pending = Buffer.alloc(0)
  let discardingOversized = false
  for await (const chunk of stream) {
    let data = Buffer.from(chunk)
    while (data.length > 0) {
      const newlineIndex = data.indexOf(0x0a)
      const segment = newlineIndex === -1 ? data : data.subarray(0, newlineIndex)
      data = newlineIndex === -1 ? Buffer.alloc(0) : data.subarray(newlineIndex + 1)

      if (discardingOversized) {
        if (newlineIndex !== -1) discardingOversized = false
        continue
      }

      if (pending.length + segment.length > MAX_MESSAGE_BYTES) {
        pending = Buffer.alloc(0)
        discardingOversized = newlineIndex === -1
        await writeMessage({ type: MESSAGE_TYPES.PROTOCOL_ERROR, status: 'error', error: 'Protocol message too large' })
        continue
      }

      pending = Buffer.concat([pending, segment])
      if (newlineIndex !== -1) {
        if (pending.length > 0) await handleFrame(pending)
        pending = Buffer.alloc(0)
      }
    }
  }
  if (!discardingOversized && pending.length > 0) await handleFrame(pending)
}

async function main() {
  if (process.argv.includes('--self-test')) {
    await selfTest()
    await writeQueue
    return
  }

  await readNdjson(process.stdin)
  await Promise.allSettled([...activeTurns.keys()].map((turnId) => abortTurn(turnId)))
  await Promise.allSettled([...activeTurns.values()].map((turn) => turn.promise))
  await writeQueue
}

if (process.argv[1] && (process.argv[1].endsWith('index.mjs') || process.argv[1].endsWith('index.cjs'))) {
  main().catch((error) => {
    process.stderr.write(`${publicErrorMessage(error)}\n`)
    process.exitCode = 1
  })
}
