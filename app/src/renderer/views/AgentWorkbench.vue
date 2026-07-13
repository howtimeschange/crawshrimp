<template>
  <section class="agent-workbench">
    <header class="agent-topbar">
      <div class="agent-title-row">
        <h2>智能体</h2>
        <select v-model="state.mode" class="agent-select agent-mode" aria-label="运行模式">
          <option value="auto">auto</option>
          <option value="ask">ask</option>
          <option value="manual">manual</option>
        </select>
        <select
          :value="state.model.provider_id"
          class="agent-select"
          aria-label="模型供应商"
          @change="selectProvider($event.target.value)"
        >
          <option v-for="provider in providers" :key="provider.id" :value="provider.id">
            {{ provider.display_name || provider.id }}
          </option>
        </select>
        <select
          :value="state.model.model_id"
          class="agent-select agent-model"
          aria-label="模型"
          @change="selectModel($event.target.value)"
        >
          <option v-for="model in selectedProviderModels" :key="model.id" :value="model.id">
            {{ model.id }}
          </option>
        </select>
        <AgentTaskStrip
          :class="{ 'agent-task-strip-compact': anchorFixture }"
          :sessions="sessionList"
          :active-id="state.selectedSessionId"
          @select="selectSession"
        />
      </div>
    </header>

    <div class="agent-body">
      <div class="agent-thread-column">
        <section class="agent-thread" aria-live="polite">
          <div v-if="connection.loading" class="agent-state">正在连接智能体运行时...</div>
          <div v-else-if="connection.reconnecting" class="agent-state warning">连接中断，正在按 after cursor 续拉事件...</div>
          <div v-else-if="connection.error" class="agent-state error">
            <strong>连接失败</strong>
            <span>{{ connection.error }}</span>
            <button type="button" @click="loadProviders">重试</button>
          </div>
          <template v-else>
            <p v-if="!displayMessages.length" class="agent-assistant-copy">等待智能体运行事件...</p>
            <p
              v-for="message in displayMessages"
              :key="message.id"
              :class="['agent-message', message.role === 'user' ? 'user' : 'assistant']"
            >
              {{ message.text }}
            </p>

            <ol class="agent-steps" aria-label="执行步骤">
              <li v-for="step in displaySteps" :key="step.id" :class="stepClass(step)">
                <span class="agent-step-status"></span>
                <span>{{ step.label }}</span>
                <code>{{ step.code }}</code>
              </li>
            </ol>

            <AgentApprovalCard
              v-if="displayApproval"
              :approval="displayApproval"
              @decide="decideApproval"
            />

            <div v-if="!state.pendingApproval && state.runStatus === 'completed'" class="agent-state ok">任务已完成</div>
          </template>
        </section>
      </div>
    </div>

    <form class="agent-composer" @submit.prevent="submitTurn">
      <button type="button" class="agent-compose-tool" disabled aria-label="添加上下文">+</button>
      <textarea
        v-model="draft"
        rows="1"
        placeholder="继续描述任务，或补充限制条件..."
        :disabled="turnBusy"
      ></textarea>
      <button type="submit" class="agent-send" :disabled="turnBusy || !draft.trim()" aria-label="发送">›</button>
    </form>
    <p class="agent-model-footnote">auto · {{ providerLabel }} / {{ state.model.model_id }}</p>
  </section>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import AgentTaskStrip from '../components/AgentTaskStrip.vue'
import AgentApprovalCard from '../components/AgentApprovalCard.vue'
import {
  applyTurnQueued,
  buildLocalApprovalDecisionEvent,
  buildStartTurnDto,
  emptyAgentWorkbenchState,
  reduceAgentEvents,
  routeAgentEventsForTurn,
  selectAgentSession,
  updateAgentModel,
  currentTurnCursor,
} from '../utils/agentWorkbenchState.js'

