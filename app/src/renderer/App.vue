<template>
  <div
    class="layout"
    :class="{
      'layout-ai-image': currentView === 'ai_image' || currentView === 'ai_video' || currentView === 'ai_video_generation',
      'sidebar-collapsed': navVisuallyCollapsed,
      'layout-browser-narrow': narrowBrowserWorkspace,
      'titlebar-macos': isMacTitlebar,
    }"
  >
    <!-- 标题栏 -->
    <div class="titlebar">
      <div class="brand">
        <span class="logo">🦐 抓虾</span>
        <button
          v-if="!activeScript"
          class="collapse-btn"
          type="button"
          :aria-label="sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'"
          :title="sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'"
          @click="toggleSidebar"
        >
          {{ sidebarCollapsed ? '›' : '‹' }}
        </button>
      </div>
      <div class="status-bar">
        <span class="dot" :class="status.api ? 'on' : 'off'">
          <i></i>核心
        </span>
        <span class="dot" :class="status.chrome ? 'on' : 'off'">
          <i></i>Chrome
        </span>
      </div>
      <BrowserPanelToggle
        v-if="isBrowserWorkspaceView"
        :expanded="browserPanelExpanded"
        @toggle-browser-panel="toggleBrowserPanel"
      />
    </div>

    <!-- 侧边栏 -->
    <aside class="sidebar">
      <!-- 一级菜单 -->
      <nav v-if="!activeScript">
        <button
          v-for="item in filteredNavItems" :key="item.id"
          :class="['nav-btn', { active: currentView === item.id }]"
          :aria-label="item.label"
          :data-tooltip="navVisuallyCollapsed ? item.label : null"
          :title="navVisuallyCollapsed ? undefined : item.label"
          @click="selectNav(item)"
        >
          <span class="icon">{{ item.icon }}</span>
          <span>{{ item.label }}</span>
        </button>
      </nav>

      <!-- 二级菜单：进入脚本后 -->
      <div v-else class="sub-nav">
        <button class="back-btn" @click="exitScript">
          ← 我的脚本
        </button>
        <div class="script-title">
          <span class="icon">{{ activeScript.icon || '📄' }}</span>
          {{ activeScript.adapter_name }}
        </div>
        <div class="task-list">
          <button
            v-for="t in activeScript.tasks" :key="t.task_id"
            :class="['task-btn', { active: activeTaskId === t.task_id, 'task-btn-detailed': hasEnhancedSidebarProgress(t) }]"
            @click="activeTaskId = t.task_id"
          >
            <template v-if="hasEnhancedSidebarProgress(t)">
              <div class="task-btn-main">
                <span class="task-btn-label">{{ t.task_name }}</span>
                <span class="task-btn-status">
                  <span v-if="taskProgressSummary(t)?.percentLabel" class="task-btn-percent">
                    {{ taskProgressSummary(t)?.percentLabel }}
                  </span>
                  <span class="running-dot"></span>
                </span>
              </div>
              <div
                v-if="taskProgressSummary(t)?.overall"
                class="task-btn-progress"
                role="progressbar"
                :aria-label="taskProgressSummary(t)?.overall?.ariaLabel"
                :aria-valuenow="taskProgressSummary(t)?.overall?.percentValue"
                aria-valuemin="0"
                aria-valuemax="100"
              >
                <div class="task-btn-progress-fill" :style="{ width: `${taskProgressSummary(t)?.overall?.percentValue || 0}%` }"></div>
              </div>
              <div v-if="taskProgressSummary(t)?.batch" class="task-btn-sub">
                {{ taskProgressSummary(t).batch.main }}
              </div>
            </template>
            <template v-else>
              {{ t.task_name }}
              <span v-if="isTaskLiveActive(t.live?.status)" class="running-dot"></span>
            </template>
          </button>
        </div>
      </div>
      <SidebarUpdateFooter
        :update-status="updateStatus"
        :collapsed="effectiveSidebarCollapsed"
        :busy="updateActionBusy"
        @download="downloadUpdate"
        @install="installUpdate"
        @retry="retryUpdateCheck"
      />
    </aside>

    <!-- 主内容区 -->
    <main class="content">
      <!-- 我的脚本：脚本列表 -->
      <BrowserWorkspace
        v-if="currentView === 'agent'"
        ref="browserWorkspaceRef"
        :left-component="AgentWorkbench"
        :left-listeners="agentWorkbenchListeners"
        :bindings="browserWorkspaceBindings"
        :focused-binding-id="focusedBrowserBindingId"
        :browser-panel-expanded="browserPanelExpanded"
        @focus-binding="focusedBrowserBindingId = $event"
        @browser-panel-expanded-change="onBrowserPanelExpandedChange"
        @left-pane-percent-change="onBrowserLeftPanePercentChange"
      />
      <ScriptList
        v-if="currentView === 'scripts' && !activeScript"
        @open-script="openScript"
        @reload="loadScriptGroups"
      />
      <!-- 脚本任务执行页 -->
      <BrowserWorkspace
        v-else-if="currentView === 'scripts' && activeScript && activeTaskId"
        ref="browserWorkspaceRef"
        :bindings="browserWorkspaceBindings"
        :focused-binding-id="focusedBrowserBindingId"
        :browser-panel-expanded="browserPanelExpanded"
        @focus-binding="focusedBrowserBindingId = $event"
        @browser-panel-expanded-change="onBrowserPanelExpandedChange"
        @left-pane-percent-change="onBrowserLeftPanePercentChange"
      >
        <template #control>
          <TaskRunner
            :key="`${activeScript?.adapter_id || ''}:${activeTaskId || ''}:${taskRunnerHandoffKey}`"
            :adapter-id="activeScript.adapter_id"
            :task="activeScript.tasks.find(t => t.task_id === activeTaskId)"
            :initial-params="taskRunnerHandoffParams"
            @status-change="onTaskStatusChange"
            @browser-bindings-change="onTaskRunnerBrowserBindingsChange"
            @open-task="openTaskFromRunner"
          />
        </template>
      </BrowserWorkspace>
      <!-- 任务中心 -->
      <TaskCenter
        v-else-if="currentView === 'task_center' && !activeInstanceUid"
        :target-schedule-uid="taskCenterTargetScheduleUid"
        @open-instance="openTaskInstance"
      />
      <TaskInstanceRunner
        v-else-if="currentView === 'task_center' && activeInstanceUid"
        :instance-uid="activeInstanceUid"
        @back="activeInstanceUid = ''"
      />
      <!-- AI 生图 -->
      <KeepAlive>
        <AiImageWorkbench
          v-if="currentView === 'ai_image'"
          @open-settings="openSettingsPanel('ai-1xm')"
        />
      </KeepAlive>
      <!-- AI 生视频 -->
      <KeepAlive>
        <AiVideoGenerationWorkbench
          v-if="currentView === 'ai_video_generation'"
          @open-settings="openSettingsPanel('ai-video')"
        />
      </KeepAlive>
      <!-- AI 视频工作流 -->
      <KeepAlive>
        <AiVideoWorkflow
          v-if="currentView === 'ai_video'"
          @open-settings="openSettingsPanel"
        />
      </KeepAlive>
      <!-- 提示词库 -->
      <LocalPromptLibrary
        v-if="currentView === 'local_prompt_library'"
        @open-cloud-approval="currentView = 'cloud_approval'"
      />
      <!-- 数据文件 -->
      <DataFiles v-if="currentView === 'files'" />
      <!-- 云端审批 -->
      <CloudApprovalFrame v-if="currentView === 'cloud_approval'" />
      <!-- 设置 -->
      <SettingsPage
        v-if="currentView === 'settings'"
        :status="status"
        :focus-panel-id="focusSettingsPanelId"
        :update-status="updateStatus"
        :update-action-busy="updateActionBusy"
        @runtime-refresh="refreshRuntimeStatus"
        @check-update="retryUpdateCheck"
      />
    </main>
  </div>
