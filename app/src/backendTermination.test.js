'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')

const { terminateStaleBackend } = require('./backendTermination')

test('terminateStaleBackend escalates only after a stale backend ignores SIGTERM', async () => {
  const signals = []
  const logs = []
  const waits = []

  const stopped = await terminateStaleBackend({
    pid: 41001,
    terminate: (_pid, signal) => {
      signals.push(signal)
      return true
    },
    waitForExit: async (_pid, timeoutMs) => {
      waits.push(timeoutMs)
      return waits.length === 2
    },
    log: message => logs.push(message),
  })

  assert.equal(stopped, true)
  assert.deepEqual(signals, ['SIGTERM', 'SIGKILL'])
  assert.equal(waits.length, 2)
  assert.match(logs.join('\n'), /SIGKILL/)
})

test('terminateStaleBackend does not force-kill a backend that exits after SIGTERM', async () => {
  const signals = []

  const stopped = await terminateStaleBackend({
    pid: 41002,
    terminate: (_pid, signal) => {
      signals.push(signal)
      return true
    },
    waitForExit: async () => true,
  })

  assert.equal(stopped, true)
  assert.deepEqual(signals, ['SIGTERM'])
})
