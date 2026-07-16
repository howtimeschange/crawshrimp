'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')

const FALLBACK = 'http://127.0.0.1:18765'

test('preload stays self-contained for the Electron renderer sandbox', () => {
  const source = fs.readFileSync(path.join(__dirname, 'preload.js'), 'utf8')
  assert.doesNotMatch(source, /require\(['"]\.\//)
})

test('normalizeLocalApiBase accepts only explicit-port loopback HTTP origins', () => {
  const { normalizeLocalApiBase } = preloadSecurityHooks()

  assert.equal(normalizeLocalApiBase('http://127.0.0.1:18765', FALLBACK), 'http://127.0.0.1:18765')
  assert.equal(normalizeLocalApiBase('http://localhost:18765', FALLBACK), 'http://localhost:18765')
  assert.equal(normalizeLocalApiBase('http://[::1]:18765', FALLBACK), 'http://[::1]:18765')
})

test('normalizeLocalApiBase accepts explicit default port while rejecting an omitted port', () => {
  const { normalizeLocalApiBase } = preloadSecurityHooks()

  assert.equal(normalizeLocalApiBase('http://127.0.0.1:80', FALLBACK), 'http://127.0.0.1')
  assert.equal(normalizeLocalApiBase('http://localhost:80', FALLBACK), 'http://localhost')
  assert.equal(normalizeLocalApiBase('http://[::1]:80', FALLBACK), 'http://[::1]')
  assert.equal(normalizeLocalApiBase('http://127.0.0.1', FALLBACK), FALLBACK)
})

test('normalizeLocalApiBase rejects unsafe bases and returns the safe fallback', () => {
  const { normalizeLocalApiBase } = preloadSecurityHooks()

  const rejected = [
    'https://127.0.0.1:18765',
    'http://example.test:18765',
    'http://user:pass@127.0.0.1:18765',
    'http://127.0.0.1',
    'http://127.0.0.1:18765/api',
    'http://127.0.0.1:18765?x=1',
    'http://127.0.0.1:18765#hash',
    'http://0.0.0.0:18765',
    'http://localhost.evil.test:18765',
    'not a url',
  ]

  for (const value of rejected) {
    assert.equal(normalizeLocalApiBase(value, FALLBACK), FALLBACK, value)
  }
})

test('normalizeLocalApiBase normalizes an already safe fallback', () => {
  const { normalizeLocalApiBase } = preloadSecurityHooks()

  assert.equal(normalizeLocalApiBase('', 'http://localhost:18765/'), 'http://localhost:18765')
  assert.equal(normalizeLocalApiBase('http://evil.test:18765', 'http://[::1]:18765/'), 'http://[::1]:18765')
})

test('buildLocalApiUrl joins safe bases with normal relative API paths and query strings', () => {
  const { buildLocalApiUrl } = preloadSecurityHooks()

  assert.equal(
    buildLocalApiUrl('http://127.0.0.1:18765', '/agent/providers?active=1'),
    'http://127.0.0.1:18765/agent/providers?active=1',
  )
  assert.equal(
    buildLocalApiUrl('http://localhost:18765', 'settings'),
    'http://localhost:18765/settings',
  )
})

test('buildLocalApiUrl rejects absolute, scheme-relative, and backslash request paths', () => {
  const { buildLocalApiUrl } = preloadSecurityHooks()

  const rejected = [
    'http://evil.test/agent/providers',
    'https://evil.test/agent/providers',
    'ftp://evil.test/agent/providers',
    'data:text/plain,secret',
    'mailto:ops@example.test',
    '//evil.test/agent/providers',
    '\\\\evil.test\\agent',
    '/agent\\providers',
  ]

  for (const requestPath of rejected) {
    assert.throws(
      () => buildLocalApiUrl(FALLBACK, requestPath),
      /local API request path/i,
      requestPath,
    )
  }
})

function createLocalStorage(initial = {}) {
  const values = new Map(Object.entries(initial))
  const writes = []
  const removals = []
  return {
    values,
    writes,
    removals,
    api: {
      getItem: key => values.get(key) || '',
      setItem: (key, value) => {
        writes.push([key, String(value)])
        values.set(key, String(value))
      },
      removeItem: key => {
        removals.push(key)
        values.delete(key)
      },
    },
  }
}

function loadPreloadHarness(options = {}) {
  const source = fs.readFileSync(path.join(__dirname, 'preload.js'), 'utf8')
  const exposed = { value: null }
  const invokes = []
  const fetches = []
  const storage = createLocalStorage(options.storage)
  const ipcResponses = options.ipcResponses || {}

  const sandbox = {
    require: specifier => {
      if (specifier === 'electron') {
        return {
          contextBridge: {
            exposeInMainWorld: (_key, value) => {
              exposed.value = value
            },
          },
          ipcRenderer: {
            invoke: async (channel, ...args) => {
              invokes.push({ channel, args })
              if (Object.prototype.hasOwnProperty.call(ipcResponses, channel)) {
                const response = ipcResponses[channel]
                return typeof response === 'function' ? response(...args) : response
              }
              throw new Error(`Error invoking remote method '${channel}': Error: No handler registered for '${channel}'`)
            },
            on: () => {},
            removeListener: () => {},
            removeAllListeners: () => {},
          },
        }
      }
      throw new Error(`unexpected require: ${specifier}`)
    },
    window: {
      location: { search: options.search || '' },
      localStorage: storage.api,
    },
    process: { env: options.env || {} },
    URL,
    URLSearchParams,
    fetch: async (url, requestOptions) => {
      fetches.push({ url, options: requestOptions })
      return {
        ok: true,
        headers: { get: () => 'application/json' },
        json: async () => ({ ok: true }),
        text: async () => '{"ok":true}',
      }
    },
    module: { exports: {} },
    exports: {},
  }

  vm.runInNewContext(source, sandbox, { filename: 'app/src/preload.js' })
  assert.ok(exposed.value)
  return { cs: exposed.value, moduleExports: sandbox.module.exports, storage, invokes, fetches }
}

function preloadSecurityHooks() {
  const harness = loadPreloadHarness({
    env: { CRAWSHRIMP_PRELOAD_TEST: '1' },
  })
  return harness.moduleExports.__test
}

test('preload does not expose internal test hooks in production evaluation', () => {
  const harness = loadPreloadHarness()

  assert.equal(harness.moduleExports.__test, undefined)
})

test('preload exposes internal test hooks only with explicit preload test flag', () => {
  const harness = loadPreloadHarness({
    env: { CRAWSHRIMP_PRELOAD_TEST: '1' },
  })

  assert.equal(typeof harness.moduleExports.__test?.apiBase, 'function')
  assert.equal(typeof harness.moduleExports.__test?.rememberApiConnectionFromStatus, 'function')
  assert.equal(typeof harness.moduleExports.__test?.apiCall, 'function')
})

test('preload ignores unsafe query API bases without storing them', () => {
  const harness = loadPreloadHarness({
    search: '?api_base=http%3A%2F%2Fevil.test%3A18765',
  })

  assert.equal(harness.cs.getApiBase(), FALLBACK)
  assert.equal(harness.storage.values.has('crawshrimp.apiBase'), false)
  assert.deepEqual(harness.storage.writes, [])
})

test('preload removes unsafe stored API bases immediately', () => {
  const harness = loadPreloadHarness({
    storage: { 'crawshrimp.apiBase': 'http://evil.test:18765' },
  })

  assert.equal(harness.cs.getApiBase(), FALLBACK)
  assert.equal(harness.storage.values.has('crawshrimp.apiBase'), false)
  assert.deepEqual(harness.storage.removals, ['crawshrimp.apiBase'])
})

test('preload stores normalized safe query and status bases with query precedence', async () => {
  const queryHarness = loadPreloadHarness({
    search: '?api_base=http%3A%2F%2Flocalhost%3A18765%2F',
    storage: { 'crawshrimp.apiBase': 'http://127.0.0.1:18765' },
  })

  assert.equal(queryHarness.cs.getApiBase(), 'http://localhost:18765')
  assert.equal(queryHarness.storage.values.get('crawshrimp.apiBase'), 'http://localhost:18765')

  const statusHarness = loadPreloadHarness({
    ipcResponses: {
      'get-status': { apiBase: 'http://[::1]:18765/' },
      'get-api-token': '',
    },
  })

  await statusHarness.cs.getStatus()
  assert.equal(statusHarness.storage.values.get('crawshrimp.apiBase'), 'http://[::1]:18765')
})

test('preload rejects unsafe request paths before token lookup, body serialization, or fetch', async () => {
  const harness = loadPreloadHarness({
    env: { CRAWSHRIMP_PRELOAD_TEST: '1' },
  })
  let serialized = false

  await assert.rejects(
    () => harness.moduleExports.__test.apiCall('POST', 'ftp://evil.test/agent/providers', {
      api_key: {
        toJSON: () => {
          serialized = true
          return 'should-not-serialize'
        },
      },
    }),
    /local API request path/i,
  )

  assert.equal(serialized, false)
  assert.equal(harness.invokes.some(invoke => invoke.channel === 'get-api-token'), false)
  assert.equal(harness.fetches.length, 0)
})

test('preload exposes only binding, bounds, and visibility for the native embedded browser surface', async () => {
  const harness = loadPreloadHarness({
    ipcResponses: {
      'browser:set-embedded-view': { ok: true, browser_binding_id: 'bb-public', visible: true },
    },
  })

  await harness.cs.setEmbeddedBrowserView('bb-public', { x: 400, y: 80, width: 600, height: 620 }, true)

  assert.deepEqual(harness.invokes, [{
    channel: 'browser:set-embedded-view',
    args: ['bb-public', { x: 400, y: 80, width: 600, height: 620 }, true],
  }])
  const serialized = JSON.stringify(harness.cs)
  assert.doesNotMatch(serialized, /target_id|webSocketDebuggerUrl|cdp_base_url|browser_ws_url|profile|token/i)
})