</template>

<script setup>
import { computed, ref, onMounted, onUnmounted, watch } from 'vue'
import AgentWorkbench from './views/AgentWorkbench.vue'
import BrowserWorkspace from './views/BrowserWorkspace.vue'
import ScriptList  from './views/ScriptList.vue'
import TaskRunner  from './views/TaskRunner.vue'
import TaskCenter  from './views/TaskCenter.vue'
import TaskInstanceRunner from './views/TaskInstanceRunner.vue'
import AiImageWorkbench from './views/AiImageWorkbench.vue'
import AiVideoGenerationWorkbench from './views/AiVideoGenerationWorkbench.vue'
import AiVideoWorkflow from './views/AiVideoWorkflow.vue'
import LocalPromptLibrary from './views/LocalPromptLibrary.vue'
import DataFiles   from './views/DataFiles.vue'
import SettingsPage from './views/SettingsPage.vue'
import CloudApprovalFrame from './views/CloudApprovalFrame.vue'
import BrowserPanelToggle from './components/BrowserPanelToggle.vue'
import SidebarUpdateFooter from './components/SidebarUpdateFooter.vue'
import { buildScriptGroups } from './utils/scriptGroups'
import { buildTaskOverviewProgress, isTaskLiveActive, resolveTaskProgressConfig } from './utils/taskProgress'
import { readSidebarCollapsed, writeSidebarCollapsed } from './utils/sidebarState.js'
import { loadBrowserWorkspacePreferences, nextExpandedLeftPanePercent, saveBrowserWorkspacePreferences } from './utils/browserWorkspaceState.js'
import { createUpdateActionRunner } from './utils/updateActions.js'

