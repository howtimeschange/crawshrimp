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
    messages: normalizeSessionMessages(patch.messages),
    steps: Array.isArray(patch.steps) ? patch.steps : [],
    resultFiles: Array.isArray(patch.resultFiles) ? patch.resultFiles : [],
    pendingApproval: patch.pendingApproval || null,
    exploreReview: normalizeExploreReview(patch.exploreReview),
    permissions: Array.isArray(patch.permissions) ? patch.permissions : [],
    shellTasks: Array.isArray(patch.shellTasks) ? patch.shellTasks : [],
    workspaceDiffs: Array.isArray(patch.workspaceDiffs) ? patch.workspaceDiffs : [],
    scheduleCards: Array.isArray(patch.scheduleCards) ? patch.scheduleCards.map(normalizeScheduleCard).filter(Boolean) : [],
    heartbeatCards: Array.isArray(patch.heartbeatCards) ? patch.heartbeatCards.map(normalizeHeartbeatCard).filter(Boolean) : [],
    pendingAnalysisSource: normalizeAnalysisSource(patch.pendingAnalysisSource),
    runFailure: normalizeRunFailure(patch.runFailure),
    turnCursors: patch.turnCursors && typeof patch.turnCursors === 'object' ? { ...patch.turnCursors } : {},
    seenSequences: new Set(Array.isArray(patch.seenSequences) ? patch.seenSequences.map(String) : []),
    timeline: normalizeTimeline(patch.timeline, patch),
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
      const message = {
        id,
        role: 'user',
        text,
        sequence: 0,
      }
      current.messages.push(message)
      upsertTimelineItem(current, {
        id,
        sequence: 0,
        turnId: current.turnId,
        kind: 'message',
        eventType: 'user_message',
        payload: message,
        order: timelineOrderForEvent({ event_id: id }, message, current.turnId, 0, id, 'user_message'),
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
  const eventId = timelineEventId(event, turnId, current)
  if (eventId && current.timeline.some(item => item.id === eventId)) {
    sessions[sessionId] = current
    return { ...state, sessions }
  }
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
    appendMessage(current, event, payload, turnId)
  } else if (
    type === 'step_started'
    || type === 'step_completed'
    || type === 'tool_call'
    || type === 'tool_result'
    || type === 'tool_started'
    || type === 'tool_finished'
    || type === 'intent_plan'
    || type === 'capability_match'
  ) {
    appendStep(current, event, payload, type)
  } else if (type === 'browser_workspace_request') {
    const bindingId = normalizeBindingId(payload)
    if (bindingId) current.browser_binding_id = bindingId
    current.uiHints = {
      ...(current.uiHints && typeof current.uiHints === 'object' ? current.uiHints : {}),
      expandBrowserPanel: payload.expand !== false,
      launchChromeRequired: Boolean(payload.launch_required || payload.launchChromeRequired),
      browserHint: String(payload.message || ''),
      browserHintAt: Date.now(),
      ...(bindingId ? { browserBindingId: bindingId } : {}),
    }
  } else if (type === 'result_files') {
    appendResultFiles(current, payload, event, turnId)
  } else if (type === 'analysis_source') {
    current.pendingAnalysisSource = normalizeAnalysisSource(payload)
  } else if (type === 'explore_binding_acquired') {
    const bindingId = normalizeBindingId(payload)
    if (bindingId) {
      current.browser_binding_id = bindingId
      current.uiHints = {
        ...(current.uiHints && typeof current.uiHints === 'object' ? current.uiHints : {}),
        expandBrowserPanel: true,
        browserBindingId: bindingId,
        browserHintAt: Date.now(),
      }
    }
  } else if (type === 'explore_binding_released') {
    const bindingId = normalizeBindingId(payload)
    if (!bindingId || !current.browser_binding_id || current.browser_binding_id === bindingId) {
      current.browser_binding_id = ''
    }
  } else if (type === 'explore_binding_release_blocked') {
    const bindingId = normalizeBindingId(payload)
    if (bindingId && current.browser_binding_id === bindingId) current.browser_binding_id = ''
  } else if (type.startsWith('explore_')) {
    current.exploreReview = mergeExploreReview(current.exploreReview, payload)
  } else if (type === 'permission_request') {
    current.permissions = upsertById(current.permissions, { ...normalizePermission(payload), turnId }, 'permission_id').slice(-20)
  } else if (type === 'permission_decided') {
    current.permissions = upsertById(current.permissions, { ...normalizePermission(payload), turnId }, 'permission_id').slice(-20)
  } else if (type === 'shell_task') {
    current.shellTasks = upsertById(current.shellTasks, { ...normalizeShellTask(payload), turnId }, 'shell_task_id').slice(-20)
  } else if (type === 'workspace_diff') {
    current.workspaceDiffs = upsertById(current.workspaceDiffs, { ...normalizeWorkspaceDiff(payload), turnId }, 'checkpoint_id').slice(-20)
  } else if (type === 'schedule_preview' || type === 'schedule_summary' || type === 'schedule_review') {
    const card = normalizeScheduleCard({ ...payload, turnId })
    if (card) current.scheduleCards = upsertById(current.scheduleCards, card, 'id').slice(-20)
  } else if (type === 'heartbeat_status') {
    const card = normalizeHeartbeatCard({ ...payload, turnId })
    if (card) current.heartbeatCards = upsertById(current.heartbeatCards, card, 'id').slice(-20)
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
      turnId,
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
    if (current.runStatus !== 'failed') current.runFailure = null
    // Keep binding after terminal so the in-app preview can still show the last page
    // (e.g. login required). Explicit binding lifecycle events clear it.
  } else if (type === 'run_failed') {
    const bindingId = normalizeBindingId(payload)
    if (bindingId) current.browser_binding_id = bindingId
    current.runStatus = 'failed'
    current.runFailure = normalizeRunFailure({
      code: payload.code,
      message: payload.message,
      can_request_control: payload.can_request_control,
      browser_binding_id: bindingId || current.browser_binding_id,
      takeover_reason: payload.takeover_reason,
    })
    appendMessage(current, event, { text: current.runFailure?.message || '智能体运行失败', role: 'system' }, turnId)
  } else if (isBindingLifecycleClearEvent(type, payload)) {
    current.browser_binding_id = ''
  } else if (type === 'error') {
    current.runStatus = 'failed'
    // Do not drop browser_binding_id here — login failures still need the preview pane.
    appendMessage(current, event, { text: payload.message || payload.error || '智能体运行失败', role: 'system' }, turnId)
  }

  appendTimelineForEvent(current, event, type, payload, turnId)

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
    resultFiles: [...(session.resultFiles || [])],
    permissions: [...(session.permissions || [])],
    shellTasks: [...(session.shellTasks || [])],
    workspaceDiffs: [...(session.workspaceDiffs || [])],
    scheduleCards: [...(session.scheduleCards || [])],
    heartbeatCards: [...(session.heartbeatCards || [])],
    timeline: normalizeTimeline(session.timeline, session),
    exploreReview: normalizeExploreReview(session.exploreReview),
    pendingAnalysisSource: normalizeAnalysisSource(session.pendingAnalysisSource),
    turnCursors: { ...(session.turnCursors || {}) },
    seenSequences: new Set(session.seenSequences || []),
  }
}

