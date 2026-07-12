'use strict'

const { EventEmitter } = require('events')
const crypto = require('crypto')

const AGENT_WORKER_PROTOCOL_VERSION = 'agent-worker.v1'
const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled', 'interrupted'])

function sanitizeDiagnostic(value) {
  return String(value || '')
    .replace(/[A-Za-z0-9_-]{24,}/g, '[redacted]')
    .slice(0, 240)
}

function parseNdjsonLine(line) {
  try {
    return JSON.parse(line)
  } catch {
    return null
  }
}

function createDeferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function createAgentWorkerSupervisor({
  spawnWorker,
  postGateway,
  restartMax = 3,
  restartBackoffMs = 100,
} = {}) {
  if (typeof spawnWorker !== 'function') throw new TypeError('spawnWorker is required')
  if (typeof postGateway !== 'function') throw new TypeError('postGateway is required')

  const events = new EventEmitter()
  const turns = new Map()
  const pendingAborts = new Set()
  const pendingTerminals = new Set()
  const timers = new Set()
  let worker = null
  let ready = null
  let restartCount = 0
  let stopping = false
  let replacingWorker = false
  let lastError = ''
  let stdoutBuffer = ''

  function clearWorkerListeners(child) {
    if (!child) return
    child.stdout?.removeAllListeners?.('data')
    child.stderr?.removeAllListeners?.('data')
    child.removeAllListeners?.('exit')
    child.removeAllListeners?.('error')
  }

  function replaceIdleWorker() {
    if (!worker) return
    const hasActiveTurn = [...turns.values()].some(turn => !TERMINAL_STATUSES.has(turn.status))
    if (hasActiveTurn) return
    replacingWorker = true
    try {
      clearWorkerListeners(worker)
      if (worker.kill) worker.kill()
    } finally {
      worker = null
      ready = null
      replacingWorker = false
    }
  }

  function terminalizeTurn(turnId, status, reason) {
    const turn = turns.get(turnId)
    if (!turn || TERMINAL_STATUSES.has(turn.status)) return false
    turn.status = status
    events.emit(status, { turnId, reason })
    return true
  }

  async function interruptActiveTurns(reason) {
    const active = [...turns.values()].filter(turn => ['queued', 'running', 'awaiting_approval'].includes(turn.status))
    let interrupted = 0
    for (const turn of active) {
      if (pendingTerminals.has(turn.turnId)) continue
      pendingTerminals.add(turn.turnId)
      try {
        await postGateway(`/agent/turns/${turn.turnId}/interrupted`, { reason })
        if (terminalizeTurn(turn.turnId, 'interrupted', reason)) interrupted += 1
      } finally {
        pendingTerminals.delete(turn.turnId)
      }
    }
    return interrupted
  }

  function terminalStatusFromWorker(status) {
    const normalized = String(status || '')
    if (normalized === 'aborted') return 'cancelled'
    if (normalized === 'error' || normalized === 'tool_round_limit') return 'failed'
    if (TERMINAL_STATUSES.has(normalized)) return normalized
    return ''
  }

  async function settleWorkerTurn(message) {
    const turnId = String(message?.turnId || '')
    const status = terminalStatusFromWorker(message?.status)
    if (!turnId || !status) return
    if (pendingTerminals.has(turnId)) return
    pendingTerminals.add(turnId)
    try {
      if (TERMINAL_STATUSES.has(turns.get(turnId)?.status)) return
      await postGateway(`/agent/turns/${turnId}/settle`, {
        status,
        checkpoint: {
          ...(message.toolRounds !== undefined ? { toolRounds: message.toolRounds } : {}),
          ...(message.error ? { error: sanitizeDiagnostic(message.error) } : {}),
        },
      })
      terminalizeTurn(turnId, status, 'worker_settled')
    } catch (error) {
      lastError = sanitizeDiagnostic(error?.message || error)
      return
    } finally {
      pendingTerminals.delete(turnId)
    }
  }

  function scheduleRestart() {
    if (stopping || restartCount >= restartMax) return
    restartCount += 1
    const timer = setTimeout(() => {
      timers.delete(timer)
      if (!stopping) spawn()
    }, restartBackoffMs)
    timers.add(timer)
  }

  function handleHello(message) {
    if (String(message.protocolVersion || '') !== AGENT_WORKER_PROTOCOL_VERSION) {
      lastError = `Agent Worker protocol mismatch: ${sanitizeDiagnostic(message.protocolVersion)}`
      ready?.reject(new Error(lastError))
      const doomed = worker
      if (doomed?.kill) doomed.kill()
      return
    }
    ready?.resolve(message)
  }

  function handleWorkerMessage(message) {
    if (!message || typeof message !== 'object') return
    if (message.type === 'hello') {
      handleHello(message)
      return
    }
    if (message.type === 'turn_settled') {
      settleWorkerTurn(message).catch(error => {
        lastError = sanitizeDiagnostic(error?.message || error)
      })
      return
    }
    if (message.type === 'turn_status' && message.turnId) {
      const target = String(message.status || '')
      if (TERMINAL_STATUSES.has(target)) terminalizeTurn(message.turnId, target, 'worker_terminal')
    }
  }

  function spawn() {
    clearWorkerListeners(worker)
    worker = spawnWorker()
    ready = createDeferred()
    stdoutBuffer = ''

    worker.stdout?.on('data', chunk => {
      stdoutBuffer += String(chunk)
      let index = stdoutBuffer.indexOf('\n')
      while (index >= 0) {
        const line = stdoutBuffer.slice(0, index).trim()
        stdoutBuffer = stdoutBuffer.slice(index + 1)
        if (line) handleWorkerMessage(parseNdjsonLine(line))
        index = stdoutBuffer.indexOf('\n')
      }
    })
    worker.stderr?.on('data', chunk => {
      lastError = sanitizeDiagnostic(chunk)
    })
    worker.on?.('error', error => {
      lastError = sanitizeDiagnostic(error?.message || error)
      interruptActiveTurns('worker_error').catch(() => {})
      scheduleRestart()
    })
    worker.on?.('exit', (code, signal) => {
      if (stopping || replacingWorker) return
      const reason = code === 23 ? 'worker_exit_23' : `worker_exit_${code ?? signal ?? 'unknown'}`
      interruptActiveTurns(reason).catch(() => {})
      scheduleRestart()
    })
    return worker
  }

  async function ensureWorkerReady() {
    if (!worker) spawn()
    return ready.promise
  }

  function ensureWorkerSpawned() {
    if (!worker) spawn()
  }

  function writeNdjson(message) {
    if (!worker?.stdin?.write) throw new Error('Agent Worker is not running')
    worker.stdin.write(`${JSON.stringify(message)}\n`)
  }

  async function sendToWorker(message) {
    try {
      writeNdjson(message)
    } catch (error) {
      if (error?.code === 'EPIPE' || /broken pipe/i.test(String(error?.message || error))) {
        lastError = 'worker pipe closed'
        await interruptActiveTurns('worker_broken_pipe')
        scheduleRestart()
        return { ok: false, interrupted: true }
      }
      throw error
    }
    return { ok: true }
  }

  async function startTurn(turnId, payload = {}) {
    const normalizedTurnId = String(turnId || '')
    if (!normalizedTurnId) throw new Error('turnId is required')
    replaceIdleWorker()
    ensureWorkerSpawned()
    turns.set(normalizedTurnId, { turnId: normalizedTurnId, status: 'running' })
    await sendToWorker({
      type: 'start_turn',
      requestId: crypto.randomUUID(),
      turnId: normalizedTurnId,
      messages: Array.isArray(payload?.messages) ? payload.messages : [],
    })
    await ensureWorkerReady()
    return { turnId: normalizedTurnId, status: 'running' }
  }

  async function abortTurn(turnId) {
    const normalizedTurnId = String(turnId || '')
    if (!normalizedTurnId) throw new Error('turnId is required')
    if (pendingAborts.has(normalizedTurnId)) return { ok: true, deduped: true }
    pendingAborts.add(normalizedTurnId)
    try {
      await sendToWorker({ type: 'abort_turn', requestId: crypto.randomUUID(), turnId: normalizedTurnId })
      await postGateway(`/agent/turns/${normalizedTurnId}/cancel`, {})
      terminalizeTurn(normalizedTurnId, 'cancelled', 'user_cancelled')
      return { ok: true }
    } finally {
      pendingAborts.delete(normalizedTurnId)
    }
  }

  async function drain(reason = 'worker_drained') {
    try {
      const interrupted = await interruptActiveTurns(reason)
      stopping = true
      for (const timer of timers) clearTimeout(timer)
      timers.clear()
      clearWorkerListeners(worker)
      if (worker?.kill) worker.kill()
      worker = null
      ready = null
      return { ok: true, interrupted }
    } catch (error) {
      lastError = sanitizeDiagnostic(error?.message || error)
      return { ok: false, error: lastError }
    }
  }

  async function stop() {
    return drain('worker_stopped')
  }

  function diagnostics() {
    return {
      running: Boolean(worker),
      restartCount,
      lastError,
      activeTurnIds: [...turns.values()].filter(turn => !TERMINAL_STATUSES.has(turn.status)).map(turn => turn.turnId),
    }
  }

  return Object.assign(events, {
    startTurn,
    abortTurn,
    drain,
    stop,
    diagnostics,
    sendToWorker,
  })
}

module.exports = {
  AGENT_WORKER_PROTOCOL_VERSION,
  createAgentWorkerSupervisor,
}