const currentView = ref('agent')
const status = ref({
  api: false,
  apiState: 'starting',
  apiPort: 18765,
  apiDiagnostic: { state: 'starting', lastError: '', launchAttempt: 0 },
  dataDirRecovery: { recovered: false, hasErrors: false },
  chrome: false,
  chromeDiagnostic: { kind: 'unknown', message: '' },
})
const activeScript = ref(null)   // { adapter_id, adapter_name, tasks[] }
const activeTaskId = ref(null)
const activeInstanceUid = ref('')
const taskCenterTargetScheduleUid = ref('')
const taskRunnerHandoffParams = ref({})
const taskRunnerHandoffKey = ref(0)
const scriptGroups = ref([])
const cloudApprovalStatus = ref(null)
const focusSettingsPanelId = ref('')
const sidebarCollapsed = ref(readSidebarCollapsed(window.localStorage))
const browserWorkspacePrefs = loadBrowserWorkspacePreferences(window.localStorage)
const browserPanelExpanded = ref(resolveInitialBrowserPanelExpanded(browserWorkspacePrefs.browserPanelExpanded))
const browserLeftPanePercent = ref(browserWorkspacePrefs.leftPanePercent)
const browserWorkspaceRef = ref(null)
const focusedBrowserBindingId = ref('')
const agentBrowserBindings = ref([])
const taskRunnerBrowserBindings = ref([])
const narrowBrowserWorkspace = ref(false)
const effectiveSidebarCollapsed = computed(() => !activeScript.value && sidebarCollapsed.value)
const navVisuallyCollapsed = computed(() => effectiveSidebarCollapsed.value || narrowBrowserWorkspace.value)
const isMacTitlebar = /mac/i.test(String(navigator.userAgentData?.platform || navigator.platform || navigator.userAgent))
const updateStatus = ref({
  status: 'idle',
  currentVersion: '',
  latestVersion: '',
  progress: null,
  blockers: [],
  error: '',
  downloaded: false,
})
const updateActionBusy = ref(false)
const updateActionRunner = createUpdateActionRunner({
  setBusy: busy => {
    updateActionBusy.value = busy
  },
  getLatestStatus: async () => {
    if (typeof window.cs.getUpdateStatus !== 'function') return null
    return window.cs.getUpdateStatus()
  },
  handleError: (error, latestStatus) => {
    const message = formatUpdateActionError(error)
    updateStatus.value = {
      ...updateStatus.value,
      ...(latestStatus || {}),
      status: 'error',
      error: message,
    }
  },
})

const navItems = [
  { id: 'agent', icon: '≡', label: '智能体' },
  { id: 'scripts',  icon: '📄', label: '我的脚本' },
  { id: 'task_center', icon: '📋', label: '任务中心' },
  { id: 'ai_image', icon: '🎨', label: 'AI 生图' },
  { id: 'ai_video_generation', icon: '🎬', label: 'AI 生视频' },
  { id: 'ai_video', icon: '🎞️', label: 'AI 视频工作流' },
  { id: 'local_prompt_library', icon: '💬', label: '提示词库' },
  { id: 'files',    icon: '📁', label: '数据文件' },
  { id: 'cloud_approval', icon: '☁️', label: '云端审批' },
  { id: 'settings', icon: '⚙️', label: '设置' },
]

const cloudApprovalConfigured = computed(() => {
  const cloudStatus = cloudApprovalStatus.value || {}
  return Boolean(cloudStatus.configured || String(cloudStatus.base_url || '').trim())
})

const filteredNavItems = computed(() =>
  navItems.filter(item => item.id !== 'cloud_approval' || cloudApprovalConfigured.value)
)
const isBrowserWorkspaceView = computed(() =>
  currentView.value === 'agent' ||
  (currentView.value === 'scripts' && Boolean(activeScript.value && activeTaskId.value))
)

