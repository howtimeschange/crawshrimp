'use strict'

const FORBIDDEN_PUBLIC_KEY_PATTERN = /(^|_)(path|token|secret|nonce)($|_)|api[-_]?key|credential|target_id|runtime_generation|target_generation|browser_generation|websocket|web_socket|browser_ws|cdp/i
const POLLUTION_KEYS = new Set(['__proto__', 'prototype', 'constructor'])
const KNOWN_EVENT_TYPES = new Set([
  'message_delta',
  'message',
  'assistant_message',
  'step_started',
  'step_completed',
  'tool_call',
  'tool_result',
  'approval_required',
  'approval_decided',
  'approval_resolved',
  'run_status',
  'turn_status',
  'error',
  'browser_binding_status',
  'binding_status',
])
const PUBLIC_EVENT_KEYS = new Set([
  'event_id',
  'id',
  'sequence',
  'session_id',
  'sessionId',
  'turn_id',
  'turnId',
  'type',
  'event_type',
  'payload',
  'created_at',
  'timestamp',
])
const PUBLIC_PAYLOAD_KEYS = new Set([
  'approval_id',
  'id',
  'title',
  'name',
  'description',
  'summary',
  'risk',
  'risk_level',
  'text',
  'message',
  'message_id',
  'delta',
  'content',
  'role',
  'status',
  'state',
  'decision',
  'progress',
  'progress_text',
  'browser_binding_id',
  'tool_call_id',
  'tool_name',
  'canonical_tool',
  'step_id',
  'code',
  'error',
  'product',
  'products',
  'item',
  'items',
  'evidence',
  'evidence_unavailable',
  'captured_at',
])
const PUBLIC_APPROVAL_PAYLOAD_KEYS = new Set([
  'approval_id',
  'id',
  'session_id',
  'sessionId',
  'title',
  'name',
  'description',
  'summary',
  'risk',
  'risk_level',
  'text',
  'message',
  'status',
  'state',
  'decision',
  'tool_call_id',
  'tool_name',
  'canonical_tool',
  'adapter_label',
  'task_label',
  'scope',
  'url',
  'captured_at',
  'evidence',
  'evidence_unavailable',
  'browser_binding_id',
  'adapter_id',
  'version',
  'files',
  'content_hash',
])
const PUBLIC_EVIDENCE_KEYS = new Set([
  'mime',
  'bytes',
  'url',
  'captured_at',
  'message',
  'evidence_unavailable',
])

function isForbiddenPublicKey(key) {
  const raw = String(key || '')
  const normalized = raw.replace(/[^A-Za-z0-9]/g, '').toLowerCase()
  if (POLLUTION_KEYS.has(raw)) return true
  if (FORBIDDEN_PUBLIC_KEY_PATTERN.test(raw)) return true
  if (['targetid', 'runtimegeneration', 'targetgeneration', 'browsergeneration'].includes(normalized)) return true
  if (normalized.includes('evidencehash') || normalized.includes('artifacthash')) return true
  if (normalized.includes('apikey') || normalized.includes('credential')) return true
  if (normalized.includes('websocket') || normalized.includes('browserws') || normalized.includes('cdp')) return true
  if (normalized.includes('secret') || normalized.includes('nonce') || normalized.includes('path')) return true
  if (normalized === 'token' || normalized.endsWith('token')) return true
  return false
}

