<template>
  <section class="agent-workbench">
    <header class="agent-topbar">
      <div class="agent-title-row">
        <h2>智能体</h2>
        <AgentTaskStrip
          :class="{ 'agent-task-strip-compact': anchorFixture }"
          :sessions="sessionList"
          :active-id="state.selectedSessionId"
          @select="selectSession"
          @create="createSession"
          @close="closeSession"
        />
      </div>
    </header>

    <div class="agent-body">
      <div class="agent-thread-column">
        <div class="agent-conversation-rail">
          <AgentThread
            :connection="connection"
            :messages="displayMessages"
            :steps="displaySteps"
            :result-files="displayResultFiles"
            :approval="displayApproval"
            :pending-approval="state.pendingApproval"
            :explore-review="state.exploreReview"
            :permissions="state.permissions"
            :shell-tasks="state.shellTasks"
            :workspace-diffs="state.workspaceDiffs"
            :timeline="state.sessions?.[state.selectedSessionId]?.timeline || []"
            :run-status="state.runStatus"
            :opening-ref="openingResultRef"
            @retry-connection="loadProviders"
            @decide="decideApproval"
            @update-params="updateApprovalParams"
            @decide-permission="decidePermission"
            @pick-attachment="pickApprovalAttachment"
            @choose-explore="chooseExploreReview"
            @open-result-file="openResultFile"
            @analyze-result-file="analyzeResultFile"
            @schedule-card-action="handleScheduleCardAction"
          />
        </div>
      </div>
    </div>

    <div class="agent-composer-dock">
      <div class="agent-conversation-rail">
        <AgentComposer
          ref="composerRef"
          v-model:draft="draft"
          v-model:mode="state.mode"
          :busy="turnBusy"
          :session-id="state.selectedSessionId"
          :provider-label="providerLabel"
          :provider-id="state.model.provider_id"
          :model-id="state.model.model_id"
          :providers="providers"
          :ensure-session="ensureSession"
          @select-provider-model="selectProviderModel"
          @attachments-change="stagedAttachmentIds = $event"
          @submit="submitTurn"
        />
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import AgentTaskStrip from '../components/AgentTaskStrip.vue'
import AgentComposer from '../components/AgentComposer.vue'
import AgentThread from '../components/AgentThread.vue'
import {
  applyTurnQueued,
  buildLocalApprovalDecisionEvent,
  buildStartTurnDto,
  clearTurnProjection,
  closeAgentSession,
  emptyAgentWorkbenchState,
  isLocalAgentSessionId,
  listAgentSessions,
  openNewAgentSession,
  loadWorkbenchSessions,
  promoteLocalSession,
  reduceAgentEvents,
  routeAgentEventsForTurn,
  saveWorkbenchSessions,
  selectAgentSession,
  updateAgentModel,
  currentTurnCursor,
} from '../utils/agentWorkbenchState.js'
import { extractBrowserBindingsFromSessions } from '../utils/browserWorkspaceState.js'
import {
  buildTerminalTurnReplayTarget,
  createTurnPollCoordinator,
  listActiveTurnPollingTargets,
} from '../utils/agentTurnPolling.js'

const state = reactive(loadWorkbenchSessions() || emptyAgentWorkbenchState())
const emit = defineEmits(['browser-bindings-change', 'browser-panel-request', 'task-center-request'])
const workbenchDefaults = { mode: 'auto' }
const draft = ref('')
const composerRef = ref(null)
const stagedAttachmentIds = ref([])
const openingResultRef = ref('')
const providersPayload = ref({ providers: [], default_model: state.model })
const connection = reactive({ loading: true, empty: false, error: '', reconnecting: false })
let pollTimer = null
let replayEpoch = 0
const turnPollCoordinator = createTurnPollCoordinator(fetchTurnEvents)

