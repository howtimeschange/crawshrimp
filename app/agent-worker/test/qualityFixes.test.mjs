import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { createServer } from 'node:http'
import { once } from 'node:events'
import { test } from 'node:test'
import { GatewayClient } from '../src/gatewayClient.mjs'
import { MESSAGE_TYPES, parseMessage } from '../src/protocol.mjs'
import { validateBootstrap } from '../src/runtimeAdapter.mjs'

async function listen(server) {
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
  return server.address().port
}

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

function spawnWorker(env, args = ['agent-worker/src/index.mjs']) {
  return spawn(process.execPath, args, {
    cwd: new URL('../..', import.meta.url),
    env: { ...process.env, NODE_ENV: 'test', ...env },
    stdio: ['pipe', 'pipe', 'pipe'],
  })
}

test('bootstrap can be aborted before Gateway responds', async () => {
  const server = createServer((req, res) => {
    if (req.url === '/agent-worker/turns/bootstrap-hang/bootstrap') {
      req.on('close', () => {})
      return
    }
    res.statusCode = 404
    res.end()
  })
  const port = await listen(server)
  const worker = spawnWorker({
    AGENT_WORKER_GATEWAY_URL: 'http://127.0.0.1:' + port,
    AGENT_WORKER_TEST_FAUX_PROVIDER: 'complete',
  })

  try {
    worker.stdin.write(JSON.stringify({
      type: MESSAGE_TYPES.START_TURN,
      turnId: 'bootstrap-hang',
      messages: [],
      gateway: { baseUrl: 'http://127.0.0.1:' + port, workerToken: 'worker-token' },
    }) + '\n')
    worker.stdin.write(JSON.stringify({ type: MESSAGE_TYPES.ABORT_TURN, turnId: 'bootstrap-hang' }) + '\n')
    const ack = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.ABORT_ACK, 1000)
    assert.equal(ack.status, 'accepted')
    const settled = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.TURN_SETTLED, 1000)
    assert.equal(settled.turnId, 'bootstrap-hang')
    assert.equal(settled.status, 'aborted')
  } finally {
    worker.kill('SIGTERM')
    server.close()
  }
})

test('each NDJSON start_turn gets a fresh bootstrap and tool set', async () => {
  const bootstraps = []
  const server = createServer((req, res) => {
    if (req.url?.startsWith('/agent-worker/turns/')) {
      const turnId = decodeURIComponent(req.url.split('/')[3])
      bootstraps.push(turnId)
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({
        turnId,
        workerToken: 'worker-token',
        provider: { id: 'faux-test', model: 'faux-model' },
        credentials: [],
        tools: [{ name: turnId === 'turn-a' ? 'scripts_search' : 'scripts_lookup', description: 'Tool', parameters: { type: 'object' } }],
      }))
      return
    }
    if (req.url?.startsWith('/agent/worker/turns/') && req.url.endsWith('/events')) {
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({ ok: true }))
      return
    }
    if (req.url === '/agent-worker/tools/call') {
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({ ok: true }))
      return
    }
    res.statusCode = 404
    res.end()
  })
  const port = await listen(server)
  const worker = spawnWorker({
    AGENT_WORKER_GATEWAY_URL: 'http://127.0.0.1:' + port,
    AGENT_WORKER_TEST_FAUX_PROVIDER: 'complete',
  })

  try {
    worker.stdin.write(JSON.stringify({
      type: MESSAGE_TYPES.START_TURN,
      turnId: 'turn-a',
      messages: [],
      gateway: { baseUrl: 'http://127.0.0.1:' + port, workerToken: 'worker-token-a' },
    }) + '\n')
    const first = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.TURN_SETTLED && message.turnId === 'turn-a', 1000)
    assert.equal(first.status, 'completed')
    worker.stdin.write(JSON.stringify({
      type: MESSAGE_TYPES.START_TURN,
      turnId: 'turn-b',
      messages: [],
      gateway: { baseUrl: 'http://127.0.0.1:' + port, workerToken: 'worker-token-b' },
    }) + '\n')
    const second = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.TURN_SETTLED && message.turnId === 'turn-b', 1000)
    assert.equal(second.status, 'completed')
    assert.deepEqual(bootstraps, ['turn-a', 'turn-b'])
  } finally {
    worker.kill('SIGTERM')
    server.close()
  }
})

