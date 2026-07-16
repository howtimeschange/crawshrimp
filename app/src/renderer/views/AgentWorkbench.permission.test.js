import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

test('AgentWorkbench wires permission decisions from inline card to preload API', () => {
  const source = readFileSync(new URL('./AgentWorkbench.vue', import.meta.url), 'utf8')

  assert.match(source, /@decide-permission="decidePermission"/)
  assert.match(source, /async function decidePermission/)
  assert.match(source, /window\.cs\.agent\.decidePermission/)
})

