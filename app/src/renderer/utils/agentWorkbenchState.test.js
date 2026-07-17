import test from 'node:test'
import assert from 'node:assert/strict'

import {
  applyTurnQueued,
  buildLocalApprovalDecisionEvent,
  buildStartTurnDto,
  closeAgentSession,
  currentTurnCursor,
  emptyAgentWorkbenchState,
  humanizeToolStepLabel,
  isLocalAgentSessionId,
  hydrateWorkbenchSessions,
  listAgentSessions,
  loadWorkbenchSessions,
  openNewAgentSession,
  promoteLocalSession,
  reduceAgentEvents,
  routeAgentEventsForTurn,
  saveWorkbenchSessions,
  selectAgentSession,
  serializeWorkbenchSessions,
} from './agentWorkbenchState.js'

test('event reducer de-duplicates sequence and keeps approval pending', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    { sequence: 1, type: 'message_delta', payload: { text: '正在' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
  ])

  assert.equal(state.lastSequence, 2)
  assert.equal(state.pendingApproval.approval_id, 'ap-1')
  assert.equal(state.messages.length, 1)
})

test('message deltas preserve streamed whitespace while appending to one message', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    { sequence: 1, turn_id: 'turn-text', type: 'message_delta', payload: { message_id: 'assistant-turn-text', delta: 'Hello' } },
    { sequence: 2, turn_id: 'turn-text', type: 'message_delta', payload: { message_id: 'assistant-turn-text', delta: ' world' } },
    { sequence: 3, turn_id: 'turn-text', type: 'message_delta', payload: { message_id: 'assistant-turn-text', delta: '\nNext line' } },
  ])

  assert.equal(state.messages.length, 1)
  assert.equal(state.messages[0].text, 'Hello world\nNext line')
})

test('approval_required normalizes real backend evidence payload for the approval card', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    {
      sequence: 1,
      type: 'approval_required',
      payload: {
        approval_id: 'approval-real',
        canonical_tool: 'scripts.run',
        evidence_hash: 'sha256:evidence-real',
        evidence_url: '/agent/approval-evidence/binding-1/public.png',
        url: 'https://agentseller.temu.com/newon/goods-data',
        captured_at: '2026-07-13T00:00:00+00:00',
      },
    },
  ])

  assert.equal(state.pendingApproval.approval_id, 'approval-real')
  assert.deepEqual(state.pendingApproval.evidence, {
    artifact_hash: 'sha256:evidence-real',
    artifact_url: '/agent/approval-evidence/binding-1/public.png',
    url: 'https://agentseller.temu.com/newon/goods-data',
    captured_at: '2026-07-13T00:00:00+00:00',
  })
})

test('reduceAgentEvents stores permission shell and diff cards', () => {
  const state = emptyAgentWorkbenchState()
  const next = reduceAgentEvents(state, [
    {
      sequence: 1,
      session_id: 's1',
      turn_id: 't1',
      type: 'permission_request',
      payload: {
        permission_id: 'perm-1',
        tool_name: 'shell.exec',
        summary: 'Run tests',
        decision_options: ['allow_once', 'allow_session', 'deny'],
      },
    },
    {
      sequence: 2,
      session_id: 's1',
      turn_id: 't1',
      type: 'shell_task',
      payload: {
        shell_task_id: 'shell-1',
        status: 'completed',
        exit_code: 0,
        output: 'ok',
      },
    },
    {
      sequence: 3,
      session_id: 's1',
      turn_id: 't1',
      type: 'workspace_diff',
      payload: {
        checkpoint_id: 'ck-1',
        summary: '1 file changed',
        files: [{ path: 'notes.txt', lines_added: 1, lines_removed: 0 }],
      },
    },
  ])

  const session = next.sessions.s1
  assert.equal(session.permissions[0].permission_id, 'perm-1')
  assert.equal(session.shellTasks[0].shell_task_id, 'shell-1')
  assert.equal(session.workspaceDiffs[0].checkpoint_id, 'ck-1')
})