test('start_turn private gateway token is used per turn without env bearer token', async () => {
  const authorizations = []
  const server = createServer((req, res) => {
    if (req.url?.startsWith('/agent-worker/turns/')) {
      authorizations.push([decodeURIComponent(req.url.split('/')[3]), req.headers.authorization])
      const turnId = decodeURIComponent(req.url.split('/')[3])
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({
        turnId,
        provider: { id: 'faux-test', model: 'faux-model' },
        credentials: [],
        tools: [{ name: 'scripts_search', description: 'Tool', parameters: { type: 'object' } }],
      }))
      return
    }
    if (req.url?.startsWith('/agent/worker/turns/') && req.url.endsWith('/events')) {
      const turnId = decodeURIComponent(req.url.split('/')[4])
      authorizations.push([`event:${turnId}`, req.headers.authorization])
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({ ok: true }))
      return
    }
    if (req.url === '/agent-worker/tools/call') {
      authorizations.push([req.url, req.headers.authorization])
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({ ok: true }))
      return
    }
    res.statusCode = 404
    res.end()
  })
  const port = await listen(server)
  const worker = spawnWorker({
    AGENT_WORKER_GATEWAY_URL: 'http://127.0.0.1:' + port,
    AGENT_WORKER_TOKEN: undefined,
    AGENT_WORKER_TEST_FAUX_PROVIDER: 'complete',
  })

  try {
    worker.stdin.write(JSON.stringify({
      type: MESSAGE_TYPES.START_TURN,
      turnId: 'turn-private-a',
      messages: [],
      gateway: { baseUrl: 'http://127.0.0.1:' + port, workerToken: 'token-a' },
    }) + '\n')
    const first = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.TURN_SETTLED && message.turnId === 'turn-private-a', 1000)
    assert.equal(first.status, 'completed')

    worker.stdin.write(JSON.stringify({
      type: MESSAGE_TYPES.START_TURN,
      turnId: 'turn-private-b',
      messages: [],
      gateway: { baseUrl: 'http://127.0.0.1:' + port, workerToken: 'token-b' },
    }) + '\n')
    const second = await readJsonLine(worker.stdout, (message) => message.type === MESSAGE_TYPES.TURN_SETTLED && message.turnId === 'turn-private-b', 1000)
    assert.equal(second.status, 'completed')
    assert.deepEqual(authorizations.filter(([path]) => path.startsWith('turn-private')), [
      ['turn-private-a', 'Bearer token-a'],
      ['turn-private-b', 'Bearer token-b'],
    ])
    const eventAuthorizations = authorizations.filter(([path]) => path.startsWith('event:turn-private'))
    assert.deepEqual([...new Set(eventAuthorizations.map(([path]) => path))], [
      'event:turn-private-a',
      'event:turn-private-b',
    ])
    assert(eventAuthorizations.some(([path, authorization]) => path === 'event:turn-private-a' && authorization === 'Bearer token-a'))
    assert(eventAuthorizations.some(([path, authorization]) => path === 'event:turn-private-b' && authorization === 'Bearer token-b'))
    assert(eventAuthorizations.every(([path, authorization]) => (
      (path === 'event:turn-private-a' && authorization === 'Bearer token-a') ||
      (path === 'event:turn-private-b' && authorization === 'Bearer token-b')
    )))
  } finally {
    worker.kill('SIGTERM')
    server.close()
  }
})

test('protocol rejects oversized, unknown, and malformed control messages deterministically', () => {
  assert.throws(() => parseMessage('{'), /invalid json/i)
  assert.throws(() => parseMessage(JSON.stringify({ type: 'unknown' })), /unknown message type/i)
  assert.throws(() => parseMessage(JSON.stringify({ type: MESSAGE_TYPES.START_TURN })), /turnId/i)
  assert.throws(() => parseMessage(JSON.stringify({ type: MESSAGE_TYPES.START_TURN, turnId: '../bad' })), /turnId/i)
  assert.throws(() => parseMessage(JSON.stringify({ type: MESSAGE_TYPES.START_TURN, turnId: 't', messages: 'bad' })), /messages/i)
  assert.throws(() => parseMessage(' '.repeat(1024 * 1024 + 1)), /too large/i)
})