const providers = computed(() => {
  const items = providersPayload.value.providers || []
  return items.length ? items : [{ id: '1xm', display_name: '1XM', models: [{ id: 'gpt-5.6-terra' }] }]
})
const selectedProvider = computed(() => providers.value.find(item => item.id === state.model.provider_id) || providers.value[0])
const selectedProviderModels = computed(() => {
  const models = selectedProvider.value?.models || []
  return models.length ? models : [{ id: state.model.model_id || 'gpt-5.6-terra' }]
})
const providerLabel = computed(() => selectedProvider.value?.display_name || selectedProvider.value?.id || '1XM')
const sessionList = computed(() => listAgentSessions(state))
const turnBusy = computed(() => Boolean(state.composer?.submitting) || ['queued', 'running', 'awaiting_input', 'awaiting_approval'].includes(state.runStatus))
const anchorFixture = computed(() => {
  try {
    return new URLSearchParams(window.location.search).get('browserWorkspaceFixture') === 'anchor'
  } catch {
    return false
  }
})
const fixtureCleanMode = computed(() => anchorFixture.value)
const displayMessages = computed(() => {
  if (state.messages.length || !anchorFixture.value) return state.messages
  return [
    { id: 'fixture-user', role: 'user', text: '检查 Temu 近 7 天商品数据，导出异常 SKU，并告诉我哪些商品需要优先处理。' },
    { id: 'fixture-agent', role: 'assistant', text: '已找到可复用的 Temu 商品数据导出脚本，参数可直接使用当前登录账号与近 7 天范围。执行前需要你确认一次；确认前任务保持暂停。' },
  ]
})
const displaySteps = computed(() => {
  if (state.steps.length || !anchorFixture.value) return state.steps
  return [
    { id: 'fixture-step-1', label: '查找可复用脚本', code: 'scripts.search', status: 'completed' },
    { id: 'fixture-step-2', label: '检查任务参数', code: 'scripts.inspect', status: 'completed' },
    { id: 'fixture-step-3', label: '等待执行确认', code: 'approval', status: 'approval_required' },
  ]
})
const displayApproval = computed(() => {
  if (state.pendingApproval || !anchorFixture.value) return state.pendingApproval
  return {
    approval_id: '',
    title: '运行 Temu 商品数据导出',
    scope: '近 7 天 · 当前登录账号 · 预计生成 1 个 Excel 文件',
    description: '读取业务数据，并写入本地数据目录',
    risk: 'L2',
    params: { time_range: '近7日', mode: 'new' },
  }
})
const displayResultFiles = computed(() => {
  const fromState = Array.isArray(state.resultFiles) ? state.resultFiles : []
  if (fromState.length || !anchorFixture.value) return fromState
  return [
    {
      id: 'fixture-result-1',
      output_ref: 'outref-fixture',
      filename: 'temu-goods-data-7d.xlsx',
      label: 'Temu 近7日商品数据',
      kind: 'sheet',
      size_bytes: 128000,
    },
  ]
})

async function openResultFile(file = {}) {
  const outputRef = String(file.output_ref || file.outputRef || '').trim()
  const sessionId = String(state.selectedSessionId || '').trim()
  if (!outputRef || !sessionId || isLocalAgentSessionId(sessionId)) return
  if (typeof window.cs?.agent?.openResultFile !== 'function') {
    connection.error = '当前环境无法打开结果文件'
    return
  }
  openingResultRef.value = outputRef
  try {
    await window.cs.agent.openResultFile(sessionId, outputRef)
  } catch (error) {
    connection.error = String(error?.message || error || '打开结果文件失败')
  } finally {
    openingResultRef.value = ''
  }
}

async function analyzeResultFile(file = {}) {
  const outputRef = String(file.output_ref || file.outputRef || '').trim()
  if (!/^outref-[A-Za-z0-9_-]{8,200}$/.test(outputRef)) {
    connection.error = '结果引用无效，无法开始分析'
    return
  }
  await submitTurn({
    content: `分析此结果（output_ref: ${outputRef}）。请先读取此文件的可用数据，再给出分析；没有表格预览时不要编造行级结论。`,
    attachmentIds: [],
  })
}