test('permission state defaults include project-level approval option', () => {
  const next = reduceAgentEvents(emptyAgentWorkbenchState(), [
    {
      sequence: 1,
      session_id: 's1',
      turn_id: 't1',
      type: 'permission_request',
      payload: {
        permission_id: 'perm-project-default',
        tool_name: 'schedules.create',
        summary: 'Create schedule',
      },
    },
  ])

  assert.deepEqual(next.sessions.s1.permissions[0].decision_options, ['allow_once', 'allow_session', 'allow_project', 'deny'])
})

test('event reducer keeps sessions and turns isolated while sharing provider selection', () => {
  let state = emptyAgentWorkbenchState()
  state = selectAgentSession(state, 'session-a')
  state = reduceAgentEvents(state, [
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-a', type: 'message_delta', payload: { text: 'A' } },
    { sequence: 2, session_id: 'session-a', turn_id: 'turn-a', type: 'run_status', payload: { status: 'running' } },
  ])
  state = selectAgentSession(state, 'session-b')
  state = reduceAgentEvents(state, [
    { sequence: 1, session_id: 'session-b', turn_id: 'turn-b', type: 'message_delta', payload: { text: 'B' } },
    { sequence: 2, session_id: 'session-b', turn_id: 'turn-b', type: 'approval_required', payload: { approval_id: 'ap-b' } },
  ])

  assert.equal(state.sessions['session-a'].messages[0].text, 'A')
  assert.equal(state.sessions['session-a'].runStatus, 'running')
  assert.equal(state.sessions['session-a'].pendingApproval, null)
  assert.equal(state.sessions['session-b'].messages[0].text, 'B')
  assert.equal(state.sessions['session-b'].pendingApproval.approval_id, 'ap-b')
  assert.equal(state.selectedSessionId, 'session-b')
  assert.equal(state.mode, 'auto')
  assert.deepEqual(state.model, { provider_id: '1xm', model_id: 'gpt-5.6-terra' })
})

test('approval decision events clear approval without erasing run status', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    { sequence: 1, type: 'run_status', payload: { status: 'awaiting_approval' } },
    { sequence: 2, type: 'approval_required', payload: { approval_id: 'ap-1' } },
    { sequence: 3, type: 'approval_decided', payload: { approval_id: 'ap-1', decision: 'reject' } },
  ])

  assert.equal(state.pendingApproval, null)
  assert.equal(state.runStatus, 'awaiting_approval')
})

test('run_failed stores only public retry state and keeps the browser binding for recovery', () => {
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), [
    {
      sequence: 1,
      type: 'run_failed',
      payload: {
        run_ref: 'runref-opaque',
        browser_binding_id: 'bb-public',
        code: 'target_not_ready',
        message: '页面未加载或未登录，请在抓虾内完成登录后重试。',
        can_request_control: true,
        takeover_reason: 'captcha',
        phase: 'ensure_target',
        error: 'ws://127.0.0.1:9222/private /Users/example/secret',
      },
    },
  ])

  assert.equal(state.runStatus, 'failed')
  assert.equal(state.sessions[state.selectedSessionId].browser_binding_id, 'bb-public')
  assert.deepEqual(state.sessions[state.selectedSessionId].runFailure, {
    code: 'target_not_ready',
    message: '页面未加载或未登录，请在抓虾内完成登录后重试。',
    can_request_control: true,
    browser_binding_id: 'bb-public',
    takeover_reason: 'captcha',
  })
  assert.doesNotMatch(JSON.stringify(state.sessions[state.selectedSessionId].runFailure), /ws:|\/Users\//)
})

