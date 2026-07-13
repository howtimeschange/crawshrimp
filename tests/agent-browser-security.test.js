const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')

const {
  assertBudgets,
  assertForbiddenToolSurface,
  assertPiDependencies,
  scanRendererBundle,
} = require('../app/scripts/agent-build-gates')

const repoRoot = path.resolve(__dirname, '..')
const appRoot = path.join(repoRoot, 'app')

test('production dependencies pin Pi and exclude coding-agent', () => {
  assert.doesNotThrow(() => assertPiDependencies(appRoot))
})

test('renderer bundle contains no CDP websocket or provider secret fields', () => {
  for (const forbidden of ['webSocketDebuggerUrl', 'agent-master.key', 'encrypted_blob']) {
    assert.equal(scanRendererBundle(appRoot, forbidden), false, `renderer bundle leaked ${forbidden}`)
  }
})

test('renderer bundle no longer carries raw current Chrome target identifiers', () => {
  for (const forbidden of ['current_tab_id', 'currentTabId']) {
    assert.equal(scanRendererBundle(appRoot, forbidden), false, `renderer bundle leaked ${forbidden}`)
  }
})

test('agent worker excludes generic coding-agent and shell/file tool imports', () => {
  assert.doesNotThrow(() => assertForbiddenToolSurface(appRoot))
})

test('browser workspace performance budgets remain fixed for release gate', () => {
  assert.doesNotThrow(() => assertBudgets(appRoot))
})
