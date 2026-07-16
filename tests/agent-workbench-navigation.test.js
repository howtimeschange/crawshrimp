import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'

function read(path) {
  return fs.readFileSync(path, 'utf8')
}

test('App registers intelligent agent as the first top-level route and renders the workbench', () => {
  const app = read('app/src/renderer/App.vue')
  const navStart = app.indexOf('const navItems = [')
  const firstAgent = app.indexOf("id: 'agent'")
  const scripts = app.indexOf("id: 'scripts'")

  assert.notEqual(navStart, -1, 'navItems should exist')
  assert.ok(firstAgent > navStart, 'agent route should exist')
  assert.ok(firstAgent < scripts, 'agent route must be the first top-level route')
  assert.match(app, /label: '智能体'/)
  assert.match(app, /import AgentWorkbench from '\.\/views\/AgentWorkbench\.vue'/)
  assert.match(app, /<BrowserWorkspace[\s\S]*v-if="currentView === 'agent'"[\s\S]*:left-component="AgentWorkbench"/)
  assert.match(app, /:left-listeners="agentWorkbenchListeners"/)
  assert.match(app, /const currentView = ref\('agent'\)/)
})

test('Agent workbench source declares auto mode and shared composer provider model controls', () => {
  const source = read('app/src/renderer/views/AgentWorkbench.vue')
  const header = source.match(/<header class="agent-topbar">[\s\S]*?<\/header>/)?.[0] || ''
  const composer = read('app/src/renderer/components/AgentComposer.vue')

  assert.match(source, /mode:\s*'auto'/)
  assert.match(source, /provider_id/)
  assert.match(source, /model_id/)
  assert.match(source, /selectProvider/)
  assert.match(source, /selectModel/)
  assert.doesNotMatch(header, /aria-label="运行模式"/)
  assert.doesNotMatch(header, /aria-label="模型供应商"/)
  assert.doesNotMatch(header, /aria-label="模型"/)
  assert.match(composer, /aria-label="添加附件"[\s\S]*aria-label="审批偏好"[\s\S]*aria-label="模型"[\s\S]*aria-label="发送"/)
  assert.match(composer, /providerLabel[\s\S]*·[\s\S]*modelId/)
  assert.match(composer, /onDraftKeydown/)
  assert.match(composer, /event\.key !== 'Enter'|key === 'Enter'/)
  assert.match(composer, /shiftKey/)
  assert.match(composer, /审批/)
  assert.match(composer, /value="auto"[\s\S]*value="ask"[\s\S]*value="manual"/)
  assert.match(source, /defineEmits\(\[[^\]]*'browser-bindings-change'[^\]]*\]\)/)
  assert.match(source, /emit\('browser-bindings-change',\s*extractBrowserBindings\(state\)\)/)
  assert.match(source, /extractBrowserBindingsFromSessions/)
  assert.match(source, /return extractBrowserBindingsFromSessions\(nextState\.sessions\)/)
  assert.match(source, /promoteLocalSession\(state,\s*currentId/)
  assert.match(source, /openNewAgentSession|createSession/)
  assert.match(source, /closeAgentSession|closeSession/)
  assert.doesNotMatch(source, /class="agent-compose-tool" disabled/)
  assert.doesNotMatch(source, /screencast|Screencast|canvas/i)
})