test('gateway requests time out and do not follow redirects with Authorization', async () => {
  let redirectedAuthorization
  const target = createServer((req, res) => {
    redirectedAuthorization = req.headers.authorization
    res.end('leaked')
  })
  const targetPort = await listen(target)
  const gateway = createServer((req, res) => {
    if (req.url === '/agent-worker/turns/slow/bootstrap') return
    if (req.url === '/agent-worker/turns/redirect/bootstrap') {
      res.statusCode = 302
      res.setHeader('location', 'http://127.0.0.1:' + targetPort + '/leak')
      res.end()
      return
    }
    res.statusCode = 404
    res.end()
  })
  const gatewayPort = await listen(gateway)
  const client = new GatewayClient({ baseUrl: 'http://127.0.0.1:' + gatewayPort, workerToken: 'secret-token', timeoutMs: 50 })

  try {
    await assert.rejects(() => client.bootstrap('slow'), /timed out|aborted/i)
    await assert.rejects(() => client.bootstrap('redirect'), /redirect|302/i)
    assert.equal(redirectedAuthorization, undefined)
  } finally {
    gateway.close()
    target.close()
  }
})

test('gateway failures retain only safe JSON copy and HTTP status metadata', async () => {
  const safeClient = new GatewayClient({
    baseUrl: 'http://127.0.0.1:9',
    workerToken: 'worker-token',
    fetchImpl: async () => new Response(JSON.stringify({
      detail: { message: '页面未加载或未登录，请在抓虾内完成登录后重试。' },
    }), { status: 409, headers: { 'content-type': 'application/json', 'x-private': 'secret' } }),
  })
  const unsafeClient = new GatewayClient({
    baseUrl: 'http://127.0.0.1:9',
    workerToken: 'worker-token',
    fetchImpl: async () => new Response(JSON.stringify({
      error: 'ws://127.0.0.1:9222/private /Users/example/secret',
    }), { status: 500, headers: { 'content-type': 'application/json', 'x-private': 'secret' } }),
  })

  await assert.rejects(
    () => safeClient.callTool({ id: 'tool-safe', name: 'scripts_search', arguments: {} }),
    error => error?.message === '页面未加载或未登录，请在抓虾内完成登录后重试。'
      && error?.status === 409
      && !Object.prototype.hasOwnProperty.call(error, 'headers')
      && !Object.prototype.hasOwnProperty.call(error, 'body'),
  )
  await assert.rejects(
    () => unsafeClient.callTool({ id: 'tool-unsafe', name: 'scripts_search', arguments: {} }),
    error => error?.message === 'Gateway request failed: 500'
      && error?.status === 500
      && !/ws:|\/Users\//.test(String(error?.message || '')),
  )
})

test('gateway callTool uses an extended timeout while bootstrap keeps the short timeout', async () => {
  const requests = []
  const client = new GatewayClient({
    baseUrl: 'http://127.0.0.1:9',
    workerToken: 'secret-token',
    timeoutMs: 20,
    toolTimeoutMs: 80,
    fetchImpl: async (url, init) => {
      requests.push({ url, signal: init.signal })
      return new Promise((_resolve, reject) => {
        init.signal.addEventListener('abort', () => reject(new Error('fetch aborted')), { once: true })
      })
    },
  })

  const bootstrapStarted = client.bootstrap('slow-bootstrap')
  const bootstrapRejected = assert.rejects(bootstrapStarted, /timed out|aborted/i)
  await new Promise((resolve) => setTimeout(resolve, 35))
  await bootstrapRejected

  const toolStarted = client.callTool({ id: 'call-1', name: 'scripts_run', arguments: {} })
  const toolRejected = assert.rejects(toolStarted, /timed out|aborted/i)
  await new Promise((resolve) => setTimeout(resolve, 35))
  assert.equal(requests.length, 2)
  assert.equal(requests[1].signal.aborted, false)
  await toolRejected
})

test('gateway callTool overrides the undici response headers timeout for approval waits', async () => {
  let requestInit
  const client = new GatewayClient({
    baseUrl: 'http://127.0.0.1:9',
    workerToken: 'secret-token',
    fetchImpl: async (_url, init) => {
      requestInit = init
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    },
  })

  await client.callTool({ id: 'call-long-approval', name: 'scripts_run', arguments: {} })

  assert.ok(requestInit?.dispatcher, 'long Gateway requests must provide an undici dispatcher')
  const optionsSymbol = Object.getOwnPropertySymbols(requestInit.dispatcher)
    .find(symbol => symbol.description === 'options')
  assert.ok(optionsSymbol, 'undici dispatcher must expose its configured timeout options')
  assert.equal(requestInit.dispatcher[optionsSymbol].headersTimeout, 30 * 60 * 1000)
  assert.equal(requestInit.dispatcher[optionsSymbol].bodyTimeout, 30 * 60 * 1000)
})