const state = reactive(emptyAgentWorkbenchState())
const emit = defineEmits(['browser-bindings-change'])
const workbenchDefaults = { mode: 'auto' }
const draft = ref('')
const providersPayload = ref({ providers: [], default_model: state.model })
const connection = reactive({ loading: true, empty: false, error: '', reconnecting: false })
let pollTimer = null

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
const sessionList = computed(() => Object.values(state.sessions || {}))
const turnBusy = computed(() => Boolean(state.composer?.submitting) || ['queued', 'running', 'awaiting_approval'].includes(state.runStatus))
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
  }
})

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

function selectSession(sessionId) {
  ObjectAssign(state, selectAgentSession(state, sessionId))
}

function stepClass(step) {
  return {
    done: ['completed', 'tool_result'].includes(step.status),
    pending: ['pending', 'approval_required', 'idle'].includes(step.status),
    running: ['running', 'step_started', 'tool_call'].includes(step.status),
  }
}

watch(() => state.sessions, () => {
  emit('browser-bindings-change', extractBrowserBindings(state))
}, { deep: true, immediate: true })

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
  const current = state.sessions[state.selectedSessionId]
  if (current?.sessionId && !current.sessionId.startsWith('local-')) return current.sessionId
  const model = buildStartTurnDto(state, '').model
  const created = await window.cs.agent.createSession({ mode: state.mode, model })
  const sessionId = created.session_id || created.sessionId
  ObjectAssign(state, selectAgentSession(state, sessionId))
  return sessionId
}

async function submitTurn() {
  const content = draft.value.trim()
  if (!content || turnBusy.value) return
  connection.error = ''
  state.composer.submitting = true
  try {
    const sessionId = await ensureSession()
    const turn = await window.cs.agent.startTurn(sessionId, buildStartTurnDto(state, content))
    ObjectAssign(state, applyTurnQueued(state, sessionId, turn))
    draft.value = ''
    state.composer.submitting = false
    await pollEvents()
  } catch (error) {
    state.composer.submitting = false
    connection.error = error?.message || '启动智能体失败'
  }
}

async function pollEvents(target = {}) {
  const sessionId = String(target.sessionId || target.session_id || state.selectedSessionId || '').trim()
  const current = state.sessions[sessionId]
  const turnId = String(target.turnId || target.turn_id || current?.turnId || '').trim()
  if (!turnId || typeof window.cs?.agent?.listEvents !== 'function') return
  try {
    const payload = await window.cs.agent.listEvents(turnId, currentTurnCursor(state, { sessionId, turnId }))
    const events = Array.isArray(payload) ? payload : (payload.events || [])
    ObjectAssign(state, reduceAgentEvents(state, routeAgentEventsForTurn(events, { sessionId, turnId })))
    connection.reconnecting = false
  } catch (error) {
    connection.reconnecting = true
    connection.error = error?.message || ''
  }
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

function extractBrowserBindings(nextState) {
  const bindings = []
  for (const session of Object.values(nextState.sessions || {})) {
    const candidates = [
      session.browser_binding_id,
      session.browserBindingId,
      session.pendingApproval?.browser_binding_id,
      session.pendingApproval?.browserBindingId,
    ]
    for (const id of candidates) {
      const safeId = String(id || '').trim()
      if (!safeId || bindings.some(binding => binding.browser_binding_id === safeId)) continue
      bindings.push({
        browser_binding_id: safeId,
        title: session.title || '智能体浏览器任务',
        status: session.runStatus || 'running',
        state: 'bound',
        watchable: true,
      })
    }
  }
  return bindings.slice(0, 2)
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
  grid-template-rows: 52px 1fr auto auto;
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

.agent-select {
  height: 30px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg2);
  color: var(--text2);
  padding: 0 10px;
  font-size: 12px;
  min-width: 0;
  flex: 0 1 auto;
}

.agent-model {
  min-width: 150px;
  max-width: 150px;
}

.agent-body {
  min-height: 0;
  overflow: hidden;
}

.agent-thread-column {
  height: 100%;
  display: block;
  padding: 24px 28px;
  min-width: 0;
}

.agent-thread {
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-bottom: 18px;
}

.agent-thread > * {
  flex: 0 0 auto;
}

.agent-user-bubble {
  align-self: flex-end;
  width: min(520px, 48%);
  margin: 0;
  padding: 13px 16px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: #242430;
  color: var(--text);
  line-height: 1.55;
}

.agent-assistant-copy,
.agent-message {
  width: min(720px, 70%);
  margin: 0;
  color: var(--text);
  line-height: 1.6;
  font-size: 13px;
}

.agent-message.user {
  align-self: flex-end;
  width: min(520px, 48%);
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--bg3);
}

