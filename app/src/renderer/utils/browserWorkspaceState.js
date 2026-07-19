export const BROWSER_WORKSPACE_PREFS_KEY = 'crawshrimp.browserWorkspace.v1'
export const BROWSER_WORKSPACE_LAYOUT_VERSION = 2
export const DEFAULT_LEFT_PANE_PERCENT = 50
export const MIN_LEFT_PANE_PERCENT = 32
export const MAX_LEFT_PANE_PERCENT = 60
const TAKEOVER_REASONS = new Set(['file_chooser', 'os_permission', 'captcha', 'complex_ime', 'site_blocked'])

export function stateWithRuns(...bindingIds) {
  const runs = bindingIds.map((bindingId, index) => ({
    runUid: `run-${index + 1}`,
    bindingId,
    status: index === 0 ? 'awaiting_approval' : 'running',
  }))
  return {
    browserPanelExpanded: true,
    leftPanePercent: DEFAULT_LEFT_PANE_PERCENT,
    focusedBindingId: runs[0]?.bindingId || '',
    runs,
    bindings: runs.map(run => ({
      browser_binding_id: run.bindingId,
      run_uid: run.runUid,
      state: 'bound',
      watchable: true,
    })),
  }
}

export function focusBinding(state, bindingId) {
  const safeBindingId = String(bindingId || '').trim()
  if (!safeBindingId) return { ...state }
  const exists = (state.bindings || []).some(binding => publicBindingId(binding) === safeBindingId) ||
    (state.runs || []).some(run => run.bindingId === safeBindingId)
  if (!exists) return { ...state }
  return { ...state, focusedBindingId: safeBindingId }
}

export function setBrowserPanelExpanded(state, expanded) {
  return { ...state, browserPanelExpanded: Boolean(expanded) }
}

export function updateLeftPanePercent(state, percent) {
  return { ...state, leftPanePercent: clampLeftPanePercent(percent) }
}

export function nextExpandedLeftPanePercent(currentPercent, nextPercent, options = {}) {
  if (options.expanded === false || options.narrow === true) return clampLeftPanePercent(currentPercent)
  return clampLeftPanePercent(nextPercent)
}

export function shouldWatchFocusedBinding(state) {
  if (!state?.browserPanelExpanded || !state.focusedBindingId) return false
  const binding = (state.bindings || []).find(item => publicBindingId(item) === state.focusedBindingId)
  if (!binding) return false
  const bindingState = String(binding.state || binding.status || 'bound')
  return binding.watchable !== false && !['allocating', 'invalid', 'closed', 'released', 'error'].includes(bindingState)
}

export function loadBrowserWorkspacePreferences(storage = globalThis.localStorage) {
  const fallback = { browserPanelExpanded: true, leftPanePercent: DEFAULT_LEFT_PANE_PERCENT }
  try {
    const raw = storage?.getItem?.(BROWSER_WORKSPACE_PREFS_KEY)
    if (!raw) return fallback
    const parsed = JSON.parse(raw)
    const rawPercent = Number(parsed.leftPanePercent)
    const savedPercent = clampLeftPanePercent(rawPercent)
    const isLegacyNarrowSplit = Number(parsed.layoutVersion || 0) < BROWSER_WORKSPACE_LAYOUT_VERSION && rawPercent < 42
    return {
      browserPanelExpanded: parsed.browserPanelExpanded !== false,
      // Version 1 allowed the browser pane to persist below a readable chat
      // width. Upgrade those legacy narrow splits once; later manual choices
      // are versioned and remain untouched.
      leftPanePercent: isLegacyNarrowSplit ? DEFAULT_LEFT_PANE_PERCENT : savedPercent,
    }
  } catch {
    return fallback
  }
}

export function saveBrowserWorkspacePreferences(storage, prefs) {
  try {
    storage?.setItem?.(BROWSER_WORKSPACE_PREFS_KEY, JSON.stringify({
      layoutVersion: BROWSER_WORKSPACE_LAYOUT_VERSION,
      browserPanelExpanded: prefs?.browserPanelExpanded !== false,
      leftPanePercent: clampLeftPanePercent(prefs?.leftPanePercent),
    }))
  } catch {}
}

export function clampLeftPanePercent(percent) {
  const value = Number(percent)
  if (!Number.isFinite(value)) return DEFAULT_LEFT_PANE_PERCENT
  return Math.min(MAX_LEFT_PANE_PERCENT, Math.max(MIN_LEFT_PANE_PERCENT, value))
}

export function publicBindingId(binding = {}) {
  return String(binding.browser_binding_id || binding.bindingId || '').trim()
}

