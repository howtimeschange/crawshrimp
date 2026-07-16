import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

test('AgentThread imports AgentPermissionCard exactly once', () => {
  const source = readFileSync(new URL('./AgentThread.vue', import.meta.url), 'utf8')
  const matches = source.match(/import AgentPermissionCard from/g) || []

  assert.equal(matches.length, 1)
})

