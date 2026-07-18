import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createServer } from 'node:http'
import { once } from 'node:events'
import { test } from 'node:test'
import { adaptProviderPayload, validateBootstrap, createWorkerRuntime } from '../src/runtimeAdapter.mjs'
import { configureProviders } from '../src/providerRegistry.mjs'
import { MESSAGE_TYPES, PROTOCOL_VERSION } from '../src/protocol.mjs'

test('payload adapter flattens tool choice only when provider compat requests flat names', () => {
  const onexm = { id: '1xm', compat: { tool_choice_style: 'flat_name' } }
  const customFlat = { id: 'custom-flat', compat: { tool_choice_style: 'flat_name' } }
  const customNested = { id: 'custom-nested', compat: { tool_choice_style: 'openai_nested' } }

  assert.deepEqual(adaptProviderPayload(onexm, {
    tool_choice: { type: 'function', function: { name: 'scripts_search' } },
  }).tool_choice, { type: 'function', name: 'scripts_search' })

  assert.deepEqual(adaptProviderPayload(onexm, { tool_choice: 'auto' }), { tool_choice: 'auto' })
  assert.deepEqual(adaptProviderPayload(onexm, { tool_choice: 'none' }), { tool_choice: 'none' })
  assert.deepEqual(adaptProviderPayload(customFlat, {
    tool_choice: { type: 'function', function: { name: 'scripts_search' } },
  }).tool_choice, { type: 'function', name: 'scripts_search' })
  assert.deepEqual(
    adaptProviderPayload(customNested, {
      tool_choice: { type: 'function', function: { name: 'scripts_search' } },
    }).tool_choice,
    { type: 'function', function: { name: 'scripts_search' } },
  )
})

test('worker bootstrap accepts only supplied safe tools and proxy credential reference', () => {
  assert.throws(() => validateBootstrap({ tools: [{ name: 'bash' }] }), /forbidden tool/i)
  assert.throws(() => validateBootstrap({ tools: Array.from({ length: 16 }, (_, index) => ({ name: `tool_${index}` })) }), /too many tools/i)
  assert.throws(() => validateBootstrap({ provider: { id: '1xm', model: 'm', credentialRef: 'one' }, credentials: [{ id: 'one' }, { id: 'two' }] }), /selected credential/i)

  const bootstrap = validateBootstrap({
    turnId: 'turn-1',
    workerToken: 'worker-token',
    provider: { id: '1xm', model: 'gpt-4.1-mini', credentialRef: 'cred-1', proxyBaseUrl: '/agent/worker/turns/turn-1/providers/1xm/proxy/v1' },
    credentials: [{ id: 'cred-1', scope: 'worker_provider_proxy' }],
    tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
  })

  assert.deepEqual(bootstrap.tools.map((tool) => tool.name), ['scripts_search'])
  assert.equal(bootstrap.provider.id, '1xm')
  assert.equal(bootstrap.workerToken, 'worker-token')
})

test('bootstrap credentialRef must select exactly the supplied credential', () => {
  assert.doesNotThrow(() => validateBootstrap({
    provider: { id: '1xm', model: 'm', credentialRef: 'cred-1', proxyBaseUrl: '/agent/worker/turns/turn-1/providers/1xm/proxy/v1' },
    credentials: [{ id: 'cred-1', scope: 'worker_provider_proxy' }],
    tools: [],
  }))

  assert.doesNotThrow(() => validateBootstrap({
    provider: { id: 'faux', model: 'm' },
    credentials: [],
    tools: [],
  }))

  assert.throws(() => validateBootstrap({
    provider: { id: '1xm', model: 'm', credentialRef: 'cred-1' },
    credentials: [],
    tools: [],
  }), /selected credential/i)

  assert.throws(() => validateBootstrap({
    provider: { id: '1xm', model: 'm', credentialRef: 'cred-1' },
    credentials: [{ id: 'wrong', apiKey: 'short-lived' }],
    tools: [],
  }), /credentialRef/i)

  assert.throws(() => validateBootstrap({
    provider: { id: '1xm', model: 'm' },
    credentials: [{ id: 'unexpected', apiKey: 'short-lived' }],
    tools: [],
  }), /credentialRef/i)
})