test('event reducer de-duplicates by turn and sequence inside one session', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-a', type: 'message_delta', payload: { message_id: 'msg-a', text: 'A' } },
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b', text: 'B' } },
    { sequence: 1, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b-dupe', text: 'B duplicate' } },
  ])

  assert.deepEqual(state.messages.map(item => item.text), ['A', 'B'])
  assert.equal(state.sessions['session-a'].turnCursors['turn-a'], 1)
  assert.equal(state.sessions['session-a'].turnCursors['turn-b'], 1)
  assert.equal(currentTurnCursor(state), 1)
})

test('event reducer keeps the polling cursor scoped to the selected turn', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    { sequence: 4, session_id: 'session-a', turn_id: 'turn-a', type: 'message_delta', payload: { message_id: 'msg-a', text: 'A' } },
    { sequence: 2, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b', text: 'B' } },
  ])

  assert.equal(state.sessions['session-a'].lastSequence, 4)
  assert.equal(state.sessions['session-a'].turnId, 'turn-b')
  assert.equal(currentTurnCursor(state), 2)

  state = reduceAgentEvents(state, [
    { sequence: 3, session_id: 'session-a', turn_id: 'turn-b', type: 'message_delta', payload: { message_id: 'msg-b2', text: 'B2' } },
  ])

  assert.equal(state.sessions['session-a'].turnCursors['turn-a'], 4)
  assert.equal(state.sessions['session-a'].turnCursors['turn-b'], 3)
  assert.equal(currentTurnCursor(state), 3)
})

test('queued turn update projects selected session busy state before polling events', () => {
  const state = selectAgentSession(emptyAgentWorkbenchState(), 'session-a')

  const next = applyTurnQueued(state, 'session-a', { turn_id: 'turn-a', status: 'queued' })

  assert.equal(next.selectedSessionId, 'session-a')
  assert.equal(next.sessions['session-a'].turnId, 'turn-a')
  assert.equal(next.sessions['session-a'].runStatus, 'queued')
  assert.equal(next.runStatus, 'queued')
})

test('queued turn update projects one accepted user message after start succeeds', () => {
  const state = selectAgentSession(emptyAgentWorkbenchState(), 'session-a')

  let next = applyTurnQueued(state, 'session-a', { turn_id: 'turn-a', status: 'queued' }, '只回复：LIVE-IPC-OK')
  next = applyTurnQueued(next, 'session-a', { turn_id: 'turn-a', status: 'queued' }, '只回复：LIVE-IPC-OK')

  assert.deepEqual(next.sessions['session-a'].messages, [{
    id: 'user-turn-a',
    role: 'user',
    text: '只回复：LIVE-IPC-OK',
    sequence: 0,
  }])
})

test('queued turn update projects deterministic attachment-only user message', () => {
  const state = selectAgentSession(emptyAgentWorkbenchState(), 'session-a')

  const next = applyTurnQueued(
    state,
    'session-a',
    { turn_id: 'turn-attachments', status: 'queued', attachment_summary: { count: 2 } },
    '',
  )

  assert.deepEqual(next.sessions['session-a'].messages, [{
    id: 'user-turn-attachments',
    role: 'user',
    text: '已发送 2 个附件',
    sequence: 0,
  }])
})

test('start turn DTO is structured-cloneable and only carries allowed primitive fields', () => {
  const reactiveLikeState = {
    mode: 'auto',
    model: {
      provider_id: '1xm',
      model_id: 'gpt-5.6-terra',
      nested: { forbidden: true },
    },
    providers: [{ id: '1xm' }],
    messages: [{ role: 'assistant', content: 'forbidden history' }],
    circular: null,
    callback: () => {},
  }
  reactiveLikeState.circular = reactiveLikeState

  const dto = buildStartTurnDto(reactiveLikeState, '  inspect sku data  ', [' file-1 ', '', 99])

  assert.deepEqual(dto, {
    content: 'inspect sku data',
    mode: 'auto',
    provider_id: '1xm',
    model_id: 'gpt-5.6-terra',
    model: { provider_id: '1xm', model_id: 'gpt-5.6-terra' },
    attachment_ids: ['file-1', '99'],
    messages: [{ role: 'user', content: 'inspect sku data' }],
  })
  assert.deepEqual(structuredClone(dto), dto)
})

