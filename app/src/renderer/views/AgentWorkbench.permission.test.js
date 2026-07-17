import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

test('AgentWorkbench wires permission decisions from inline card to preload API', () => {
  const source = readFileSync(new URL('./AgentWorkbench.vue', import.meta.url), 'utf8')

  assert.match(source, /@decide-permission="decidePermission"/)
  assert.match(source, /async function decidePermission/)
  assert.match(source, /window\.cs\.agent\.decidePermission/)
})

test('AgentWorkbench terminal replay fetches before clearing cached projection', () => {
  const source = readFileSync(new URL('./AgentWorkbench.vue', import.meta.url), 'utf8')

  assert.match(source, /async function replayTerminalTurn/)
  const replayFunction = source.slice(source.indexOf('async function replayTerminalTurn'), source.indexOf('function createSession'))
  assert.match(replayFunction, /await fetchTerminalReplayEvents\(replayTarget\)/)
  assert.match(replayFunction, /clearTurnProjection/)
  assert.ok(
    replayFunction.indexOf('await fetchTerminalReplayEvents(replayTarget)') < replayFunction.indexOf('clearTurnProjection'),
    'replay must fetch successfully before clearing cached projection',
  )
})

test('AgentWorkbench ignores stale active polling commits after terminal replay starts', () => {
  const source = readFileSync(new URL('./AgentWorkbench.vue', import.meta.url), 'utf8')

  assert.match(source, /let replayEpoch = 0/)
  assert.match(source, /startedReplayEpoch/)
  assert.match(source, /stale active poll/i)
})
