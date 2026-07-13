'use strict'

const { normalizeAgentEventsForRenderer } = require('./agentEventDto')

function createProtectAgentEventsForRenderer({ readApprovalEvidenceForApproval }) {
  async function protectApprovalEvidencePayload(payload = {}) {
    if (!payload || typeof payload !== 'object' || Array.isArray(payload)) return payload
    const next = { ...payload }
    delete next.evidence_url
    delete next.safe_evidence_url
    delete next.browser_binding_id
    const approvalId = String(next.approval_id || '').trim()
    const sessionId = String(next.session_id || '').trim()
    delete next.session_id
    if (approvalId && sessionId) {
      try {
        const evidence = await readApprovalEvidenceForApproval(approvalId, sessionId)
        next.evidence = {
          mime: evidence.mime,
          bytes: evidence.bytes,
          url: next.url || '',
          captured_at: next.captured_at || '',
        }
      } catch {
        next.evidence_unavailable = true
        next.evidence = {
          evidence_unavailable: true,
          message: '审批证据截图不可用，请拒绝后重试。',
          url: next.url || '',
          captured_at: next.captured_at || '',
        }
      }
    }
    delete next.evidence_hash
    delete next.artifact_hash
    return next
  }

  return async function protectAgentEventsForRenderer(events = []) {
    const source = Array.isArray(events) ? events : (Array.isArray(events?.events) ? events.events : null)
    if (!source) return normalizeAgentEventsForRenderer(events)
    const protectedEvents = await Promise.all(source.map(async event => {
      if (String(event?.type || '') !== 'approval_required') return event
      return {
        ...event,
        payload: await protectApprovalEvidencePayload(event.payload || {}),
      }
    }))
    return normalizeAgentEventsForRenderer(Array.isArray(events) ? protectedEvents : { ...events, events: protectedEvents })
  }
}

module.exports = {
  createProtectAgentEventsForRenderer,
}
