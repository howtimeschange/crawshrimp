import { getUnroutedFetch } from './providerFetch.mjs'
import { Agent } from 'undici'

const DEFAULT_TIMEOUT_MS = 30000
const DEFAULT_TOOL_TIMEOUT_MS = 30 * 60 * 1000
const LONG_GATEWAY_REQUEST_DISPATCHER = new Agent({
  headersTimeout: DEFAULT_TOOL_TIMEOUT_MS,
  bodyTimeout: DEFAULT_TOOL_TIMEOUT_MS,
})

function gatewayFailureMessage(payload, status) {
  const detail = payload && typeof payload === 'object' ? payload.detail : undefined
  const candidates = [
    typeof detail === 'string' ? detail : detail?.message,
    payload?.error,
    payload?.message,
  ]
  const message = candidates.find(value => typeof value === 'string' && value.trim())?.trim() || ''
  if (!message || message.length > 600 || /(?:ws|wss):\/\/|\/Users\/|\\Users\\|(?:authorization|bearer|token|secret|password)\s*[:=]/i.test(message)) {
    return `Gateway request failed: ${status}`
  }
  return message
}

function gatewayRequestError(message, status) {
  const error = new Error(message)
  error.name = 'GatewayRequestError'
  error.status = Number(status)
  return error
}

function combineAbortSignals(signal, timeoutMs) {
  const controller = new AbortController()
  let timeout
  const abort = () => controller.abort()
  if (signal?.aborted) abort()
  signal?.addEventListener('abort', abort, { once: true })
  if (timeoutMs > 0) {
    timeout = setTimeout(() => controller.abort(), timeoutMs)
  }
  return {
    signal: controller.signal,
    cleanup() {
      if (timeout) clearTimeout(timeout)
      signal?.removeEventListener('abort', abort)
    },
  }
}

export class GatewayClient {
  constructor({
    baseUrl,
    workerToken,
    fetchImpl = getUnroutedFetch(),
    timeoutMs = DEFAULT_TIMEOUT_MS,
    toolTimeoutMs = DEFAULT_TOOL_TIMEOUT_MS,
  }) {
    if (!baseUrl) throw new Error('Gateway baseUrl is required')
    if (!workerToken) throw new Error('Worker token is required')
    const parsed = new URL(baseUrl)
    if (parsed.pathname !== '/' || parsed.search || parsed.hash) {
      throw new Error('Gateway baseUrl must be an exact origin')
    }
    this.baseUrl = parsed.origin
    this.workerToken = workerToken
    this.fetchImpl = fetchImpl
    this.timeoutMs = timeoutMs
    this.toolTimeoutMs = toolTimeoutMs
  }

  async bootstrap(turnId, { signal } = {}) {
    return this.#request(`/agent-worker/turns/${encodeURIComponent(turnId)}/bootstrap`, { method: 'POST', signal })
  }

  async callTool(toolCall, { signal } = {}) {
    return this.#request('/agent-worker/tools/call', {
      method: 'POST',
      body: JSON.stringify({ toolCall }),
      signal,
    }, { timeoutMs: this.toolTimeoutMs })
  }

  async updateApprovalParamsForTurn(turnId, approvalId, params = {}, { signal } = {}) {
    return this.#request(
      `/agent/worker/turns/${encodeURIComponent(turnId)}/approvals/${encodeURIComponent(approvalId)}/params`,
      {
        method: 'POST',
        body: JSON.stringify({ params }),
        signal,
      },
      { timeoutMs: this.toolTimeoutMs },
    )
  }

  async decideApprovalForTurn(turnId, approvalId, decision, { signal } = {}) {
    return this.#request(
      `/agent/worker/turns/${encodeURIComponent(turnId)}/approvals/${encodeURIComponent(approvalId)}/decision`,
      {
        method: 'POST',
        body: JSON.stringify({ decision }),
        signal,
      },
      { timeoutMs: this.toolTimeoutMs },
    )
  }

  async emit(event, { signal } = {}) {
    const turnId = String(event?.turnId || event?.turn_id || '').trim()
    if (!turnId) throw new Error('Worker event turnId is required')
    const payload = event?.payload && typeof event.payload === 'object'
      ? event.payload
      : Object.fromEntries(
          Object.entries(event || {}).filter(([key]) => !['type', 'turnId', 'turn_id', 'event_id', 'eventId', 'idempotency_key', 'idempotencyKey'].includes(key)),
        )
    return this.#request(`/agent/worker/turns/${encodeURIComponent(turnId)}/events`, {
      method: 'POST',
      body: JSON.stringify({
        event_id: String(event?.event_id || event?.eventId || ''),
        type: String(event?.type || ''),
        payload,
        idempotency_key: String(event?.idempotency_key || event?.idempotencyKey || ''),
      }),
      signal,
    })
  }

  async inspectAttachment(_attachmentId, { endpoint, maxBytes = 1048576, signal } = {}) {
    const safeEndpoint = String(endpoint || '')
    if (!safeEndpoint.startsWith('/agent/worker/turns/') || !safeEndpoint.includes('/attachments/')) {
      throw new Error('Attachment inspect endpoint is invalid')
    }
    return this.#request(safeEndpoint, {
      method: 'POST',
      body: JSON.stringify({ max_bytes: maxBytes }),
      signal,
    })
  }

  async #request(path, init = {}, options = {}) {
    const timeoutMs = options.timeoutMs ?? this.timeoutMs
    const timeout = combineAbortSignals(init.signal, timeoutMs)
    try {
      const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
        ...init,
        ...(timeoutMs > this.timeoutMs ? { dispatcher: LONG_GATEWAY_REQUEST_DISPATCHER } : {}),
        redirect: 'manual',
        signal: timeout.signal,
        headers: {
          'content-type': 'application/json',
          authorization: `Bearer ${this.workerToken}`,
          ...init.headers,
        },
      })
      if (response.status >= 300 && response.status < 400) {
        throw gatewayRequestError(`Gateway redirect rejected: ${response.status}`, response.status)
      }
      if (!response.ok) {
        const payload = await response.json().catch(() => null)
        throw gatewayRequestError(gatewayFailureMessage(payload, response.status), response.status)
      }
      if (response.status === 204) return undefined
      return response.json()
    } catch (error) {
      if (timeout.signal.aborted) throw new Error('Gateway request timed out or aborted')
      throw error
    } finally {
      timeout.cleanup()
    }
  }
}