test('gateway callTool external abort is prompt despite extended timeout', async () => {
  const controller = new AbortController()
  const client = new GatewayClient({
    baseUrl: 'http://127.0.0.1:9',
    workerToken: 'secret-token',
    timeoutMs: 20,
    toolTimeoutMs: 500,
    fetchImpl: async (_url, init) => new Promise((_resolve, reject) => {
      init.signal.addEventListener('abort', () => reject(new Error('fetch aborted')), { once: true })
    }),
  })

  const started = client.callTool({ id: 'call-2', name: 'scripts_run', arguments: {} }, { signal: controller.signal })
  const rejected = assert.rejects(started, /timed out|aborted/i)
  await new Promise((resolve) => setTimeout(resolve, 25))
  controller.abort()

  await rejected
})

test('tool names use strict ASCII grammar and reject namespace/confusable shapes', () => {
  for (const name of ['Scripts.Search', 'scripts/search', ' scripts_search', 'édit', 'ｂash', 'pi_coding_agent', 'read_file', '_hidden', 'a'.repeat(129)]) {
    assert.throws(() => validateBootstrap({
      provider: { id: 'faux', model: 'm' },
      credentials: [],
      tools: [{ name }],
    }), /tool name|forbidden tool/i)
  }
  assert.doesNotThrow(() => validateBootstrap({
    provider: { id: 'faux', model: 'm' },
    credentials: [],
    tools: [{ name: 'scripts_search' }],
  }))
})

test('dist bundle self-test emits hello without dynamic require errors', async () => {
  const build = spawn(process.execPath, ['scripts/build-agent-worker.mjs'], {
    cwd: new URL('../..', import.meta.url),
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  const [buildCode] = await once(build, 'exit')
  assert.equal(buildCode, 0)

  const worker = spawn(process.execPath, ['dist/agent-worker/index.cjs', '--self-test'], {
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
  assert.deepEqual(hello.tools, ['scripts_search'])
  assert.doesNotMatch(stdout + stderr, /dynamic require|Cannot find module/i)
})

test('dist bundle constructs OpenAI-compatible provider registry', async () => {
  const build = spawn(process.execPath, ['scripts/build-agent-worker.mjs'], {
    cwd: new URL('../..', import.meta.url),
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  const [buildCode] = await once(build, 'exit')
  assert.equal(buildCode, 0)

  const { createRequire } = await import('node:module')
  const require = createRequire(import.meta.url)
  const { configureProviders } = require(fileURLToPath(new URL('../../dist/agent-worker/index.cjs', import.meta.url)))

  const originalFetch = globalThis.fetch
  globalThis.fetch = async (url, init) => {
    assert.equal(String(url), 'https://api.1xm.ai/v1/chat/completions')
    assert.equal(init?.method, 'POST')
    const body = [
      `data: ${JSON.stringify({ id: 'cmpl-test', model: 'gpt-5.6-terra', choices: [{ delta: { content: 'OK' }, finish_reason: null }] })}`,
      '',
      `data: ${JSON.stringify({ id: 'cmpl-test', model: 'gpt-5.6-terra', choices: [{ delta: {}, finish_reason: 'stop' }] })}`,
      '',
      'data: [DONE]',
      '',
    ].join('\n')
    return new Response(body, { status: 200, headers: { 'content-type': 'text/event-stream' } })
  }

  try {
    const models = configureProviders([{
      id: '1xm',
      model: 'gpt-5.6-terra',
      baseUrl: 'https://api.1xm.ai/v1',
      credentialRef: 'cred-1',
      credential: { id: 'cred-1', apiKey: 'sk-test-bundle-provider', origin: 'https://api.1xm.ai' },
      networkRoute: { mode: 'direct', target_origin: 'https://api.1xm.ai', addresses: ['127.0.0.1'] },
    }])
    const model = models.getModel('1xm', 'gpt-5.6-terra')
    assert.equal(model?.id, 'gpt-5.6-terra')

    const events = []
    for await (const event of models.streamSimple(model, { messages: [{ role: 'user', content: 'hi' }] }, { tools: [] })) {
      events.push(event.type)
    }
    assert.deepEqual(events, ['start', 'text_start', 'text_delta', 'text_end', 'done'])
  } finally {
    globalThis.fetch = originalFetch
  }
})