function handleScheduleCardAction(payload = {}) {
  if (String(payload.action || '') !== 'open_task_center') return
  emit('task-center-request', { schedule_uid: String(payload.schedule_uid || '') })
}

function ObjectAssign(target, source) {
  for (const key of Object.keys(target)) delete target[key]
  Object.assign(target, source)
}

function selectProvider(providerId) {
  const provider = providers.value.find(item => item.id === providerId) || providers.value[0]
  const firstModel = provider?.models?.[0]?.id || state.model.model_id
  ObjectAssign(state, updateAgentModel(state, { provider_id: provider.id, model_id: firstModel }))
}

function selectModel(modelId) {
  ObjectAssign(state, updateAgentModel(state, { provider_id: state.model.provider_id, model_id: modelId }))
}

function selectProviderModel(selection = {}) {
  const providerId = String(selection.providerId || '').trim()
  const modelId = String(selection.modelId || '').trim()
  if (!providerId || !modelId) return
  const provider = providers.value.find(item => item.id === providerId) || providers.value[0]
  if (!provider) return
  const model = (provider.models || []).find(item => item.id === modelId) || provider.models?.[0]
  ObjectAssign(state, updateAgentModel(state, { provider_id: provider.id, model_id: model?.id || modelId }))
}

async function selectSession(sessionId) {
  const replayTarget = buildTerminalTurnReplayTarget(state, sessionId)
  ObjectAssign(state, selectAgentSession(state, sessionId))
  if (!replayTarget || typeof window.cs?.agent?.listEvents !== 'function') return
  try {
    await replayTerminalTurn(replayTarget)
  } catch (error) {
    connection.error = error?.message || '回放终端任务失败，已保留本地缓存'
  }
}

async function replayTerminalTurn(replayTarget) {
  const currentReplayEpoch = replayEpoch + 1
  replayEpoch = currentReplayEpoch
  const events = await fetchTerminalReplayEvents(replayTarget)
  if (currentReplayEpoch !== replayEpoch) return
  const cleared = clearTurnProjection(state, replayTarget.turnId)
  ObjectAssign(state, reduceAgentEvents(
    cleared,
    routeAgentEventsForTurn(events, {
      sessionId: replayTarget.sessionId,
      turnId: replayTarget.turnId,
    }),
  ))
}

async function fetchTerminalReplayEvents(replayTarget) {
  if (typeof window.cs?.agent?.listEvents !== 'function') return []
  const payload = await window.cs.agent.listEvents(replayTarget.turnId, 0)
  return Array.isArray(payload) ? payload : (payload.events || [])
}

function createSession() {
  ObjectAssign(state, openNewAgentSession(state))
  draft.value = ''
  stagedAttachmentIds.value = []
  composerRef.value?.clearAttachments?.()
  connection.error = ''
}

function closeSession(sessionId) {
  const safeId = String(sessionId || '').trim()
  if (!safeId) return
  ObjectAssign(state, closeAgentSession(state, safeId))
  if (state.selectedSessionId !== safeId) {
    draft.value = ''
    stagedAttachmentIds.value = []
    composerRef.value?.clearAttachments?.()
  }
  connection.error = ''
}

watch(() => state.sessions, () => {
  emit('browser-bindings-change', extractBrowserBindings(state))
  if (!fixtureCleanMode.value) saveWorkbenchSessions(state)
}, { deep: true, immediate: true })

watch(
  () => [state.selectedSessionId, state.sessionOrder, state.mode, state.model],
  () => {
    if (!fixtureCleanMode.value) saveWorkbenchSessions(state)
  },
  { deep: true },
)

// When chrome.ensure_open (or similar) asks the UI to expand the browser pane.
watch(
  () => state.sessions?.[state.selectedSessionId]?.uiHints?.browserHintAt,
  (hintAt, previous) => {
    if (!hintAt || hintAt === previous) return
    const hints = state.sessions?.[state.selectedSessionId]?.uiHints || {}
    if (!hints.expandBrowserPanel) return
    emit('browser-panel-request', {
      expand: true,
      launchRequired: Boolean(hints.launchChromeRequired),
      message: hints.browserHint || '',
    })
  },
)

