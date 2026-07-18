const PHASE_RANK = Object.freeze({
  idle: 0,
  searched: 1,
  inspected: 2,
  ran: 3,
})

function normalizeToolName(name) {
  return String(name || '').trim().toLowerCase().replaceAll('.', '_')
}

function phaseForTool(name) {
  const normalized = normalizeToolName(name)
  if (normalized === 'scripts_run') return 'ran'
  if (normalized === 'scripts_inspect') return 'inspected'
  if (normalized === 'scripts_search') return 'searched'
  return 'idle'
}

function advancePhase(current, candidate) {
  const safeCurrent = PHASE_RANK[current] === undefined ? 'idle' : current
  const safeCandidate = PHASE_RANK[candidate] === undefined ? 'idle' : candidate
  return PHASE_RANK[safeCandidate] > PHASE_RANK[safeCurrent] ? safeCandidate : safeCurrent
}

function normalizeContinuationState(input = {}) {
  const source = input && typeof input === 'object' ? input : {}
  const parentGoalId = String(source.parent_goal_id || source.parentGoalId || '').trim()
  const completedSteps = Array.isArray(source.completed_steps || source.completedSteps)
    ? (source.completed_steps || source.completedSteps)
      .map(item => String(item || '').trim())
      .filter(Boolean)
    : []
  const outputRefs = Array.isArray(source.output_refs || source.outputRefs)
    ? (source.output_refs || source.outputRefs)
      .map(item => String(item || '').trim())
      .filter(item => /^outref-[A-Za-z0-9_-]{1,200}$/.test(item))
    : []
  const malformed = Boolean(parentGoalId) && (
    !Array.isArray(source.completed_steps || source.completedSteps || [])
    || !Array.isArray(source.output_refs || source.outputRefs || [])
  )
  return {
    parentGoalId,
    completedSteps,
    outputRefs,
    malformed,
    blockedResume: Boolean(parentGoalId),
  }
}

export function createOrchestrationState(continuationState = {}) {
  const continuation = normalizeContinuationState(continuationState)
  const completedRun = continuation.completedSteps.includes('scripts.run') ||
    continuation.completedSteps.includes('scripts_run') ||
    continuation.malformed
  return {
    phase: completedRun ? 'ran' : 'idle',
    toolRounds: 0,
    toolResults: [],
    lastSearchResult: null,
    lastSearchToken: '',
    lastCapabilityFit: null,
    parentGoalId: continuation.parentGoalId,
    completedSteps: continuation.completedSteps,
    outputRefs: continuation.outputRefs,
    blockedResume: continuation.blockedResume,
    malformedContinuation: continuation.malformed,
  }
}

export function reduceOrchestrationState(state, action = {}) {
  const current = state || createOrchestrationState()
  if (action.type === 'tool_completed') {
    return {
      ...current,
      phase: advancePhase(current.phase, phaseForTool(action.name)),
      toolRounds: Math.max(0, Number(current.toolRounds || 0) || 0) + 1,
      toolResults: [
        ...(Array.isArray(current.toolResults) ? current.toolResults : []),
        {
          toolCallId: String(action.toolCallId || ''),
          name: String(action.name || ''),
          result: action.result,
        },
      ],
    }
  }
  if (action.type === 'search_recorded') {
    return {
      ...current,
      phase: advancePhase(current.phase, 'searched'),
      lastSearchResult: action.result ?? null,
      lastSearchToken: String(action.searchToken || '').trim(),
      lastCapabilityFit: action.capabilityFit ?? null,
    }
  }
  throw new Error(`unknown orchestration action: ${String(action.type || '')}`)
}

export function hasSearchResult(state) {
  return state?.lastSearchResult !== null && state?.lastSearchResult !== undefined
}

export function didInspect(state) {
  return (PHASE_RANK[state?.phase] || 0) >= PHASE_RANK.inspected
}

export function didRun(state) {
  return (PHASE_RANK[state?.phase] || 0) >= PHASE_RANK.ran
}

export function canAutoContinueExecute(state, {
  executeIntent = false,
  aborted = false,
  limit = 12,
} = {}) {
  return Boolean(
    executeIntent
    && !aborted
    && !state?.blockedResume
    && hasSearchResult(state)
    && !didRun(state)
    && (Number(state?.toolRounds || 0) || 0) < Math.max(0, Number(limit || 0) || 0)
  )
}

export function shouldForceToolChoice(state, {
  executeIntent = false,
  aborted = false,
  hasTools = false,
  limit = 12,
} = {}) {
  return Boolean(
    hasTools
    && canAutoContinueExecute(state, { executeIntent, aborted, limit })
  )
}