test('local approval decision events do not consume backend sequence or cursor', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    { sequence: 5, session_id: 'session-a', turn_id: 'turn-a', type: 'approval_required', payload: { approval_id: 'ap-1' } },
  ])

  state = reduceAgentEvents(state, [buildLocalApprovalDecisionEvent('ap-1', 'allow_once')])

  assert.equal(state.sessions['session-a'].lastSequence, 5)
  assert.equal(currentTurnCursor(state), 5)
  assert.equal(state.sessions['session-a'].seenSequences.has('turn-a:6'), false)

  state = reduceAgentEvents(state, [
    { sequence: 6, session_id: 'session-a', turn_id: 'turn-a', type: 'turn_status', payload: { status: 'running' } },
  ])

  assert.equal(state.sessions['session-a'].runStatus, 'running')
  assert.equal(state.sessions['session-a'].lastSequence, 6)
  assert.equal(currentTurnCursor(state), 6)
})

test('local approval decision events target the captured session even after selection changes', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    {
      sequence: 5,
      session_id: 'session-a',
      turn_id: 'turn-a',
      type: 'approval_required',
      payload: { approval_id: 'ap-a', browser_binding_id: 'bb-a' },
    },
  ])
  state = selectAgentSession(state, 'session-b')
  state = reduceAgentEvents(state, [
    {
      sequence: 1,
      session_id: 'session-b',
      turn_id: 'turn-b',
      type: 'approval_required',
      payload: { approval_id: 'ap-b', browser_binding_id: 'bb-b' },
    },
  ])

  state = reduceAgentEvents(state, [
    buildLocalApprovalDecisionEvent('ap-a', 'allow_once', { sessionId: 'session-a', turnId: 'turn-a' }),
  ])

  assert.equal(state.selectedSessionId, 'session-b')
  assert.equal(state.sessions['session-a'].pendingApproval, null)
  assert.equal(state.sessions['session-a'].approvalStatus, 'allow_once')
  assert.equal(state.sessions['session-a'].browser_binding_id, 'bb-a')
  assert.equal(state.sessions['session-a'].lastSequence, 5)
  assert.equal(state.sessions['session-b'].pendingApproval.approval_id, 'ap-b')
  assert.equal(state.sessions['session-b'].browser_binding_id, 'bb-b')
  assert.equal(currentTurnCursor(state), 1)
})

test('browser binding survives approval clearing until authoritative terminal event', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    {
      sequence: 1,
      session_id: 'session-a',
      turn_id: 'turn-a',
      type: 'approval_required',
      payload: { approval_id: 'ap-1', browser_binding_id: 'bb-session-a' },
    },
  ])

  assert.equal(state.pendingApproval.browser_binding_id, 'bb-session-a')
  assert.equal(state.sessions['session-a'].browser_binding_id, 'bb-session-a')

  state = reduceAgentEvents(state, [buildLocalApprovalDecisionEvent('ap-1', 'allow_once')])

  assert.equal(state.pendingApproval, null)
  assert.equal(state.sessions['session-a'].browser_binding_id, 'bb-session-a')

  state = reduceAgentEvents(state, [
    { sequence: 2, session_id: 'session-a', turn_id: 'turn-a', type: 'turn_status', payload: { status: 'completed' } },
  ])

  // Keep binding after terminal so the in-app preview can still show login/error pages.
  assert.equal(state.sessions['session-a'].browser_binding_id, 'bb-session-a')
})

