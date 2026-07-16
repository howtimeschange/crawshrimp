'use strict'

const assert = require('node:assert/strict')
const { EventEmitter, once } = require('node:events')
const { PassThrough } = require('node:stream')
const { test } = require('node:test')

const {
  AGENT_WORKER_PROTOCOL_VERSION,
  DEFAULT_RESTART_BACKOFF_MS,
  createAgentWorkerSupervisor,
} = require('./agentWorkerSupervisor')

const delay = (ms) => new Promise(resolve => setTimeout(resolve, ms))
function createDeferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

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

  backpressureWriteOnce() {
    let used = false
    const originalWrite = this.stdin.write.bind(this.stdin)
    this.stdin.write = (chunk, callback) => {
      originalWrite(chunk)
      if (!used) {
        used = true
        setTimeout(() => {
          if (callback) callback()
          this.stdin.emit('drain')
        }, 10)
        return false
      }
      if (callback) callback()
      return true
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

test('worker restart defaults use the bounded 1s 4s 16s ladder', () => {
  assert.deepEqual(DEFAULT_RESTART_BACKOFF_MS, [1000, 4000, 16000])
  assert.equal(Object.isFrozen(DEFAULT_RESTART_BACKOFF_MS), true)
})

test('duplicate error and exit signals schedule only one replacement', async () => {
  const fake = fakeOptions({ restartBackoffMs: [20, 40, 80] })
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-duplicate-crash')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].emit('error', new Error('transport failed'))
  fake.workers[0].emit('exit', 23, null)
  await delay(5)

  assert.equal(supervisor.diagnostics().restartCount, 1)
  assert.equal(supervisor.diagnostics().restartScheduled, true)
  assert.equal(fake.workers.length, 1)
  assert.equal(fake.gatewayCalls.filter(call => call.path === '/agent/turns/turn-duplicate-crash/interrupted').length, 1)

  await delay(25)
  assert.equal(fake.workers.length, 2)
  assert.equal(supervisor.diagnostics().restartScheduled, false)
  await supervisor.stop()
})

test('stop cancels a pending restart before a replacement spawns', async () => {
  const fake = fakeOptions({ restartBackoffMs: [25, 50, 100] })
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-stop-pending-restart')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].emit('exit', 23, null)
  await delay(5)
  assert.equal(supervisor.diagnostics().restartScheduled, true)

  await supervisor.stop()
  await delay(30)

  assert.equal(fake.workers.length, 1)
  assert.equal(supervisor.diagnostics().restartScheduled, false)
})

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

test('worker crash waits for gateway interruption cleanup before restart', async () => {
  let releaseCleanup
  const cleanupStarted = createDeferred()
  const cleanupReleased = new Promise(resolve => { releaseCleanup = resolve })
  const fake = fakeOptions({
    postGateway: async (path, body) => {
      fake.gatewayCalls.push({ path, body })
      cleanupStarted.resolve()
      await cleanupReleased
      return { ok: true }
    },
  })
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const interrupted = once(supervisor, 'interrupted')
  const start = supervisor.startTurn('turn-crash-await')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].emit('exit', 23, null)
  await cleanupStarted.promise
  await delay(5)

  assert.equal(supervisor.diagnostics().restartCount, 0)
  releaseCleanup()
  const [event] = await interrupted
  await delay(5)

  assert.equal(event.turnId, 'turn-crash-await')
  assert.equal(supervisor.diagnostics().restartCount, 1)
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

test('pre-hello worker settlement rejects start and allows the next turn to replace worker', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const failed = once(supervisor, 'failed')
  const start = supervisor.startTurn('turn-prehello-fail')

  fake.workers[0].sendMessage({
    type: 'turn_settled',
    turnId: 'turn-prehello-fail',
    status: 'error',
    error: 'bf is not a constructor',
  })

  await failed
  await assert.rejects(start, /failed before ready/)
  assert.equal(fake.gatewayCalls.filter(item => item.path === '/agent/turns/turn-prehello-fail/settle').length, 1)
  assert.deepEqual(supervisor.diagnostics().activeTurnIds, [])

  const second = supervisor.startTurn('turn-after-prehello-fail')
  assert.equal(fake.workers[0].killed, true)
  assert.equal(fake.workers.length, 2)
  fake.workers[1].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await assert.doesNotReject(second)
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

test('worker settled diagnostics redact structured keys, bearer tokens, and known short secrets', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const failed = once(supervisor, 'failed')
  const start = supervisor.startTurn('turn-redact')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].sendMessage({
    type: 'turn_settled',
    turnId: 'turn-redact',
    status: 'error',
    error: 'upstream failed {"apiKey":"sk-short","api_key":"short-secret"} Authorization: Bearer bearer-secret known-selected-secret',
    knownSecrets: ['known-selected-secret'],
  })
  await failed

  const serialized = JSON.stringify(fake.gatewayCalls.at(-1))
  assert.doesNotMatch(serialized, /sk-short|short-secret|bearer-secret|known-selected-secret/)
  assert.match(serialized, /\[redacted\]/)
})

test('worker turn_status cannot locally terminalize without gateway settlement', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-spoof')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].sendMessage({ type: 'turn_status', turnId: 'turn-spoof', status: 'completed' })
  await delay(1)

  assert.deepEqual(supervisor.diagnostics().activeTurnIds, ['turn-spoof'])
  assert.deepEqual(fake.gatewayCalls, [])
})

test('gateway settle failure keeps turn active', async () => {
  const fake = fakeOptions({
    postGateway: async () => {
      throw new Error('settle failed')
    },
  })
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-settle-fail')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].sendMessage({ type: 'turn_settled', turnId: 'turn-settle-fail', status: 'completed' })
  await delay(1)

  assert.deepEqual(supervisor.diagnostics().activeTurnIds, ['turn-settle-fail'])
  assert.match(supervisor.diagnostics().lastError, /settle failed/)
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

test('drain blocks late crash restart while gateway interruption is unresolved', async () => {
  const interruptionStarted = createDeferred()
  const releaseInterruption = createDeferred()
  const fake = fakeOptions({
    restartBackoffMs: [5, 10, 20],
    postGateway: async (path, body) => {
      fake.gatewayCalls.push({ path, body })
      interruptionStarted.resolve()
      await releaseInterruption.promise
      throw new Error('gateway unavailable')
    },
  })
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-drain-race')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  const draining = supervisor.drain()
  await interruptionStarted.promise
  fake.workers[0].emit('exit', 23, null)
  await delay(10)

  assert.equal(fake.workers.length, 1)
  assert.equal(supervisor.diagnostics().restartCount, 0)
  assert.equal(supervisor.diagnostics().restartScheduled, false)

  releaseInterruption.resolve()
  const drained = await draining
  assert.equal(drained.ok, false)
  assert.equal(fake.workers[0].killed, false)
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

test('startTurn sends per-turn private worker token without exposing diagnostics', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-token', {
    workerToken: 'worker-secret-token-1234567890',
    gatewayUrl: 'http://127.0.0.1:18765',
    messages: [],
  })
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  const startFrame = fake.workers[0].sent.find(item => item.type === 'start_turn')
  assert.equal(startFrame.gateway.workerToken, 'worker-secret-token-1234567890')
  assert.equal(startFrame.gateway.baseUrl, 'http://127.0.0.1:18765')
  assert.doesNotMatch(JSON.stringify(supervisor.diagnostics()), /worker-secret-token/)
})

test('oversized unterminated stdout frame is bounded and interrupts active turn', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-large-stdout')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start

  fake.workers[0].stdout.write(Buffer.alloc(1024 * 1024 + 1, 0x61))
  await delay(1)

  assert.match(supervisor.diagnostics().lastError, /too large/i)
  assert.equal(fake.gatewayCalls.at(-1).path, '/agent/turns/turn-large-stdout/interrupted')
})

test('sendToWorker waits for stdin drain when backpressured', async () => {
  const fake = fakeOptions()
  const supervisor = createAgentWorkerSupervisor(fake.options)
  const start = supervisor.startTurn('turn-backpressure')
  fake.workers[0].sendMessage({ type: 'hello', protocolVersion: AGENT_WORKER_PROTOCOL_VERSION })
  await start
  fake.workers[0].backpressureWriteOnce()

  let resolved = false
  const sent = supervisor.sendToWorker({ type: 'abort_turn', turnId: 'turn-backpressure' }).then(() => { resolved = true })
  await delay(1)
  assert.equal(resolved, false)
  await sent
  assert.equal(resolved, true)
})