test('configureProviders refuses credentials that do not match credentialRef', () => {
  assert.throws(() => configureProviders([{
    id: '1xm',
    model: 'm',
    credentialRef: 'cred-1',
    credentials: [{ id: 'wrong', apiKey: 'short-lived' }],
  }]), /credentialRef/i)
})

test('configureProviders consumes the Gateway bootstrap runtime config and selected credential only', async () => {
  const onexm = validateBootstrap({
    provider: {
      id: '1xm',
      type: 'openai_compatible',
      name: '1XM',
      model: 'gpt-5.6-terra',
      baseUrl: 'https://api.1xm.ai/v1',
      apiProtocol: 'openai-completions',
      networkProfile: 'internet',
      compat: { tool_choice_style: 'flat_name' },
      input_capabilities: { text: true, images: true },
      credentialRef: 'credential-1xm',
      proxyBaseUrl: '/agent/worker/turns/turn-1/providers/1xm/proxy/v1',
    },
    credentials: [{
      id: 'credential-1xm',
      provider_id: '1xm',
      origin: 'https://api.1xm.ai',
      scope: 'worker_provider_proxy',
    }],
    tools: [],
  })
  const onexmModels = configureProviders([{ ...onexm.provider, credential: onexm.selectedCredential }], {
    gatewayBaseUrl: 'http://127.0.0.1:18765',
    workerToken: 'worker-token',
  })
  const onexmModel = onexmModels.getModel('1xm', 'gpt-5.6-terra')
  assert.equal(onexmModel.baseUrl, 'http://127.0.0.1:18765/agent/worker/turns/turn-1/providers/1xm/proxy/v1')
  assert.deepEqual(onexmModel.compat, { tool_choice_style: 'flat_name' })
  assert.deepEqual(onexmModel.input, ['text', 'image'])
  assert.deepEqual(
    await onexmModels.providers.get('1xm').auth.apiKey.resolve(),
    { auth: { apiKey: 'worker-token' } },
  )

  const custom = validateBootstrap({
    provider: {
      id: 'custom_runtime',
      type: 'openai_compatible',
      name: 'Custom Runtime',
      model: 'custom-model',
      baseUrl: 'http://127.0.0.1:11434/v1',
      apiProtocol: 'openai-completions',
      networkProfile: 'local',
      compat: { tool_choice_style: 'openai_nested' },
      input_capabilities: { text: true, images: false },
      credentialRef: 'credential-custom_runtime',
      proxyBaseUrl: '/agent/worker/turns/turn-1/providers/custom_runtime/proxy/v1',
    },
    credentials: [{
      id: 'credential-custom_runtime',
      provider_id: 'custom_runtime',
      origin: 'http://127.0.0.1:11434',
      scope: 'worker_provider_proxy',
    }],
    tools: [],
  })
  const customModels = configureProviders([{ ...custom.provider, credential: custom.selectedCredential }], {
    gatewayBaseUrl: 'http://127.0.0.1:18765',
    workerToken: 'worker-token',
  })
  assert.equal(customModels.getModel('custom_runtime', 'custom-model').baseUrl, 'http://127.0.0.1:18765/agent/worker/turns/turn-1/providers/custom_runtime/proxy/v1')
  assert.deepEqual(customModels.getModel('custom_runtime', 'custom-model').input, ['text'])
  assert.deepEqual(
    await customModels.providers.get('custom_runtime').auth.apiKey.resolve(),
    { auth: { apiKey: 'worker-token' } },
  )
  assert.equal(customModels.providers.has('1xm'), false)
})

test('bootstrap rejects forbidden tool names case-insensitively', () => {
  for (const name of ['BASH', 'Read_File', 'writeFile', 'EDIT-FILE', 'pi-coding-agent']) {
    assert.throws(() => validateBootstrap({
      provider: { id: 'faux', model: 'm' },
      tools: [{ name }],
    }), /forbidden tool/i)
  }
})

