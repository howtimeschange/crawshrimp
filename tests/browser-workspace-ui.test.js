'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const root = path.resolve(__dirname, '..')

function read(relativePath) {
  return fs.readFileSync(path.join(root, relativePath), 'utf8')
}

function exists(relativePath) {
  return fs.existsSync(path.join(root, relativePath))
}

test('browser workspace component files exist in the renderer surface', () => {
  for (const file of [
    'app/src/renderer/components/BrowserViewport.vue',
    'app/src/renderer/components/BrowserSessionStrip.vue',
    'app/src/renderer/components/BrowserPanelToggle.vue',
    'app/src/renderer/views/BrowserWorkspace.vue',
  ]) {
    assert.equal(exists(file), true, `${file} should exist`)
  }
})

test('titlebar browser toggle is accessible and mounted outside the agent pane', () => {
  const app = read('app/src/renderer/App.vue')
  const toggle = read('app/src/renderer/components/BrowserPanelToggle.vue')

  assert.match(app, /<BrowserPanelToggle\b/)
  assert.match(toggle, /aria-controls="agent-browser-panel"/)
  assert.match(toggle, /aria-expanded/)
  assert.match(toggle, /收起浏览器预览/)
  assert.match(toggle, /展开浏览器预览/)
  assert.match(toggle, /min-(?:width|height):\s*32px/)
  assert.doesNotMatch(read('app/src/renderer/views/AgentWorkbench.vue'), /agent-preview-toggle/)
})