async function loadProviders() {
  if (fixtureCleanMode.value) {
    providersPayload.value = { providers: [{ id: '1xm', display_name: '1XM', models: [{ id: 'gpt-5.6-terra' }] }], default_model: state.model }
    connection.loading = false
    connection.error = ''
    connection.reconnecting = false
    return
  }
  connection.loading = true
  connection.error = ''
  try {
    if (typeof window.cs?.agent?.listProviders === 'function') {
      providersPayload.value = await window.cs.agent.listProviders()
      const defaultModel = providersPayload.value.default_model || state.model
      ObjectAssign(state, updateAgentModel(state, defaultModel))
    }
  } catch (error) {
    console.warn('Failed to load agent providers, using fallback provider catalog', error)
    connection.error = ''
  } finally {
    connection.loading = false
  }
}

async function ensureSession() {
  const currentId = String(state.selectedSessionId || '').trim()
  const current = state.sessions[currentId]
  if (current?.sessionId && !isLocalAgentSessionId(current.sessionId)) {
    return current.sessionId
  }
  const model = buildStartTurnDto(state, '').model
  const created = await window.cs.agent.createSession({ mode: state.mode, model })
  const sessionId = String(created.session_id || created.sessionId || '').trim()
  if (!sessionId) throw new Error('创建智能体会话失败')
  // Promote the local placeholder in place so the first reply stays on the same chip.
  ObjectAssign(state, promoteLocalSession(state, currentId || current?.sessionId, sessionId))
  return sessionId
}

async function submitTurn(payload = {}) {
  const content = String(payload.content ?? draft.value).trim()
  const attachmentIds = Array.isArray(payload.attachmentIds) ? payload.attachmentIds : stagedAttachmentIds.value
  if ((!content && !attachmentIds.length) || turnBusy.value) return
  connection.error = ''
  state.composer.submitting = true
  try {
    const sessionId = await ensureSession()
    const turn = await window.cs.agent.startTurn(sessionId, buildStartTurnDto(state, content, attachmentIds))
    ObjectAssign(state, applyTurnQueued(state, sessionId, turn, content))
    draft.value = ''
    composerRef.value?.clearAttachments()
    state.composer.submitting = false
    await pollEvents()
  } catch (error) {
    state.composer.submitting = false
    composerRef.value?.markSubmitFailed?.()
    connection.error = error?.message || '启动智能体失败'
  }
}

async function fetchTurnEvents({ sessionId, turnId, after, startedReplayEpoch = replayEpoch, mode = 'active' }) {
  if (typeof window.cs?.agent?.listEvents !== 'function') return []
  const payload = await window.cs.agent.listEvents(turnId, after)
  const events = Array.isArray(payload) ? payload : (payload.events || [])
  if (mode !== 'replay' && startedReplayEpoch !== replayEpoch) {
    // stale active poll response after terminal replay starts; replay owns replacement.
    return events
  }
  ObjectAssign(state, reduceAgentEvents(
    state,
    routeAgentEventsForTurn(events, { sessionId, turnId }),
  ))
  return events
}

async function pollEvents(target = {}) {
  const explicitSessionId = String(target.sessionId || target.session_id || '').trim()
  const explicitTurnId = String(target.turnId || target.turn_id || '').trim()
  const targets = explicitTurnId
    ? [{
        sessionId: explicitSessionId || state.selectedSessionId,
        turnId: explicitTurnId,
        after: currentTurnCursor(state, {
          sessionId: explicitSessionId || state.selectedSessionId,
          turnId: explicitTurnId,
        }),
        startedReplayEpoch: replayEpoch,
      }]
    : listActiveTurnPollingTargets(state).map(target => ({ ...target, startedReplayEpoch: replayEpoch }))
  if (!targets.length || typeof window.cs?.agent?.listEvents !== 'function') return []

  const results = await turnPollCoordinator.poll(targets)
  const failures = results.filter(result => result.status === 'rejected')
  connection.reconnecting = failures.length > 0
  if (failures.length) {
    connection.error = failures[0].reason?.message || ''
  }
  return results
}

