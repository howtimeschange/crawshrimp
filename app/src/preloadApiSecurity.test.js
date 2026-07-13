'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')

const {
  normalizeLocalApiBase,
  buildLocalApiUrl,
} = require('./preloadApiSecurity')

const FALLBACK = 'http://127.0.0.1:18765'

test('normalizeLocalApiBase accepts only explicit-port loopback HTTP origins', () => {
  assert.equal(normalizeLocalApiBase('http://127.0.0.1:18765', FALLBACK), 'http://127.0.0.1:18765')
  assert.equal(normalizeLocalApiBase('http://localhost:18765', FALLBACK), 'http://localhost:18765')
  assert.equal(normalizeLocalApiBase('http://[::1]:18765', FALLBACK), 'http://[::1]:18765')
})

test('normalizeLocalApiBase rejects unsafe bases and returns the safe fallback', () => {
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
  assert.equal(normalizeLocalApiBase('', 'http://localhost:18765/'), 'http://localhost:18765')
  assert.equal(normalizeLocalApiBase('http://evil.test:18765', 'http://[::1]:18765/'), 'http://[::1]:18765')
})

test('buildLocalApiUrl joins safe bases with normal relative API paths and query strings', () => {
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
  const rejected = [
    'http://evil.test/agent/providers',
    'https://evil.test/agent/providers',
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