test('workspace mounts the native embedded target by binding and reports only bounds', () => {
  const workspace = read('app/src/renderer/views/BrowserWorkspace.vue')
  const viewport = read('app/src/renderer/components/BrowserViewport.vue')
  const combined = `${workspace}\n${viewport}`

  assert.match(combined, /setEmbeddedBrowserView\(/)
  assert.match(combined, /native-browser-slot/)
  assert.match(combined, /ResizeObserver/)
  assert.match(combined, /openBrowserRealWindow\(/)
  assert.doesNotMatch(combined, /startBrowserWatch\(/)
  assert.doesNotMatch(combined, /onBrowserWatchPort\(/)
  assert.doesNotMatch(combined, /consumer-ready|frame\.jpeg|canvasPayload/)
  assert.doesNotMatch(combined, /target_id|webSocketDebuggerUrl|cdp_base_url|target_ws_url|profile|pid|token/i)
})

test('workspace hides the native view before local binding teardown', () => {
  const workspace = read('app/src/renderer/views/BrowserWorkspace.vue')
  const match = workspace.match(/async function pauseAndOpenRealWindow[\s\S]*?\n}/)
  assert.ok(match, 'pauseAndOpenRealWindow should exist')
  const body = match[0]
  assert.match(body, /openBrowserRealWindow/)
})

test('workspace implements approved layout constraints and mobile single-view switcher', () => {
  const workspace = read('app/src/renderer/views/BrowserWorkspace.vue')
  const strip = read('app/src/renderer/components/BrowserSessionStrip.vue')
  const viewport = read('app/src/renderer/components/BrowserViewport.vue')

  assert.match(workspace, /agent-browser-panel/)
  assert.match(workspace, /32/)
  assert.match(workspace, /55/)
  assert.match(workspace, /控制/)
  assert.match(workspace, /浏览器/)
  assert.match(workspace, /@media\s*\(max-width:\s*960px\)/)
  assert.match(strip, /slice\(0,\s*2\)/)
  assert.match(viewport, /等待确认，尚未执行导出/)
  assert.match(viewport, /内嵌浏览器/)
  assert.match(viewport, /只读/)
})

test('agent narrow workspace keeps content and topbar compact without fixture-only hacks', () => {
  const agent = read('app/src/renderer/views/AgentWorkbench.vue')
  const composer = read('app/src/renderer/components/AgentComposer.vue')
  const thread = read('app/src/renderer/components/AgentThread.vue')
  const approval = read('app/src/renderer/components/AgentApprovalCard.vue')

  assert.match(agent, /container-type:\s*inline-size/)
  assert.match(agent, /\.agent-conversation-rail[\s\S]*max-width:\s*100%/)
  assert.doesNotMatch(agent, /max-width:\s*min\(760px,\s*100%\)/)
  assert.match(agent, /\.agent-conversation-rail[\s\S]*margin:\s*0\s+auto/)
  assert.match(agent, /\.agent-composer-dock[\s\S]*justify-content:\s*center/)
  assert.match(agent, /@container\s+agent-workspace\s+\(max-width:\s*720px\)/)
  assert.match(agent, /@container\s+agent-workspace\s+\(max-width:\s*620px\)/)
  assert.match(thread, /agent-message\.user[\s\S]*max-width:\s*min\(640px,\s*88%\)/)
  assert.match(thread, /\.agent-timeline-card-row\s*\{[^}]*width:\s*100%/)
  assert.match(thread, /agent-thread\s*>\s*\*[\s\S]*flex:\s*0\s+0\s+auto/)
  assert.match(thread, /overflow-wrap:\s*anywhere/)
  assert.match(thread, /renderAgentMessageMarkdown|agent-md-body/)
  assert.match(approval, /agent-approval-card[\s\S]*width:\s*100%/)
  const workspace = read('app/src/renderer/views/BrowserWorkspace.vue')
  assert.match(workspace, /grid-template-columns:\s*minmax\(0,\s*var\(--browser-left-pane\)\)\s*7px\s*minmax\(0,\s*1fr\)/)
  assert.doesNotMatch(workspace, /FIRST_FRAME_TIMEOUT_MS|firstFrameTimer|armFirstFrameTimer/)
  assert.match(agent, /agent-title-row[\s\S]*flex-wrap:\s*nowrap/)
  assert.match(agent, /agent-task-strip-compact/)
  assert.match(agent, /@create="createSession"/)
  assert.match(agent, /@close="closeSession"/)
  assert.match(agent, /promoteLocalSession/)
  assert.match(composer, /AgentAttachmentTray/)
  assert.match(composer, /agent-composer-footer/)
  assert.match(composer, /onDraftKeydown|keydown/)
  assert.match(composer, /Shift|shiftKey/)
})

test('agent task strip supports many sessions with create and close controls', () => {
  const strip = read('app/src/renderer/components/AgentTaskStrip.vue')
  assert.match(strip, /const AGENT_SESSION_STRIP_LIMIT\s*=\s*24/)
  assert.doesNotMatch(strip, /export const AGENT_SESSION_STRIP_LIMIT/)
  assert.match(strip, /\$emit\('create'\)/)
  assert.match(strip, /\$emit\('close'/)
  assert.doesNotMatch(strip, /最多显示 2 个任务/)
  assert.match(strip, /slice\(0,\s*safeLimit\.value\)|slice\(0,\s*limit/)
})

test('agent task strip renders its overflow scrollbar in the dark workspace palette', () => {
  const strip = read('app/src/renderer/components/AgentTaskStrip.vue')

  assert.match(strip, /\.agent-task-strip-scroll[\s\S]*overflow-x:\s*auto/)
  assert.match(strip, /scrollbar-color:\s*color-mix\(in srgb, var\(--text3\) 55%, var\(--bg\) 45%\) var\(--bg\)/)
  assert.match(strip, /\.agent-task-strip-scroll::-webkit-scrollbar\s*\{[\s\S]*height:\s*8px/)
  assert.match(strip, /\.agent-task-strip-scroll::-webkit-scrollbar-track\s*\{[\s\S]*background:\s*var\(--bg\)/)
  assert.match(strip, /\.agent-task-strip-scroll::-webkit-scrollbar-thumb\s*\{[\s\S]*background:\s*color-mix\(in srgb, var\(--text3\) 55%, var\(--bg\) 45%\)/)
})

test('agent composer supports attachment tray states', () => {
  const composer = read('app/src/renderer/components/AgentComposer.vue')
  const tray = read('app/src/renderer/components/AgentAttachmentTray.vue')
  const attachments = read('app/src/renderer/utils/agentAttachments.js')

  assert.match(tray, /<img[\s\S]*previewUrl/)
  assert.match(tray, /attachment-kind-document|attachment-kind-sheet/)
  assert.match(tray, /name[\s\S]*sizeLabel[\s\S]*移除/)
  assert.match(composer, /pickAttachments/)
  assert.match(composer, /removeAttachment/)
  assert.match(composer, /retryAttachment/)
  assert.match(composer, /onBeforeUnmount[\s\S]*revokeAttachmentPreviewUrls/)
  assert.match(attachments, /AGENT_ATTACHMENT_LIMIT\s*=\s*10/)
  assert.match(attachments, /AGENT_ATTACHMENT_MAX_BYTES\s*=\s*20\s*\*\s*1024\s*\*\s*1024/)
  assert.match(attachments, /最多 10 个附件/)
  assert.match(attachments, /20 MB/)
})

test('browser statusbar remains one line with user-facing live copy and priority ellipsis', async () => {
  const { browserMediaStatusLabel } = await import('../app/src/renderer/utils/browserViewport.js')
  const viewport = read('app/src/renderer/components/BrowserViewport.vue')
  const template = viewport.match(/<template>[\s\S]*<\/template>/)?.[0] || ''

  assert.equal(browserMediaStatusLabel('live'), '直播中 · 浏览器画面')
  assert.doesNotMatch(browserMediaStatusLabel('live'), /CDP|Screencast|webSocket|target/i)
  assert.doesNotMatch(template, />[^<]*(?:CDP|Screencast|webSocket|target)[^<]*</i)
  assert.match(viewport, /white-space:\s*nowrap/)
  assert.match(viewport, /text-overflow:\s*ellipsis/)
  assert.match(viewport, /browser-statusbar[\s\S]*height:\s*42px/)
  assert.match(viewport, /browser-title[\s\S]*overflow:\s*hidden/)
})

test('anchor fixture is dev-only, clean, and matches source table density', () => {
  const app = read('app/src/renderer/App.vue')
  const agent = read('app/src/renderer/views/AgentWorkbench.vue')
  const viewport = read('app/src/renderer/components/BrowserViewport.vue')

  assert.match(app, /isBrowserWorkspaceAnchorFixture/)
  assert.match(app, /fixtureCleanMode/)
  assert.match(agent, /fixtureCleanMode/)
  assert.equal((viewport.match(/<tr(?: class="warn")?><td/g) || []).length, 8)
  assert.match(viewport, /<colgroup>[\s\S]*fixture-col-product[\s\S]*fixture-col-sku[\s\S]*<\/colgroup>/)
  assert.match(viewport, /fixture-col-product[\s\S]*width:\s*3[4-8]%/)
  assert.match(viewport, /fixture-col-stock[\s\S]*width:\s*15%/)
  assert.match(viewport, /fixture-product-line[\s\S]*min-width:\s*0[\s\S]*overflow:\s*hidden/)
  assert.match(viewport, /fixture-product-name[\s\S]*text-overflow:\s*ellipsis/)
  assert.match(viewport, /fixture-product-code[\s\S]*text-overflow:\s*ellipsis/)
  assert.match(viewport, /fixture-page mark[\s\S]*padding:\s*2px\s+5px/)
  assert.match(viewport, /@media\s*\(max-width:\s*760px\)[\s\S]*fixture-body/)
  assert.match(viewport, /fixture-filters[\s\S]*flex-wrap:\s*nowrap/)
  assert.match(viewport, /fixture-page td[\s\S]*line-height:\s*1\.2/)
})

test('narrow 960px workspace uses mobile single-view layout and collapsed sidebar visuals', () => {
  const app = read('app/src/renderer/App.vue')
  const workspace = read('app/src/renderer/views/BrowserWorkspace.vue')

  assert.match(workspace, /@media\s*\(max-width:\s*960px\)/)
  assert.match(workspace, /workspace-divider[\s\S]*display:\s*none/)
  assert.match(workspace, /mobile-switch[\s\S]*display:\s*flex/)
  assert.match(app, /narrowBrowserWorkspace/)
  assert.match(app, /layout-browser-narrow/)
})

test('task runner shares the browser workspace binding surface without private material', () => {
  const app = read('app/src/renderer/App.vue')
  const runner = read('app/src/renderer/views/TaskRunner.vue')

  assert.match(app, /currentView === 'scripts' && activeScript && activeTaskId/)
  assert.match(app, /<BrowserWorkspace[\s\S]*<TaskRunner/)
  assert.match(runner, /browser-bindings-change/)
  assert.match(runner, /normalizeTaskRunnerBrowserBinding/)
  assert.doesNotMatch(`${app}\n${runner}`, /target_id|webSocketDebuggerUrl|cdp_base_url|target_ws_url/i)
})

test('browser panel collapse preserves the last expanded split width', async () => {
  const { nextExpandedLeftPanePercent } = await import('../app/src/renderer/utils/browserWorkspaceState.js')
  const app = read('app/src/renderer/App.vue')

  let savedPercent = nextExpandedLeftPanePercent(41, 49, { expanded: true, narrow: false })
  savedPercent = nextExpandedLeftPanePercent(savedPercent, 32, { expanded: false, narrow: false })
  savedPercent = nextExpandedLeftPanePercent(savedPercent, 35, { expanded: true, narrow: true })

  assert.equal(savedPercent, 49)
  assert.match(app, /nextExpandedLeftPanePercent/)
  assert.match(app, /@left-pane-percent-change="onBrowserLeftPanePercentChange"/)
})

test('approval card uses one in-flight decision state for all actions', async () => {
  const { createApprovalDecisionState } = await import('../app/src/renderer/utils/approvalDecisionState.js')
  const approval = read('app/src/renderer/components/AgentApprovalCard.vue')
  const decisions = []
  const state = createApprovalDecisionState({ setTimeout: () => 1, clearTimeout: () => {} })

  assert.equal(state.run('allow_once', decision => decisions.push(decision), { approvalId: 'ap-1' }), true)
  assert.equal(state.run('reject', decision => decisions.push(decision), { approvalId: 'ap-1' }), false)
  assert.deepEqual(decisions, ['allow_once'])
  assert.match(approval, /createApprovalDecisionState/)
  assert.match(approval, /本会话允许当前目标同类操作/)
  assert.equal((approval.match(/:disabled="approvalAllowActionDisabled"/g) || []).length, 1)
  assert.match(approval, /:disabled="approvalAllowActionDisabled\s*\|\|\s*!approvalAllowsSession"/)
  assert.match(approval, /:disabled="decisionPending"/)
  assert.doesNotMatch(approval, /\$emit\('decide'/)
})

test('approval card keeps evidence gating except for adapter install approvals', () => {
  const approval = read('app/src/renderer/components/AgentApprovalCard.vue')

  assert.match(approval, /approvalRequiresEvidence\s*=\s*computed\(\(\)\s*=>\s*props\.approval\?\.canonical_tool\s*!==\s*'author\.install_adapter'\)/)
  assert.match(approval, /approvalAllowDisabled\s*=\s*computed\(\(\)\s*=>\s*approvalRequiresEvidence\.value\s*&&\s*\(evidenceUnavailable\.value\s*\|\|\s*!evidenceHasBytes\.value\)\)/)
  assert.match(approval, /approvalAllowsSession\s*=\s*computed\(\(\)\s*=>\s*props\.approval\?\.canonical_tool\s*!==\s*'author\.install_adapter'\)/)
})

test('approval card renders neutral approval and bounded adapter audit details', () => {
  const approval = read('app/src/renderer/components/AgentApprovalCard.vue')

  assert.match(approval, /需要确认的操作/)
  assert.match(approval, /范围未提供/)
  assert.match(approval, /影响未提供/)
  for (const label of ['适配器', '版本', '文件', '内容哈希']) {
    assert.match(approval, new RegExp(label))
  }
  assert.match(approval, /adapterFiles\s*=\s*computed/)
  assert.match(approval, /isSafeRelativeAdapterFile/)
  assert.match(approval, /safeAdapterFiles\s*=\s*computed/)
  assert.match(approval, /filter\(isSafeRelativeAdapterFile\)/)
  assert.match(approval, /adapterFiles\s*=\s*computed\(\(\)\s*=>\s*safeAdapterFiles\.value\.slice\(0,\s*20\)\)/)
  assert.match(approval, /adapterFileOverflowCount\s*=\s*computed/)
  assert.match(approval, /Math\.max\(0,\s*safeAdapterFiles\.value\.length\s*-\s*20\)/)
  assert.match(approval, /canonical_tool\s*===\s*'author\.install_adapter'/)
  assert.match(approval, /v-for="file in adapterFiles"/)
  assert.match(approval, /\+\{\{\s*adapterFileOverflowCount\s*\}\}/)
  assert.match(approval, /approval\.content_hash/)
  assert.doesNotMatch(approval, /:href="[^"]*content_hash|:src="[^"]*content_hash/)
  assert.doesNotMatch(approval, /运行 Temu 商品数据导出|近 7 天；当前登录账号；预计生成 1 个 Excel 文件|读取业务数据，并写入本地数据目录/)
})

test('browser preview errors are translated without CDP engineering terms', async () => {
  const { browserPreviewErrorCopy } = await import('../app/src/renderer/utils/browserViewport.js')
  const viewport = read('app/src/renderer/components/BrowserViewport.vue')
  const copy = browserPreviewErrorCopy('CDP target failed for ws://127.0.0.1/private')

  assert.match(copy, /浏览器预览暂时不可用/)
  assert.match(copy, /重试/)
  assert.match(copy, /真实 Chrome/)
  assert.doesNotMatch(copy, /CDP|Screencast|webSocket|ws:|target|private|127\.0\.0\.1/i)
  assert.match(viewport, /browserPreviewErrorCopy/)
  assert.match(viewport, /copy:\s*browserPreviewErrorCopy\(props\.watchState\.error\)/)
})
