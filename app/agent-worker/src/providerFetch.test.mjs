import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import { test } from 'node:test'

import { configureProviders } from './providerRegistry.mjs'
import { installProviderFetch, redactSecret } from './providerFetch.mjs'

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
    const restore = installProviderFetch({ mode: 'direct', target_origin: origin }, { onRequest: call => calls.push(call) })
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
      assert.equal(calls[0].init.dispatcher, undefined)
      assert.ok(events.some(event => event.type === 'text_delta'))
    } finally {
      restore()
    }
  })
})

test('installProviderFetch blocks cross-origin redirects before authorization can follow', async () => {
  await withHttpServer((req, res) => {
    res.writeHead(302, { location: 'https://evil.example.test/v1/chat/completions' })
    res.end()
  }, async (origin) => {
    const restore = installProviderFetch({ mode: 'direct', target_origin: origin })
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
  const restore = installProviderFetch({ mode: 'direct', target_origin: 'https://api.example.test' })
  try {
    await assert.rejects(
      () => fetch('https://other.example.test/v1/chat/completions'),
      /provider egress target origin mismatch/,
    )
  } finally {
    restore()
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