function isPlainObject(value) {
  if (!value || typeof value !== 'object') return false
  const proto = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

function isSafeRelativeAdapterFile(value) {
  if (typeof value !== 'string') return false
  const candidate = value.trim()
  if (!candidate) return false
  if (/[\u0000-\u001f\u007f]/.test(candidate)) return false
  if (candidate.startsWith('/') || candidate.startsWith('~') || candidate.startsWith('\\')) return false
  if (candidate.includes('\\')) return false
  if (/^[A-Za-z]:/.test(candidate)) return false
  if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(candidate)) return false
  if (/^[A-Za-z0-9.-]+\.[A-Za-z]{2,}\//.test(candidate)) return false
  const segments = candidate.split('/')
  return segments.every(segment => segment && segment !== '.' && segment !== '..')
}

function sanitizeAdapterFiles(value) {
  if (!Array.isArray(value)) return undefined
  const files = value
    .filter(item => typeof item === 'string')
    .map(item => item.trim())
    .filter(isSafeRelativeAdapterFile)
  return files.length ? files : undefined
}

function toCloneSafeValue(value, seen = new WeakSet(), options = {}) {
  if (value === null) return null
  const type = typeof value
  if (type === 'string' || type === 'number' || type === 'boolean') {
    if (type === 'number' && !Number.isFinite(value)) return null
    return value
  }
  if (type === 'bigint') return value.toString()
  if (type === 'undefined' || type === 'function' || type === 'symbol') return undefined

  if (value instanceof Date) return value.toISOString()
  if (value instanceof Error) {
    return {
      name: String(value.name || 'Error'),
      message: String(value.message || ''),
    }
  }
  if (typeof Buffer !== 'undefined' && Buffer.isBuffer?.(value)) {
    return options.allowBinary ? new Uint8Array(value) : undefined
  }
  if (ArrayBuffer.isView(value)) {
    return options.allowBinary ? new Uint8Array(value.buffer.slice(value.byteOffset, value.byteOffset + value.byteLength)) : undefined
  }
  if (value instanceof ArrayBuffer) {
    return options.allowBinary ? value.slice(0) : undefined
  }
  if (seen.has(value)) return '[Circular]'
  seen.add(value)

  if (Array.isArray(value)) {
    const result = []
    for (const item of value) {
      const next = toCloneSafeValue(item, seen, options)
      if (next !== undefined) result.push(next)
    }
    seen.delete(value)
    return result
  }

  if (!isPlainObject(value)) {
    seen.delete(value)
    return undefined
  }

  const result = {}
  for (const key of Object.keys(value)) {
    if (isForbiddenPublicKey(key)) continue
    const descriptor = Object.getOwnPropertyDescriptor(value, key)
    if (!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'value')) continue
    const childOptions = (options.allowEvidenceBinary && (key === 'evidence' || key === 'bytes'))
      ? { ...options, allowBinary: true }
      : options
    const next = toCloneSafeValue(descriptor.value, seen, childOptions)
    if (next !== undefined) result[key] = next
  }
  seen.delete(value)
  return result
}

function assertStructuredCloneSafe(value) {
  try {
    structuredClone(value)
    return value
  } catch {
    return JSON.parse(JSON.stringify(value))
  }
}

function pickPublicKeys(source, allowedKeys) {
  if (!source || typeof source !== 'object') return {}
  const result = {}
  for (const key of Object.keys(source)) {
    if (!allowedKeys.has(key) || isForbiddenPublicKey(key)) continue
    const descriptor = Object.getOwnPropertyDescriptor(source, key)
    if (!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'value')) continue
    const next = key === 'evidence'
      ? pickPublicEvidence(descriptor.value)
      : key === 'files'
        ? sanitizeAdapterFiles(descriptor.value)
        : toCloneSafeValue(descriptor.value, new WeakSet())
    if (next !== undefined) result[key] = next
  }
  return result
}

function pickPublicEvidence(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const result = {}
  for (const key of Object.keys(value)) {
    if (!PUBLIC_EVIDENCE_KEYS.has(key) || isForbiddenPublicKey(key)) continue
    const descriptor = Object.getOwnPropertyDescriptor(value, key)
    if (!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'value')) continue
    const next = toCloneSafeValue(descriptor.value, new WeakSet(), key === 'bytes' ? { allowBinary: true } : {})
    if (next !== undefined) result[key] = next
  }
  return result
}

function normalizePayloadForRenderer(type, payload = {}) {
  const safePayload = payload && typeof payload === 'object' ? payload : {}
  if (String(type || '') === 'approval_required') {
    return pickPublicKeys(safePayload, PUBLIC_APPROVAL_PAYLOAD_KEYS)
  }
  if (KNOWN_EVENT_TYPES.has(String(type || ''))) {
    return pickPublicKeys(safePayload, PUBLIC_PAYLOAD_KEYS)
  }
  return toCloneSafeValue(safePayload) || {}
}

function normalizeAgentEventForRenderer(event = {}) {
  const safeEvent = event && typeof event === 'object' ? event : {}
  const result = pickPublicKeys(safeEvent, PUBLIC_EVENT_KEYS)
  const type = String(result.type || result.event_type || safeEvent.type || safeEvent.event_type || '')
  result.type = type
  result.payload = normalizePayloadForRenderer(type, safeEvent.payload || {})
  return assertStructuredCloneSafe(result)
}

function normalizeAgentEventsForRenderer(events = []) {
  const source = Array.isArray(events) ? events : (Array.isArray(events?.events) ? events.events : null)
  if (!source) return assertStructuredCloneSafe(toCloneSafeValue(events) || events)
  const normalized = source.map(event => normalizeAgentEventForRenderer(event))
  if (Array.isArray(events)) return normalized
  return assertStructuredCloneSafe({ ...pickPublicKeys(events, new Set([...PUBLIC_EVENT_KEYS, 'events', 'cursor', 'next_after'])), events: normalized })
}

module.exports = {
  FORBIDDEN_PUBLIC_KEY_PATTERN,
  normalizeAgentEventForRenderer,
  normalizeAgentEventsForRenderer,
}