.agent-steps {
  width: min(720px, 70%);
  list-style: none;
  display: grid;
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
}

.agent-steps li {
  display: grid;
  grid-template-columns: 14px minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  min-height: 38px;
  padding: 0 12px;
  border-bottom: 1px solid var(--border);
  color: var(--text2);
}

.agent-steps li:last-child {
  border-bottom: 0;
}

.agent-steps li.pending {
  background: rgba(255, 107, 43, 0.1);
  color: var(--text);
}

.agent-step-status {
  width: 12px;
  height: 12px;
  border: 1px solid currentColor;
  border-radius: 50%;
}

.agent-steps li.done .agent-step-status {
  background: var(--text2);
}

.agent-steps code {
  color: var(--text3);
  font-size: 11px;
}

.agent-state {
  width: min(720px, 70%);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
  background: var(--bg2);
  color: var(--text2);
}

.agent-state.error {
  display: flex;
  align-items: center;
  gap: 12px;
  color: #f87171;
}

.agent-state.warning {
  color: var(--orange);
}

.agent-state.ok {
  color: #4ade80;
}

.agent-composer {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) 34px;
  gap: 10px;
  align-items: center;
  width: min(720px, calc(100% - 56px));
  min-height: 62px;
  margin: 0 0 0 28px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--bg2);
  padding: 10px 10px 10px 12px;
}

.agent-composer textarea {
  width: 100%;
  min-height: 36px;
  max-height: 86px;
  resize: none;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  padding: 9px 0 0;
}

.agent-compose-tool,
.agent-send {
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: 8px;
  background: var(--bg3);
  color: var(--text2);
  font-size: 18px;
}

.agent-send:not(:disabled) {
  background: var(--orange);
  color: white;
}

.agent-model-footnote {
  margin: 8px 0 14px 30px;
  color: var(--text3);
  font-size: 12px;
}

@media (max-width: 900px) {
  .agent-user-bubble,
  .agent-assistant-copy,
  .agent-message,
  .agent-steps,
  .agent-state {
    width: 100%;
  }

  .agent-topbar {
    align-items: flex-start;
    flex-direction: column;
    padding: 10px 16px;
  }
}

@container agent-workspace (max-width: 620px) {
  .agent-topbar {
    padding: 0 16px;
  }

  .agent-title-row {
    gap: 6px;
  }

  .agent-title-row h2 {
    margin-right: 6px;
    font-size: 17px;
  }

  .agent-mode {
    width: 62px;
  }

  .agent-select:not(.agent-mode):not(.agent-model) {
    width: 68px;
  }

  .agent-model {
    min-width: 122px;
    max-width: 122px;
  }

  .agent-title-row :deep(.agent-task-strip) {
    flex: 1 1 42px;
    min-width: 42px;
    justify-content: flex-end;
    gap: 4px;
  }

  .agent-title-row :deep(.agent-session-chip) {
    max-width: 56px;
    min-width: 42px;
    grid-template-columns: minmax(0, 1fr);
    justify-items: center;
    padding: 6px 8px;
  }

  .agent-title-row :deep(.agent-session-chip span) {
    max-width: 38px;
  }

  .agent-title-row :deep(.agent-session-chip small) {
    display: none;
  }

  .agent-thread-column {
    padding: 18px 18px;
  }

  .agent-user-bubble,
  .agent-message.user {
    width: min(520px, 96%);
    max-width: 520px;
  }

  .agent-assistant-copy,
  .agent-message.assistant,
  .agent-steps,
  .agent-state {
    width: 100%;
  }

  .agent-composer {
    width: calc(100% - 36px);
    margin-left: 18px;
  }

  .agent-model-footnote {
    margin-left: 20px;
  }
}
</style>
