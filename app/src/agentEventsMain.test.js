const test = require('node:test')
const assert = require('node:assert/strict')

const { createProtectAgentEventsForRenderer } = require('./agentEventsMain')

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
      browser_binding_id: 'bb-private',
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
  for (const forbidden of [
    'evidence_hash',
    'sha256-private',
    'evidence_url',
    'approval-evidence/private',
    'browser_binding_id',
    'bb-private',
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
