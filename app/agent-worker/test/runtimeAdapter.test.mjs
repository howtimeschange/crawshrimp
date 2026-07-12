import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { test } from 'node:test'
import { adaptProviderPayload, validateBootstrap, createWorkerRuntime } from '../src/runtimeAdapter.mjs'
import { PROTOCOL_VERSION } from '../src/protocol.mjs'

test('1xm payload adapter flattens only a named nested tool choice', () => {
  assert.deepEqual(adaptProviderPayload('1xm', {
    tool_choice: { type: 'function', function: { name: 'scripts_search' } },
  }).tool_choice, { type: 'function', name: 'scripts_search' })

  assert.deepEqual(adaptProviderPayload('1xm', { tool_choice: 'auto' }), { tool_choice: 'auto' })
  assert.deepEqual(adaptProviderPayload('1xm', { tool_choice: 'none' }), { tool_choice: 'none' })
  assert.deepEqual(
    adaptProviderPayload('custom-openai-compatible', {
      tool_choice: { type: 'function', function: { name: 'scripts_search' } },
    }).tool_choice,
    { type: 'function', function: { name: 'scripts_search' } },
  )
})

test('worker bootstrap accepts only supplied safe tools and selected credential', () => {
  assert.throws(() => validateBootstrap({ tools: [{ name: 'bash' }] }), /forbidden tool/i)
  assert.throws(() => validateBootstrap({ tools: Array.from({ length: 16 }, (_, index) => ({ name: `tool_${index}` })) }), /too many tools/i)
  assert.throws(() => validateBootstrap({ credentials: [{ id: 'one' }, { id: 'two' }] }), /single credential/i)

  const bootstrap = validateBootstrap({
    turnId: 'turn-1',
    workerToken: 'worker-token',
    provider: { id: '1xm', model: 'gpt-4.1-mini', credentialRef: 'cred-1' },
    credentials: [{ id: 'cred-1', apiKey: 'short-lived' }],
    tools: [{ name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } }],
  })

  assert.deepEqual(bootstrap.tools.map((tool) => tool.name), ['scripts_search'])
  assert.equal(bootstrap.provider.id, '1xm')
  assert.equal(bootstrap.workerToken, 'worker-token')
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
  assert.deepEqual(calls.filter((entry) => entry.event?.type === 'tool_started').map((entry) => entry.event.toolCall.name), ['scripts_search', 'scripts_search'])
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
  assert.equal(hello.type, 'hello')
  assert.equal(hello.protocolVersion, PROTOCOL_VERSION)
  assert.deepEqual(hello.tools, ['scripts_search'])
  assert.doesNotMatch(stdout + stderr, /bash|read_file|write_file|edit_file|dynamic require/i)
})