test('run statuses keep browser binding; only binding lifecycle events clear it', () => {
  const keepStatuses = [
    'queued',
    'running',
    'awaiting_approval',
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
  ]

  for (const status of keepStatuses) {
    const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), `session-${status}`), [
      {
        sequence: 1,
        session_id: `session-${status}`,
        turn_id: `turn-${status}`,
        type: 'approval_required',
        payload: { approval_id: `ap-${status}`, browser_binding_id: `bb-${status}` },
      },
      {
        sequence: 2,
        session_id: `session-${status}`,
        turn_id: `turn-${status}`,
        type: 'turn_status',
        payload: { status },
      },
    ])
    assert.equal(state.sessions[`session-${status}`].browser_binding_id, `bb-${status}`, `${status} should keep binding`)
  }

  const cleared = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-released'), [
    {
      sequence: 1,
      session_id: 'session-released',
      turn_id: 'turn-released',
      type: 'approval_required',
      payload: { approval_id: 'ap-released', browser_binding_id: 'bb-released' },
    },
    {
      sequence: 2,
      session_id: 'session-released',
      turn_id: 'turn-released',
      type: 'browser_binding_status',
      payload: { status: 'released' },
    },
  ])
  assert.equal(cleared.sessions['session-released'].browser_binding_id, '')
})

test('browser_workspace_request with binding id opens preview before approval', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-ws'), [
    {
      sequence: 1,
      session_id: 'session-ws',
      turn_id: 'turn-ws',
      type: 'browser_workspace_request',
      payload: {
        expand: true,
        browser_binding_id: 'bb-early',
        message: '已绑定内置浏览器预览',
      },
    },
  ])
  assert.equal(state.sessions['session-ws'].browser_binding_id, 'bb-early')
  assert.equal(state.sessions['session-ws'].uiHints.expandBrowserPanel, true)
  assert.equal(state.sessions['session-ws'].uiHints.browserBindingId, 'bb-early')
})

test('targeted backend events without session id are routed to the requested session', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-a'), [
    {
      sequence: 5,
      session_id: 'session-a',
      turn_id: 'turn-a',
      type: 'approval_required',
      payload: { approval_id: 'ap-a', browser_binding_id: 'bb-a' },
    },
  ])
  state = selectAgentSession(state, 'session-b')
  state = reduceAgentEvents(state, [
    {
      sequence: 1,
      session_id: 'session-b',
      turn_id: 'turn-b',
      type: 'approval_required',
      payload: { approval_id: 'ap-b', browser_binding_id: 'bb-b' },
    },
  ])

  const routed = routeAgentEventsForTurn([
    { sequence: 6, turn_id: 'turn-a', type: 'turn_status', payload: { status: 'running' } },
  ], { sessionId: 'session-a', turnId: 'turn-a' })
  state = reduceAgentEvents(state, routed)

  assert.equal(state.selectedSessionId, 'session-b')
  assert.equal(state.sessions['session-a'].runStatus, 'running')
  assert.equal(state.sessions['session-a'].lastSequence, 6)
  assert.equal(state.sessions['session-b'].pendingApproval.approval_id, 'ap-b')
  assert.equal(state.sessions['session-b'].runStatus, 'idle')
  assert.equal(state.sessions['session-b'].lastSequence, 1)
  assert.equal(currentTurnCursor(state), 1)
})

test('targeted backend event routing rejects mismatched turn or session ids', () => {
  assert.throws(
    () => routeAgentEventsForTurn([
      { sequence: 6, turn_id: 'turn-other', type: 'turn_status', payload: { status: 'running' } },
    ], { sessionId: 'session-a', turnId: 'turn-a' }),
    /agent event turn mismatch/
  )
  assert.throws(
    () => routeAgentEventsForTurn([
      { sequence: 6, session_id: 'session-b', turn_id: 'turn-a', type: 'turn_status', payload: { status: 'running' } },
    ], { sessionId: 'session-a', turnId: 'turn-a' }),
    /agent event session mismatch/
  )
})

