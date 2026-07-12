import test from 'node:test'
import assert from 'node:assert/strict'

import {
  BROWSER_WORKSPACE_PREFS_KEY,
  focusBinding,
  loadBrowserWorkspacePreferences,
  setBrowserPanelExpanded,
  shouldWatchFocusedBinding,
  stateWithRuns,
  isCurrentWatchRequest,
  nextWatchRequest,
  updateLeftPanePercent,
} from './browserWorkspaceState.js'

function storageWith(value) {
  return {
    getItem(key) {
      assert.equal(key, BROWSER_WORKSPACE_PREFS_KEY)
      return JSON.stringify(value)
    },
  }
}

test('focus switch changes watch only, not execution binding', () => {
  const next = focusBinding(stateWithRuns('bb-a', 'bb-b'), 'bb-b')

  assert.equal(next.focusedBindingId, 'bb-b')
  assert.deepEqual(next.runs.map(run => run.bindingId), ['bb-a', 'bb-b'])
})

test('collapse is a window-only preference and disables hidden media', () => {
  const before = stateWithRuns('bb-a', 'bb-b')
  before.focusedBindingId = 'bb-a'
  const collapsed = setBrowserPanelExpanded(before, false)

  assert.equal(collapsed.browserPanelExpanded, false)
  assert.equal(collapsed.focusedBindingId, 'bb-a')
  assert.deepEqual(collapsed.runs, before.runs)
  assert.equal(shouldWatchFocusedBinding(collapsed), false)

  const reopened = setBrowserPanelExpanded(collapsed, true)
  assert.equal(reopened.focusedBindingId, 'bb-a')
  assert.equal(shouldWatchFocusedBinding(reopened), true)
})

test('workspace preferences restore the previous split without task state', () => {
  const prefs = loadBrowserWorkspacePreferences(storageWith({
    browserPanelExpanded: false,
    leftPanePercent: 41,
    focusedBindingId: 'must-not-restore',
  }))

  assert.deepEqual(prefs, { browserPanelExpanded: false, leftPanePercent: 41 })
})

test('left pane preference is clamped to the approved browser workspace range', () => {
  assert.equal(updateLeftPanePercent(stateWithRuns('bb-a'), 20).leftPanePercent, 32)
  assert.equal(updateLeftPanePercent(stateWithRuns('bb-a'), 60).leftPanePercent, 55)
  assert.equal(updateLeftPanePercent(stateWithRuns('bb-a'), 44).leftPanePercent, 44)
})

test('stale async watch starts cannot overwrite a newer active binding', () => {
  const first = nextWatchRequest(null, 'bb-a')
  const second = nextWatchRequest(first, 'bb-b')

  assert.equal(isCurrentWatchRequest(first, second, 'bb-a'), false)
  assert.equal(isCurrentWatchRequest(first, second, 'bb-b'), false)
  assert.equal(isCurrentWatchRequest(second, second, 'bb-b'), true)
})
