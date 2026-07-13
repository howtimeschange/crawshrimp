export const BROWSER_WORKSPACE_PREFS_KEY = 'crawshrimp.browserWorkspace.v1'
export const DEFAULT_LEFT_PANE_PERCENT = 39
export const MIN_LEFT_PANE_PERCENT = 32
export const MAX_LEFT_PANE_PERCENT = 55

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
    return {
      browserPanelExpanded: parsed.browserPanelExpanded !== false,
      leftPanePercent: clampLeftPanePercent(parsed.leftPanePercent),
    }
  } catch {
    return fallback
  }
}

export function saveBrowserWorkspacePreferences(storage, prefs) {
  try {
    storage?.setItem?.(BROWSER_WORKSPACE_PREFS_KEY, JSON.stringify({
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
    normalized.push(publicBinding)
    if (normalized.length >= 2) break
  }
  return normalized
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