export function normalizeBrowserBindings(bindings = []) {
  const seen = new Set()
  const normalized = []
  for (const binding of Array.isArray(bindings) ? bindings : []) {
    const id = publicBindingId(binding)
    if (!id || seen.has(id)) continue
    seen.add(id)
    const publicBinding = {
      browser_binding_id: id,
      title: firstNonEmptyString(binding.title, binding.run_title, binding.task_title) || '浏览器任务',
      status: firstNonEmptyString(binding.status, binding.run_status, binding.state) || 'bound',
      state: firstNonEmptyString(binding.state) || 'bound',
      watchable: binding.watchable !== false,
    }
    copyPublicBindingField(publicBinding, binding, 'statusLabel')
    copyPublicBindingField(publicBinding, binding, 'progress')
    copyPublicBindingField(publicBinding, binding, 'pageTitle')
    copyPublicBindingField(publicBinding, binding, 'url')
    copyPublicBindingField(publicBinding, binding, 'latencyMs')
    copyPublicBindingField(publicBinding, binding, 'latency_ms')
    copyPublicBindingField(publicBinding, binding, 'viewport')
    copyPublicBindingField(publicBinding, binding, 'thumbnailUrl')
    copyPublicBindingField(publicBinding, binding, 'devFixture')
    const sessionId = firstNonEmptyString(binding.session_id, binding.sessionId)
    if (sessionId) publicBinding.session_id = sessionId.slice(0, 200)
    const takeoverReason = firstNonEmptyString(binding.takeover_reason, binding.takeoverReason)
    if (TAKEOVER_REASONS.has(takeoverReason)) publicBinding.takeover_reason = takeoverReason
    normalized.push(publicBinding)
    if (normalized.length >= 2) break
  }
  return normalized
}

export function preferredFocusedBindingId(bindings = [], currentBindingId = '') {
  const normalized = Array.isArray(bindings) ? bindings : []
  const active = normalized.find(binding => isActiveBrowserBinding(binding))
  const current = String(currentBindingId || '').trim()
  const currentBinding = normalized.find(binding => publicBindingId(binding) === current)
  if (active && (!currentBinding || !isActiveBrowserBinding(currentBinding))) {
    return publicBindingId(active)
  }
  return currentBinding ? current : publicBindingId(normalized[0])
}

export function extractBrowserBindingsFromSessions(sessions = {}) {
  const bindings = []
  for (const [sessionKey, sessionValue] of Object.entries(sessions || {})) {
    const session = sessionValue && typeof sessionValue === 'object' ? sessionValue : {}
    const sessionId = firstNonEmptyString(session.sessionId, session.session_id, sessionKey)
    const failureBindingId = publicBindingId(session.runFailure || {})
    const takeoverReason = firstNonEmptyString(session.runFailure?.takeover_reason, session.runFailure?.takeoverReason)
    const candidates = [
      session.browser_binding_id,
      session.browserBindingId,
      session.pendingApproval?.browser_binding_id,
      session.pendingApproval?.browserBindingId,
    ]
    for (const id of candidates) {
      const safeId = String(id || '').trim()
      if (!safeId || bindings.some(binding => binding.browser_binding_id === safeId)) continue
      const binding = {
        browser_binding_id: safeId,
        session_id: sessionId,
        title: session.title || '智能体浏览器任务',
        status: session.runStatus || 'running',
        state: 'bound',
        watchable: true,
      }
      if ((!failureBindingId || failureBindingId === safeId) && TAKEOVER_REASONS.has(takeoverReason)) {
        binding.takeover_reason = takeoverReason
      }
      // Browser targets belong to an Electron runtime generation. A terminal
      // run restored from renderer storage can only point at a target from an
      // older generation after the desktop app restarts, so remounting it
      // produces a guaranteed stale-binding error. Keep terminal bindings only
      // when the worker explicitly asked for a user takeover (for example a
      // CAPTCHA); those are still actionable while their runtime is alive.
      if (!isActiveBrowserBinding(binding) && !binding.takeover_reason) continue
      bindings.push(binding)
    }
  }
  // Active tasks take priority so their native viewport remains available for
  // evidence capture and the user control lease.
  return bindings
    .map((binding, index) => ({ binding, index }))
    .sort((left, right) => {
      const leftActive = isActiveBrowserBinding(left.binding) ? 0 : 1
      const rightActive = isActiveBrowserBinding(right.binding) ? 0 : 1
      return leftActive - rightActive || left.index - right.index
    })
    .slice(0, 2)
    .map(item => item.binding)
}

function isActiveBrowserBinding(binding = {}) {
  return new Set(['queued', 'running', 'awaiting_input', 'awaiting_approval'])
    .has(String(binding.status || '').toLowerCase())
}

function copyPublicBindingField(target, source, field) {
  if (source?.[field] !== undefined && source?.[field] !== null) {
    target[field] = source[field]
  }
}

function firstNonEmptyString(...values) {
  for (const value of values) {
    const normalized = String(value || '').trim()
    if (normalized) return normalized
  }
  return ''
}

export function nextWatchRequest(current, bindingId) {
  return {
    sequence: (Number(current?.sequence || 0) || 0) + 1,
    bindingId: String(bindingId || '').trim(),
  }
}

export function isCurrentWatchRequest(request, current, bindingId) {
  return Boolean(
    request &&
    current &&
    request.sequence === current.sequence &&
    request.bindingId === current.bindingId &&
    request.bindingId === String(bindingId || '').trim()
  )
}
