const test = require('node:test')
const assert = require('node:assert/strict')

const { createProtectAgentEventsForRenderer } = require('./agentEventsMain')

test('main approval protection preserves public binding through reducer while filtering adapter audit fields', async () => {
  const { emptyAgentWorkbenchState, reduceAgentEvents } = await import('./renderer/utils/agentWorkbenchState.js')
  const protectAgentEventsForRenderer = createProtectAgentEventsForRenderer({
    readApprovalEvidenceForApproval: async () => ({ mime: 'image/png', bytes: new Uint8Array([1]) }),
  })
  const approvalEvent = {
    event_id: 'evt-approval-binding',
    sequence: 12,
    session_id: 'local-agent-session',
    type: 'approval_required',
    payload: {
      approval_id: 'approval-binding',
      session_id: 'local-agent-session',
      canonical_tool: 'author.install_adapter',
      browser_binding_id: 'bb-public',
      adapter_id: 'tmall-ops-assistant',
      version: '2026.07.14',
      files: [
        ' manifest.yaml ',
        'scripts/export.js',
        '中文/导出.js',
        '/Users/xingyicheng/private/adapter.js',
        '../secret.js',
        'scripts/../secret.js',
        './dot.js',
        'scripts/.',
        'scripts//double.js',
        'C:/private/adapter.js',
        'C:\\private\\adapter.js',
        '~/.ssh/config',
        'https://example.test/adapter.js',
        'file:///tmp/adapter.js',
        '//server/share/adapter.js',
        'scripts\\windows.js',
        'bad\u0000nul.js',
        'bad\u001fcontrol.js',
        '',
        '   ',
        '.',
        false,
        { path: '/Users/xingyicheng/private/object.js' },
      ],
      content_hash: 'sha256:content-public',
      artifact_hash: 'sha256:artifact-private',
      evidence_hash: 'sha256:evidence-private',
      target_id: 'target-private',
      runtime_generation: 'runtime-private',
      target_generation: 'target-generation-private',
      browser_generation: 'browser-generation-private',
      nonce: 'nonce-private',
      credentials: { api_key: 'sk-private' },
      local_path: '/Users/xingyicheng/private/adapter',
      webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/private',
      cdp_base_url: 'http://127.0.0.1:9222',
    },
  }

  const protectedEvents = await protectAgentEventsForRenderer([approvalEvent])
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), protectedEvents)

  assert.equal(protectedEvents[0].payload.browser_binding_id, 'bb-public')
  assert.equal(state.sessions['local-agent-session'].browser_binding_id, 'bb-public')
  assert.equal(state.sessions['local-agent-session'].pendingApproval.browser_binding_id, 'bb-public')
  assert.equal(protectedEvents[0].payload.adapter_id, 'tmall-ops-assistant')
  assert.equal(protectedEvents[0].payload.version, '2026.07.14')
  assert.deepEqual(protectedEvents[0].payload.files, ['manifest.yaml', 'scripts/export.js', '中文/导出.js'])
  assert.equal(protectedEvents[0].payload.content_hash, 'sha256:content-public')

  const serialized = JSON.stringify(protectedEvents)
  for (const forbidden of [
    'artifact_hash',
    'sha256:artifact-private',
    'evidence_hash',
    'sha256:evidence-private',
    'target_id',
    'target-private',
    'runtime_generation',
    'target-generation-private',
    'browser-generation-private',
    'nonce-private',
    'credentials',
    'sk-private',
    'local_path',
    '/Users/xingyicheng/private/adapter',
    '../secret.js',
    'scripts/../secret.js',
    './dot.js',
    'scripts/.',
    'scripts//double.js',
    'C:/private/adapter.js',
    'C:\\private\\adapter.js',
    '~/.ssh/config',
    'https://example.test/adapter.js',
    'file:///tmp/adapter.js',
    '//server/share/adapter.js',
    'scripts\\windows.js',
    'bad\\u0000nul.js',
    'bad\\u001fcontrol.js',
    '/Users/xingyicheng/private/object.js',
    'webSocketDebuggerUrl',
    'cdp_base_url',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(forbidden.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
  }
})