function refreshNarrowBrowserWorkspace() {
  narrowBrowserWorkspace.value = isBrowserWorkspaceView.value && window.innerWidth <= 960
}
const fixtureCleanMode = computed(() => isBrowserWorkspaceAnchorFixture())
const fixtureBrowserBindings = computed(() => {
  if (!isBrowserWorkspaceAnchorFixture()) return []
  return [
    {
      browser_binding_id: 'dev-anchor-temu-goods',
      title: 'Temu 商品数据',
      status: 'awaiting_approval',
      state: 'bound',
      statusLabel: '已暂停 · 等待确认',
      pageTitle: 'Temu 卖家中心 · 商品数据',
      url: 'agentseller.temu.com/newon/goods-data',
      latencyMs: 86,
      viewport: '1280×720',
      devFixture: 'anchor',
      watchable: true,
    },
    {
      browser_binding_id: 'dev-anchor-temu-campaign',
      title: 'Temu 活动数据',
      status: 'running',
      state: 'bound',
      progress: '1/4',
      pageTitle: 'Temu 卖家中心 · 活动数据',
      url: 'agentseller.temu.com/newon/campaign-data',
      latencyMs: 92,
      devFixture: 'anchor',
      watchable: true,
    },
  ]
})
const browserWorkspaceBindings = computed(() => {
  if (fixtureBrowserBindings.value.length) return fixtureBrowserBindings.value
  if (currentView.value === 'scripts' && activeScript.value && activeTaskId.value) return taskRunnerBrowserBindings.value
  return agentBrowserBindings.value
})
const agentWorkbenchListeners = computed(() => ({
  'browser-bindings-change': onAgentBrowserBindingsChange,
  'browser-panel-request': onAgentBrowserPanelRequest,
  'task-center-request': openTaskCenterFromAgent,
}))

function selectNav(item) {
  if (shouldClearActiveScriptForNav(item)) {
    activeScript.value = null
    activeTaskId.value = null
  }
  currentView.value = item.id
  activeInstanceUid.value = ''
  if (item.id !== 'task_center') taskCenterTargetScheduleUid.value = ''
  if (item.id !== 'settings') focusSettingsPanelId.value = ''
}

function toggleBrowserPanel() {
  const next = !browserPanelExpanded.value
  browserPanelExpanded.value = next
  browserWorkspaceRef.value?.setExpanded?.(next)
  saveBrowserWorkspacePreferences(window.localStorage, {
    browserPanelExpanded: next,
    leftPanePercent: browserLeftPanePercent.value,
  })
}

function onBrowserPanelExpandedChange(expanded) {
  browserPanelExpanded.value = expanded
}

function onBrowserLeftPanePercentChange(percent) {
  browserLeftPanePercent.value = nextExpandedLeftPanePercent(browserLeftPanePercent.value, percent, {
    expanded: browserPanelExpanded.value,
    narrow: narrowBrowserWorkspace.value,
  })
}

function onAgentBrowserBindingsChange(bindings = []) {
  if (fixtureBrowserBindings.value.length) return
  agentBrowserBindings.value = Array.isArray(bindings) ? bindings : []
  if (!focusedBrowserBindingId.value && agentBrowserBindings.value[0]?.browser_binding_id) {
    focusedBrowserBindingId.value = agentBrowserBindings.value[0].browser_binding_id
  }
}

async function onAgentBrowserPanelRequest(payload = {}) {
  if (payload?.expand === false) return
  browserPanelExpanded.value = true
  browserWorkspaceRef.value?.setExpanded?.(true)
  saveBrowserWorkspacePreferences(window.localStorage, {
    browserPanelExpanded: true,
    leftPanePercent: browserLeftPanePercent.value,
  })
  if (payload?.launchRequired && typeof window.cs?.launchChrome === 'function') {
    try {
      await window.cs.launchChrome()
    } catch (error) {
      console.warn('Agent requested Chrome launch but it failed', error)
    }
  }
}

function onTaskRunnerBrowserBindingsChange(bindings = []) {
  if (fixtureBrowserBindings.value.length) return
  taskRunnerBrowserBindings.value = Array.isArray(bindings) ? bindings : []
  if (!focusedBrowserBindingId.value && taskRunnerBrowserBindings.value[0]?.browser_binding_id) {
    focusedBrowserBindingId.value = taskRunnerBrowserBindings.value[0].browser_binding_id
  }
}

