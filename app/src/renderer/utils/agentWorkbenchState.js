export const DEFAULT_AGENT_MODEL = Object.freeze({ provider_id: '1xm', model_id: 'gpt-5.6-terra' })
export const AGENT_WORKBENCH_STORAGE_KEY = 'crawshrimp.agent.workbench.v1'
const MAX_PERSISTED_SESSIONS = 40
const MAX_PERSISTED_MESSAGES_PER_SESSION = 200

export function emptyAgentWorkbenchState() {
  const session = createSessionState('local-agent-session')
  return {
    mode: 'auto',
    model: { ...DEFAULT_AGENT_MODEL },
    providers: [],
    selectedSessionId: session.sessionId,
    sessions: { [session.sessionId]: session },
    // Explicit insertion order so new chats always append at the strip end.
    sessionOrder: [session.sessionId],
    lastSequence: 0,
    messages: session.messages,
    steps: session.steps,
    pendingApproval: null,
    runStatus: 'idle',
    composer: { draft: '', submitting: false, error: '' },
    connection: { loading: false, empty: false, error: '', reconnecting: false },
  }
}

export function createSessionState(sessionId, patch = {}) {
  return {
    sessionId: String(sessionId || 'local-agent-session'),
    title: patch.title || '新会话',
    turnId: patch.turnId || '',
    browser_binding_id: String(patch.browser_binding_id || patch.browserBindingId || ''),
    lastSequence: Number(patch.lastSequence || 0) || 0,
    createdAt: Number(patch.createdAt || Date.now()) || Date.now(),
    runStatus: patch.runStatus || 'idle',
    approvalStatus: patch.approvalStatus || 'idle',
    messages: Array.isArray(patch.messages) ? patch.messages : [],
    steps: Array.isArray(patch.steps) ? patch.steps : [],
    pendingApproval: patch.pendingApproval || null,
    turnCursors: patch.turnCursors && typeof patch.turnCursors === 'object' ? { ...patch.turnCursors } : {},
    seenSequences: new Set(Array.isArray(patch.seenSequences) ? patch.seenSequences.map(String) : []),
  }
}

export function buildStartTurnDto(state, text, attachmentIds = []) {
  const content = String(text || '').trim()
  const mode = normalizeMode(state?.mode)
  const model = normalizeModelRef(state?.model)
  return {
    content,
    mode,
    provider_id: model.provider_id,
    model_id: model.model_id,
    model,
    attachment_ids: normalizeAttachmentIds(attachmentIds),
    messages: [{ role: 'user', content }],
  }
}

export function buildLocalApprovalDecisionEvent(approvalId, decision, target = {}) {
  return {
    sequence: 0,
    session_id: String(target.sessionId || target.session_id || '').trim(),
    turn_id: String(target.turnId || target.turn_id || '').trim(),
    event_id: `local-approval-${String(approvalId || '').trim() || 'unknown'}`,
    type: 'approval_decided',
    payload: {
      approval_id: String(approvalId || '').trim(),
      decision: normalizeApprovalDecision(decision),
      local_only: true,
    },
  }
}

export function routeAgentEventsForTurn(events = [], target = {}) {
  const sessionId = String(target.sessionId || target.session_id || '').trim()
  const turnId = String(target.turnId || target.turn_id || '').trim()
  if (!sessionId || !turnId) return Array.isArray(events) ? events : []
  return (Array.isArray(events) ? events : []).map((event = {}) => {
    const eventTurnId = String(event.turn_id || event.turnId || '').trim()
    if (eventTurnId && eventTurnId !== turnId) {
      throw new Error(`agent event turn mismatch: expected ${turnId}, got ${eventTurnId}`)
    }
    const eventSessionId = String(event.session_id || event.sessionId || '').trim()
    if (eventSessionId && eventSessionId !== sessionId) {
      throw new Error(`agent event session mismatch: expected ${sessionId}, got ${eventSessionId}`)
    }
    if (eventSessionId) return event
    return { ...event, session_id: sessionId }
  })
}

