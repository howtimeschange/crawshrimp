import assert from 'node:assert/strict'
import dns from 'node:dns'
import { createServer } from 'node:http'
import { test } from 'node:test'

import { configureProviders } from './providerRegistry.mjs'
import { GatewayClient } from './gatewayClient.mjs'
import { installProviderFetch, redactSecret, withProviderFetch } from './providerFetch.mjs'

function listen(server) {
  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => resolve(server.address().port))
  })
}

async function withHttpServer(handler, run) {
  const server = createServer(handler)
  const port = await listen(server)
  try {
    return await run(`http://127.0.0.1:${port}`)
  } finally {
    await new Promise(resolve => server.close(resolve))
  }
}

async function collect(stream) {
  const events = []
  for await (const event of stream) events.push(event)
  return events
}

test('installProviderFetch allows direct requests only to validated target origin', async () => {
  await withHttpServer((req, res) => {
    assert.equal(req.url, '/v1/chat/completions')
    res.writeHead(200, { 'content-type': 'text/event-stream' })
    res.end('data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n')
  }, async (origin) => {
    const calls = []
    const restore = installProviderFetch({ mode: 'direct', target_origin: origin, addresses: ['127.0.0.1'] }, { onRequest: call => calls.push(call) })
    try {
      const models = configureProviders([{
        id: 'faux-openai',
        name: 'Faux OpenAI',
        model: 'faux-model',
        baseUrl: `${origin}/v1`,
        apiProtocol: 'openai-completions',
        credentialRef: 'cred-faux',
        credential: { id: 'cred-faux', provider_id: 'faux-openai', origin, apiKey: 'sk-fake-provider-key' },
      }])
      const model = models.getModel('faux-openai', 'faux-model')
      const events = await collect(models.streamSimple(model, {
        messages: [{ role: 'user', content: 'hello', timestamp: Date.now() }],
      }))
      assert.equal(calls.length, 1)
      assert.equal(calls[0].url.origin, origin)
      assert.equal(calls[0].init.redirect, 'manual')
      assert.equal(calls[0].init.dispatcher?.constructor?.name, 'Agent')
      assert.ok(events.some(event => event.type === 'text_delta'))
    } finally {
      restore()
    }
  })
})

test('installProviderFetch direct mode pins lookup to bootstrap addresses and preserves target host', async () => {
  let expectedHost = ''
  await withHttpServer((req, res) => {
    assert.equal(req.headers.host, expectedHost)
    res.writeHead(200, { 'content-type': 'application/json' })
    res.end('{"ok":true}')
  }, async (localOrigin) => {
    const port = new URL(localOrigin).port
    const targetOrigin = `http://api.example.test:${port}`
    expectedHost = `api.example.test:${port}`
    const originalLookup = dns.lookup
    let systemDnsUsed = false
    dns.lookup = function lookupSpy(host, ...args) {
      if (host === 'api.example.test') {
        systemDnsUsed = true
        const callback = args.at(-1)
        callback(new Error('system DNS must not resolve provider target'))
        return
      }
      return originalLookup.call(this, host, ...args)
    }
    const restore = installProviderFetch({ mode: 'direct', target_origin: targetOrigin, addresses: ['127.0.0.1'] })
    try {
      const response = await fetch(`${targetOrigin}/v1/models`)
      assert.equal(response.status, 200)
      assert.deepEqual(await response.json(), { ok: true })
      assert.equal(systemDnsUsed, false)
    } finally {
      restore()
      dns.lookup = originalLookup
    }
  })
})

test('installProviderFetch direct mode fails closed without validated addresses', () => {
  assert.throws(
    () => installProviderFetch({ mode: 'direct', target_origin: 'https://api.example.test' }),
    /validated provider addresses are required/,
  )
})

