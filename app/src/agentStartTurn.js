'use strict'

const { redactSecret } = require('./secretRedaction')

function assertPlainObject(value, label) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error(`${label} must be an object`)
  }
  return value
}

function assertShortText(value, label, max = 4096, { allowEmpty = false } = {}) {
  const text = String(value || '').trim()
  if ((!allowEmpty && !text) || text.length > max) throw new Error(`${label} is invalid`)
  return text
}

function sanitizeError(error) {
  const sanitized = String(redactSecret(error?.message || error || 'start turn failed'))
    .replace(/(?:\/Users|\/private|[A-Za-z]:\\)[^\s,;}\"']+/g, '[path]')
    .replace(/[A-Za-z0-9_-]{24,}/g, '[redacted]')
    .slice(0, 240)
  const next = new Error(sanitized || 'start turn failed')
  next.stack = `${next.name}: ${next.message}`
  return next
}

function sanitizeDiagnostic(step, error) {
  return {
    step,
    message: String(redactSecret(error?.message || error || 'cleanup failed'))
      .replace(/(?:\/Users|\/private|[A-Za-z]:\\)[^\s,;}\"']+/g, '[path]')
      .replace(/[A-Za-z0-9_-]{24,}/g, '[redacted]')
      .slice(0, 180),
  }
}

function cleanupStatusMessage(startMessage, diagnostics) {
  const steps = [...new Set((Array.isArray(diagnostics) ? diagnostics : [])
    .map(item => String(item?.step || '').replace(/[^A-Za-z0-9_]/g, ''))
    .filter(Boolean))]
  const status = steps.length > 0 ? steps.join(',') : 'unknown'
  return `${String(startMessage || 'start turn failed')}; cleanup incomplete: ${status}`.slice(0, 320)
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, Math.max(0, Number(ms || 0) || 0)))
}

function publicTurnDto(turn = {}, attachmentCount = 0) {
  const dto = {
    turn_id: String(turn.turn_id || ''),
    session_id: String(turn.session_id || ''),
    status: String(turn.status || ''),
    mode: String(turn.mode || ''),
    model_ref: turn.model_ref && typeof turn.model_ref === 'object'
      ? {
          provider_id: String(turn.model_ref.provider_id || ''),
          model_id: String(turn.model_ref.model_id || ''),
        }
      : undefined,
  }
  if (attachmentCount > 0) dto.attachment_summary = { count: attachmentCount }
  return dto
}

async function compensateStartedTurn({ apiCall, agentWorkerSupervisor, retryDelayMs = 20 }, turnId) {
  const diagnostics = []
  let interrupted = false
  try {
    await agentWorkerSupervisor.abortTurn?.(turnId)
  } catch (error) {
    diagnostics.push(sanitizeDiagnostic('abortTurn', error))
  }
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      await apiCall('POST', `/agent/turns/${encodeURIComponent(turnId)}/interrupted`, { reason: 'start_turn_failed' })
      interrupted = true
      break
    } catch (error) {
      diagnostics.push(sanitizeDiagnostic('gatewayInterrupt', error))
      if (attempt === 0) await sleep(retryDelayMs)
    }
  }
  return { interrupted, diagnostics }
}

async function startAgentTurn(deps, sessionId, payload = {}) {
  const { apiCall, agentWorkerSupervisor, apiPort, randomUUID, cleanupRetryDelayMs } = deps || {}
  if (typeof apiCall !== 'function') throw new TypeError('apiCall is required')
  if (!agentWorkerSupervisor?.startTurn) throw new TypeError('agentWorkerSupervisor is required')
  const body = assertPlainObject(payload, 'payload')
  const safeSessionId = assertShortText(sessionId, 'sessionId', 160)
  const model = assertPlainObject(body.model || { provider_id: '1xm', model_id: 'gpt-5.6-terra' }, 'model')
  const attachmentIds = Array.isArray(body.attachment_ids)
    ? body.attachment_ids.map(item => String(item || '').trim()).filter(Boolean)
    : []
  const content = assertShortText(body.content || body.message || '', 'content', 20000, { allowEmpty: attachmentIds.length > 0 })
  let turn
  try {
    turn = await apiCall('POST', '/agent/turns', {
      session_id: safeSessionId,
      content,
      mode: String(body.mode || 'auto'),
      model,
      attachment_ids: attachmentIds,
    })
    const processId = typeof randomUUID === 'function' ? randomUUID() : ''
    const issued = await apiCall('POST', `/agent/turns/${encodeURIComponent(turn.turn_id)}/worker-token`, {
      process_id: processId,
      expires_in: 300,
    })
    await agentWorkerSupervisor.startTurn(turn.turn_id, {
      messages: Array.isArray(body.messages) ? body.messages : [{ role: 'user', content }],
      gatewayUrl: `http://127.0.0.1:${apiPort}`,
      workerToken: issued.token,
    })
    return publicTurnDto(turn, attachmentIds.length)
  } catch (error) {
    const startError = sanitizeError(error)
    if (turn?.turn_id) {
      const cleanup = await compensateStartedTurn({
        apiCall,
        agentWorkerSupervisor,
        retryDelayMs: cleanupRetryDelayMs,
      }, turn.turn_id)
      startError.cleanupDiagnostics = cleanup.diagnostics
      startError.cleanupFailed = !cleanup.interrupted
      startError.operatorVisible = !cleanup.interrupted
      if (!cleanup.interrupted) {
        startError.message = cleanupStatusMessage(startError.message, cleanup.diagnostics)
        startError.stack = `${startError.name}: ${startError.message}`
      }
    }
    throw startError
  }
}

module.exports = {
  publicTurnDto,
  startAgentTurn,
}