export function clearTurnProjection(state, turnId) {
  const targetTurnId = String(turnId || '').trim()
  if (!targetTurnId) return projectSelectedState(state || emptyAgentWorkbenchState())
  const sessions = { ...(state?.sessions || {}) }
  for (const [sessionId, rawSession] of Object.entries(sessions)) {
    const session = cloneSession(rawSession)
    session.timeline = (session.timeline || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.messages = (session.messages || []).filter(item => String(item.turnId || '') !== targetTurnId && String(item.id || '') !== `user-${targetTurnId}`)
    session.steps = (session.steps || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.resultFiles = (session.resultFiles || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.permissions = (session.permissions || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.shellTasks = (session.shellTasks || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.workspaceDiffs = (session.workspaceDiffs || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.scheduleCards = (session.scheduleCards || []).filter(item => String(item.turnId || '') !== targetTurnId)
    session.heartbeatCards = (session.heartbeatCards || []).filter(item => String(item.turnId || '') !== targetTurnId)
    if (String(session.turnId || '') === targetTurnId) {
      session.pendingApproval = null
      session.exploreReview = null
      session.pendingAnalysisSource = null
      session.runFailure = null
      session.runStatus = 'idle'
    }
    delete session.turnCursors[targetTurnId]
    session.seenSequences = new Set(Array.from(session.seenSequences || []).filter(key => !key.startsWith(`${targetTurnId}:`)))
    session.lastSequence = Math.max(0, ...Array.from(session.seenSequences || []).map(key => Number(String(key).split(':').pop() || 0) || 0))
    sessions[sessionId] = session
  }
  return projectSelectedState({ ...state, sessions })
}

function turnSequenceKey(turnId, sequence) {
  return `${String(turnId || '__session__')}:${Number(sequence || 0) || 0}`
}

function timelineEventId(event = {}, turnId = '', session = {}) {
  const explicit = String(event.event_id || event.eventId || '').trim()
  if (explicit) return explicit
  const sequence = Number(event.sequence || 0) || 0
  if (sequence > 0) {
    return `${String(turnId || '__session__')}:${sequence}:${String(event.type || event.event_type || 'event')}`
  }
  return ''
}

function timelineKindForEvent(type = '') {
  if (['message_delta', 'message', 'assistant_message', 'user_message', 'result_files'].includes(type)) return 'message'
  if (['step_started', 'step_completed', 'tool_call', 'tool_result', 'tool_started', 'tool_finished', 'intent_plan', 'capability_match'].includes(type)) return 'step'
  if (type === 'approval_required' || type === 'approval_decided' || type === 'approval_resolved') return 'approval'
  if (type.startsWith('explore_')) return 'explore'
  if (type.startsWith('permission_')) return 'permission'
  if (type === 'shell_task') return 'shell'
  if (type === 'workspace_diff') return 'diff'
  if (type === 'schedule_preview' || type === 'schedule_summary' || type === 'schedule_review') return 'schedule'
  if (type === 'heartbeat_status') return 'heartbeat'
  if (['goal_identified'].includes(type)) return 'goal'
  if (['plan_created', 'skill_selected'].includes(type)) return 'plan'
  if (['reasoning_summary', 'capability_match_summary', 'toolchain_trace', 'evidence_chain'].includes(type)) return 'trace'
  if (type === 'ops_review') return 'ops_review'
  if (type === 'memory_search' || type === 'memory_updated') return 'memory'
  if (type === 'run_status' || type === 'turn_status' || type === 'run_failed' || type === 'error') return 'status'
  return 'event'
}

function isExploreBindingLifecycleEvent(type = '') {
  return [
    'explore_binding_acquired',
    'explore_binding_released',
    'explore_binding_release_blocked',
  ].includes(String(type || ''))
}

function appendTimelineForEvent(session, event, type, payload, turnId) {
  if (!type || isExploreBindingLifecycleEvent(type) || [
    'message_delta',
    'message',
    'assistant_message',
    'result_files',
    'step_started',
    'step_completed',
    'tool_call',
    'tool_result',
    'tool_started',
    'tool_finished',
    'intent_plan',
    'capability_match',
  ].includes(type)) return
  const eventId = timelineEventId(event, turnId, session)
  const reviewId = type.startsWith('explore_')
    ? String(payload?.review_id || payload?.reviewId || '').trim()
    : ''
  const id = reviewId ? `explore:${turnId || '__session__'}:${reviewId}` : eventId
  if (!id) return
  const sequence = Number(event.sequence || 0) || 0
  let itemPayload = sanitizeTimelinePayload(payload, type)
  if (type === 'permission_request' || type === 'permission_decided') itemPayload = { ...normalizePermission(payload), turnId }
  if (type === 'shell_task') itemPayload = { ...normalizeShellTask(payload), turnId }
  if (type === 'workspace_diff') itemPayload = { ...normalizeWorkspaceDiff(payload), turnId }
  if (type === 'schedule_preview' || type === 'schedule_summary' || type === 'schedule_review') itemPayload = normalizeScheduleCard({ ...payload, turnId }) || itemPayload
  if (type === 'heartbeat_status') itemPayload = normalizeHeartbeatCard({ ...payload, turnId }) || itemPayload
  if (type.startsWith('explore_')) {
    const existing = (session.timeline || []).find(item => item?.id === id)
    itemPayload = mergeExploreReview(existing?.payload, payload) || itemPayload
  }
  if (type === 'approval_required') itemPayload = { ...(session.pendingApproval || itemPayload), turnId }
  upsertTimelineItem(session, {
    id,
    sequence,
    turnId,
    kind: timelineKindForEvent(type),
    eventType: type,
    payload: itemPayload,
    order: timelineOrderForEvent(event, payload, turnId, sequence, id, type),
  })
}

function sanitizeTimelinePayload(payload = {}, type = '') {
  if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return {}
  const result = {}
  for (const [rawKey, rawValue] of Object.entries(payload).slice(0, 60)) {
    const key = String(rawKey || '').trim().slice(0, 80)
    if (!key) continue
    if (Array.isArray(rawValue)) {
      result[key] = rawValue.slice(0, 20).map(item => {
        if (item && typeof item === 'object' && !Array.isArray(item)) {
          const row = {}
          for (const [itemKey, itemValue] of Object.entries(item).slice(0, 12)) {
            row[String(itemKey).slice(0, 80)] = typeof itemValue === 'string' ? itemValue.slice(0, 800) : itemValue
          }
          return row
        }
        return String(item ?? '').slice(0, 800)
      })
    } else if (rawValue && typeof rawValue === 'object') {
      result[key] = sanitizeTimelinePayload(rawValue)
    } else if (typeof rawValue === 'string') {
      result[key] = rawValue.slice(0, 4000)
    } else {
      result[key] = rawValue
    }
  }
  return result
}

function upsertTimelineItem(session, item) {
  if (!item?.id) return
  const source = Array.isArray(session.timeline) ? session.timeline : []
  const existingIndex = source.findIndex(row => row?.id === item.id)
  const nextItem = {
    id: String(item.id),
    sequence: Number(item.sequence || 0) || 0,
    turnId: String(item.turnId || ''),
    kind: String(item.kind || 'event'),
    eventType: String(item.eventType || ''),
    payload: item.payload && typeof item.payload === 'object' ? item.payload : {},
    order: normalizeTimelineOrder(item.order, item),
  }
  if (existingIndex >= 0) {
    source[existingIndex] = { ...source[existingIndex], ...nextItem, order: source[existingIndex].order || nextItem.order }
  } else {
    source.push(nextItem)
  }
  session.timeline = source.sort(compareTimelineItems)
}

function normalizeTimeline(value, session = {}) {
  const rows = Array.isArray(value)
    ? value.map(item => item && typeof item === 'object' ? {
        id: String(item.id || ''),
        sequence: Number(item.sequence || 0) || 0,
        turnId: String(item.turnId || item.turn_id || ''),
        kind: String(item.kind || 'event'),
        eventType: String(item.eventType || item.event_type || ''),
        payload: item.payload && typeof item.payload === 'object' ? item.payload : {},
        order: normalizeTimelineOrder(item.order, item),
      } : null).filter(item => item?.id)
    : []
  if (rows.length) return compactTimelineRows(rows)
  return buildCompatibilityTimeline(session)
}

function compactTimelineRows(rows = []) {
  const compacted = []
  const exploreIndexes = new Map()
  const ordered = [...rows].sort(compareTimelineItems)
  for (const row of ordered) {
    if (isExploreBindingLifecycleEvent(row.eventType)) continue
    const reviewId = row.kind === 'explore'
      ? String(row.payload?.review_id || row.payload?.reviewId || '').trim()
      : ''
    if (!reviewId) {
      compacted.push(row)
      continue
    }
    const key = `${String(row.turnId || '__session__')}:${reviewId}`
    const existingIndex = exploreIndexes.get(key)
    if (existingIndex === undefined) {
      exploreIndexes.set(key, compacted.length)
      compacted.push({
        ...row,
        id: `explore:${String(row.turnId || '__session__')}:${reviewId}`,
        payload: mergeExploreReview(null, row.payload) || row.payload,
      })
      continue
    }
    const existing = compacted[existingIndex]
    compacted[existingIndex] = {
      ...existing,
      sequence: Math.max(Number(existing.sequence || 0) || 0, Number(row.sequence || 0) || 0),
      eventType: row.eventType || existing.eventType,
      payload: mergeExploreReview(existing.payload, row.payload) || existing.payload,
    }
  }
  return compacted.sort(compareTimelineItems)
}

function buildCompatibilityTimeline(session = {}) {
  const rows = []
  let compatibilityIndex = 0
  const push = (id, sequence, turnId, kind, eventType, payload) => {
    if (!id) return
    const item = { id: String(id), sequence: Number(sequence || 0) || 0, turnId: String(turnId || session.turnId || ''), kind, eventType, payload }
    item.order = {
      turnKey: item.turnId || session.turnId || '__session__',
      phase: item.sequence > 0 ? 1 : 2,
      sequence: item.sequence,
      localKey: String(compatibilityIndex++).padStart(6, '0'),
      tieKey: item.id,
    }
    rows.push(item)
  }
  for (const message of Array.isArray(session.messages) ? session.messages : []) {
    push(message.timelineId || message.id, message.sequence, message.turnId, 'message', message.role === 'user' ? 'user_message' : 'message_delta', message)
  }
  for (const step of Array.isArray(session.steps) ? session.steps : []) {
    push(step.id, step.sequence, step.turnId, 'step', step.status || 'step', step)
  }
  for (const file of Array.isArray(session.resultFiles) ? session.resultFiles : []) {
    push(file.id || file.output_ref, file.sequence, file.turnId, 'result_files', 'result_files', {
      id: `result-files-${file.id || file.output_ref}`,
      role: 'system',
      text: `附件：${file.filename || file.label || '结果文件'}`,
      resultFiles: [file],
    })
  }
  return rows.map(item => ({ ...item, order: normalizeTimelineOrder(item.order, item) })).sort(compareTimelineItems)
}

function timelineOrderForEvent(event = {}, payload = {}, turnId = '', sequence = 0, id = '', eventType = '') {
  const eventPayload = payload && typeof payload === 'object' ? payload : {}
  const rawTurnKey = event.turn_order
    || event.turnOrder
    || eventPayload.turn_order
    || eventPayload.turnOrder
    || event.turn_started_at
    || event.turnStartedAt
    || eventPayload.turn_started_at
    || eventPayload.turnStartedAt
    || turnId
    || '__session__'
  const gatewaySequence = Number(sequence || 0) || 0
  const phase = gatewaySequence > 0 ? 1 : (eventType === 'user_message' ? 0 : 2)
  const localKey = String(
    event.created_at
    || event.createdAt
    || eventPayload.created_at
    || eventPayload.createdAt
    || event.event_id
    || event.eventId
    || id
    || '',
  )
  return {
    turnKey: String(rawTurnKey),
    phase,
    sequence: gatewaySequence > 0 ? gatewaySequence : 0,
    localKey,
    tieKey: String(event.event_id || event.eventId || id || ''),
  }
}

function normalizeTimelineOrder(order, item = {}) {
  const source = order && typeof order === 'object' ? order : {}
  return {
    turnKey: String(source.turnKey || item.turnId || '__session__'),
    phase: Number.isFinite(Number(source.phase)) ? Number(source.phase) : (Number(item.sequence || 0) > 0 ? 1 : 2),
    sequence: Math.max(0, Number(source.sequence ?? item.sequence ?? 0) || 0),
    localKey: String(source.localKey || item.id || ''),
    tieKey: String(source.tieKey || item.id || ''),
  }
}

function compareTimelineItems(a = {}, b = {}) {
  const left = normalizeTimelineOrder(a.order, a)
  const right = normalizeTimelineOrder(b.order, b)
  for (const key of ['turnKey', 'phase', 'sequence', 'localKey', 'tieKey']) {
    if (left[key] < right[key]) return -1
    if (left[key] > right[key]) return 1
  }
  return String(a.id || '').localeCompare(String(b.id || ''))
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

function normalizeRunFailure(value) {
  if (!value || typeof value !== 'object') return null
  const message = String(value.message || '').trim().slice(0, 600)
  if (!message) return null
  const result = {
    code: String(value.code || 'script_failed').trim().slice(0, 80) || 'script_failed',
    message,
    can_request_control: Boolean(value.can_request_control),
    browser_binding_id: String(value.browser_binding_id || value.browserBindingId || '').trim(),
  }
  const takeoverReason = String(value.takeover_reason || value.takeoverReason || '').trim()
  if (['file_chooser', 'os_permission', 'captcha', 'complex_ime', 'site_blocked'].includes(takeoverReason)) {
    result.takeover_reason = takeoverReason
  }
  return result
}

function normalizeExploreReview(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const reviewId = String(value.review_id || value.reviewId || '').trim()
  if (!reviewId) return null
  const result = { review_id: reviewId }
  for (const key of ['state', 'choice', 'target_summary', 'site_summary', 'next_tool', 'recommendation']) {
    const text = String(value[key] || '').trim()
    if (text) result[key] = text.slice(0, 600)
  }
  for (const key of ['observed_constraints', 'risks', 'test_evidence']) {
    if (!Array.isArray(value[key])) continue
    const rows = value[key]
      .map(item => String(item || '').trim())
      .filter(Boolean)
      .slice(0, 20)
      .map(item => item.slice(0, 600))
    if (rows.length) result[key] = rows
  }
  if (Array.isArray(value.choices)) {
    result.choices = value.choices
      .map(item => String(item || '').trim())
      .filter(choice => choice === 'one_off' || choice === 'solidify')
      .slice(0, 2)
  }
  if (value.proposed_params && typeof value.proposed_params === 'object' && !Array.isArray(value.proposed_params)) {
    const params = {}
    for (const [rawKey, rawValue] of Object.entries(value.proposed_params).slice(0, 20)) {
      const key = String(rawKey || '').trim().slice(0, 80)
      if (!key || /(?:path|token|secret|credential|api[_-]?key)/i.test(key)) continue
      if (rawValue === null || ['string', 'number', 'boolean'].includes(typeof rawValue)) {
        params[key] = String(rawValue ?? '').slice(0, 240)
      }
    }
    if (Object.keys(params).length) result.proposed_params = params
  }
  if (typeof value.solidify_available === 'boolean') result.solidify_available = value.solidify_available
  return result
}

function mergeExploreReview(current, payload) {
  const incoming = normalizeExploreReview(payload)
  if (!incoming) return normalizeExploreReview(current)
  const existing = normalizeExploreReview(current)
  if (!existing || existing.review_id !== incoming.review_id) return incoming
  return { ...existing, ...incoming }
}

function upsertById(rows = [], item = {}, key = 'id') {
  if (!item?.[key]) return Array.isArray(rows) ? rows : []
  const source = Array.isArray(rows) ? rows : []
  const existing = source.find(row => row?.[key] === item[key])
  const next = source.filter(row => row?.[key] !== item[key])
  next.push(existing ? { ...existing, ...item } : item)
  return next
}

function normalizeScheduleCard(payload = {}) {
  const summary = payload.schedule_summary && typeof payload.schedule_summary === 'object' ? payload.schedule_summary : payload.schedule || {}
  const heartbeat = payload.heartbeat_summary && typeof payload.heartbeat_summary === 'object' ? payload.heartbeat_summary : {}
  const scheduleUid = String(payload.schedule_uid || summary.schedule_uid || '').trim()
  const reviewId = String(payload.review_id || heartbeat.review_id || '').trim()
  if (!scheduleUid && !reviewId) return null
  const id = scheduleUid ? `schedule-${scheduleUid}` : `schedule-review-${reviewId}`
  return {
    id,
    review_id: reviewId,
    schedule_uid: scheduleUid,
    title: String(summary.title || payload.title || '定时任务').slice(0, 120),
    status: String(summary.last_status || payload.status || '').slice(0, 80),
    enabled: Boolean(summary.enabled),
    disabled: summary.enabled === false,
    requires_confirmation: Boolean(payload.requires_confirmation || payload.approval_id),
    frequency: String(summary.frequency || payload.frequency || '').slice(0, 40),
    time_of_day: String(summary.time_of_day || payload.time_of_day || '').slice(0, 20),
    weekday: summary.weekday ?? payload.weekday ?? null,
    next_run: String(summary.next_run || payload.next_run || '').slice(0, 80),
    next_run_source: String(summary.next_run_source || payload.next_run_source || '').slice(0, 80),
    classification: String(heartbeat.classification || payload.classification || '').slice(0, 80),
    action: String(heartbeat.action || payload.action || '').slice(0, 80),
    reason: String(heartbeat.reason || payload.reason || '').slice(0, 600),
    adapter_id: String(summary.adapter_id || payload.adapter_id || '').slice(0, 120),
    task_id: String(summary.task_id || payload.task_id || '').slice(0, 120),
    turnId: String(payload.turnId || payload.turn_id || ''),
  }
}

function normalizeHeartbeatCard(payload = {}) {
  const summary = payload.heartbeat_summary && typeof payload.heartbeat_summary === 'object' ? payload.heartbeat_summary : payload.heartbeat || payload
  const run = payload.task_run_summary && typeof payload.task_run_summary === 'object' ? payload.task_run_summary : {}
  const reviewId = String(payload.review_id || summary.review_id || '').trim()
  const runId = summary.run_id ?? payload.run_id ?? run.run_id ?? ''
  if (!reviewId && !runId) return null
  return {
    id: reviewId ? `heartbeat-${reviewId}` : `heartbeat-run-${runId}`,
    review_id: reviewId,
    schedule_uid: String(payload.schedule_uid || summary.schedule_uid || payload.schedule_summary?.schedule_uid || '').slice(0, 120),
    run_id: runId,
    run_uid: String(summary.run_uid || run.run_uid || '').slice(0, 160),
    classification: String(summary.classification || payload.classification || '').slice(0, 80),
    status: String(summary.status || run.status || payload.status || '').slice(0, 80),
    severity: String(summary.severity || payload.severity || 'info').slice(0, 40),
    action: String(summary.action || payload.action || '').slice(0, 80),
    reason: String(summary.reason || payload.reason || '').slice(0, 600),
    phase: String(summary.phase || run.phase || '').slice(0, 120),
    heartbeat_age_seconds: Number(summary.heartbeat_age_seconds ?? run.heartbeat_age_seconds ?? 0) || 0,
    stale_after_seconds: Number(summary.stale_after_seconds ?? 0) || 0,
    output_ref: String(summary.output_ref || payload.output_ref || run.output_ref || '').slice(0, 240),
    adapter_id: String(run.adapter_id || payload.adapter_id || '').slice(0, 120),
    task_id: String(run.task_id || payload.task_id || '').slice(0, 120),
    turnId: String(payload.turnId || payload.turn_id || ''),
  }
}

function normalizePermission(payload = {}) {
  return {
    permission_id: String(payload.permission_id || payload.id || ''),
    tool_name: String(payload.tool_name || payload.canonical_tool || ''),
    summary: String(payload.summary || payload.description || '').slice(0, 600),
    state: String(payload.state || payload.decision || 'pending'),
    decision_options: Array.isArray(payload.decision_options)
      ? payload.decision_options.map(String)
      : ['allow_once', 'allow_session', 'allow_project', 'deny'],
  }
}

function normalizeShellTask(payload = {}) {
  return {
    shell_task_id: String(payload.shell_task_id || payload.id || ''),
    status: String(payload.status || ''),
    exit_code: Number(payload.exit_code || 0) || 0,
    cwd: String(payload.cwd || '.'),
    output: String(payload.output || '').slice(0, 4000),
    truncated: Boolean(payload.truncated),
  }
}

function normalizeWorkspaceDiff(payload = {}) {
  const status = String(payload.rollback_status || '')
  const safeStatus = ['available', 'restored', 'partial_refused', 'blocked', 'unavailable'].includes(status) ? status : ''
  return {
    checkpoint_id: String(payload.checkpoint_id || payload.id || ''),
    summary: String(payload.summary || '').slice(0, 600),
    rollback_available: Boolean(payload.rollback_available),
    rollback_status: safeStatus,
    restored_count: Math.max(0, Number(payload.restored_count || 0) || 0),
    refused_count: Math.max(0, Number(payload.refused_count || 0) || 0),
    files: Array.isArray(payload.files)
      ? payload.files.slice(0, 20).map(file => ({
          path: String(file.path || ''),
          operation: String(file.operation || '').slice(0, 40),
          old_hash: /^[0-9a-f]{64}$/.test(String(file.old_hash || '')) ? String(file.old_hash) : '',
          new_hash: /^[0-9a-f]{64}$/.test(String(file.new_hash || '')) ? String(file.new_hash) : '',
          rollback_disposition: ['restored', 'refused_diverged', 'blocked'].includes(String(file.rollback_disposition || '')) ? String(file.rollback_disposition) : '',
          lines_added: Number(file.lines_added || 0) || 0,
          lines_removed: Number(file.lines_removed || 0) || 0,
        }))
      : [],
  }
}

function normalizeAnalysisSource(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const outputRef = String(value.output_ref || value.outputRef || '').trim()
  const filename = String(value.filename || '').trim()
  const kind = String(value.kind || 'file').trim()
  if (!/^outref-[A-Za-z0-9_-]{8,200}$/.test(outputRef)) return null
  if (!filename || /[\\/]/.test(filename) || filename.length > 240) return null
  if (!/^[A-Za-z0-9_-]{1,40}$/.test(kind)) return null
  return { output_ref: outputRef, filename, kind }
}

function normalizeSessionMessages(value) {
  if (!Array.isArray(value)) return []
  return value.filter(item => item && typeof item === 'object').map((item) => {
    const message = { ...item }
    const sourceFile = normalizeAnalysisSource(item.sourceFile)
    if (sourceFile) message.sourceFile = sourceFile
    else delete message.sourceFile
    return message
  })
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

function appendMessage(session, event, payload, turnId = '') {
  const text = readMessageText(payload)
  if (!text) return
  const id = String(payload.message_id || event.event_id || `msg-${event.sequence || session.messages.length + 1}`)
  const role = String(payload.role || 'assistant')
  const existing = session.messages.find(item => item.id === id)
  if (existing && String(event.type) === 'message_delta') {
    existing.text = `${existing.text || ''}${text}`
    upsertTimelineItem(session, {
      id: existing.timelineId || existing.id,
      sequence: Number(existing.sequence || event.sequence || 0) || 0,
      turnId: existing.turnId || turnId,
      kind: 'message',
      eventType: role === 'user' ? 'user_message' : 'message_delta',
      payload: { ...existing },
      order: existing.timelineOrder || timelineOrderForEvent(event, payload, existing.turnId || turnId, Number(existing.sequence || event.sequence || 0) || 0, existing.timelineId || existing.id, role === 'user' ? 'user_message' : 'message_delta'),
    })
    return
  }
  const timelineId = String(event.event_id || id)
  const message = withMessageTimelineMeta({ id, role, text, sequence: Number(event.sequence || 0) || 0 }, turnId, timelineId)
  if (role === 'assistant' && session.pendingAnalysisSource) {
    message.sourceFile = session.pendingAnalysisSource
    session.pendingAnalysisSource = null
  }
  session.messages.push(message)
  upsertTimelineItem(session, {
    id: timelineId,
    sequence: Number(event.sequence || 0) || 0,
    turnId,
    kind: 'message',
    eventType: role === 'user' ? 'user_message' : String(event.type || 'message'),
    payload: { ...message },
    order: timelineOrderForEvent(event, payload, turnId, Number(event.sequence || 0) || 0, timelineId, role === 'user' ? 'user_message' : String(event.type || 'message')),
  })
}

function withMessageTimelineMeta(message, turnId = '', timelineId = '') {
  if (turnId) {
    Object.defineProperty(message, 'turnId', {
      value: String(turnId),
      enumerable: false,
      configurable: true,
    })
  }
  if (timelineId) {
    Object.defineProperty(message, 'timelineId', {
      value: String(timelineId),
      enumerable: false,
      configurable: true,
    })
  }
  return message
}

function appendResultFiles(session, payload, event, turnId = '') {
  if (!Array.isArray(session.resultFiles)) session.resultFiles = []
  const files = Array.isArray(payload.files) ? payload.files : []
  const batchId = String(payload.tool_call_id || event.event_id || `results-${event.sequence || session.resultFiles.length + 1}`)
  const cards = []
  for (const item of files) {
    if (!item || typeof item !== 'object') continue
    const outputRef = String(item.output_ref || item.outputRef || '').trim()
    if (!outputRef) continue
    // Dedup by output_ref across the session.
    if (session.resultFiles.some(existing => existing.output_ref === outputRef)) continue
    cards.push({
      id: `${batchId}:${outputRef}`,
      output_ref: outputRef,
      filename: String(item.filename || item.label || 'result'),
      label: String(item.label || item.filename || '结果文件'),
      kind: String(item.kind || 'file'),
      size_bytes: Math.max(0, Number(item.size_bytes || 0) || 0),
      adapter_id: String(item.adapter_id || payload.adapter_id || ''),
      task_id: String(item.task_id || payload.task_id || ''),
      run_ref: String(payload.run_ref || ''),
      sequence: Number(event.sequence || 0) || 0,
      turnId,
    })
  }
  if (!cards.length) return
  session.resultFiles = [...session.resultFiles, ...cards].slice(-100)
  // Also surface a system line so the transcript mentions attachments.
  const names = cards.map(item => item.filename || item.label).filter(Boolean).slice(0, 5)
  const more = cards.length > names.length ? ` 等 ${cards.length} 个` : ''
  const message = {
    id: `result-files-${batchId}`,
    role: 'system',
    text: `附件：${names.join('、')}${more}`,
    sequence: Number(event.sequence || 0) || 0,
    resultFiles: cards,
  }
  withMessageTimelineMeta(message, turnId, String(event.event_id || `result-files-${batchId}`))
  session.messages.push(message)
  upsertTimelineItem(session, {
    id: message.timelineId,
    sequence: Number(event.sequence || 0) || 0,
    turnId,
    kind: 'result_files',
    eventType: 'result_files',
    payload: { ...message },
    order: timelineOrderForEvent(event, payload, turnId, Number(event.sequence || 0) || 0, message.timelineId, 'result_files'),
  })
}

function readMessageText(payload = {}) {
  for (const field of ['delta', 'text', 'content']) {
    if (Object.prototype.hasOwnProperty.call(payload, field) && payload[field] !== undefined && payload[field] !== null) {
      return String(payload[field])
    }
  }
  return ''
}

/** User-facing Chinese labels for agent tool steps (canonical + snake_case tool names). */
const TOOL_STEP_LABELS = Object.freeze({
  'intent.plan': '理解任务',
  intent_plan: '理解任务',
  'capability.match': '匹配可用能力',
  capability_match: '匹配可用能力',
  'scripts.search': '查找可复用脚本',
  scripts_search: '查找可复用脚本',
  'scripts.inspect': '检查任务参数',
  scripts_inspect: '检查任务参数',
  'scripts.run': '执行脚本',
  scripts_run: '执行脚本',
  'scripts.get_run': '查询运行状态',
  scripts_get_run: '查询运行状态',
  'scripts.control': '控制运行',
  scripts_control: '控制运行',
  'chrome.ensure_open': '打开浏览器',
  chrome_ensure_open: '打开浏览器',
  'chrome.health': '检查浏览器状态',
  chrome_health: '检查浏览器状态',
  'chrome.list_tabs': '列出浏览器标签',
  chrome_list_tabs: '列出浏览器标签',
  'browser.observe': '观察页面',
  browser_observe: '观察页面',
  'data.list_outputs': '列出结果文件',
  data_list_outputs: '列出结果文件',
  'data.preview_table': '预览表格',
  data_preview_table: '预览表格',
  'data.summarize_output': '总结结果',
  data_summarize_output: '总结结果',
  'knowledge.search': '检索知识',
  knowledge_search: '检索知识',
  'author.draft_adapter': '编写适配器草稿',
  author_draft_adapter: '编写适配器草稿',
  'author.install_adapter': '安装适配器',
  author_install_adapter: '安装适配器',
  'author.validate_adapter': '校验适配器',
  author_validate_adapter: '校验适配器',
  approval: '等待执行确认',
})

export function humanizeToolStepLabel(raw) {
  const key = String(raw || '').trim()
  if (!key) return ''
  if (TOOL_STEP_LABELS[key]) return TOOL_STEP_LABELS[key]
  const dotted = key.replace(/_/g, '.')
  if (TOOL_STEP_LABELS[dotted]) return TOOL_STEP_LABELS[dotted]
  const underscored = key.replace(/\./g, '_')
  if (TOOL_STEP_LABELS[underscored]) return TOOL_STEP_LABELS[underscored]
  // Already human Chinese (e.g. fixture labels) or unknown tool — pass through.
  return key
}

function appendStep(session, event, payload, type) {
  const turnId = String(event.turn_id || event.turnId || session.turnId || '')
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
  const rawLabel = String(
    payload.label
    || payload.name
    || toolCall.name
    || payload.tool
    || payload.canonical_tool
    || type,
  )
  const label = humanizeToolStepLabel(rawLabel)
  const detail = formatToolStepDetail(payload, type)
  const code = String(
    payload.code
    || payload.capability
    || payload.canonical_tool
    || toolCall.name
    || payload.name
    || '',
  )
  const existing = session.steps.find(item => item.id === id)
  if (existing) {
    existing.status = payload.status || type
    existing.detail = detail || existing.detail || ''
    existing.label = label || existing.label
    if (code) existing.code = code
    if (payload.top_hits) existing.top_hits = payload.top_hits
    if (payload.result_count !== undefined) existing.result_count = payload.result_count
    upsertTimelineItem(session, {
      id,
      sequence: Number(event.sequence || existing.sequence || 0) || 0,
      turnId: existing.turnId || turnId,
      kind: 'step',
      eventType: type,
      payload: { ...existing },
      order: timelineOrderForEvent(event, payload, existing.turnId || turnId, Number(event.sequence || existing.sequence || 0) || 0, id, type),
    })
    return
  }
  const step = {
    id,
    label,
    status: payload.status || type,
    detail,
    code,
    sequence: Number(event.sequence || 0) || 0,
    turnId,
    ...(payload.top_hits ? { top_hits: payload.top_hits } : {}),
    ...(payload.result_count !== undefined ? { result_count: payload.result_count } : {}),
  }
  session.steps.push(step)
  upsertTimelineItem(session, {
    id,
    sequence: step.sequence,
    turnId,
    kind: 'step',
    eventType: type,
    payload: { ...step },
    order: timelineOrderForEvent(event, payload, turnId, step.sequence, id, type),
  })
}

function formatToolStepDetail(payload = {}, type = '') {
  if (payload.detail) return String(payload.detail)
  if (typeof payload.summary === 'string') return payload.summary
  const hits = Array.isArray(payload.top_hits)
    ? payload.top_hits
    : (payload.summary && Array.isArray(payload.summary.top_hits) ? payload.summary.top_hits : [])
  const count = payload.result_count ?? payload.summary?.result_count
  if (hits.length || count !== undefined) {
    const names = hits.slice(0, 5).map((item) => {
      const adapter = item.adapter_id || item.adapterId || ''
      const task = item.task_id || item.taskId || ''
      return `${adapter}/${task}`
    }).filter(Boolean)
    const head = count !== undefined ? `命中 ${count}` : '命中'
    return names.length ? `${head}：${names.join('、')}` : head
  }
  if (type === 'tool_result' || type === 'tool_finished') return '完成'
  return payload.summary && typeof payload.summary === 'object'
    ? String(payload.summary.message || '')
    : ''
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
    resultFiles: session.resultFiles || [],
    pendingApproval: session.pendingApproval || null,
    runFailure: session.runFailure || null,
    runStatus: session.runStatus || 'idle',
    exploreReview: session.exploreReview || null,
    permissions: session.permissions || [],
    shellTasks: session.shellTasks || [],
    workspaceDiffs: session.workspaceDiffs || [],
    scheduleCards: session.scheduleCards || [],
    heartbeatCards: session.heartbeatCards || [],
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
          turnId: String(message.turnId || ''),
          timelineId: String(message.timelineId || message.id || ''),
          ...(normalizeAnalysisSource(message.sourceFile) ? { sourceFile: normalizeAnalysisSource(message.sourceFile) } : {}),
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
      resultFiles: Array.isArray(session.resultFiles)
        ? session.resultFiles.slice(-50).map(file => ({
            id: String(file.id || file.output_ref || ''),
            output_ref: String(file.output_ref || ''),
            filename: String(file.filename || file.label || 'result').slice(0, 240),
            label: String(file.label || file.filename || '结果文件').slice(0, 240),
            kind: String(file.kind || 'file').slice(0, 40),
            size_bytes: Math.max(0, Number(file.size_bytes || 0) || 0),
            adapter_id: String(file.adapter_id || '').slice(0, 120),
            task_id: String(file.task_id || '').slice(0, 120),
            run_ref: String(file.run_ref || '').slice(0, 200),
            sequence: Number(file.sequence || 0) || 0,
            turnId: String(file.turnId || ''),
          }))
        : [],
      timeline: Array.isArray(session.timeline)
        ? session.timeline.slice(-300).map(item => ({
            id: String(item.id || ''),
            sequence: Number(item.sequence || 0) || 0,
            turnId: String(item.turnId || ''),
            kind: String(item.kind || 'event'),
            eventType: String(item.eventType || ''),
            payload: item.payload && typeof item.payload === 'object' ? item.payload : {},
            order: normalizeTimelineOrder(item.order, item),
          }))
        : [],
      exploreReview: normalizeExploreReview(session.exploreReview),
      permissions: Array.isArray(session.permissions) ? session.permissions.slice(-20).map(normalizePermission) : [],
      shellTasks: Array.isArray(session.shellTasks) ? session.shellTasks.slice(-20).map(normalizeShellTask) : [],
      workspaceDiffs: Array.isArray(session.workspaceDiffs) ? session.workspaceDiffs.slice(-20).map(normalizeWorkspaceDiff) : [],
      scheduleCards: Array.isArray(session.scheduleCards) ? session.scheduleCards.slice(-20).map(normalizeScheduleCard).filter(Boolean) : [],
      heartbeatCards: Array.isArray(session.heartbeatCards) ? session.heartbeatCards.slice(-20).map(normalizeHeartbeatCard).filter(Boolean) : [],
      pendingAnalysisSource: normalizeAnalysisSource(session.pendingAnalysisSource),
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
      resultFiles: value.resultFiles,
      timeline: value.timeline,
      exploreReview: value.exploreReview,
      permissions: value.permissions,
      shellTasks: value.shellTasks,
      workspaceDiffs: value.workspaceDiffs,
      scheduleCards: value.scheduleCards,
      heartbeatCards: value.heartbeatCards,
      pendingAnalysisSource: value.pendingAnalysisSource,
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