function isBrowserWorkspaceAnchorFixture() {
  try {
    const params = new URLSearchParams(window.location.search)
    return params.get('browserWorkspaceFixture') === 'anchor'
  } catch {
    return false
  }
}

function resolveInitialBrowserPanelExpanded(defaultValue) {
  try {
    const params = new URLSearchParams(window.location.search)
    const requested = params.get('browserPanel')
    if (requested === 'collapsed') return false
    if (requested === 'expanded') return true
  } catch {}
  return defaultValue !== false
}

function shouldClearActiveScriptForNav(item) {
  return Boolean(activeScript.value) && item.id !== currentView.value
}

function openSettingsPanel(panelId) {
  focusSettingsPanelId.value = panelId
  currentView.value = 'settings'
  activeScript.value = null
  activeTaskId.value = null
  activeInstanceUid.value = ''
}

async function refreshCloudApprovalStatus() {
  if (typeof window.cs.getCloudApprovalStatus !== 'function') {
    cloudApprovalStatus.value = null
    if (currentView.value === 'cloud_approval') currentView.value = 'settings'
    return
  }
  try {
    cloudApprovalStatus.value = await window.cs.getCloudApprovalStatus()
  } catch (error) {
    console.error('Failed to get cloud approval status', error)
    cloudApprovalStatus.value = null
  }
  if (!cloudApprovalConfigured.value && currentView.value === 'cloud_approval') {
    currentView.value = 'settings'
  }
}

async function loadScriptGroups(options = {}) {
  const tasks = await window.cs.getTasks()
  const nextGroups = buildScriptGroups(tasks)
  if (options.preserveOnShrink && scriptGroups.value.length > 0) {
    const beforeTaskCount = scriptGroups.value.reduce((sum, group) => sum + (group.tasks?.length || 0), 0)
    const nextTaskCount = nextGroups.reduce((sum, group) => sum + (group.tasks?.length || 0), 0)
    const adapterShrink = nextGroups.length > 0 && nextGroups.length < Math.ceil(scriptGroups.value.length * 0.75)
    const taskShrink = nextTaskCount > 0 && nextTaskCount < Math.ceil(beforeTaskCount * 0.75)
    if (adapterShrink || taskShrink) {
      return scriptGroups.value
    }
  }
  scriptGroups.value = nextGroups
  if (activeScript.value) {
    const nextActiveScript = nextGroups.find(group => group.adapter_id === activeScript.value.adapter_id)
    if (nextActiveScript) {
      activeScript.value = nextActiveScript
      if (!nextActiveScript.tasks.some(task => task.task_id === activeTaskId.value)) {
        activeTaskId.value = nextActiveScript.tasks[0]?.task_id || null
      }
    }
  }
  return scriptGroups.value
}

function openScript(group) {
  activeScript.value = group
  activeTaskId.value = group.tasks[0]?.task_id || null
  taskRunnerHandoffParams.value = {}
  taskRunnerHandoffKey.value += 1
  currentView.value = 'scripts'
  activeInstanceUid.value = ''
  taskRunnerBrowserBindings.value = []
}

function exitScript() {
  activeScript.value = null
  activeTaskId.value = null
}

function openTaskInstance(instanceUid) {
  activeInstanceUid.value = instanceUid || ''
}

function openTaskCenterFromAgent(payload = {}) {
  taskCenterTargetScheduleUid.value = String(payload?.schedule_uid || '')
  currentView.value = 'task_center'
  activeInstanceUid.value = ''
}

function openTaskFromRunner(request = {}) {
  const adapterId = String(request.adapterId || request.adapter_id || '').trim()
  const taskId = String(request.taskId || request.task_id || '').trim()
  if (!adapterId || !taskId) return
  const group = scriptGroups.value.find(item => item.adapter_id === adapterId)
  if (!group || !group.tasks?.some(task => task.task_id === taskId)) return
  activeScript.value = group
  activeTaskId.value = taskId
  taskRunnerHandoffParams.value = request.params && typeof request.params === 'object' ? request.params : {}
  taskRunnerHandoffKey.value += 1
  currentView.value = 'scripts'
  activeInstanceUid.value = ''
}

function onTaskStatusChange(status) {
  if (activeScript.value && activeTaskId.value) {
    const t = activeScript.value.tasks.find(x => x.task_id === activeTaskId.value)
    if (t) t.live = status
  }
}

