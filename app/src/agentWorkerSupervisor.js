'use strict'

const { EventEmitter } = require('events')
const crypto = require('crypto')
const { redactSecret } = require('./secretRedaction')

const AGENT_WORKER_PROTOCOL_VERSION = 'agent-worker.v1'
const TERMINAL_STATUSES = new Set(['completed', 'failed', 'cancelled', 'interrupted'])
const MAX_STDOUT_FRAME_BYTES = 1024 * 1024
const DEFAULT_RESTART_BACKOFF_MS = Object.freeze([1000, 4000, 16000])

function normalizeDelay(value) {
  const delay = Number(value)
  return Number.isFinite(delay) && delay >= 0 ? delay : 0
}

function sanitizeDiagnostic(value) {
  return String(redactSecret(value || ''))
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
  restartBackoffMs = DEFAULT_RESTART_BACKOFF_MS,
} = {}) {
  if (typeof spawnWorker !== 'function') throw new TypeError('spawnWorker is required')
  if (typeof postGateway !== 'function') throw new TypeError('postGateway is required')

  const events = new EventEmitter()
  const turns = new Map()
  const pendingAborts = new Set()
  const pendingTerminals = new Set()
  const timers = new Set()
  const configuredRestartDelays = Array.isArray(restartBackoffMs)
    ? restartBackoffMs.map(normalizeDelay)
    : Array.from({ length: restartMax }, () => normalizeDelay(restartBackoffMs))
  const restartDelays = configuredRestartDelays.length > 0
    ? configuredRestartDelays
    : DEFAULT_RESTART_BACKOFF_MS
  let worker = null
  let ready = null
  let readySettled = false
  let readyWaiters = 0
  let restartCount = 0
  let stopping = false
  let draining = false
  let restartScheduled = false
  let restartTimer = null
  let restartGeneration = 0
  let replacingWorker = false
  let lastError = ''
  let stdoutBuffer = Buffer.alloc(0)
  let discardingOversizedStdout = false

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
      readySettled = false
      replacingWorker = false
    }
  }

  function resolveReady(value) {
    if (!ready || readySettled) return
    readySettled = true
    ready.resolve(value)
  }

  function rejectReady(error) {
    if (!ready || readySettled) return
    if (readyWaiters <= 0) return
    readySettled = true
    ready.reject(error)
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
    // empty_completion: provider returned no text and no tools — treat as failed, not success.
    if (
      normalized === 'error'
      || normalized === 'tool_round_limit'
      || normalized === 'empty_completion'
    ) {
      return 'failed'
    }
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
      const knownSecrets = Array.isArray(message.knownSecrets) ? message.knownSecrets : []
      await postGateway(`/agent/turns/${turnId}/settle`, {
        status,
        checkpoint: {
          ...(message.toolRounds !== undefined ? { toolRounds: message.toolRounds } : {}),
          ...(message.error ? { error: sanitizeDiagnostic(redactSecret(message.error, knownSecrets)) } : {}),
        },
      })
      const terminalized = terminalizeTurn(turnId, status, 'worker_settled')
      if (terminalized && !readySettled) {
        rejectReady(new Error(`Agent Worker ${status} before ready: ${turnId}`))
      }
    } catch (error) {
      lastError = sanitizeDiagnostic(error?.message || error)
      return
    } finally {
      pendingTerminals.delete(turnId)
    }
  }

  function clearRestartSchedule() {
    if (restartTimer) {
      clearTimeout(restartTimer)
      timers.delete(restartTimer)
    }
    restartTimer = null
    restartScheduled = false
  }

  function scheduleRestart(expectedGeneration = restartGeneration) {
    if (
      stopping
      || draining
      || restartScheduled
      || expectedGeneration !== restartGeneration
      || restartCount >= restartMax
    ) return false

    const delayIndex = Math.min(restartCount, restartDelays.length - 1)
    const delayMs = restartDelays[delayIndex]
    restartCount += 1
    const timer = setTimeout(() => {
      timers.delete(timer)
      if (restartTimer === timer) {
        restartTimer = null
        restartScheduled = false
      }
      if (!stopping && !draining && expectedGeneration === restartGeneration) spawn()
    }, delayMs)
    restartTimer = timer
    restartScheduled = true
    timers.add(timer)
    return true
  }

  async function interruptThenRestart(reason) {
    const expectedGeneration = restartGeneration
    try {
      await interruptActiveTurns(reason)
    } catch (error) {
      lastError = sanitizeDiagnostic(error?.message || error)
      return
    }
    scheduleRestart(expectedGeneration)
  }

  function handleHello(message) {
    if (String(message.protocolVersion || '') !== AGENT_WORKER_PROTOCOL_VERSION) {
      lastError = `Agent Worker protocol mismatch: ${sanitizeDiagnostic(message.protocolVersion)}`
      rejectReady(new Error(lastError))
      const doomed = worker
      if (doomed?.kill) doomed.kill()
      return
    }
    resolveReady(message)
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
  }

  function spawn() {
    clearWorkerListeners(worker)
    worker = spawnWorker()
    ready = createDeferred()
    readySettled = false
    stdoutBuffer = Buffer.alloc(0)
    discardingOversizedStdout = false

    worker.stdout?.on('data', chunk => {
      let data = Buffer.from(chunk)
      while (data.length > 0) {
        const newlineIndex = data.indexOf(0x0a)
        const segment = newlineIndex === -1 ? data : data.subarray(0, newlineIndex)
        data = newlineIndex === -1 ? Buffer.alloc(0) : data.subarray(newlineIndex + 1)

        if (discardingOversizedStdout) {
          if (newlineIndex !== -1) discardingOversizedStdout = false
          continue
        }

        if (stdoutBuffer.length + segment.length > MAX_STDOUT_FRAME_BYTES) {
          stdoutBuffer = Buffer.alloc(0)
          discardingOversizedStdout = newlineIndex === -1
          lastError = 'worker stdout frame too large'
          interruptActiveTurns('worker_stdout_frame_too_large').catch(() => {})
          continue
        }

        stdoutBuffer = Buffer.concat([stdoutBuffer, segment])
        if (newlineIndex !== -1) {
          const line = stdoutBuffer.toString('utf8').trim()
          stdoutBuffer = Buffer.alloc(0)
          if (line) handleWorkerMessage(parseNdjsonLine(line))
        }
      }
    })
    worker.stderr?.on('data', chunk => {
      lastError = sanitizeDiagnostic(chunk)
    })
    worker.on?.('error', error => {
      lastError = sanitizeDiagnostic(error?.message || error)
      rejectReady(new Error(`Agent Worker failed before ready: ${lastError}`))
      interruptThenRestart('worker_error').catch(err => {
        lastError = sanitizeDiagnostic(err?.message || err)
      })
    })
    worker.on?.('exit', (code, signal) => {
      if (stopping || replacingWorker) return
      const reason = code === 23 ? 'worker_exit_23' : `worker_exit_${code ?? signal ?? 'unknown'}`
      rejectReady(new Error(`Agent Worker exited before ready: ${reason}`))
      interruptThenRestart(reason).catch(error => {
        lastError = sanitizeDiagnostic(error?.message || error)
      })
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
    if (!worker?.stdin?.write) return Promise.reject(new Error('Agent Worker is not running'))
    return new Promise((resolve, reject) => {
      const line = `${JSON.stringify(message)}\n`
      let settled = false
      const cleanup = () => {
        worker?.stdin?.off?.('error', onError)
      }
      const finish = (error) => {
        if (settled) return
        settled = true
        cleanup()
        if (error) reject(error)
        else resolve()
      }
      const onError = (error) => finish(error)
      worker.stdin.once?.('error', onError)
      try {
        const accepted = worker.stdin.write(line, (error) => finish(error))
        if (accepted === false) {
          worker.stdin.once?.('drain', () => finish())
        }
      } catch (error) {
        finish(error)
      }
    })
  }

  async function sendToWorker(message) {
    try {
      await writeNdjson(message)
    } catch (error) {
      if (error?.code === 'EPIPE' || /broken pipe/i.test(String(error?.message || error))) {
        lastError = 'worker pipe closed'
        const expectedGeneration = restartGeneration
        await interruptActiveTurns('worker_broken_pipe')
        scheduleRestart(expectedGeneration)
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
    readyWaiters += 1
    try {
      await sendToWorker({
        type: 'start_turn',
        requestId: crypto.randomUUID(),
        turnId: normalizedTurnId,
        messages: Array.isArray(payload?.messages) ? payload.messages : [],
        ...(payload?.workerToken ? {
          gateway: {
            baseUrl: String(payload.gatewayUrl || ''),
            workerToken: String(payload.workerToken),
          },
        } : {}),
      })
      await ensureWorkerReady()
      return { turnId: normalizedTurnId, status: 'running' }
    } finally {
      readyWaiters -= 1
    }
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
    restartGeneration += 1
    draining = true
    clearRestartSchedule()
    try {
      const interrupted = await interruptActiveTurns(reason)
      stopping = true
      clearRestartSchedule()
      for (const timer of timers) clearTimeout(timer)
      timers.clear()
      clearWorkerListeners(worker)
      if (worker?.kill) worker.kill()
      worker = null
      ready = null
      draining = false
      return { ok: true, interrupted }
    } catch (error) {
      lastError = sanitizeDiagnostic(error?.message || error)
      draining = false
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
      restartScheduled: Boolean(restartScheduled),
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
  DEFAULT_RESTART_BACKOFF_MS,
  createAgentWorkerSupervisor,
}