test('main approval protection fetches evidence bytes from public API approval event and returns renderer-safe payload', async () => {
  const evidenceRequests = []
  const protectAgentEventsForRenderer = createProtectAgentEventsForRenderer({
    readApprovalEvidenceForApproval: async (approvalId, sessionId) => {
      evidenceRequests.push({ approvalId, sessionId })
      return { mime: 'image/png', bytes: new Uint8Array([9, 8, 7]) }
    },
  })

  const result = await protectAgentEventsForRenderer([{
    event_id: 'evt-approval-public',
    sequence: 11,
    session_id: 'session-public',
    turn_id: 'turn-public',
    type: 'approval_required',
    payload: {
      approval_id: 'approval-public',
      session_id: 'session-public',
      title: 'Confirm goods data extraction',
      description: 'Read the current goods data report.',
      summary: 'Public approval copy',
      scope: 'tool_call',
      canonical_tool: 'scripts.run',
      adapter_label: 'Temu',
      task_label: 'Goods Data',
      url: 'https://seller.example.test/item/1',
      captured_at: '2026-07-14T03:45:00+08:00',
      risk: { effect_level: 'remote_read', egress_level: 'business_detail' },
      evidence_hash: 'sha256-private',
      evidence_url: '/agent/approval-evidence/private.png',
      browser_binding_id: 'bb-public',
      runtime_generation: 'runtime-private',
      target_id: 'target-private',
      nonce: 'nonce-private',
    },
  }])

  assert.deepEqual(evidenceRequests, [{ approvalId: 'approval-public', sessionId: 'session-public' }])
  assert.equal(result[0].session_id, 'session-public')
  assert.equal(result[0].payload.approval_id, 'approval-public')
  assert.equal(result[0].payload.title, 'Confirm goods data extraction')
  assert.equal(result[0].payload.description, 'Read the current goods data report.')
  assert.equal(result[0].payload.summary, 'Public approval copy')
  assert.equal(result[0].payload.scope, 'tool_call')
  assert.equal(result[0].payload.canonical_tool, 'scripts.run')
  assert.equal(result[0].payload.adapter_label, 'Temu')
  assert.equal(result[0].payload.task_label, 'Goods Data')
  assert.deepEqual(result[0].payload.risk, { effect_level: 'remote_read', egress_level: 'business_detail' })
  assert.equal(result[0].payload.evidence.mime, 'image/png')
  assert.deepEqual([...result[0].payload.evidence.bytes], [9, 8, 7])
  assert.equal(result[0].payload.evidence.url, 'https://seller.example.test/item/1')
  assert.equal(result[0].payload.evidence.captured_at, '2026-07-14T03:45:00+08:00')

  const serialized = JSON.stringify(result)
  assert.equal(result[0].payload.browser_binding_id, 'bb-public')
  for (const forbidden of [
    'evidence_hash',
    'sha256-private',
    'evidence_url',
    'approval-evidence/private',
    'runtime_generation',
    'runtime-private',
    'target_id',
    'target-private',
    'nonce-private',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(forbidden.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
  }
  assert.doesNotThrow(() => structuredClone(result))
})

test('main protection keeps production message delta stream clone-safe through reducer', async () => {
  const { emptyAgentWorkbenchState, reduceAgentEvents } = await import('./renderer/utils/agentWorkbenchState.js')
  const protectAgentEventsForRenderer = createProtectAgentEventsForRenderer({
    readApprovalEvidenceForApproval: async () => null,
  })
  const event = {
    event_id: 'assistant-turn-live-delta-1',
    type: 'message_delta',
    payload: {
      message_id: 'assistant-turn-live',
      role: 'assistant',
      delta: 'LIVE-IPC-OK',
      token: 'must-not-cross',
    },
  }

  const protectedEvents = await protectAgentEventsForRenderer([event])
  const state = reduceAgentEvents(emptyAgentWorkbenchState(), protectedEvents)

  assert.deepEqual(protectedEvents, [{
    event_id: 'assistant-turn-live-delta-1',
    type: 'message_delta',
    payload: {
      message_id: 'assistant-turn-live',
      role: 'assistant',
      delta: 'LIVE-IPC-OK',
    },
  }])
  assert.deepEqual(state.messages, [{
    id: 'assistant-turn-live',
    role: 'assistant',
    text: 'LIVE-IPC-OK',
    sequence: 0,
  }])
  assert.doesNotThrow(() => structuredClone(protectedEvents))
})