test('faux provider can run two consecutive tool rounds sequentially', async () => {
  const calls = []
  const runtime = createWorkerRuntime({
    bootstrap: validateBootstrap({
      turnId: 'turn-2',
      workerToken: 'worker-token',
      provider: { id: 'faux', model: 'faux-model', credentialRef: 'cred-1' },
      credentials: [{ id: 'cred-1', apiKey: 'short-lived' }],
      tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
    }),
    provider: {
      async *stream({ messages, tools, toolResults }) {
        calls.push({ messages, tools, toolResults })
        if (toolResults.length < 2) {
          yield { type: 'tool_call', id: `call-${toolResults.length + 1}`, name: 'scripts_search', arguments: { query: `q${toolResults.length + 1}` } }
          return
        }
        yield { type: 'message', content: 'done' }
      },
    },
    gateway: {
      async callTool(call) {
        assert.equal(call.name, 'scripts_search')
        return { ok: true, result: `result:${call.arguments.query}` }
      },
      async emit(event) {
        calls.push({ event })
      },
    },
  })

  const result = await runtime.startTurn({ turnId: 'turn-2', messages: [{ role: 'user', content: 'search twice' }] })

  assert.equal(result.status, 'completed')
  assert.equal(result.toolRounds, 2)
  assert.deepEqual(
    calls
      .filter((entry) => entry.event?.type === 'tool_call' && entry.event.payload?.status === 'tool_started')
      .map((entry) => entry.event.payload.name),
    ['scripts_search', 'scripts_search'],
  )
  assert.deepEqual(calls.filter((entry) => entry.toolResults).map((entry) => entry.toolResults.length), [0, 1, 2])
})

test('worker enforces a deterministic 12 tool-round cap', async () => {
  const runtime = createWorkerRuntime({
    bootstrap: validateBootstrap({
      turnId: 'turn-3',
      workerToken: 'worker-token',
      provider: { id: 'faux', model: 'faux-model', credentialRef: 'cred-1' },
      credentials: [{ id: 'cred-1', apiKey: 'short-lived' }],
      tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
    }),
    provider: {
      async *stream({ toolResults }) {
        yield { type: 'tool_call', id: `call-${toolResults.length + 1}`, name: 'scripts_search', arguments: { query: `q${toolResults.length + 1}` } }
      },
    },
    gateway: {
      async callTool(call) {
        return { ok: true, result: call.arguments.query }
      },
      async emit() {},
    },
  })

  const result = await runtime.startTurn({ turnId: 'turn-3', messages: [] })

  assert.equal(result.status, 'tool_round_limit')
  assert.equal(result.toolRounds, 12)
})

test('abortTurn settles an active turn deterministically', async () => {
  let releaseTool
  let markToolStarted
  const toolStarted = new Promise((resolve) => { markToolStarted = resolve })
  const runtime = createWorkerRuntime({
    bootstrap: validateBootstrap({
      turnId: 'turn-4',
      workerToken: 'worker-token',
      provider: { id: 'faux', model: 'faux-model', credentialRef: 'cred-1' },
      credentials: [{ id: 'cred-1', apiKey: 'short-lived' }],
      tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
    }),
    provider: {
      async *stream() {
        yield { type: 'tool_call', id: 'call-1', name: 'scripts_search', arguments: { query: 'q' } }
      },
    },
    gateway: {
      async callTool() {
        markToolStarted()
        return new Promise((resolve) => {
          releaseTool = () => resolve({ ok: true, result: 'late' })
        })
      },
      async emit() {},
    },
  })

  const turn = runtime.startTurn({ turnId: 'turn-4', messages: [] })
  await toolStarted
  await runtime.abortTurn('turn-4')
  releaseTool()

  const result = await turn
  assert.equal(result.status, 'aborted')
})