test('promoteLocalSession replaces the local placeholder in place without orphaning history', () => {
  let state = emptyAgentWorkbenchState()
  assert.equal(isLocalAgentSessionId(state.selectedSessionId), true)
  state = reduceAgentEvents(state, [
    { sequence: 1, type: 'message_delta', payload: { message_id: 'm1', text: 'local draft context' } },
  ])
  const localId = state.selectedSessionId
  state = promoteLocalSession(state, localId, 'session-server-1')

  assert.equal(state.selectedSessionId, 'session-server-1')
  assert.equal(state.sessions[localId], undefined)
  assert.equal(state.sessions['session-server-1'].messages[0].text, 'local draft context')
  assert.equal(listAgentSessions(state).length, 1)
})

test('applyTurnQueued after promote keeps the first user message on the promoted session', () => {
  let state = emptyAgentWorkbenchState()
  const localId = state.selectedSessionId
  state = promoteLocalSession(state, localId, 'session-server-2')
  state = applyTurnQueued(state, 'session-server-2', { turn_id: 'turn-1', status: 'queued' }, '你好')

  assert.equal(Object.keys(state.sessions).length, 1)
  assert.equal(state.selectedSessionId, 'session-server-2')
  assert.equal(state.messages[0].text, '你好')
  assert.equal(state.sessions['session-server-2'].title, '你好')
  assert.equal(state.sessions[localId], undefined)
})

test('openNewAgentSession and closeAgentSession manage many local sessions', () => {
  let state = emptyAgentWorkbenchState()
  const first = state.selectedSessionId
  state = openNewAgentSession(state, 'local-second')
  state = openNewAgentSession(state, 'local-third')
  assert.equal(listAgentSessions(state).length, 3)
  assert.equal(state.selectedSessionId, 'local-third')

  state = closeAgentSession(state, 'local-second')
  assert.equal(listAgentSessions(state).length, 2)
  assert.equal(state.sessions['local-second'], undefined)
  assert.equal(state.selectedSessionId, 'local-third')

  state = closeAgentSession(state, first)
  state = closeAgentSession(state, 'local-third')
  assert.equal(listAgentSessions(state).length, 1)
  assert.equal(isLocalAgentSessionId(state.selectedSessionId), true)
})

test('openNewAgentSession appends chips at the end instead of reordering by id', () => {
  let state = emptyAgentWorkbenchState()
  const first = state.selectedSessionId
  state = openNewAgentSession(state, 'local-zzz')
  state = openNewAgentSession(state, 'local-aaa')
  assert.deepEqual(
    listAgentSessions(state).map(session => session.sessionId),
    [first, 'local-zzz', 'local-aaa'],
  )
  assert.deepEqual(state.sessionOrder, [first, 'local-zzz', 'local-aaa'])
})

test('promoteLocalSession keeps the original strip position', () => {
  let state = emptyAgentWorkbenchState()
  const first = state.selectedSessionId
  state = openNewAgentSession(state, 'local-middle')
  state = openNewAgentSession(state, 'local-tail')
  state = promoteLocalSession(state, 'local-middle', 'session-server-middle')
  assert.deepEqual(
    listAgentSessions(state).map(session => session.sessionId),
    [first, 'session-server-middle', 'local-tail'],
  )
})

test('workbench sessions survive serialize/hydrate and localStorage round-trip', () => {
  let state = emptyAgentWorkbenchState()
  state = openNewAgentSession(state, 'local-keep')
  state = applyTurnQueued(state, 'local-keep', { turn_id: 'turn-1', status: 'completed' }, '导出 Temu 近7天商品数据')
  const snapshot = serializeWorkbenchSessions(state)
  assert.equal(snapshot.sessions['local-keep'].messages[0].text, '导出 Temu 近7天商品数据')

  const restored = hydrateWorkbenchSessions(snapshot)
  assert.equal(restored.selectedSessionId, 'local-keep')
  assert.equal(restored.sessions['local-keep'].messages[0].text, '导出 Temu 近7天商品数据')
  assert.deepEqual(restored.sessionOrder.slice(-1), ['local-keep'])

  const memory = {
    data: new Map(),
    getItem(key) { return this.data.get(key) || null },
    setItem(key, value) { this.data.set(key, String(value)) },
  }
  assert.equal(saveWorkbenchSessions(state, memory), true)
  const loaded = loadWorkbenchSessions(memory)
  assert.equal(loaded.sessions['local-keep'].title.includes('导出') || loaded.sessions['local-keep'].messages.length > 0, true)
})

