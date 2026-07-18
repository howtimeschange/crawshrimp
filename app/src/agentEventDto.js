'use strict'

const FORBIDDEN_PUBLIC_KEY_PATTERN = /(^|_)(path|token|secret|nonce|cookie)($|_)|api[-_]?key|credential|target_id|runtime_generation|target_generation|browser_generation|websocket|web_socket|browser_ws|cdp/i
const LOCAL_PATH_VALUE_PATTERN = /(^|[^\w/])\/(?:Users|home|private|var|tmp|Volumes|opt|etc|Library)(?:\/[^\s,;}"']+)*/gi
const WINDOWS_PATH_VALUE_PATTERN = /(^|[^\w])(?:[A-Za-z]:\\[^\s,;}"']+)/g
const SECRET_VALUE_PATTERN = /((?:token|api[-_]?key|authorization|password|secret|cookie)\s*[:=]\s*)([^\s,;}"']+)/gi
const POLLUTION_KEYS = new Set(['__proto__', 'prototype', 'constructor'])
const LIFECYCLE_EVENT_TYPES = new Set([
  'goal_identified',
  'plan_created',
  'skill_selected',
  'reasoning_summary',
  'capability_match_summary',
  'toolchain_trace',
  'evidence_chain',
  'ops_review',
])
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
  'run_failed',
  'error',
  'browser_binding_status',
  'binding_status',
  'browser_workspace_request',
  'result_files',
  'analysis_source',
  'explore_started',
  'explore_findings',
  'explore_choice_required',
  'explore_choice_resolved',
  'explore_one_off_completed',
  'explore_adapter_drafted',
  'explore_adapter_validated',
  'explore_installed',
  'explore_binding_acquired',
  'explore_binding_released',
  'explore_binding_release_blocked',
  'permission_request',
  'permission_decided',
  'shell_task',
  'workspace_diff',
  'memory_search',
  'memory_updated',
  'schedule_preview',
  'schedule_summary',
  'schedule_review',
  'heartbeat_status',
  ...LIFECYCLE_EVENT_TYPES,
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
  'run_uid',
  'tool_call_id',
  'tool_name',
  'canonical_tool',
  'step_id',
  'code',
  'error',
  'reason',
  'product',
  'products',
  'item',
  'items',
  'evidence',
  'evidence_unavailable',
  'captured_at',
  'expand',
  'launch_required',
  'launchChromeRequired',
  'available',
  'run_ref',
  'adapter_id',
  'task_id',
  'files',
  'count',
  'filename',
  'label',
  'kind',
  'size_bytes',
  'output_ref',
  'params',
  'result_count',
  'returned_count',
  'truncated',
  'top_hits',
  'summary',
  'arguments',
  'code',
  'permission_id',
  'decision_options',
  'shell_task_id',
  'exit_code',
  'cwd',
  'output',
  'checkpoint_id',
  'diff_stat',
  'lines_added',
  'lines_removed',
  'rollback_available',
  'rollback_status',
  'restored_count',
  'refused_count',
  'review_id',
  'classification',
  'severity',
  'action',
  'heartbeat_summary',
  'schedule_summary',
  'task_run_summary',
  'next_run',
  'next_run_source',
  'instance_uid',
  'choice',
  'choices',
  'solidify_available',
  'target_summary',
  'site_summary',
  'observed_constraints',
  'proposed_params',
  'risks',
  'test_evidence',
  'next_tool',
  'artifact_ref',
  'valid',
  'analysis_context',
  'memory_id',
  'memories',
  'score',
  'scope',
  'memory_type',
  'source_ref',
  'source_goal_id',
  'source_review_id',
  'trusted_for_side_effects',
  'confidence',
  'expires_at',
  'deleted_at',
  'schedule_uid',
  'schedule',
  'schedules',
  'registered',
  'last_run',
  'heartbeat',
  'health',
  'heartbeat_age_seconds',
  'recommendation',
  'last_seen_at',
  'run_id',
  'frequency',
  'time_of_day',
  'weekday',
])
const PUBLIC_LIFECYCLE_PAYLOAD_KEYS = new Set([
  'goal_id',
  'plan_id',
  'review_id',
  'trace_id',
  'skill_id',
  'name',
  'version',
  'domain',
  'user_text',
  'target_platforms',
  'target_objects',
  'desired_outcome',
  'success_criteria',
  'status',
  'steps',
  'step_id',
  'label',
  'canonical_tool',
  'evidence_requirements',
  'required_inputs',
  'approval_points',
  'expected_outputs',
  'fallback_paths',
  'procedure_steps',
  'kind',
  'title',
  'summary',
  'items',
  'item_id',
  'purpose',
  'source',
  'safe_args_summary',
  'evidence_refs',
  'output_refs',
  'review_refs',
  'approval_id',
  'risk_summary',
  'outcome',
  'findings',
  'decisions',
  'persona_notes',
  'skill_trace',
  'memory_writes',
  'next_actions',
  'reusable_workflow_candidates',
  'principles_checked',
  'can_claim_success',
])
const LIFECYCLE_NESTED_LIST_KEYS = new Set(['steps', 'items', 'skill_trace', 'memory_writes'])
const LIFECYCLE_PRIVATE_KEYS = new Set([
  'providerpayload',
  'systemprompt',
  'hiddenreasoning',
  'chainofthought',
  'input',
  'output',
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
  'task_id',
  'version',
  'files',
  'content_hash',
  'params',
])
const PUBLIC_RUN_FAILURE_PAYLOAD_KEYS = new Set([
  'run_ref',
  'browser_binding_id',
  'code',
  'message',
  'can_request_control',
  'takeover_reason',
])
const PUBLIC_TAKEOVER_REASONS = new Set(['file_chooser', 'os_permission', 'captcha', 'complex_ime', 'site_blocked'])
const EXPLORE_REVIEW_EVENT_TYPES = new Set([
  'explore_started',
  'explore_findings',
  'explore_choice_required',
  'explore_choice_resolved',
  'explore_one_off_completed',
  'explore_adapter_drafted',
  'explore_adapter_validated',
  'explore_installed',
])
const PUBLIC_EXPLORE_CHOICES = new Set(['one_off', 'solidify'])
const PUBLIC_EVIDENCE_KEYS = new Set([
  'mime',
  'bytes',
  'url',
  'captured_at',
  'message',
  'evidence_unavailable',
])
const PUBLIC_HEARTBEAT_SUMMARY_KEYS = new Set([
  'review_id',
  'classification',
  'status',
  'severity',
  'action',
  'reason',
  'run_id',
  'run_uid',
  'phase',
  'heartbeat_age_seconds',
  'stale_after_seconds',
  'created_at',
  'output_ref',
  'schedule_uid',
])
const PUBLIC_SCHEDULE_SUMMARY_KEYS = new Set([
  'schedule_uid',
  'adapter_id',
  'task_id',
  'title',
  'enabled',
  'frequency',
  'time_of_day',
  'weekday',
  'last_run_id',
  'last_instance_uid',
  'last_status',
  'last_triggered_at',
  'next_run',
  'next_run_source',
])
const PUBLIC_TASK_RUN_SUMMARY_KEYS = new Set([
  'run_id',
  'run_uid',
  'adapter_id',
  'task_id',
  'status',
  'phase',
  'current_row',
  'records_count',
  'last_seen_at',
  'heartbeat_age_seconds',
  'output_ref',
  'output_files',
  'error',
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
  if (normalized.includes('cookie')) return true
  if (normalized === 'token' || normalized.endsWith('token')) return true
  return false
}

function isPlainObject(value) {
  if (!value || typeof value !== 'object') return false
  const proto = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

function sanitizePublicString(value) {
  return String(value || '')
    .replace(LOCAL_PATH_VALUE_PATTERN, (match, prefix = '') => `${prefix}[workspace]`)
    .replace(WINDOWS_PATH_VALUE_PATTERN, (match, prefix = '') => `${prefix}[workspace]`)
    .replace(SECRET_VALUE_PATTERN, '$1[redacted]')
    .replace(/\bsk-[A-Za-z0-9_-]+\b/g, '[redacted]')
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

function isSafeRelativeWorkspacePath(value) {
  if (typeof value !== 'string') return false
  const candidate = value.trim()
  if (!candidate || candidate.length > 500) return false
  if (/[\u0000-\u001f\u007f]/.test(candidate)) return false
  if (candidate.startsWith('/') || candidate.startsWith('~') || candidate.startsWith('\\')) return false
  if (candidate.includes('\\') || candidate.includes('//')) return false
  if (/^[A-Za-z]:/.test(candidate)) return false
  if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(candidate)) return false
  const deniedSegments = new Set(['.ssh', 'id_rsa', 'cookies', 'login data', 'keychain'])
  return candidate.split('/').every((segment) => {
    if (!segment || segment === '.' || segment === '..') return false
    const lowered = segment.toLowerCase()
    return !lowered.startsWith('.env') && !deniedSegments.has(lowered)
  })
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
  if (type === 'string') return sanitizePublicString(value)
  if (type === 'number' || type === 'boolean') {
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

function sanitizeScheduleHeartbeatPayload(payload = {}) {
  const picked = pickPublicKeys(payload, PUBLIC_PAYLOAD_KEYS)
  if (payload.heartbeat_summary && typeof payload.heartbeat_summary === 'object') {
    picked.heartbeat_summary = pickPublicKeys(payload.heartbeat_summary, PUBLIC_HEARTBEAT_SUMMARY_KEYS)
  }
  if (payload.schedule_summary && typeof payload.schedule_summary === 'object') {
    picked.schedule_summary = pickPublicKeys(payload.schedule_summary, PUBLIC_SCHEDULE_SUMMARY_KEYS)
  }
  if (payload.task_run_summary && typeof payload.task_run_summary === 'object') {
    picked.task_run_summary = pickPublicKeys(payload.task_run_summary, PUBLIC_TASK_RUN_SUMMARY_KEYS)
  }
  return picked
}

function sanitizePublicUrl(value) {
  const raw = String(value || '').trim()
  if (!raw) return ''
  try {
    const parsed = new URL(raw)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return ''
    if (!parsed.hostname) return ''
    return `${parsed.protocol}//${parsed.host}${parsed.pathname || ''}`
  } catch {
    return ''
  }
}

function sanitizeExploreBindingPayload(payload) {
  const picked = pickPublicKeys(payload, PUBLIC_PAYLOAD_KEYS)
  const url = sanitizePublicUrl(payload?.url)
  if (url) picked.url = url
  return picked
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

function sanitizeLifecycleFreeform(value) {
  const cloned = toCloneSafeValue(value, new WeakSet())

  function scrub(item) {
    if (Array.isArray(item)) return item.map(scrub)
    if (!item || typeof item !== 'object') return item
    const result = {}
    for (const key of Object.keys(item)) {
      const normalized = key.replace(/[^A-Za-z0-9]/g, '').toLowerCase()
      if (isForbiddenPublicKey(key) || LIFECYCLE_PRIVATE_KEYS.has(normalized)) continue
      result[key] = scrub(item[key])
    }
    return result
  }

  return scrub(cloned)
}

function sanitizeLifecyclePayload(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  const result = {}
  for (const key of Object.keys(value)) {
    if (!PUBLIC_LIFECYCLE_PAYLOAD_KEYS.has(key) || isForbiddenPublicKey(key)) continue
    const descriptor = Object.getOwnPropertyDescriptor(value, key)
    if (!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'value')) continue
    if (LIFECYCLE_NESTED_LIST_KEYS.has(key)) {
      if (!Array.isArray(descriptor.value)) continue
      result[key] = descriptor.value
        .slice(0, 100)
        .filter(item => item && typeof item === 'object' && !Array.isArray(item))
        .map(item => sanitizeLifecyclePayload(item))
      continue
    }
    const next = sanitizeLifecycleFreeform(descriptor.value)
    if (next !== undefined) result[key] = next
  }
  return result
}

function sanitizeCapabilityMatches(value) {
  if (!Array.isArray(value)) return undefined
  const allowed = new Set([
    'capability_id',
    'label',
    'reason',
    'confidence',
    'matched_platforms',
    'matched_actions',
    'matched_objects',
    'matched_outputs',
    'risk_summary',
    'requires_approval',
  ])
  const matches = []
  for (const item of value.slice(0, 8)) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    const picked = {}
    for (const key of Object.keys(item)) {
      if (!allowed.has(key) || isForbiddenPublicKey(key)) continue
      const descriptor = Object.getOwnPropertyDescriptor(item, key)
      if (!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'value')) continue
      const next = sanitizeLifecycleFreeform(descriptor.value)
      if (next !== undefined) picked[key] = next
    }
    if (picked.capability_id) matches.push(picked)
  }
  return matches.length ? matches : undefined
}

function sanitizeCapabilityMatchSummary(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
  const allowed = new Set([
    'trace_id',
    'session_id',
    'turn_id',
    'goal_id',
    'kind',
    'title',
    'summary',
    'fit',
    'confidence',
    'catalog_revision',
    'missing_capabilities',
    'requires_approval',
    'items',
  ])
  const result = {}
  for (const key of Object.keys(value)) {
    if (key === 'matches') {
      const matches = sanitizeCapabilityMatches(value[key])
      if (matches) result.matches = matches
      continue
    }
    if (!allowed.has(key) || isForbiddenPublicKey(key)) continue
    const descriptor = Object.getOwnPropertyDescriptor(value, key)
    if (!descriptor || !Object.prototype.hasOwnProperty.call(descriptor, 'value')) continue
    if (key === 'items') {
      if (!Array.isArray(descriptor.value)) continue
      result.items = descriptor.value
        .slice(0, 100)
        .filter(item => item && typeof item === 'object' && !Array.isArray(item))
        .map(item => sanitizeLifecyclePayload(item))
      continue
    }
    const next = sanitizeLifecycleFreeform(descriptor.value)
    if (next !== undefined) result[key] = next
  }
  return result
}

function sanitizeExploreReviewPayload(value) {
  const safePayload = value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  const picked = pickPublicKeys(safePayload, PUBLIC_PAYLOAD_KEYS)
  if (Array.isArray(safePayload.choices)) {
    picked.choices = safePayload.choices
      .map(item => String(item || '').trim())
      .filter(choice => PUBLIC_EXPLORE_CHOICES.has(choice))
  } else {
    delete picked.choices
  }
  if (typeof safePayload.solidify_available === 'boolean') {
    picked.solidify_available = safePayload.solidify_available
  } else {
    delete picked.solidify_available
  }
  return picked
}

function sanitizeResultFiles(value) {
  if (!Array.isArray(value)) return undefined
  const files = []
  for (const item of value) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    const outputRef = String(item.output_ref || item.outputRef || '').trim()
    if (!outputRef) continue
    const card = {
      output_ref: outputRef,
      filename: String(item.filename || item.label || 'result').slice(0, 240),
      label: String(item.label || item.filename || '结果文件').slice(0, 240),
      kind: String(item.kind || 'file').slice(0, 40),
      size_bytes: Math.max(0, Number(item.size_bytes || item.sizeBytes || 0) || 0),
    }
    if (item.adapter_id) card.adapter_id = String(item.adapter_id).slice(0, 120)
    if (item.task_id) card.task_id = String(item.task_id).slice(0, 120)
    files.push(card)
    if (files.length >= 50) break
  }
  return files.length ? files : undefined
}

function sanitizeWorkspaceDiffFiles(value) {
  if (!Array.isArray(value)) return undefined
  const files = []
  for (const item of value.slice(0, 50)) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    const filePath = String(item.path || '').trim()
    if (!isSafeRelativeWorkspacePath(filePath)) continue
    const row = {
      path: filePath,
      operation: String(item.operation || '').slice(0, 40),
      lines_added: Math.max(0, Number(item.lines_added || 0) || 0),
      lines_removed: Math.max(0, Number(item.lines_removed || 0) || 0),
    }
    for (const key of ['old_hash', 'new_hash']) {
      const hash = String(item[key] || '')
      if (/^[0-9a-f]{64}$/.test(hash)) row[key] = hash
    }
    const disposition = String(item.rollback_disposition || '')
    if (['restored', 'refused_diverged', 'blocked'].includes(disposition)) {
      row.rollback_disposition = disposition
    }
    files.push(row)
  }
  return files.length ? files : undefined
}

function sanitizeParamsSummary(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const result = {}
  for (const key of Object.keys(value).slice(0, 40)) {
    if (isForbiddenPublicKey(key)) continue
    const raw = value[key]
    if (raw === null || typeof raw === 'string' || typeof raw === 'number' || typeof raw === 'boolean') {
      const text = raw === null ? '' : String(raw)
      const sanitized = sanitizePublicString(text)
      result[key] = sanitized.length > 240 ? `${sanitized.slice(0, 237)}...` : sanitized
    } else if (Array.isArray(raw)) {
      result[key] = `[列表 ${raw.length} 项]`
    } else if (typeof raw === 'object') {
      result[key] = `[对象 ${Object.keys(raw).length} 键]`
    }
  }
  return Object.keys(result).length ? result : undefined
}

function normalizePayloadForRenderer(type, payload = {}) {
  const safePayload = payload && typeof payload === 'object' ? payload : {}
  const eventType = String(type || '')
  if (eventType === 'approval_required') {
    const picked = pickPublicKeys(safePayload, PUBLIC_APPROVAL_PAYLOAD_KEYS)
    if (safePayload.params !== undefined) {
      const params = sanitizeParamsSummary(safePayload.params)
      if (params) picked.params = params
    }
    return picked
  }
  if (eventType === 'result_files') {
    const picked = pickPublicKeys(safePayload, PUBLIC_PAYLOAD_KEYS)
    const files = sanitizeResultFiles(safePayload.files)
    if (files) picked.files = files
    return picked
  }
  if (eventType === 'workspace_diff') {
    const picked = pickPublicKeys(safePayload, PUBLIC_PAYLOAD_KEYS)
    const files = sanitizeWorkspaceDiffFiles(safePayload.files)
    if (files) picked.files = files
    else delete picked.files
    if (typeof safePayload.rollback_available === 'boolean') picked.rollback_available = safePayload.rollback_available
    else delete picked.rollback_available
    const status = String(safePayload.rollback_status || '')
    if (['available', 'restored', 'partial_refused', 'blocked', 'unavailable'].includes(status)) {
      picked.rollback_status = status
    } else {
      delete picked.rollback_status
    }
    for (const key of ['restored_count', 'refused_count']) {
      if (safePayload[key] !== undefined) picked[key] = Math.max(0, Number(safePayload[key] || 0) || 0)
    }
    return picked
  }
  if (eventType === 'run_failed') {
    const picked = pickPublicKeys(safePayload, PUBLIC_RUN_FAILURE_PAYLOAD_KEYS)
    if (safePayload.can_request_control !== undefined) {
      picked.can_request_control = Boolean(safePayload.can_request_control)
    }
    const takeoverReason = String(safePayload.takeover_reason || '').trim()
    if (PUBLIC_TAKEOVER_REASONS.has(takeoverReason)) picked.takeover_reason = takeoverReason
    else delete picked.takeover_reason
    return picked
  }
  if (eventType === 'tool_result' || eventType === 'tool_finished') {
    const picked = pickPublicKeys(safePayload, PUBLIC_PAYLOAD_KEYS)
    delete picked.result
    if (safePayload.result_count !== undefined) {
      picked.result_count = Math.max(0, Number(safePayload.result_count) || 0)
    }
    if (safePayload.returned_count !== undefined) {
      picked.returned_count = Math.max(0, Number(safePayload.returned_count) || 0)
    }
    if (safePayload.truncated !== undefined) {
      picked.truncated = Boolean(safePayload.truncated)
    }
    const topHits = sanitizeTopHits(safePayload.top_hits)
    if (topHits) picked.top_hits = topHits
    const summary = sanitizeToolSummary(safePayload.summary)
    if (summary) picked.summary = summary
    return picked
  }
  if (eventType === 'capability_match_summary') {
    return sanitizeCapabilityMatchSummary(safePayload)
  }
  if (eventType === 'schedule_preview' || eventType === 'schedule_summary' || eventType === 'schedule_review' || eventType === 'heartbeat_status') {
    return sanitizeScheduleHeartbeatPayload(safePayload)
  }
  if (eventType === 'explore_binding_acquired' || eventType === 'explore_binding_released' || eventType === 'explore_binding_release_blocked') {
    return sanitizeExploreBindingPayload(safePayload)
  }
  if (EXPLORE_REVIEW_EVENT_TYPES.has(eventType)) {
    return sanitizeExploreReviewPayload(safePayload)
  }
  if (LIFECYCLE_EVENT_TYPES.has(eventType)) {
    return sanitizeLifecyclePayload(safePayload)
  }
  if (KNOWN_EVENT_TYPES.has(eventType)) {
    return pickPublicKeys(safePayload, PUBLIC_PAYLOAD_KEYS)
  }
  return toCloneSafeValue(safePayload) || {}
}

function sanitizeTopHits(value) {
  if (!Array.isArray(value)) return undefined
  const hits = []
  for (const item of value.slice(0, 12)) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue
    const adapterId = String(item.adapter_id || item.adapterId || '').trim()
    const taskId = String(item.task_id || item.taskId || '').trim()
    if (!adapterId || !taskId) continue
    const hit = {
      adapter_id: adapterId.slice(0, 120),
      task_id: taskId.slice(0, 120),
      adapter_name: String(item.adapter_name || item.adapterName || adapterId).slice(0, 160),
      task_name: String(item.task_name || item.taskName || taskId).slice(0, 160),
    }
    if (item.score !== undefined && item.score !== null) {
      hit.score = Number(item.score) || 0
    }
    hits.push(hit)
  }
  return hits.length ? hits : undefined
}

function sanitizeToolSummary(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const result = {}
  if (value.result_count !== undefined) result.result_count = Math.max(0, Number(value.result_count) || 0)
  if (value.returned_count !== undefined) result.returned_count = Math.max(0, Number(value.returned_count) || 0)
  if (value.truncated !== undefined) result.truncated = Boolean(value.truncated)
  if (value.message) result.message = String(value.message).slice(0, 500)
  if (value.status) result.status = String(value.status).slice(0, 80)
  if (value.success !== undefined) result.success = Boolean(value.success)
  if (value.run_ref) result.run_ref = String(value.run_ref).slice(0, 120)
  const topHits = sanitizeTopHits(value.top_hits)
  if (topHits) result.top_hits = topHits
  return Object.keys(result).length ? result : undefined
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