test('installProviderFetch blocks cross-origin redirects before authorization can follow', async () => {
  await withHttpServer((req, res) => {
    res.writeHead(302, { location: 'https://evil.example.test/v1/chat/completions' })
    res.end()
  }, async (origin) => {
    const restore = installProviderFetch({ mode: 'direct', target_origin: origin, addresses: ['127.0.0.1'] })
    try {
      await assert.rejects(
        () => fetch(`${origin}/v1/chat/completions`, { headers: { authorization: 'Bearer sk-fake-provider-key' } }),
        /cross-origin provider redirect blocked/,
      )
    } finally {
      restore()
    }
  })
})

test('installProviderFetch uses validated loopback proxy dispatcher in proxy mode', async () => {
  const dispatchers = []
  const restore = installProviderFetch({
    mode: 'proxy',
    target_origin: 'https://provider.example.test',
    proxy_url: 'http://127.0.0.1:29758',
    proxy_origin: 'http://127.0.0.1:29758',
  }, {
    fetch: async (input, init = {}) => {
      dispatchers.push(init.dispatcher)
      return new Response('ok')
    },
  })
  try {
    const response = await fetch('https://provider.example.test/v1/models')
    assert.equal(await response.text(), 'ok')
    assert.equal(dispatchers.length, 1)
    assert.equal(dispatchers[0]?.constructor?.name, 'ProxyAgent')
  } finally {
    restore()
  }
})

test('installProviderFetch rejects provider request origins outside bootstrap target', async () => {
  const restore = installProviderFetch({ mode: 'direct', target_origin: 'https://api.example.test', addresses: ['93.184.216.34'] })
  try {
    await assert.rejects(
      () => fetch('https://other.example.test/v1/chat/completions'),
      /provider egress target origin mismatch/,
    )
  } finally {
    restore()
  }
})

test('installProviderFetch rejects non-provider loopback origins instead of broad bypass', async () => {
  const restore = installProviderFetch({ mode: 'direct', target_origin: 'https://api.example.test', addresses: ['93.184.216.34'] })
  try {
    await assert.rejects(() => fetch('http://127.0.0.1:18765/agent-worker/tools/call'), /provider egress target origin mismatch/)
    await assert.rejects(() => fetch('http://127.0.0.1:18766/agent-worker/tools/call'), /provider egress target origin mismatch/)
    await assert.rejects(() => fetch('http://localhost:18765/agent-worker/tools/call'), /provider egress target origin mismatch/)
    await assert.rejects(() => fetch('http://[::1]:18765/agent-worker/tools/call'), /provider egress target origin mismatch/)
  } finally {
    restore()
  }
})

