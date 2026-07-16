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

export function createOrchestrationState() {
  return {
    phase: 'idle',
    toolRounds: 0,
    toolResults: [],
    lastSearchResult: null,
    lastSearchToken: '',
    lastCapabilityFit: null,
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