test('Agent workbench does not inject demo events by default and preserves approval decisions', () => {
  const source = read('app/src/renderer/views/AgentWorkbench.vue')
  const main = read('app/src/main.js')

  assert.doesNotMatch(source, /demo-ap-1/)
  assert.match(source, /const fixtureCleanMode = computed\(\(\) => anchorFixture\.value\)/)
  assert.match(source, /if \(fixtureCleanMode\.value\) \{[\s\S]*?await loadProviders\(\)[\s\S]*?return[\s\S]*?\}/)
  assert.doesNotMatch(source, /onMounted[\s\S]{0,220}reduceAgentEvents\(state,\s*\[/)
  assert.doesNotMatch(source, /decision === 'reject' \? 'reject' : 'allow_once'/)
  assert.match(source, /decideApproval\(approval\.approval_id,\s*safeDecision\)/)
  assert.doesNotMatch(source, /decideApproval\(approval\.approval_id,\s*decision\)/)
  assert.match(source, /applyTurnQueued\(state,\s*sessionId,\s*turn(?:,\s*content)?\)/)
  assert.match(main, /\['allow_once', 'allow_session', 'reject'\]/)
  assert.match(main, /decision must be allow_once, allow_session, or reject/)
})

test('Agent workbench projects accepted user content only after startTurn resolves', () => {
  const source = read('app/src/renderer/views/AgentWorkbench.vue')
  const submitTurn = source.match(/async function submitTurn\(payload = \{\}\) \{[\s\S]*?\n}\n\nasync function pollEvents/)?.[0] || ''
  const catchBlock = submitTurn.match(/} catch \(error\) \{[\s\S]*?connection\.error = error\?\.message \|\| '启动智能体失败'[\s\S]*?\n  \}/)?.[0] || ''

  assert.match(submitTurn, /const content = String\(payload\.content \?\? draft\.value\)\.trim\(\)/)
  assert.match(submitTurn, /const turn = await window\.cs\.agent\.startTurn\(sessionId,\s*buildStartTurnDto\(state,\s*content,\s*attachmentIds\)\)/)
  assert.match(submitTurn, /ObjectAssign\(state,\s*applyTurnQueued\(state,\s*sessionId,\s*turn,\s*content\)\)/)
  assert.ok(
    submitTurn.indexOf('await window.cs.agent.startTurn') < submitTurn.indexOf('applyTurnQueued(state, sessionId, turn, content)'),
    'accepted user message must be projected only after startTurn resolves',
  )
  assert.doesNotMatch(catchBlock, /applyTurnQueued/)
})

test('Agent workbench sends cloneable DTOs and uses local approval events without backend sequence numbers', () => {
  const source = read('app/src/renderer/views/AgentWorkbench.vue')

  assert.match(source, /buildStartTurnDto/)
  assert.match(source, /startTurn\(sessionId,\s*buildStartTurnDto\(state,\s*content/)
  assert.doesNotMatch(source, /startTurn\(sessionId,\s*\{[\s\S]{0,180}model:\s*state\.model/)
  assert.match(source, /buildLocalApprovalDecisionEvent\(approval\.approval_id,\s*safeDecision,\s*\{ sessionId: approvalSessionId,\s*turnId: approvalTurnId \}\)/)
  assert.doesNotMatch(source, /sequence:\s*\(state\.lastSequence\s*\|\|\s*0\)\s*\+\s*1/)
})

test('Main IPC normalizes agent events and diagnostic result DTOs before returning to renderer', () => {
  const main = read('app/src/main.js')
  const dto = read('app/src/agentEventDto.js')
  const mainDto = read('app/src/agentEventsMain.js')
  const diagnosticHandler = main.match(/secureHandle\('open-diagnostic-log'[\s\S]*?\n}\)/)?.[0] || ''

  assert.match(dto, /function normalizeAgentEventForRenderer/)
  assert.match(dto, /FORBIDDEN_PUBLIC_KEY_PATTERN/)
  assert.match(dto, /structuredClone/)
  assert.match(main, /createProtectAgentEventsForRenderer/)
  assert.match(main, /protectAgentEventsForRenderer\(events\)/)
  assert.match(mainDto, /normalizeAgentEventsForRenderer/)
  assert.match(mainDto, /return normalizeAgentEventsForRenderer\(events\)/)
  assert.match(diagnosticHandler, /return \{ ok: true \}/)
  assert.doesNotMatch(diagnosticHandler, /path:\s*logPath/)
})

test('Agent workbench resets composer submitted attachment guard when startTurn fails', () => {
  const workbench = read('app/src/renderer/views/AgentWorkbench.vue')
  const composer = read('app/src/renderer/components/AgentComposer.vue')
  const submitTurn = workbench.match(/async function submitTurn\(payload = \{\}\) \{[\s\S]*?\n}\n\nasync function pollEvents/)?.[0] || ''
  const catchBlock = submitTurn.match(/} catch \(error\) \{[\s\S]*?connection\.error = error\?\.message \|\| '启动智能体失败'[\s\S]*?\n  \}/)?.[0] || ''

  assert.match(composer, /function markSubmitFailed\(\)/)
  assert.match(composer, /submittedAttachmentIds\.value = new Set\(\)/)
  assert.match(composer, /defineExpose\(\{ clearAttachments, pickAttachments, markSubmitFailed \}\)/)
  assert.match(catchBlock, /composerRef\.value\?\.\s*markSubmitFailed\?\.\(\)/)
  assert.ok(
    catchBlock.indexOf('markSubmitFailed') < catchBlock.indexOf('connection.error'),
    'failed startTurn must restore staged cleanup eligibility before showing the failed submit state',
  )
})

test('Agent workbench approval decisions capture the original session and poll the original turn', () => {
  const source = read('app/src/renderer/views/AgentWorkbench.vue')

  assert.match(source, /const approvalSessionId = state\.selectedSessionId/)
  assert.match(source, /const approvalTurnId = state\.sessions\?\.\[approvalSessionId\]\?\.turnId/)
  assert.match(source, /buildLocalApprovalDecisionEvent\(approval\.approval_id,\s*safeDecision,\s*\{ sessionId: approvalSessionId,\s*turnId: approvalTurnId \}\)/)
  assert.match(source, /await pollEvents\(\{ sessionId: approvalSessionId,\s*turnId: approvalTurnId \}\)/)
  assert.match(source, /async function pollEvents\(target = \{\}\)/)
  assert.match(source, /routeAgentEventsForTurn\(events,\s*\{ sessionId,\s*turnId \}\)/)
  assert.doesNotMatch(source, /reduceAgentEvents\(state,\s*events\)/)
})

test('Provider settings expose agent provider panel without raw image-key fallback', () => {
  const settings = read('app/src/renderer/views/SettingsPage.vue')
  const preload = read('app/src/preload.js')
  const devBridge = read('app/src/renderer/utils/devCsBridge.js')
  const main = read('app/src/main.js')

  assert.match(settings, /id: 'agent-providers'/)
  assert.match(settings, /模型供应商/)
  assert.match(settings, /agent_api_key/)
  assert.match(settings, /saveAgentCredential/)
  assert.match(settings, /copyImageKeyToAgentCredential/)
  assert.match(settings, /confirm\(/)
  assert.doesNotMatch(settings, /cfg\.value\['ai\.1xm\.gpt_image_2k_key'\][\s\S]{0,200}saveAgentCredential/)

  assert.match(preload, /listProviders:/)
  assert.match(preload, /saveProviderCredential:/)
  assert.match(preload, /copyImageKeyToProviderCredential:/)
  assert.match(devBridge, /listProviders:/)
  assert.match(devBridge, /copyImageKeyToProviderCredential:/)
  assert.match(main, /agent:copy-image-key-to-provider-credential/)
  assert.match(main, /detectMacSystemProxyEnv/)
  assert.match(main, /CRAWSHRIMP_PROVIDER_PROXY_SOURCE/)
})

test('Approval evidence is loaded through preload bytes instead of naked localhost URLs', () => {
  const card = read('app/src/renderer/components/AgentApprovalCard.vue')
  const preload = read('app/src/preload.js')
  const main = read('app/src/main.js')
  const mainDto = read('app/src/agentEventsMain.js')

  assert.match(card, /currentEvidence\?\.bytes/)
  assert.match(card, /evidenceUnavailable/)
  assert.match(card, /approvalRequiresEvidence\s*=\s*computed\(\(\)\s*=>\s*props\.approval\?\.canonical_tool\s*!==\s*'author\.install_adapter'\)/)
  assert.match(card, /approvalAllowDisabled\s*=\s*computed\(\(\)\s*=>\s*approvalRequiresEvidence\.value\s*&&\s*\(evidenceUnavailable\.value\s*\|\|\s*!evidenceHasBytes\.value\)\)/)
  assert.match(card, /approvalAllowsSession\s*=\s*computed\(\(\)\s*=>\s*props\.approval\?\.canonical_tool\s*!==\s*'author\.install_adapter'\)/)
  assert.match(card, /approvalAllowActionDisabled\s*=\s*computed\(\(\)\s*=>\s*decisionPending\.value\s*\|\|\s*approvalAllowDisabled\.value\)/)
  assert.match(card, /:disabled="approvalAllowActionDisabled"/)
  assert.match(card, /证据截图不可用/)
  assert.match(card, /URL\.createObjectURL/)
  assert.match(card, /URL\.revokeObjectURL/)
  assert.doesNotMatch(card, /artifact_url/)
  assert.doesNotMatch(card, /readApprovalEvidence/)
  assert.doesNotMatch(card, /localhost|127\.0\.0\.1/)
  assert.doesNotMatch(preload, /readApprovalEvidence|agent:read-approval-evidence/)
  assert.doesNotMatch(main, /secureHandle\('agent:read-approval-evidence'/)
  assert.match(main, /protectAgentEventsForRenderer\(events\)/)
  assert.match(main, /function readApprovalEvidenceForApproval\(approvalId, sessionId\)/)
  assert.match(main, /\/agent\/approvals\/\$\{encodeURIComponent\(safeApprovalId\)\}\/evidence/)
  assert.match(main, /\[MAIN_TOKEN_HEADER\]: getMainToken\(\)/)
  assert.match(mainDto, /Array\.isArray\(events\?\.events\)/)
  assert.match(mainDto, /delete next\.evidence_url/)
  assert.match(mainDto, /delete next\.safe_evidence_url/)
  assert.match(mainDto, /delete next\.session_id/)
  assert.doesNotMatch(mainDto, /delete next\.browser_binding_id/)
  assert.match(read('app/src/agentEventDto.js'), /PUBLIC_APPROVAL_PAYLOAD_KEYS[\s\S]*'browser_binding_id'/)
  assert.match(mainDto, /delete next\.evidence_hash/)
  assert.match(mainDto, /evidence_unavailable:\s*true/)
  assert.doesNotMatch(preload, /artifact_path|target_id|runtime_generation|target_generation|webSocketDebuggerUrl|browser_ws_url/)
})