async function decideApproval(decision) {
  const approval = state.pendingApproval
  if (!approval?.approval_id) return
  const approvalSessionId = state.selectedSessionId
  const approvalTurnId = state.sessions?.[approvalSessionId]?.turnId
  const safeDecision = ['allow_once', 'allow_session', 'reject'].includes(decision) ? decision : 'reject'
  try {
    await window.cs.agent.decideApproval(approval.approval_id, safeDecision)
    ObjectAssign(state, reduceAgentEvents(state, [buildLocalApprovalDecisionEvent(approval.approval_id, safeDecision, { sessionId: approvalSessionId, turnId: approvalTurnId })]))
    await pollEvents({ sessionId: approvalSessionId, turnId: approvalTurnId })
  } catch (error) {
    connection.error = error?.message || '提交确认失败'
  }
}

async function updateApprovalParams(params) {
  const approval = state.pendingApproval
  if (!approval?.approval_id || typeof window.cs?.agent?.updateApprovalParams !== 'function') return
  const approvalSessionId = state.selectedSessionId
  const approvalTurnId = state.sessions?.[approvalSessionId]?.turnId
  try {
    connection.error = ''
    await window.cs.agent.updateApprovalParams(approval.approval_id, params || {})
    await pollEvents({ sessionId: approvalSessionId, turnId: approvalTurnId })
  } catch (error) {
    connection.error = error?.message || '更新参数失败'
  }
}

async function decidePermission(payload = {}) {
  const permissionId = String(payload.permission_id || payload.id || '').trim()
  const safeDecision = ['allow_once', 'allow_session', 'allow_project', 'deny'].includes(payload.decision)
    ? payload.decision
    : 'deny'
  if (!permissionId || typeof window.cs?.agent?.decidePermission !== 'function') return
  const targetSessionId = state.selectedSessionId
  const targetTurnId = state.sessions?.[targetSessionId]?.turnId
  try {
    connection.error = ''
    await window.cs.agent.decidePermission(permissionId, safeDecision)
    await pollEvents({ sessionId: targetSessionId, turnId: targetTurnId })
  } catch (error) {
    connection.error = error?.message || '提交权限决定失败'
  }
}

async function pickApprovalAttachment() {
  const approval = state.pendingApproval
  const approvalSessionId = state.selectedSessionId
  if (!approval || !approvalSessionId || typeof window.cs?.agent?.selectAttachments !== 'function') return
  try {
    const payload = await window.cs.agent.selectAttachments(approvalSessionId)
    const selected = Array.isArray(payload?.attachments) ? payload.attachments : []
    if (!selected.length) return
    const existing = Array.isArray(approval.attachments) ? approval.attachments : []
    const byId = new Map(existing.map(item => [String(item?.attachment_id || ''), item]))
    for (const item of selected) {
      const id = String(item?.attachment_id || '')
      if (!id) continue
      byId.set(id, {
        attachment_id: id,
        sanitized_name: String(item?.sanitized_name || item?.name || '附件'),
        media_type: String(item?.media_type || item?.mediaType || ''),
        size: Math.max(0, Number(item?.size || 0) || 0),
      })
    }
    approval.attachments = [...byId.values()]
  } catch (error) {
    connection.error = error?.message || '添加数据表失败'
  }
}

async function chooseExploreReview(choice) {
  const review = state.exploreReview
  const sessionId = String(state.selectedSessionId || '').trim()
  const turnId = String(state.sessions?.[sessionId]?.turnId || '').trim()
  const reviewId = String(review?.review_id || '').trim()
  if (!sessionId || !turnId || !reviewId || typeof window.cs?.agent?.chooseExploreReview !== 'function') return
  try {
    connection.error = ''
    await window.cs.agent.chooseExploreReview(turnId, sessionId, reviewId, choice)
    await pollEvents({ sessionId, turnId })
  } catch (error) {
    connection.error = error?.message || '提交探索决策失败'
  }
}