test('withProviderFetch keeps overlapping async provider routes isolated and restores global fetch', async () => {
  const originalFetch = globalThis.fetch
  const release = new Map()
  const calls = []
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(input)
    calls.push({ origin: url.origin, dispatcher: init.dispatcher?.constructor?.name })
    await new Promise(resolve => release.set(url.origin, resolve))
    return new Response(JSON.stringify({ origin: url.origin }), { headers: { 'content-type': 'application/json' } })
  }
  const fetchBeforeContexts = globalThis.fetch

  const firstOrigin = 'https://first-provider.example.test'
  const secondOrigin = 'https://second-provider.example.test'
  const first = withProviderFetch({
    mode: 'direct',
    target_origin: firstOrigin,
    addresses: ['93.184.216.34'],
  }, async () => {
    await assert.rejects(() => fetch(`${secondOrigin}/v1/models`), /provider egress target origin mismatch/)
    const response = await fetch(`${firstOrigin}/v1/models`)
    return response.json()
  })
  const second = withProviderFetch({
    mode: 'direct',
    target_origin: secondOrigin,
    addresses: ['93.184.216.35'],
  }, async () => {
    await assert.rejects(() => fetch(`${firstOrigin}/v1/models`), /provider egress target origin mismatch/)
    const response = await fetch(`${secondOrigin}/v1/models`)
    return response.json()
  })

  try {
    while (release.size < 2) await new Promise(resolve => setImmediate(resolve))
    release.get(secondOrigin)()
    assert.deepEqual(await second, { origin: secondOrigin })
    assert.notEqual(globalThis.fetch, fetchBeforeContexts)
    release.get(firstOrigin)()
    assert.deepEqual(await first, { origin: firstOrigin })
    assert.equal(globalThis.fetch, fetchBeforeContexts)
    assert.deepEqual(calls.map(call => call.origin).sort(), [firstOrigin, secondOrigin])
    assert.deepEqual(calls.map(call => call.dispatcher), ['Agent', 'Agent'])
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('GatewayClient constructed during provider context keeps gateway fetch unrouted across overlaps', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(input)
    calls.push({ origin: url.origin, path: url.pathname, dispatcher: init.dispatcher?.constructor?.name })
    if (url.origin === 'http://127.0.0.1:18765') {
      return new Response('{"ok":true}', { status: 200, headers: { 'content-type': 'application/json' } })
    }
    return new Response(JSON.stringify({ origin: url.origin }), { headers: { 'content-type': 'application/json' } })
  }
  const fetchBeforeContexts = globalThis.fetch

  const firstOrigin = 'https://first-provider.example.test'
  const secondOrigin = 'https://second-provider.example.test'
  try {
    await withProviderFetch({
      mode: 'direct',
      target_origin: firstOrigin,
      addresses: ['93.184.216.34'],
    }, async () => {
      const gateway = new GatewayClient({ baseUrl: 'http://127.0.0.1:18765', workerToken: 'worker-fake-token' })
      await withProviderFetch({
        mode: 'direct',
        target_origin: secondOrigin,
        addresses: ['93.184.216.35'],
      }, async () => {
        assert.deepEqual(await gateway.emit({ type: 'message_delta', turnId: 'turn-provider' }), { ok: true })
        assert.deepEqual(await gateway.callTool({ id: 'tool-1', name: 'scripts_search', arguments: {} }), { ok: true })
        await assert.rejects(() => fetch('http://127.0.0.1:18765/agent-worker/events'), /provider egress target origin mismatch/)
        const providerResponse = await fetch(`${secondOrigin}/v1/models`)
        assert.deepEqual(await providerResponse.json(), { origin: secondOrigin })
      })
    })

    assert.equal(globalThis.fetch, fetchBeforeContexts)
    assert.deepEqual(calls.map(call => `${call.origin}${call.path}`), [
      'http://127.0.0.1:18765/agent/worker/turns/turn-provider/events',
      'http://127.0.0.1:18765/agent-worker/tools/call',
      `${secondOrigin}/v1/models`,
    ])
    assert.equal(calls[2].dispatcher, 'Agent')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('GatewayClient keeps its captured fetch while provider wrapper rejects loopback globals', async () => {
  const originalFetch = globalThis.fetch
  const gatewayCalls = []
  globalThis.fetch = async (input, init = {}) => {
    gatewayCalls.push({ input: String(input), init })
    return new Response('{"ok":true}', { status: 200, headers: { 'content-type': 'application/json' } })
  }
  const gateway = new GatewayClient({ baseUrl: 'http://127.0.0.1:18765', workerToken: 'worker-fake-token' })
  const restore = installProviderFetch({ mode: 'direct', target_origin: 'https://api.example.test', addresses: ['93.184.216.34'] })
  try {
    assert.deepEqual(await gateway.callTool({ id: 'tool-1', name: 'scripts_search', arguments: {} }), { ok: true })
    assert.equal(gatewayCalls[0].input, 'http://127.0.0.1:18765/agent-worker/tools/call')
    await assert.rejects(() => fetch('http://127.0.0.1:18765/agent-worker/tools/call'), /provider egress target origin mismatch/)
  } finally {
    restore()
    globalThis.fetch = originalFetch
  }
})

test('redactSecret scrubs structured api keys, bearer tokens, short sk markers, and known credentials', () => {
  const source = {
    message: 'failed with Bearer bearer-secret and api_key=short-secret',
    nested: { apiKey: 'sk-short', other: 'known-selected-secret' },
  }
  const redacted = redactSecret(source, ['known-selected-secret'])
  const serialized = JSON.stringify(redacted)
  assert.doesNotMatch(serialized, /bearer-secret|short-secret|sk-short|known-selected-secret/)
  assert.match(serialized, /\[redacted\]/)
})
