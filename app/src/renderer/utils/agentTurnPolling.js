const ACTIVE_TURN_STATUSES = new Set([
  'queued',
  'running',
  'awaiting_input',
  'awaiting_approval',
])

function orderedSessionIds(state = {}) {
  const sessions = state?.sessions && typeof state.sessions === 'object' ? state.sessions : {}
  const seen = new Set()
  const ordered = []
  for (const rawId of Array.isArray(state?.sessionOrder) ? state.sessionOrder : []) {
    const sessionId = String(rawId || '').trim()
    if (!sessionId || seen.has(sessionId) || !sessions[sessionId]) continue
    seen.add(sessionId)
    ordered.push(sessionId)
  }
  for (const rawId of Object.keys(sessions)) {
    const sessionId = String(rawId || '').trim()
    if (!sessionId || seen.has(sessionId)) continue
    seen.add(sessionId)
    ordered.push(sessionId)
  }
  return ordered
}

export function listActiveTurnPollingTargets(state = {}) {
  const sessions = state?.sessions && typeof state.sessions === 'object' ? state.sessions : {}
  const seenTurns = new Set()
  const targets = []
  for (const sessionId of orderedSessionIds(state)) {
    if (sessionId.startsWith('local-')) continue
    const session = sessions[sessionId]
    const turnId = String(session?.turnId || session?.turn_id || '').trim()
    const status = String(session?.runStatus || session?.status || '').trim().toLowerCase()
    if (!turnId || seenTurns.has(turnId) || !ACTIVE_TURN_STATUSES.has(status)) continue
    seenTurns.add(turnId)
    targets.push({
      sessionId,
      turnId,
      after: Math.max(0, Number(session?.turnCursors?.[turnId] || 0) || 0),
    })
  }
  return targets
}

export function createTurnPollCoordinator(fetchTarget) {
  if (typeof fetchTarget !== 'function') {
    throw new TypeError('fetchTarget is required')
  }
  const inFlight = new Map()

  function pollOne(target) {
    const turnId = String(target?.turnId || target?.turn_id || '').trim()
    if (!turnId) return Promise.reject(new Error('turnId is required'))
    const existing = inFlight.get(turnId)
    if (existing) return existing
    const request = Promise.resolve()
      .then(() => fetchTarget(target))
      .finally(() => {
        if (inFlight.get(turnId) === request) inFlight.delete(turnId)
      })
    inFlight.set(turnId, request)
    return request
  }

  function poll(targets = []) {
    const unique = []
    const seen = new Set()
    for (const target of Array.isArray(targets) ? targets : []) {
      const turnId = String(target?.turnId || target?.turn_id || '').trim()
      if (!turnId || seen.has(turnId)) continue
      seen.add(turnId)
      unique.push(target)
    }
    return Promise.allSettled(unique.map(pollOne))
  }

  return {
    poll,
    inFlightCount: () => inFlight.size,
  }
}