test('runtime executes Pi native toolcall_end events', async () => {
  const executed = []
  const runtime = createWorkerRuntime({
    bootstrap: validateBootstrap({
      turnId: 'turn-pi',
      workerToken: 'worker-token',
      provider: { id: 'faux', model: 'faux-model', credentialRef: 'cred-1' },
      credentials: [{ id: 'cred-1', apiKey: 'short-lived' }],
      tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
    }),
    provider: {
      async *stream({ toolResults }) {
        if (toolResults.length === 0) {
          yield { type: 'toolcall_end', toolCall: { id: 'pi-call-1', name: 'scripts_search', arguments: { query: 'pi' } } }
          return
        }
        yield { type: 'done' }
      },
    },
    gateway: {
      async callTool(call) {
        executed.push(call)
        return { ok: true }
      },
      async emit() {},
    },
  })

  const result = await runtime.startTurn({ turnId: 'turn-pi', messages: [] })

  assert.equal(result.status, 'completed')
  assert.deepEqual(executed.map((call) => call.id), ['pi-call-1'])
})

test('runtime emits normalized assistant text deltas through gateway with backpressure', async () => {
  const order = []
  let releaseFirstEmit
  let markFirstEmitStarted
  const firstEmitStarted = new Promise((resolve) => { markFirstEmitStarted = resolve })
  const firstEmitReleased = new Promise((resolve) => { releaseFirstEmit = resolve })
  const emitted = []
  const runtime = createWorkerRuntime({
    bootstrap: validateBootstrap({
      turnId: 'turn-text',
      workerToken: 'worker-token',
      provider: { id: 'faux', model: 'faux-model', credentialRef: 'cred-1' },
      credentials: [{ id: 'cred-1', apiKey: 'short-lived' }],
      tools: [],
    }),
    provider: {
      async *stream() {
        yield { type: 'text_delta', delta: 'Hello ' }
        order.push('provider-after-first-delta')
        yield { type: 'message', content: 'world' }
      },
    },
    gateway: {
      async emit(event) {
        emitted.push(event)
        order.push(`emit:${event.delta || event.payload?.delta || ''}`)
        if (emitted.length === 1) {
          markFirstEmitStarted()
          await firstEmitReleased
        }
      },
    },
  })

  const turn = runtime.startTurn({ turnId: 'turn-text', messages: [] })
  await firstEmitStarted
  await new Promise(resolve => setTimeout(resolve, 1))
  assert.deepEqual(order, ['emit:Hello '])
  releaseFirstEmit()

  const result = await turn

  assert.equal(result.status, 'completed')
  assert.deepEqual(emitted.map(event => event.type), ['message_delta', 'message_delta'])
  assert.deepEqual(emitted.map(event => event.message_id), ['assistant-turn-text', 'assistant-turn-text'])
  assert.deepEqual(emitted.map(event => event.delta), ['Hello ', 'world'])
  assert.deepEqual(emitted.map(event => event.payload), [
    { message_id: 'assistant-turn-text', role: 'assistant', delta: 'Hello ' },
    { message_id: 'assistant-turn-text', role: 'assistant', delta: 'world' },
  ])
  assert.equal(new Set(emitted.map(event => event.event_id)).size, 2)
  assert.match(emitted[0].event_id, /^assistant-turn-text-delta-1-[a-z0-9]+$/)
  assert.match(emitted[1].event_id, /^assistant-turn-text-delta-2-[a-z0-9]+$/)
  assert.deepEqual(emitted.map(event => event.idempotency_key), emitted.map(event => event.event_id))
  assert.doesNotMatch(JSON.stringify(emitted), /short-lived|faux-model|apiKey|diagnostics|raw/i)
})

async function readJsonLine(stream, predicate, timeoutMs = 1000) {
  let buffer = ''
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      cleanup()
      reject(new Error('Timed out waiting for worker message'))
    }, timeoutMs)
    function cleanup() {
      clearTimeout(timeout)
      stream.off('data', onData)
      stream.off('end', onEnd)
    }
    function onEnd() {
      cleanup()
      reject(new Error('Worker stdout ended before expected message'))
    }
    function onData(chunk) {
      buffer += chunk.toString('utf8')
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.trim()) continue
        const message = JSON.parse(line)
        if (predicate(message)) {
          cleanup()
          resolve(message)
          return
        }
      }
    }
    stream.on('data', onData)
    stream.on('end', onEnd)
  })
}