function hasEnhancedSidebarProgress(task) {
  return isTaskLiveActive(task?.live?.status) &&
    resolveTaskProgressConfig(activeScript.value?.adapter_id, task?.task_id).usage.sidebar === 'enhanced'
}

function taskProgressSummary(task) {
  return buildTaskOverviewProgress(activeScript.value?.adapter_id, task?.task_id, task?.live || {})
}

function applyRuntimeStatus(next = {}) {
  status.value = { ...status.value, ...(next || {}) }
}

async function refreshRuntimeStatus() {
  const next = await window.cs.getStatus()
  applyRuntimeStatus(next)
  return next
}

async function repairCoreService() {
  const result = await window.cs.restartBackend()
  applyRuntimeStatus(result)
  return result
}

function toggleSidebar() {
  if (activeScript.value) return
  sidebarCollapsed.value = !sidebarCollapsed.value
  writeSidebarCollapsed(window.localStorage, sidebarCollapsed.value)
}

function formatUpdateActionError(error) {
  const message = String(error?.message || error || '').trim()
  return message ? `桌面更新失败：${message}` : '桌面更新失败，请稍后重试。'
}

async function downloadUpdate() {
  const result = await updateActionRunner.run(() => window.cs.downloadUpdate())
  if (result?.status) updateStatus.value = result
}

async function retryUpdateCheck() {
  const result = await updateActionRunner.run(() => window.cs.checkForUpdates())
  if (result?.status) updateStatus.value = result
}

async function installUpdate() {
  const result = await updateActionRunner.run(() => window.cs.installUpdate())
  if (result?.status) updateStatus.value = result
}

let pollTimer = null
let updateStatusCleanup = null
onMounted(async () => {
  refreshNarrowBrowserWorkspace()
  window.addEventListener('resize', refreshNarrowBrowserWorkspace)
  if (fixtureCleanMode.value) {
    applyRuntimeStatus({ api: true, chrome: true })
    return
  }
  window.cs.onStatus(({ key, value }) => { status.value[key] = value })
  if (typeof window.cs.onUpdateStatus === 'function') {
    updateStatusCleanup = window.cs.onUpdateStatus(nextStatus => {
      updateStatus.value = { ...updateStatus.value, ...(nextStatus || {}) }
    })
  }
  try {
    if (typeof window.cs.getUpdateStatus === 'function') {
      updateStatus.value = await window.cs.getUpdateStatus()
    }
  } catch (error) {
    console.error('Failed to get update status', error)
  }
  try {
    await refreshRuntimeStatus()
  } catch (error) {
    console.error('Failed to get initial status', error)
  }

  try {
    await loadScriptGroups()
  } catch (error) {
    console.error('Failed to load initial script groups', error)
  }
  await refreshCloudApprovalStatus()

  pollTimer = setInterval(async () => {
    try {
      await refreshRuntimeStatus()
      await refreshCloudApprovalStatus()
    } catch (error) {
      console.error('Failed to poll runtime status', error)
    }
  }, 5000)
})
onUnmounted(() => {
  clearInterval(pollTimer)
  if (typeof updateStatusCleanup === 'function') updateStatusCleanup()
  window.removeEventListener('resize', refreshNarrowBrowserWorkspace)
  window.cs.offStatus()
})

watch(isBrowserWorkspaceView, refreshNarrowBrowserWorkspace)

// Expose to children via provide
import { provide } from 'vue'
provide('scriptGroups', scriptGroups)
provide('loadScriptGroups', loadScriptGroups)
provide('repairCoreService', repairCoreService)
</script>

