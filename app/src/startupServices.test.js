const test = require('node:test')
const assert = require('node:assert/strict')

const { startDesktopServices } = require('./startupServices')

test('startDesktopServices starts embedded runtime before backend and registers it only after backend readiness', async () => {
  const events = []

  const result = await startDesktopServices({
    startBrowserRuntime: async () => {
      events.push('embedded:start')
      return { ok: true, runtime_kind: 'embedded_electron' }
    },
    startBackend: async () => {
      events.push('backend:start')
    },
    registerBrowserRuntime: async () => {
      events.push('embedded:register')
      return { ok: true }
    },
    log: message => events.push(message),
  })

  assert.deepEqual(events, ['embedded:start', 'backend:start', 'embedded:register'])
  assert.equal(result.api.ok, true)
  assert.equal(result.browser.ok, true)
  assert.equal(result.browser.registered, true)
})

test('startDesktopServices never builds backend before the embedded bridge attempt finishes', async () => {
  const events = []
  const result = await startDesktopServices({
    startBrowserRuntime: async () => {
      events.push('embedded:start')
      throw new Error('bridge failed')
    },
    startBackend: async () => {
      events.push('backend:start')
    },
    registerBrowserRuntime: async () => {
      events.push('embedded:register')
    },
    log: message => events.push(message),
  })

  assert.equal(events[0], 'embedded:start')
  assert.equal(events.includes('backend:start'), true)
  assert.equal(events.includes('embedded:register'), false)
  assert.equal(result.browser.ok, false)
  assert.equal(result.api.ok, true)
})