test('spawned NDJSON worker accepts abort while a tool call is active', async () => {
  const requests = []
  let markToolCall
  const toolCallStarted = new Promise((resolve) => { markToolCall = resolve })
  const server = createServer((req, res) => {
    requests.push(req.url)
    if (req.url === '/agent-worker/turns/turn-ndjson/bootstrap') {
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({
        turnId: 'turn-ndjson',
        workerToken: 'worker-token',
        provider: { id: 'faux-test', model: 'faux-model' },
        credentials: [],
        tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
      }))
      return
    }
    if (req.url?.startsWith('/agent/worker/turns/') && req.url.endsWith('/events')) {
      assert.equal(req.headers.authorization, 'Bearer worker-token')
      res.statusCode = 204
      res.end()
      return
    }
    if (req.url === '/agent-worker/tools/call') {
      markToolCall()
      req.on('close', () => {})
      return
    }
    res.statusCode = 404
    res.end()
  })
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  const { port } = server.address()
  const worker = spawn(process.execPath, ['agent-worker/src/index.mjs'], {
    cwd: new URL('../..', import.meta.url),
    env: {
      ...process.env,
      NODE_ENV: 'test',
      AGENT_WORKER_GATEWAY_URL: 'http://127.0.0.1:' + port,
      AGENT_WORKER_TEST_FAUX_PROVIDER: 'tool-hang',
    },
    stdio: ['pipe', 'pipe', 'pipe'],
  })

  try {
    const settledPromise = readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.TURN_SETTLED && message.turnId === 'turn-ndjson', 1500)
    worker.stdin.write(JSON.stringify({
      type: 'start_turn',
      turnId: 'turn-ndjson',
      messages: [{ role: 'user', content: 'go' }],
      gateway: { baseUrl: 'http://127.0.0.1:' + port, workerToken: 'worker-token' },
    }) + '\n')
    await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.HELLO, 1000)
    await toolCallStarted
    worker.stdin.write(JSON.stringify({ type: 'abort_turn', turnId: 'turn-ndjson' }) + '\n')
    const ack = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.ABORT_ACK && message.turnId === 'turn-ndjson', 1000)
    assert.equal(ack.status, 'accepted')
    const settled = await settledPromise
    assert.equal(settled.status, 'aborted')
    worker.stdin.end()
    const [code] = await once(worker, 'exit')
    assert.equal(code, 0)
    assert.ok(requests.includes('/agent/worker/turns/turn-ndjson/events'))
    assert.ok(requests.includes('/agent-worker/tools/call'))
  } finally {
    worker.kill('SIGTERM')
    server.close()
  }
})

test('self-test hello exposes protocol version and supplied tools only', async () => {
  const worker = spawn(process.execPath, ['agent-worker/src/index.mjs', '--self-test'], {
    cwd: new URL('../..', import.meta.url),
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  const stdoutChunks = []
  const stderrChunks = []
  worker.stdout.on('data', (chunk) => stdoutChunks.push(chunk))
  worker.stderr.on('data', (chunk) => stderrChunks.push(chunk))
  const [code] = await once(worker, 'exit')
  const stdout = Buffer.concat(stdoutChunks).toString('utf8')
  const stderr = Buffer.concat(stderrChunks).toString('utf8')

  assert.equal(code, 0, stderr)
  const hello = JSON.parse(stdout.trim().split('\n')[0])
  assert.equal(hello.type, MESSAGE_TYPES.HELLO)
  assert.equal(hello.protocolVersion, PROTOCOL_VERSION)
  assert.deepEqual(hello.tools, ['scripts_search'])
  assert.doesNotMatch(stdout + stderr, /bash|read_file|write_file|edit_file|dynamic require/i)
})
