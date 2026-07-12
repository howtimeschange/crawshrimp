'use strict'

const assert = require('node:assert/strict')
const { EventEmitter, once } = require('node:events')
const { PassThrough } = require('node:stream')
const { test } = require('node:test')

const { AGENT_WORKER_PROTOCOL_VERSION, createAgentWorkerSupervisor } = require('./agentWorkerSupervisor')

const delay = (ms) => new Promise(resolve => setTimeout(resolve, ms))

class FakeWorker extends EventEmitter {
  constructor() {
    super()
    this.stdin = new PassThrough()
    this.stdout = new PassThrough()
    this.stderr = new PassThrough()
    this.killed = false
    this.sent = []
    this.stdin.on('data', chunk => {
      for (const line of String(chunk).trim().split('\n').filter(Boolean)) {
        this.sent.push(JSON.parse(line))
      }
    })
  }

  sendMessage(message) {
    this.stdout.write(`${JSON.stringify(message)}\n`)
  }

  failWriteOnce() {
    this.stdin.write = () => {
      const error = new Error('broken pipe')
      error.code = 'EPIPE'
      throw error
    }
  }

  kill() {
    this.killed = true
    this.emit('exit', null, 'SIGTERM')
  }
}

function fakeOptions(overrides = {}) {
  const workers = []
  const gatewayCalls = []
  const options = {
    restartMax: 3,
    restartBackoffMs: 1,
    spawnWorker: () => {
      const worker = new FakeWorker()
      workers.push(worker)
      return worker
    },
    postGateway: async (path, body) => {
      gatewayCalls.push({ path, body })
      return { ok: true }
    },
    ...overrides,
  }
  return { options, workers, gatewayCalls }
}

test('worker crash interrupts running turn and restarts at most three times', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const interrupted = once(supervisor, 'interrupted')

  const start = supervisor.startTurn('turn-1')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start
  fake.workers[0].emit('exit', 23, null)

  const [event] = await interrupted
  assert.equal(event.turnId, 'turn-1')
  assert.equal(supervisor.diagnostics().restartCount, 1)
  assert.deepEqual(fake.gatewayCalls.at(-1), {
    path: '/agent/turns/turn-1/interrupted',
    body: { reason: 'worker_exit_23' },
  })

  fake.workers.at(-1).emit('exit', 23, null)
  await delay(5)
  fake.workers.at(-1).emit('exit', 23, null)
  await delay(5)
  fake.workers.at(-1).emit('exit', 23, null)
  await delay(5)

  assert.equal(supervisor.diagnostics().restartCount, 3)
  assert.equal(fake.workers.length, 4)
})

test('protocol mismatch kills worker and rejects start without leaking stderr', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-bad')

  fake.workers[0].stderr.write('secret-key-should-stay-out')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: 999, apiKey: 'secret' })

  await assert.rejects(start, /protocol mismatch/)
  assert.equal(fake.workers[0].killed, true)
  assert.match(JSON.stringify(supervisor.diagnostics()), /protocol mismatch/)
  assert.doesNotMatch(JSON.stringify(supervisor.diagnostics()), /secret/)
})

test('abort sends worker abort and gateway cancel exactly once', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-abort')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  await Promise.all([
    supervisor.abortTurn('turn-abort'),
    supervisor.abortTurn('turn-abort'),
  ])

  assert.equal(fake.workers[0].sent.filter(item => item.type === 'abort_turn').length, 1)
  assert.equal(fake.gatewayCalls.filter(item => item.path === '/agent/turns/turn-abort/cancel').length, 1)
})

test('worker settled message writes exactly one gateway terminal state', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const completed = once(supervisor, 'completed')
  const start = supervisor.startTurn('turn-done')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].sendMessage({ type: 'turn_settled', turnId: 'turn-done', status: 'completed', toolRounds: 1 })
  const [event] = await completed
  await delay(1)

  assert.equal(event.turnId, 'turn-done')
  assert.deepEqual(fake.gatewayCalls.at(-1), {
    path: '/agent/turns/turn-done/settle',
    body: { status: 'completed', checkpoint: { toolRounds: 1 } },
  })
  fake.workers[0].sendMessage({ type: 'turn_settled', turnId: 'turn-done', status: 'completed', toolRounds: 1 })
  await delay(1)
  assert.equal(fake.gatewayCalls.filter(item => item.path === '/agent/turns/turn-done/settle').length, 1)
})

test('drain interrupts active turns exactly once before killing worker', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-drain')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  const drained = await supervisor.drain()
  fake.workers[0].sendMessage({ type: 'turn_settled', turnId: 'turn-drain', status: 'completed' })
  await delay(1)

  assert.deepEqual(drained, { ok: true, interrupted: 1 })
  assert.equal(fake.workers[0].killed, true)
  assert.deepEqual(fake.gatewayCalls, [{
    path: '/agent/turns/turn-drain/interrupted',
    body: { reason: 'worker_drained' },
  }])
  assert.deepEqual(supervisor.diagnostics().activeTurnIds, [])
})

test('drain fails closed when gateway interruption cannot be persisted', async () => {
  const fake = fakeOptions({
    postGateway: async () => {
      throw new Error('gateway unavailable secret-token-should-redact')
    },
  })
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-drain-fail')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  const drained = await supervisor.drain()

  assert.equal(drained.ok, false)
  assert.equal(fake.workers[0].killed, false)
  assert.deepEqual(supervisor.diagnostics().activeTurnIds, ['turn-drain-fail'])
  assert.match(supervisor.diagnostics().lastError, /gateway unavailable/)
  assert.doesNotMatch(JSON.stringify(supervisor.diagnostics()), /secret-token-should-redact/)
})

test('broken pipe interrupts active turn through the gateway', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-pipe')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start
  fake.workers[0].failWriteOnce()

  await supervisor.sendToWorker({ type: 'tool_result', turnId: 'turn-pipe', toolCallId: 'tool-done' })

  assert.equal(fake.gatewayCalls.at(-1).path, '/agent/turns/turn-pipe/interrupted')
})