export function selectAgentSession(state, sessionId) {
  const safeSessionId = String(sessionId || '').trim() || 'local-agent-session'
  const sessions = { ...(state.sessions || {}) }
  const existed = Boolean(sessions[safeSessionId])
  const session = sessions[safeSessionId] || createSessionState(safeSessionId)
  sessions[safeSessionId] = session
  const sessionOrder = existed
    ? normalizeSessionOrder(state.sessionOrder, sessions)
    : appendSessionOrder(state.sessionOrder, sessions, safeSessionId)
  return projectSelectedState({
    ...state,
    selectedSessionId: safeSessionId,
    sessions,
    sessionOrder,
  })
}

export function isLocalAgentSessionId(sessionId) {
  return String(sessionId || '').trim().startsWith('local-')
}

export function createLocalAgentSessionId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `local-${crypto.randomUUID()}`
  }
  return `local-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

/**
 * Upgrade a client-only local session placeholder to a Gateway session id in place.
 * Prevents "blank local chip forever + chat lives in a brand new chip" on first send.
 */
export function promoteLocalSession(state, localSessionId, serverSessionId) {
  const fromId = String(localSessionId || '').trim()
  const toId = String(serverSessionId || '').trim()
  if (!toId) throw new Error('server session id is required')
  if (!fromId || fromId === toId) {
    return selectAgentSession(state, toId)
  }

  const sessions = { ...(state.sessions || {}) }
  const source = cloneSession(sessions[fromId] || createSessionState(fromId))
  const existingTarget = sessions[toId] ? cloneSession(sessions[toId]) : null

  // Prefer source messages when promoting; merge if server session already had history.
  const promoted = createSessionState(toId, {
    ...source,
    sessionId: toId,
    title: source.title || existingTarget?.title || '新会话',
    turnId: source.turnId || existingTarget?.turnId || '',
    browser_binding_id: source.browser_binding_id || existingTarget?.browser_binding_id || '',
    lastSequence: Math.max(Number(source.lastSequence || 0) || 0, Number(existingTarget?.lastSequence || 0) || 0),
    createdAt: Number(source.createdAt || existingTarget?.createdAt || Date.now()) || Date.now(),
    runStatus: source.runStatus || existingTarget?.runStatus || 'idle',
    approvalStatus: source.approvalStatus || existingTarget?.approvalStatus || 'idle',
    messages: mergeMessages(existingTarget?.messages, source.messages),
    steps: mergeById(existingTarget?.steps, source.steps),
    pendingApproval: source.pendingApproval || existingTarget?.pendingApproval || null,
    turnCursors: { ...(existingTarget?.turnCursors || {}), ...(source.turnCursors || {}) },
    seenSequences: [
      ...((existingTarget?.seenSequences && Array.from(existingTarget.seenSequences)) || []),
      ...((source.seenSequences && Array.from(source.seenSequences)) || []),
    ],
  })

  sessions[toId] = promoted
  if (isLocalAgentSessionId(fromId)) delete sessions[fromId]

  // Keep the promoted chip in the same strip slot; only swap the id.
  const sessionOrder = replaceSessionOrderId(state.sessionOrder, fromId, toId, sessions)

  return projectSelectedState({
    ...state,
    selectedSessionId: toId,
    sessions,
    sessionOrder,
  })
}

export function openNewAgentSession(state, sessionId = createLocalAgentSessionId()) {
  const safeSessionId = String(sessionId || createLocalAgentSessionId()).trim() || createLocalAgentSessionId()
  const sessions = { ...(state.sessions || {}) }
  const isNew = !sessions[safeSessionId]
  if (isNew) {
    sessions[safeSessionId] = createSessionState(safeSessionId, {
      title: nextSessionTitle(sessions),
    })
  }
  const sessionOrder = isNew
    ? appendSessionOrder(state.sessionOrder, sessions, safeSessionId)
    : normalizeSessionOrder(state.sessionOrder, sessions)
  return projectSelectedState({
    ...state,
    selectedSessionId: safeSessionId,
    sessions,
    sessionOrder,
  })
}

export function closeAgentSession(state, sessionId) {
  const safeSessionId = String(sessionId || '').trim()
  const sessions = { ...(state.sessions || {}) }
  if (!safeSessionId || !sessions[safeSessionId]) {
    return projectSelectedState(state)
  }

  delete sessions[safeSessionId]
  let sessionOrder = normalizeSessionOrder(state.sessionOrder, sessions)
  if (Object.keys(sessions).length === 0) {
    const nextId = createLocalAgentSessionId()
    sessions[nextId] = createSessionState(nextId, { title: '新会话' })
    sessionOrder = [nextId]
    return projectSelectedState({
      ...state,
      selectedSessionId: nextId,
      sessions,
      sessionOrder,
    })
  }

  const selected = state.selectedSessionId === safeSessionId
    ? sessionOrder[sessionOrder.length - 1]
    : state.selectedSessionId
  return projectSelectedState({
    ...state,
    selectedSessionId: sessions[selected] ? selected : sessionOrder[sessionOrder.length - 1],
    sessions,
    sessionOrder,
  })
}

export function listAgentSessions(state) {
  const sessions = state?.sessions || {}
  const order = normalizeSessionOrder(state?.sessionOrder, sessions)
  return order.map(sessionId => cloneSession(sessions[sessionId])).filter(Boolean)
}

function nextSessionTitle(sessions = {}) {
  const count = Object.keys(sessions || {}).length + 1
  return count <= 1 ? '新会话' : `新会话 ${count}`
}

function normalizeSessionOrder(order, sessions = {}) {
  const seen = new Set()
  const next = []
  for (const raw of Array.isArray(order) ? order : []) {
    const id = String(raw || '').trim()
    if (!id || seen.has(id) || !sessions[id]) continue
    seen.add(id)
    next.push(id)
  }
  // Append any sessions missing from the order list (legacy state recovery).
  for (const id of Object.keys(sessions || {})) {
    if (seen.has(id)) continue
    seen.add(id)
    next.push(id)
  }
  return next
}

function appendSessionOrder(order, sessions, sessionId) {
  const id = String(sessionId || '').trim()
  const next = normalizeSessionOrder(order, sessions)
  if (!id || !sessions[id]) return next
  if (next.includes(id)) return next
  next.push(id)
  return next
}

function replaceSessionOrderId(order, fromId, toId, sessions) {
  const from = String(fromId || '').trim()
  const to = String(toId || '').trim()
  const base = Array.isArray(order) ? order.map(String) : []
  let replaced = false
  const next = []
  for (const id of base) {
    if (id === from) {
      if (to && sessions[to] && !next.includes(to)) next.push(to)
      replaced = true
      continue
    }
    if (id === to) {
      if (sessions[to] && !next.includes(to)) next.push(to)
      continue
    }
    if (sessions[id] && !next.includes(id)) next.push(id)
  }
  if (!replaced && to && sessions[to] && !next.includes(to)) next.push(to)
  return normalizeSessionOrder(next, sessions)
}

function mergeById(primary = [], secondary = []) {
  const map = new Map()
  for (const item of [...(primary || []), ...(secondary || [])]) {
    if (!item?.id) continue
    map.set(item.id, item)
  }
  return Array.from(map.values())
}

function mergeMessages(primary = [], secondary = []) {
  return mergeById(primary, secondary)
}

export function reduceAgentEvents(state, events = []) {
  const base = projectSelectedState(state || emptyAgentWorkbenchState())
  let next = base
  for (const rawEvent of Array.isArray(events) ? events : []) {
    next = reduceAgentEvent(next, rawEvent || {})
  }
  return projectSelectedState(next)
}

export function updateAgentModel(state, model = {}) {
  return {
    ...state,
    model: {
      provider_id: String(model.provider_id || state.model?.provider_id || DEFAULT_AGENT_MODEL.provider_id),
      model_id: String(model.model_id || state.model?.model_id || DEFAULT_AGENT_MODEL.model_id),
    },
  }
}

export function applyTurnQueued(state, sessionId, turn = {}, userContent) {
  const safeSessionId = String(sessionId || state?.selectedSessionId || '').trim() || 'local-agent-session'
  const sessions = { ...(state.sessions || {}) }
  const current = cloneSession(sessions[safeSessionId] || createSessionState(safeSessionId))
  current.turnId = String(turn.turn_id || turn.turnId || current.turnId || '')
  current.runStatus = String(turn.status || turn.state || 'queued')
  const attachmentCount = Math.max(0, Number(turn.attachment_summary?.count || turn.attachmentSummary?.count || 0) || 0)
  const text = String(userContent || '').trim() || (attachmentCount > 0 ? `已发送 ${attachmentCount} 个附件` : '')
  if (text && current.turnId) {
    const id = `user-${current.turnId}`
    if (!current.messages.some(message => message.id === id)) {
      current.messages.push({
        id,
        role: 'user',
        text,
        sequence: 0,
      })
    }
    if (!current.title || current.title === '新会话' || /^新会话\s+\d+$/.test(current.title)) {
      current.title = deriveSessionTitle(text)
    }
  }
  sessions[safeSessionId] = current
  return projectSelectedState({
    ...state,
    selectedSessionId: safeSessionId,
    sessions,
  })
}

function deriveSessionTitle(text) {
  const compact = String(text || '').replace(/\s+/g, ' ').trim()
  if (!compact) return '新会话'
  return compact.length > 18 ? `${compact.slice(0, 18)}…` : compact
}

function reduceAgentEvent(state, event) {
  const sequence = Number(event.sequence || 0) || 0
  const sessionId = String(event.session_id || event.sessionId || state.selectedSessionId || 'local-agent-session')
  const sessions = { ...(state.sessions || {}) }
  const current = cloneSession(sessions[sessionId] || createSessionState(sessionId))
  const turnId = String(event.turn_id || event.turnId || current.turnId || '')
  const sequenceKey = turnSequenceKey(turnId, sequence)
  if (sequence > 0 && current.seenSequences.has(sequenceKey)) {
    sessions[sessionId] = current
    return { ...state, sessions }
  }
  if (sequence > 0) {
    current.seenSequences.add(sequenceKey)
    current.turnCursors[turnId || '__session__'] = Math.max(current.turnCursors[turnId || '__session__'] || 0, sequence)
  }
  current.lastSequence = Math.max(current.lastSequence || 0, sequence)
  current.turnId = turnId

  const type = String(event.type || event.event_type || '').trim()
  const payload = event.payload && typeof event.payload === 'object' ? event.payload : {}
  if (type === 'message_delta' || type === 'message' || type === 'assistant_message') {
    appendMessage(current, event, payload)
  } else if (
    type === 'step_started'
    || type === 'step_completed'
    || type === 'tool_call'
    || type === 'tool_result'
    || type === 'tool_started'
    || type === 'tool_finished'
  ) {
    appendStep(current, event, payload, type)
  } else if (type === 'browser_workspace_request') {
    current.uiHints = {
      ...(current.uiHints && typeof current.uiHints === 'object' ? current.uiHints : {}),
      expandBrowserPanel: payload.expand !== false,
      launchChromeRequired: Boolean(payload.launch_required || payload.launchChromeRequired),
      browserHint: String(payload.message || ''),
      browserHintAt: Date.now(),
    }
  } else if (type === 'approval_required') {
    const evidence = normalizeApprovalEvidence(payload)
    const bindingId = normalizeBindingId(payload)
    if (bindingId) current.browser_binding_id = bindingId
    current.pendingApproval = {
      approval_id: String(payload.approval_id || payload.id || ''),
      title: payload.title || payload.name || '需要确认后继续',
      description: payload.description || payload.summary || '',
      risk: payload.risk || payload.risk_level || 'L2',
      ...payload,
      ...(evidence ? { evidence } : {}),
    }
    current.approvalStatus = 'pending'
  } else if (type === 'approval_decided' || type === 'approval_resolved') {
    const approvalId = String(payload.approval_id || payload.id || '')
    if (!approvalId || current.pendingApproval?.approval_id === approvalId) current.pendingApproval = null
    current.approvalStatus = payload.decision || payload.status || 'decided'
  } else if (type === 'run_status' || type === 'turn_status') {
    const bindingId = normalizeBindingId(payload)
    if (bindingId) current.browser_binding_id = bindingId
    current.runStatus = String(payload.status || payload.state || current.runStatus || 'idle')
    if (isTerminalRunStatus(current.runStatus)) current.browser_binding_id = ''
  } else if (isBindingLifecycleClearEvent(type, payload)) {
    current.browser_binding_id = ''
  } else if (type === 'error') {
    current.runStatus = 'failed'
    current.browser_binding_id = ''
    appendMessage(current, event, { text: payload.message || payload.error || '智能体运行失败', role: 'system' })
  }

  sessions[sessionId] = current
  return {
    ...state,
    sessions,
    lastSequence: Math.max(state.lastSequence || 0, current.lastSequence || 0),
  }
}

function cloneSession(session) {
  return {
    ...session,
    messages: [...(session.messages || [])],
    steps: [...(session.steps || [])],
    turnCursors: { ...(session.turnCursors || {}) },
    seenSequences: new Set(session.seenSequences || []),
  }
}

function turnSequenceKey(turnId, sequence) {
  return `${String(turnId || '__session__')}:${Number(sequence || 0) || 0}`
}

function normalizeApprovalEvidence(payload = {}) {
  const nested = payload.evidence && typeof payload.evidence === 'object'
    ? payload.evidence
    : payload.approval_evidence && typeof payload.approval_evidence === 'object'
      ? payload.approval_evidence
      : null
  if (nested) return nested
  const artifactUrl = String(payload.evidence_url || payload.safe_evidence_url || '').trim()
  if (!artifactUrl && !payload.evidence_hash && !payload.url && !payload.captured_at) return null
  return {
    artifact_hash: payload.evidence_hash || payload.artifact_hash || '',
    artifact_url: artifactUrl.startsWith('/agent/approval-evidence/') ? artifactUrl : '',
    url: payload.url || '',
    captured_at: payload.captured_at || '',
  }
}

function normalizeModelRef(model = {}) {
  return {
    provider_id: String(model?.provider_id || DEFAULT_AGENT_MODEL.provider_id),
    model_id: String(model?.model_id || DEFAULT_AGENT_MODEL.model_id),
  }
}

function normalizeMode(mode) {
  // auto/ask/manual = approval preference only (not execution/authoring mode).
  const safeMode = String(mode || 'auto').trim()
  if (['auto', 'ask', 'manual'].includes(safeMode)) return safeMode
  // Legacy Spec modes still accepted; treat as auto preference until author phase.
  if (safeMode === '执行' || safeMode === '编写') return 'auto'
  return 'auto'
}

function normalizeAttachmentIds(attachmentIds = []) {
  return Array.from(new Set(
    (Array.isArray(attachmentIds) ? attachmentIds : [])
      .map(item => String(item || '').trim())
      .filter(Boolean)
  ))
}

function normalizeApprovalDecision(decision) {
  const safeDecision = String(decision || '')
  return ['allow_once', 'allow_session', 'reject'].includes(safeDecision) ? safeDecision : 'reject'
}

function normalizeBindingId(payload = {}) {
  return String(payload.browser_binding_id || payload.browserBindingId || payload.binding_id || '').trim()
}

function isTerminalRunStatus(status) {
  return [
    'completed',
    'complete',
    'succeeded',
    'success',
    'failed',
    'failure',
    'error',
    'cancelled',
    'canceled',
    'aborted',
    'interrupted',
    'rejected',
    'expired',
  ].includes(String(status || '').trim().toLowerCase())
}

function isBindingLifecycleClearEvent(type, payload = {}) {
  if (['browser_binding_released', 'browser_binding_invalid', 'binding_released', 'binding_invalid'].includes(type)) return true
  const state = String(payload.state || payload.status || '').trim()
  return ['browser_binding_status', 'binding_status'].includes(type) && ['released', 'invalid'].includes(state)
}

export function currentTurnCursor(state, target = {}) {
  const sessionId = target.sessionId || target.session_id || state?.selectedSessionId || Object.keys(state?.sessions || {})[0] || 'local-agent-session'
  const session = state?.sessions?.[sessionId]
  const turnId = target.turnId || target.turn_id || session?.turnId || '__session__'
  return Number(session?.turnCursors?.[turnId] || 0) || 0
}

function appendMessage(session, event, payload) {
  const text = readMessageText(payload)
  if (!text) return
  const id = String(payload.message_id || event.event_id || `msg-${event.sequence || session.messages.length + 1}`)
  const role = String(payload.role || 'assistant')
  const existing = session.messages.find(item => item.id === id)
  if (existing && String(event.type) === 'message_delta') {
    existing.text = `${existing.text || ''}${text}`
    return
  }
  session.messages.push({ id, role, text, sequence: Number(event.sequence || 0) || 0 })
}

function readMessageText(payload = {}) {
  for (const field of ['delta', 'text', 'content']) {
    if (Object.prototype.hasOwnProperty.call(payload, field) && payload[field] !== undefined && payload[field] !== null) {
      return String(payload[field])
    }
  }
  return ''
}

function appendStep(session, event, payload, type) {
  const toolCall = payload.toolCall && typeof payload.toolCall === 'object'
    ? payload.toolCall
    : (payload.tool_call && typeof payload.tool_call === 'object' ? payload.tool_call : {})
  const id = String(
    payload.step_id
    || payload.tool_call_id
    || toolCall.id
    || event.event_id
    || `step-${event.sequence || session.steps.length + 1}`,
  )
  const label = String(
    payload.label
    || payload.name
    || toolCall.name
    || payload.tool
    || type,
  )
  const existing = session.steps.find(item => item.id === id)
  if (existing) {
    existing.status = payload.status || type
    existing.detail = payload.detail || payload.summary || existing.detail || ''
    existing.label = label || existing.label
    return
  }
  session.steps.push({
    id,
    label,
    status: payload.status || type,
    detail: payload.detail || payload.summary || '',
    code: payload.code || payload.capability || toolCall.name || '',
  })
}

function projectSelectedState(state) {
  const sessions = { ...(state.sessions || {}) }
  let sessionOrder = normalizeSessionOrder(state.sessionOrder, sessions)
  let sessionId = state.selectedSessionId || sessionOrder[0] || Object.keys(sessions)[0] || 'local-agent-session'
  if (!sessions[sessionId]) {
    sessions[sessionId] = createSessionState(sessionId)
    sessionOrder = appendSessionOrder(sessionOrder, sessions, sessionId)
  }
  const session = sessions[sessionId]
  return {
    ...state,
    selectedSessionId: sessionId,
    sessions,
    sessionOrder,
    lastSequence: session.lastSequence || state.lastSequence || 0,
    messages: session.messages || [],
    steps: session.steps || [],
    pendingApproval: session.pendingApproval || null,
    runStatus: session.runStatus || 'idle',
  }
}

export function serializeWorkbenchSessions(state) {
  const order = normalizeSessionOrder(state?.sessionOrder, state?.sessions || {})
    .slice(-MAX_PERSISTED_SESSIONS)
  const sessions = {}
  for (const sessionId of order) {
    const session = state?.sessions?.[sessionId]
    if (!session) continue
    const messages = Array.isArray(session.messages)
      ? session.messages.slice(-MAX_PERSISTED_MESSAGES_PER_SESSION).map(message => ({
          id: String(message.id || ''),
          role: String(message.role || 'assistant'),
          text: String(message.text || '').slice(0, 20000),
          sequence: Number(message.sequence || 0) || 0,
        }))
      : []
    sessions[sessionId] = {
      sessionId: String(session.sessionId || sessionId),
      title: String(session.title || '新会话').slice(0, 80),
      turnId: String(session.turnId || ''),
      browser_binding_id: String(session.browser_binding_id || ''),
      lastSequence: Number(session.lastSequence || 0) || 0,
      createdAt: Number(session.createdAt || Date.now()) || Date.now(),
      runStatus: String(session.runStatus || 'idle'),
      approvalStatus: String(session.approvalStatus || 'idle'),
      messages,
      steps: Array.isArray(session.steps) ? session.steps.slice(-50) : [],
      pendingApproval: null,
      turnCursors: session.turnCursors && typeof session.turnCursors === 'object' ? { ...session.turnCursors } : {},
      seenSequences: Array.from(session.seenSequences || []).slice(-500),
    }
  }
  return {
    version: 1,
    selectedSessionId: sessions[state?.selectedSessionId] ? state.selectedSessionId : order[order.length - 1] || '',
    sessionOrder: order,
    sessions,
    mode: normalizeMode(state?.mode),
    model: normalizeModelRef(state?.model),
  }
}

export function hydrateWorkbenchSessions(raw, base = emptyAgentWorkbenchState()) {
  const payload = raw && typeof raw === 'object' ? raw : {}
  const sessions = {}
  const sourceSessions = payload.sessions && typeof payload.sessions === 'object' ? payload.sessions : {}
  for (const [sessionId, value] of Object.entries(sourceSessions)) {
    if (!value || typeof value !== 'object') continue
    sessions[sessionId] = createSessionState(sessionId, {
      title: value.title,
      turnId: value.turnId,
      browser_binding_id: value.browser_binding_id || value.browserBindingId,
      lastSequence: value.lastSequence,
      createdAt: value.createdAt,
      runStatus: value.runStatus,
      approvalStatus: value.approvalStatus,
      messages: value.messages,
      steps: value.steps,
      pendingApproval: null,
      turnCursors: value.turnCursors,
      seenSequences: value.seenSequences,
    })
  }
  if (Object.keys(sessions).length === 0) return projectSelectedState(base)
  const sessionOrder = normalizeSessionOrder(payload.sessionOrder, sessions)
  const selectedSessionId = sessions[payload.selectedSessionId]
    ? payload.selectedSessionId
    : sessionOrder[sessionOrder.length - 1]
  return projectSelectedState({
    ...base,
    mode: normalizeMode(payload.mode || base.mode),
    model: normalizeModelRef(payload.model || base.model),
    selectedSessionId,
    sessions,
    sessionOrder,
  })
}

export function loadWorkbenchSessions(storage = globalThis.localStorage) {
  try {
    const raw = storage?.getItem?.(AGENT_WORKBENCH_STORAGE_KEY)
    if (!raw) return null
    return hydrateWorkbenchSessions(JSON.parse(raw))
  } catch {
    return null
  }
}

export function saveWorkbenchSessions(state, storage = globalThis.localStorage) {
  try {
    if (!storage?.setItem) return false
    storage.setItem(AGENT_WORKBENCH_STORAGE_KEY, JSON.stringify(serializeWorkbenchSessions(state)))
    return true
  } catch {
    return false
  }
}