test('humanizeToolStepLabel maps script tools to Chinese labels', () => {
  assert.equal(humanizeToolStepLabel('scripts_search'), '查找可复用脚本')
  assert.equal(humanizeToolStepLabel('scripts.search'), '查找可复用脚本')
  assert.equal(humanizeToolStepLabel('scripts_inspect'), '检查任务参数')
  assert.equal(humanizeToolStepLabel('scripts.inspect'), '检查任务参数')
  assert.equal(humanizeToolStepLabel('scripts_run'), '执行脚本')
  assert.equal(humanizeToolStepLabel('scripts.run'), '执行脚本')
  assert.equal(humanizeToolStepLabel('查找可复用脚本'), '查找可复用脚本')
  assert.equal(humanizeToolStepLabel('unknown_tool_xyz'), 'unknown_tool_xyz')
})

test('tool_call steps surface Chinese labels while keeping English tool codes', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-steps'), [
    {
      sequence: 1,
      session_id: 'session-steps',
      turn_id: 'turn-steps',
      type: 'tool_call',
      payload: {
        tool_call_id: 'tc-search',
        name: 'scripts_search',
        status: 'running',
      },
    },
    {
      sequence: 2,
      session_id: 'session-steps',
      turn_id: 'turn-steps',
      type: 'tool_result',
      payload: {
        tool_call_id: 'tc-search',
        name: 'scripts_search',
        status: 'completed',
        result_count: 3,
        top_hits: [{ adapter_id: 'temu', task_id: 'goods_data' }],
      },
    },
    {
      sequence: 3,
      session_id: 'session-steps',
      turn_id: 'turn-steps',
      type: 'tool_call',
      payload: {
        tool_call_id: 'tc-inspect',
        name: 'scripts_inspect',
      },
    },
    {
      sequence: 4,
      session_id: 'session-steps',
      turn_id: 'turn-steps',
      type: 'tool_call',
      payload: {
        tool_call_id: 'tc-run',
        name: 'scripts_run',
      },
    },
  ])

  const steps = state.sessions['session-steps'].steps
  assert.equal(steps.length, 3)
  assert.equal(steps[0].label, '查找可复用脚本')
  assert.equal(steps[0].code, 'scripts_search')
  assert.match(steps[0].detail, /命中 3/)
  assert.equal(steps[1].label, '检查任务参数')
  assert.equal(steps[1].code, 'scripts_inspect')
  assert.equal(steps[2].label, '执行脚本')
  assert.equal(steps[2].code, 'scripts_run')
})

test('intent_plan and capability_match events appear as task progress steps', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-plan'), [
    {
      sequence: 1,
      session_id: 'session-plan',
      turn_id: 'turn-plan',
      type: 'intent_plan',
      payload: {
        step_id: 'intent-plan-turn-plan',
        label: '理解任务',
        code: 'intent.plan',
        status: 'completed',
        summary: '下载森马云盘中指定款号的图片文件夹',
      },
    },
    {
      sequence: 2,
      session_id: 'session-plan',
      turn_id: 'turn-plan',
      type: 'capability_match',
      payload: {
        step_id: 'capability-match-call-search',
        label: '匹配可用能力',
        code: 'capability.match',
        status: 'fully_satisfies',
        summary: '已匹配 script:semir-cloud-drive/batch_image_download',
      },
    },
  ])

  const steps = state.sessions['session-plan'].steps
  assert.equal(steps[0].label, '理解任务')
  assert.equal(steps[0].code, 'intent.plan')
  assert.equal(steps[0].detail, '下载森马云盘中指定款号的图片文件夹')
  assert.equal(steps[1].label, '匹配可用能力')
  assert.equal(steps[1].code, 'capability.match')
  assert.equal(steps[1].status, 'fully_satisfies')
})