<style>
:root {
  --orange: #FF6B2B;
  --orange-dim: #cc5522;
  --orange-bg: rgba(255, 107, 43, 0.12);
  --on-orange: #17131A;
  --bg: #141418;
  --bg2: #1c1c22;
  --bg3: #242430;
  --border: #2e2e3a;
  --text: #e2e0f0;
  --text2: #aaa8bd;
  --text3: #8e8ca4;
  --green: #4ade80;
  --red: #f87171;
  --radius: 10px;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
html,
body {
  width: 100%;
  height: 100%;
  overflow: hidden;
}
body { background: var(--bg); color: var(--text); font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif; font-size: 13px; }
#app {
  position: fixed;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: hidden;
}
button { cursor: pointer; }
input, select, textarea { font-family: inherit; }
::-webkit-scrollbar { width: 5px; height: 5px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
</style>

<style scoped>
.layout {
  display: grid;
  grid-template-columns: 168px minmax(0, 1fr);
  grid-template-rows: 40px 1fr;
  height: 100vh;
}

.layout.sidebar-collapsed {
  grid-template-columns: 56px minmax(0, 1fr);
}

.layout.layout-browser-narrow {
  grid-template-columns: 56px minmax(0, 1fr);
}

/* 标题栏 */
.titlebar {
  grid-column: 1 / -1;
  -webkit-app-region: drag;
  background: var(--bg2);
  border-bottom: 1px solid var(--border);
  display: flex;
  align-items: center;
  padding: 0 20px 0 12px;
  gap: 8px;
}
.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  -webkit-app-region: no-drag;
}
.logo { font-size: 18px; font-weight: 800; color: var(--text); white-space: nowrap; }
.collapse-btn {
  width: 24px;
  height: 24px;
  border: 1px solid var(--border);
  border-radius: 7px;
  background: transparent;
  color: var(--text2);
  font-size: 18px;
  line-height: 1;
  -webkit-app-region: no-drag;
}
.collapse-btn:hover,
.collapse-btn:focus-visible {
  color: var(--text);
  background: var(--bg3);
  outline: none;
}
.sidebar-collapsed .titlebar {
  padding-left: 0;
}
.sidebar-collapsed .brand {
  width: 56px;
  justify-content: center;
  margin-left: 0;
}
.sidebar-collapsed .logo {
  display: none;
}
.titlebar-macos .titlebar {
  /* macOS 红绿灯按钮区约 78px，右侧留空给全屏等 */
  padding-left: 88px;
}
.titlebar-macos.sidebar-collapsed .titlebar {
  padding-left: 88px;
}
.titlebar-macos.sidebar-collapsed .brand {
  margin-left: -32px;
}
.status-bar { margin-left: auto; display: flex; gap: 16px; -webkit-app-region: no-drag; }
.dot { display: flex; align-items: center; gap: 5px; font-size: 11px; color: var(--text3); }
.dot i { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--text3); }
.dot.on i { background: var(--green); box-shadow: 0 0 6px var(--green); }
.dot.off i { background: var(--red); }
.dot.on { color: var(--text2); }

/* 侧边栏 */
.sidebar {
  background: var(--bg2);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  padding: 10px 0;
  min-height: 0;
  overflow: hidden;
}
.sidebar-collapsed .sidebar {
  position: relative;
  z-index: 20;
  overflow: visible;
}
nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0 8px;
  min-height: 0;
  overflow-y: auto;
}
.nav-btn {
  position: relative;
  display: flex; align-items: center; gap: 10px;
  padding: 10px 12px; border-radius: 8px;
  background: transparent; border: none;
  color: var(--text2); font-size: 13px; text-align: left;
  transition: all 0.15s;
}
.sidebar-collapsed nav {
  padding: 0 6px;
  overflow: visible;
}
.sidebar-collapsed .nav-btn {
  justify-content: center;
  padding: 10px 0;
}
.sidebar-collapsed .nav-btn > span:not(.icon) {
  display: none;
}
.sidebar-collapsed .nav-btn .icon {
  width: auto;
  font-size: 17px;
}
.nav-btn:hover { background: var(--bg3); color: var(--text); }
.nav-btn:focus-visible {
  outline: 2px solid var(--orange);
  outline-offset: 2px;
}
.sidebar-collapsed .nav-btn::after {
  content: attr(data-tooltip);
  position: absolute;
  top: 50%;
  left: calc(100% + 10px);
  z-index: 1000;
  min-width: max-content;
  padding: 7px 10px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 7px;
  background: #292932;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.36);
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  line-height: 1;
  white-space: nowrap;
  pointer-events: none;
  opacity: 0;
  visibility: hidden;
  transform: translate(-4px, -50%);
  transition: opacity 0.12s ease, transform 0.12s ease, visibility 0.12s ease;
}
.sidebar-collapsed .nav-btn:hover::after,
.sidebar-collapsed .nav-btn:focus-visible::after {
  opacity: 1;
  visibility: visible;
  transform: translate(0, -50%);
}
.nav-btn.active { background: var(--orange-bg); color: var(--orange); font-weight: 600; }
.icon { font-size: 15px; width: 20px; }