function extractBrowserBindings(nextState) {
  return extractBrowserBindingsFromSessions(nextState.sessions)
}

onMounted(async () => {
  if (fixtureCleanMode.value) {
    await loadProviders()
    return
  }
  await loadProviders()
  pollTimer = setInterval(pollEvents, 1800)
})

onUnmounted(() => {
  clearInterval(pollTimer)
})
</script>

<style scoped>
.agent-workbench {
  position: relative;
  height: 100%;
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows: 52px minmax(0, 1fr) auto;
  background: var(--bg);
  overflow: hidden;
  container-name: agent-workspace;
  container-type: inline-size;
}

.agent-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 22px 0 28px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
  z-index: 2;
}

.agent-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex-wrap: nowrap;
  width: 100%;
}

.agent-title-row h2 {
  margin: 0 12px 0 0;
  color: var(--text);
  font-size: 18px;
  line-height: 1;
  white-space: nowrap;
  flex: 0 0 auto;
}

.agent-body {
  min-height: 0;
  overflow: hidden;
  display: flex;
  justify-content: center;
  min-width: 0;
}

.agent-thread-column {
  height: 100%;
  width: 100%;
  display: flex;
  justify-content: center;
  padding: 20px 28px 8px;
  min-width: 0;
  box-sizing: border-box;
}

.agent-conversation-rail {
  width: 100%;
  max-width: 100%;
  margin: 0 auto;
  min-width: 0;
}

.agent-composer-dock {
  display: flex;
  justify-content: center;
  padding: 8px 28px 22px;
  min-width: 0;
  box-sizing: border-box;
  background:
    linear-gradient(to top, var(--bg) 62%, rgba(20, 20, 24, 0.92) 82%, rgba(20, 20, 24, 0));
  z-index: 2;
}

.agent-composer-dock .agent-conversation-rail {
  max-width: 100%;
}

@media (max-width: 900px) {
  .agent-topbar {
    align-items: flex-start;
    flex-direction: column;
    padding: 10px 16px;
  }
}

/* When the browser panel expands, the agent column becomes narrow — reflow early. */
@container agent-workspace (max-width: 720px) {
  .agent-topbar {
    padding: 0 16px;
  }

  .agent-thread-column {
    padding: 14px 16px 6px;
  }

  .agent-composer-dock {
    padding: 6px 16px 16px;
  }

  .agent-conversation-rail,
  .agent-composer-dock .agent-conversation-rail {
    max-width: 100%;
  }
}

@container agent-workspace (max-width: 620px) {
  .agent-topbar {
    padding: 0 12px;
  }

  .agent-title-row {
    gap: 6px;
  }

  .agent-title-row h2 {
    margin-right: 6px;
    font-size: 17px;
  }

  .agent-title-row :deep(.agent-task-strip) {
    flex: 1 1 42px;
    min-width: 42px;
    justify-content: flex-end;
    gap: 4px;
  }

  .agent-title-row :deep(.agent-session-chip) {
    max-width: 120px;
    min-width: 72px;
    padding: 2px 4px 2px 8px;
  }

  .agent-title-row :deep(.agent-session-main) {
    max-width: 84px;
    grid-template-columns: minmax(0, 1fr);
  }

  .agent-title-row :deep(.agent-session-chip small) {
    display: none;
  }

  .agent-title-row :deep(.agent-session-close) {
    width: 18px;
    height: 18px;
  }

  .agent-thread-column {
    padding: 12px 12px 6px;
  }

  .agent-composer-dock {
    padding: 6px 12px 14px;
  }

  .agent-conversation-rail,
  .agent-composer-dock .agent-conversation-rail {
    max-width: 100%;
  }
}

@container agent-workspace (max-width: 420px) {
  .agent-thread-column {
    padding: 10px 8px 4px;
  }

  .agent-composer-dock {
    padding: 4px 8px 12px;
  }

  .agent-title-row h2 {
    font-size: 15px;
  }
}
</style>