test('explore review events keep findings and the explicit user choice in session state', () => {
  let state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-explore'), [
    { sequence: 1, session_id: 'session-explore', turn_id: 'turn-explore', type: 'explore_started', payload: { review_id: 'review-1', state: 'exploring', target_summary: 'Temu 商品工作台' } },
    { sequence: 2, session_id: 'session-explore', turn_id: 'turn-explore', type: 'explore_findings', payload: { review_id: 'review-1', observed_constraints: ['需要登录'], test_evidence: ['search: 0'] } },
    { sequence: 3, session_id: 'session-explore', turn_id: 'turn-explore', type: 'explore_choice_required', payload: { review_id: 'review-1', choices: ['one_off', 'solidify'] } },
  ])

  assert.deepEqual(state.sessions['session-explore'].exploreReview, {
    review_id: 'review-1',
    state: 'exploring',
    target_summary: 'Temu 商品工作台',
    observed_constraints: ['需要登录'],
    test_evidence: ['search: 0'],
    choices: ['one_off', 'solidify'],
  })

  state = reduceAgentEvents(state, [
    { sequence: 4, session_id: 'session-explore', turn_id: 'turn-explore', type: 'explore_choice_resolved', payload: { review_id: 'review-1', choice: 'solidify', state: 'reviewing_adapter', next_tool: 'author.draft_adapter' } },
  ])

  assert.equal(state.sessions['session-explore'].exploreReview.choice, 'solidify')
  assert.equal(state.sessions['session-explore'].exploreReview.state, 'reviewing_adapter')
  assert.equal(state.sessions['session-explore'].exploreReview.next_tool, 'author.draft_adapter')
})

test('full-match explore review preserves an explicit empty choice allowlist and reuse recommendation', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-reuse'), [
    { sequence: 1, session_id: 'session-reuse', turn_id: 'turn-reuse', type: 'explore_started', payload: { review_id: 'review-reuse', state: 'exploring', target_summary: '已有可复用能力' } },
    { sequence: 2, session_id: 'session-reuse', turn_id: 'turn-reuse', type: 'explore_choice_required', payload: { review_id: 'review-reuse', choices: [], solidify_available: false, recommendation: 'reuse' } },
  ])

  assert.deepEqual(state.sessions['session-reuse'].exploreReview, {
    review_id: 'review-reuse',
    state: 'exploring',
    target_summary: '已有可复用能力',
    choices: [],
    solidify_available: false,
    recommendation: 'reuse',
  })
})

test('analysis source event attaches an opaque source file chip to the next assistant report', () => {
  const state = reduceAgentEvents(selectAgentSession(emptyAgentWorkbenchState(), 'session-analysis'), [
    { sequence: 1, session_id: 'session-analysis', turn_id: 'turn-analysis', type: 'analysis_source', payload: { output_ref: 'outref-source-12345678', filename: 'goods.xlsx', kind: 'sheet' } },
    { sequence: 2, session_id: 'session-analysis', turn_id: 'turn-analysis', type: 'message_delta', payload: { message_id: 'analysis-report', role: 'assistant', delta: '这是基于证据的分析。' } },
  ])

  const report = state.sessions['session-analysis'].messages.find(message => message.id === 'analysis-report')
  assert.deepEqual(report.sourceFile, { output_ref: 'outref-source-12345678', filename: 'goods.xlsx', kind: 'sheet' })
  assert.equal(state.sessions['session-analysis'].pendingAnalysisSource, null)
  assert.doesNotMatch(JSON.stringify(serializeWorkbenchSessions(state)), /\/Users|C:\\Users|path/)
})