/* 二级菜单 */
.sub-nav {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
.back-btn {
  margin: 0 8px 8px; padding: 8px 12px; border-radius: 8px;
  background: transparent; border: 1px solid var(--border);
  color: var(--text2); font-size: 12px; text-align: left;
  transition: all 0.15s;
}
.back-btn:hover { background: var(--bg3); color: var(--text); }
.script-title {
  padding: 6px 20px 10px;
  font-size: 11px; font-weight: 700;
  color: var(--text3); text-transform: uppercase; letter-spacing: 0.06em;
  display: flex; align-items: center; gap: 6px;
}
.task-list {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 2px;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0 8px 12px;
  scrollbar-gutter: stable;
}
.task-btn {
  display: flex; align-items: center; justify-content: space-between;
  padding: 9px 12px; border-radius: 8px;
  background: transparent; border: none;
  color: var(--text2); font-size: 13px; text-align: left;
  transition: all 0.15s;
}
.task-btn:hover { background: var(--bg3); color: var(--text); }
.task-btn.active { background: var(--orange-bg); color: var(--orange); font-weight: 600; }
.task-btn-detailed {
  flex-direction: column;
  align-items: stretch;
  gap: 6px;
}
.task-btn-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.task-btn-label {
  min-width: 0;
  flex: 1;
}
.task-btn-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.task-btn-percent {
  font-size: 11px;
  color: var(--orange);
  font-variant-numeric: tabular-nums;
}
.running-dot {
  width: 7px; height: 7px; border-radius: 50%;
  background: var(--orange); animation: pulse 1s infinite;
}
.task-btn-progress {
  position: relative;
  height: 5px;
  border-radius: 999px;
  overflow: hidden;
  background: rgba(255,255,255,0.08);
  border: 1px solid rgba(255, 107, 43, 0.16);
}
.task-btn-progress-fill {
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--orange), #ff9a5f);
}
.task-btn-sub {
  font-size: 11px;
  color: var(--text3);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.3} }

/* 主内容 */
.content { overflow: hidden; background: var(--bg); height: 100%; min-width: 0; min-height: 0; }

@media (max-width: 760px) {
  .layout.layout-ai-image {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 40px minmax(0, 1fr) 56px;
  }

  .layout-ai-image .titlebar {
    grid-column: 1;
    grid-row: 1;
    padding-right: 12px;
  }

  .layout-ai-image .content {
    grid-column: 1;
    grid-row: 2;
  }

  .layout-ai-image .sidebar {
    grid-column: 1;
    grid-row: 3;
    flex-direction: row;
    padding: 0;
    overflow-x: auto;
    border-top: 1px solid var(--border);
    border-right: 0;
  }

  .layout-ai-image nav {
    width: auto;
    flex: 1 1 auto;
    min-width: 0;
    flex-direction: row;
    align-items: stretch;
    gap: 4px;
    padding: 0 6px;
    overflow-x: auto;
    overflow-y: hidden;
  }

  .layout-ai-image .nav-btn {
    min-width: 48px;
    flex: 1 0 48px;
    justify-content: center;
    padding: 8px;
  }

  .layout-ai-image .nav-btn > span:not(.icon) {
    display: none;
  }

  .layout-ai-image .nav-btn .icon {
    width: auto;
    font-size: 18px;
  }

  .layout-ai-image .sidebar-update-footer {
    flex: 0 0 52px;
    height: 56px;
    display: flex;
    align-items: center;
    margin-top: 0;
    padding: 0 4px;
    border-top: 0;
    border-left: 1px solid var(--border);
  }

  .layout-ai-image .sidebar-update-footer :deep(.update-control) {
    min-height: 44px;
    padding: 4px;
  }

  .layout-ai-image .sidebar-update-footer :deep(.update-control:focus-visible) {
    outline: none;
    box-shadow: inset 0 0 0 2px var(--orange);
  }

  .layout-ai-image .sidebar-update-footer :deep(.version-label),
  .layout-ai-image .sidebar-update-footer :deep(.update-copy) {
    display: none;
  }

  .layout-ai-image.sidebar-collapsed .sidebar,
  .layout-ai-image.sidebar-collapsed nav {
    overflow: visible;
  }

  .layout-ai-image.sidebar-collapsed .nav-btn::after {
    top: auto;
    bottom: calc(100% + 8px);
    left: 50%;
    transform: translate(-50%, 4px);
  }

  .layout-ai-image.sidebar-collapsed .nav-btn:hover::after,
  .layout-ai-image.sidebar-collapsed .nav-btn:focus-visible::after {
    transform: translate(-50%, 0);
  }
}
</style>
