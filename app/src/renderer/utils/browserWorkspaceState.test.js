import test from 'node:test'
import assert from 'node:assert/strict'

import {
  BROWSER_WORKSPACE_PREFS_KEY,
  extractBrowserBindingsFromSessions,
  focusBinding,
  loadBrowserWorkspacePreferences,
  normalizeBrowserBindings,
  nextExpandedLeftPanePercent,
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

test('expanded split preference ignores collapsed and narrow layout updates until reopened', () => {
  let savedPercent = 42

  savedPercent = nextExpandedLeftPanePercent(savedPercent, 47, { expanded: true, narrow: false })
  assert.equal(savedPercent, 47)

  savedPercent = nextExpandedLeftPanePercent(savedPercent, 32, { expanded: false, narrow: false })
  assert.equal(savedPercent, 47)

  savedPercent = nextExpandedLeftPanePercent(savedPercent, 34, { expanded: true, narrow: true })
  assert.equal(savedPercent, 47)

  assert.equal(nextExpandedLeftPanePercent(savedPercent, savedPercent, { expanded: true, narrow: false }), 47)
})

test('stale async watch starts cannot overwrite a newer active binding', () => {
  const first = nextWatchRequest(null, 'bb-a')
  const second = nextWatchRequest(first, 'bb-b')

  assert.equal(isCurrentWatchRequest(first, second, 'bb-a'), false)
  assert.equal(isCurrentWatchRequest(first, second, 'bb-b'), false)
  assert.equal(isCurrentWatchRequest(second, second, 'bb-b'), true)
})

test('normalizes browser bindings with a fail-closed public allowlist', () => {
  const [binding] = normalizeBrowserBindings([
    {
      browser_binding_id: ' bb-public ',
      bindingId: 'bb-private-alias',
      title: '商品数据',
      status: 'awaiting_approval',
      state: 'bound',
      statusLabel: '已暂停 · 等待确认',
      progress: '1/4',
      pageTitle: 'Temu 卖家中心 · 商品数据',
      url: 'agentseller.temu.com/newon/goods-data',
      latencyMs: 86,
      latency_ms: 87,
      viewport: '1280×720',
      thumbnailUrl: 'data:image/png;base64,public',
      watchable: true,
      session_id: 'session-public',
      takeover_reason: 'captcha',
      devFixture: 'anchor',
      target_id: 'target-private',
      targetId: 'target-private-camel',
      webSocketDebuggerUrl: 'ws://private',
      cdp_base_url: 'http://private',
      browser_ws_url: 'ws://private-browser',
      target_ws_url: 'ws://private-target',
      profile_path: '/private/profile',
      profilePath: '/private/profile-camel',
      pid: 1234,
      token: 'secret-token',
      run_uid: 'run-private',
      focused: true,
      frame: { jpeg: 'private-frame-bytes' },
      frameBytes: 'private-frame-bytes',
      nestedPrivate: {
        target_id: 'nested-target',
        token: 'nested-token',
      },
      unknownField: 'must-not-survive',
    },
  ])

  assert.deepEqual(binding, {
    browser_binding_id: 'bb-public',
    title: '商品数据',
    status: 'awaiting_approval',
    state: 'bound',
    statusLabel: '已暂停 · 等待确认',
    progress: '1/4',
    pageTitle: 'Temu 卖家中心 · 商品数据',
    url: 'agentseller.temu.com/newon/goods-data',
    latencyMs: 86,
    latency_ms: 87,
    viewport: '1280×720',
    thumbnailUrl: 'data:image/png;base64,public',
    watchable: true,
    session_id: 'session-public',
    takeover_reason: 'captcha',
    devFixture: 'anchor',
  })
})

test('extracts the real session key and allowlisted takeover reason for viewport controls', () => {
  const bindings = extractBrowserBindingsFromSessions({
    'session-real': {
      sessionId: '',
      title: '验证任务',
      browser_binding_id: 'bb-captcha',
      runStatus: 'failed',
      runFailure: {
        browser_binding_id: 'bb-captcha',
        takeover_reason: 'captcha',
      },
    },
  })

  assert.deepEqual(bindings, [{
    browser_binding_id: 'bb-captcha',
    session_id: 'session-real',
    title: '验证任务',
    status: 'failed',
    state: 'bound',
    watchable: true,
    takeover_reason: 'captcha',
  }])

  const [invalid] = normalizeBrowserBindings([{
    browser_binding_id: 'bb-invalid',
    session_id: 'session-real',
    takeover_reason: 'arbitrary-private-value',
  }])
  assert.equal(invalid.session_id, 'session-real')
  assert.equal(invalid.takeover_reason, undefined)
})
