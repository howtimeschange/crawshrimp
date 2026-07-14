<template>
  <div
    class="browser-workspace"
    :class="{ collapsed: !browserPanelExpanded, 'mobile-browser': mobileView === 'browser' }"
    data-resize-range="32-55"
    :style="workspaceStyle"
  >
    <div class="mobile-switch" role="tablist" aria-label="智能体工作区视图">
      <button type="button" :aria-selected="mobileView === 'control'" @click="mobileView = 'control'">控制</button>
      <button type="button" :aria-selected="mobileView === 'browser'" :disabled="!normalizedBindings.length" @click="mobileView = 'browser'">浏览器</button>
    </div>

    <section class="workspace-control">
      <component v-if="leftComponent" :is="leftComponent" v-bind="leftProps" v-on="leftListeners" />
      <slot v-else name="control"></slot>
    </section>

    <button
      v-if="browserPanelExpanded"
      type="button"
      class="workspace-divider"
      aria-label="调整智能体与浏览器宽度"
      @pointerdown="beginResize"
    ></button>

    <section v-if="browserPanelExpanded" id="agent-browser-panel" class="workspace-browser" aria-label="只读浏览器预览">
      <BrowserSessionStrip
        :bindings="normalizedBindings"
        :focused-id="activeFocusedBindingId"
        @focus="handleFocus"
      />
      <BrowserViewport
        :binding="focusedBinding"
        :watch-state="watchState"
        :last-frame="lastFrameForFocused"
        @open-real-window="pauseAndOpenRealWindow"
        @retry="retryWatch"
      />
    </section>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import BrowserSessionStrip from '../components/BrowserSessionStrip.vue'
import BrowserViewport from '../components/BrowserViewport.vue'
import {
  DEFAULT_LEFT_PANE_PERCENT,
  focusBinding,
  loadBrowserWorkspacePreferences,
  normalizeBrowserBindings,
  publicBindingId,
  saveBrowserWorkspacePreferences,
  setBrowserPanelExpanded,
  shouldWatchFocusedBinding,
  stateWithRuns,
  updateLeftPanePercent,
  isCurrentWatchRequest,
  nextWatchRequest,
} from '../utils/browserWorkspaceState.js'
import {
  createBrowserWatchPortBuffer,
  createBrowserWatchFrameGuard,
  normalizeBrowserWatchFrame,
} from '../utils/browserViewport.js'

const props = defineProps({
  leftComponent: { type: [Object, Function, String], default: null },
  leftProps: { type: Object, default: () => ({}) },
  leftListeners: { type: Object, default: () => ({}) },
  bindings: { type: Array, default: () => [] },
  focusedBindingId: { type: String, default: '' },
  browserPanelExpanded: { type: Boolean, default: true },
})

const emit = defineEmits(['focus-binding', 'browser-panel-expanded-change', 'left-pane-percent-change'])

const prefs = loadBrowserWorkspacePreferences(globalThis.localStorage)
const localExpanded = ref(props.browserPanelExpanded ?? prefs.browserPanelExpanded)
const leftPanePercent = ref(prefs.leftPanePercent || DEFAULT_LEFT_PANE_PERCENT)
const activeFocusedBindingId = ref(props.focusedBindingId || '')
const mobileView = ref('control')
const watchState = reactive({ status: 'idle', error: '', subscriptionId: '', bindingId: '' })
const framesByBinding = reactive({})
let activeSubscriptionId = ''
let unlistenWatchPort = null
let activePort = null
let resizeStart = null
let activeWatchRequest = null
let firstFrameTimer = null
const FIRST_FRAME_TIMEOUT_MS = 8000
const frameGuard = createBrowserWatchFrameGuard()
const portBuffer = createBrowserWatchPortBuffer()

const normalizedBindings = computed(() => normalizeBrowserBindings(props.bindings))
const browserPanelExpanded = computed(() => localExpanded.value)
const focusedBinding = computed(() => normalizedBindings.value.find(binding => publicBindingId(binding) === activeFocusedBindingId.value) || normalizedBindings.value[0] || null)
const lastFrameForFocused = computed(() => focusedBinding.value ? framesByBinding[publicBindingId(focusedBinding.value)] || null : null)
const workspaceStyle = computed(() => ({
  '--browser-left-pane': `${leftPanePercent.value}%`,
}))
const watchPlanState = computed(() => ({
  ...stateWithRuns(...normalizedBindings.value.map(publicBindingId)),
  browserPanelExpanded: browserPanelExpanded.value,
  focusedBindingId: focusedBinding.value ? publicBindingId(focusedBinding.value) : '',
  bindings: normalizedBindings.value,
}))

watch(() => props.browserPanelExpanded, expanded => {
  localExpanded.value = expanded !== false
})

watch(() => props.focusedBindingId, bindingId => {
  if (bindingId) activeFocusedBindingId.value = bindingId
})

watch(normalizedBindings, bindings => {
  if (!bindings.length) {
    activeFocusedBindingId.value = ''
    void stopActiveWatch()
    return
  }
  if (!bindings.some(binding => publicBindingId(binding) === activeFocusedBindingId.value)) {
    activeFocusedBindingId.value = publicBindingId(bindings[0])
  }
}, { immediate: true })

watch([focusedBinding, browserPanelExpanded], () => {
  void syncWatch()
}, { immediate: true })

watch([browserPanelExpanded, leftPanePercent], () => {
  saveBrowserWorkspacePreferences(globalThis.localStorage, {
    browserPanelExpanded: browserPanelExpanded.value,
    leftPanePercent: leftPanePercent.value,
  })
})

onMounted(() => {
  if (typeof window.cs?.onBrowserWatchPort === 'function') {
    unlistenWatchPort = window.cs.onBrowserWatchPort(({ subscriptionId, port }) => {
      if (!subscriptionId) return portBuffer.receive(subscriptionId, port)
      if (subscriptionId === activeSubscriptionId) attachPort(port, subscriptionId)
      else portBuffer.receive(subscriptionId, port)
    })
  }
})

onUnmounted(() => {
  window.removeEventListener('pointermove', onResizeMove)
  window.removeEventListener('pointerup', endResize)
  if (typeof unlistenWatchPort === 'function') unlistenWatchPort()
  portBuffer.clear()
  void stopActiveWatch()
})

function handleFocus(bindingId) {
  const next = focusBinding(watchPlanState.value, bindingId)
  if (next.focusedBindingId === activeFocusedBindingId.value) return
  void stopActiveWatch().finally(() => {
    activeFocusedBindingId.value = next.focusedBindingId
    emit('focus-binding', next.focusedBindingId)
    void nextTick(syncWatch)
  })
}

function setExpanded(expanded) {
  const next = setBrowserPanelExpanded(watchPlanState.value, expanded)
  localExpanded.value = next.browserPanelExpanded
  emit('browser-panel-expanded-change', next.browserPanelExpanded)
  if (!next.browserPanelExpanded) void stopActiveWatch()
}

defineExpose({ setExpanded })

async function syncWatch() {
  const binding = focusedBinding.value
  const bindingId = binding ? publicBindingId(binding) : ''
  const request = nextWatchRequest(activeWatchRequest, bindingId)
  activeWatchRequest = request
  if (!bindingId || !shouldWatchFocusedBinding(watchPlanState.value)) {
    await stopActiveWatch()
    watchState.status = bindingId ? 'idle' : 'empty'
    return
  }
  if (binding.devFixture === 'anchor') {
    await stopActiveWatch()
    watchState.status = 'live'
    watchState.error = ''
    watchState.bindingId = bindingId
    return
  }
  if (watchState.subscriptionId && watchState.bindingId === bindingId) return
  await stopActiveWatch()
  if (typeof window.cs?.startBrowserWatch !== 'function') {
    watchState.status = 'error'
    watchState.error = '浏览器预览接口不可用'
    return
  }
  watchState.status = 'starting'
  watchState.error = ''
  try {
    const result = await window.cs.startBrowserWatch(bindingId)
    if (!isCurrentWatchRequest(request, activeWatchRequest, bindingId) || !browserPanelExpanded.value) {
      const staleSubscriptionId = String(result?.subscriptionId || '')
      if (staleSubscriptionId && typeof window.cs?.stopBrowserWatch === 'function') {
        await window.cs.stopBrowserWatch(staleSubscriptionId)
      }
      return
    }
    activeSubscriptionId = String(result?.subscriptionId || '')
    watchState.subscriptionId = activeSubscriptionId
    watchState.bindingId = bindingId
    armFirstFrameTimer(activeSubscriptionId)
    const bufferedPort = portBuffer.claim(activeSubscriptionId)
    if (bufferedPort) attachPort(bufferedPort, activeSubscriptionId)
  } catch (error) {
    if (!isCurrentWatchRequest(request, activeWatchRequest, bindingId)) return
    activeSubscriptionId = ''
    watchState.subscriptionId = ''
    clearFirstFrameTimer()
    watchState.status = 'error'
    watchState.error = error?.message || '启动浏览器预览失败'
  }
}

function clearFirstFrameTimer() {
  if (firstFrameTimer) {
    clearTimeout(firstFrameTimer)
    firstFrameTimer = null
  }
}

function armFirstFrameTimer(subscriptionId) {
  clearFirstFrameTimer()
  firstFrameTimer = setTimeout(() => {
    if (subscriptionId !== activeSubscriptionId) return
    if (watchState.status !== 'starting') return
    watchState.status = 'error'
    watchState.error = '浏览器预览长时间未收到画面，请重试或点击「在真实 Chrome 中打开」确认页面。'
  }, FIRST_FRAME_TIMEOUT_MS)
}

async function stopActiveWatch() {
  const subscriptionId = activeSubscriptionId || watchState.subscriptionId
  activeSubscriptionId = ''
  watchState.subscriptionId = ''
  watchState.bindingId = ''
  clearFirstFrameTimer()
  frameGuard.clearSubscription(subscriptionId)
  if (activePort) {
    try { activePort.close?.() } catch {}
    activePort = null
  }
  const bufferedPort = portBuffer.claim(subscriptionId)
  if (bufferedPort) {
    try { bufferedPort.close?.() } catch {}
  }
  if (subscriptionId && typeof window.cs?.stopBrowserWatch === 'function') {
    try {
      await window.cs.stopBrowserWatch(subscriptionId)
    } catch (error) {
      console.warn('Failed to stop browser preview', error)
    }
  }
}

function attachPort(port, subscriptionId) {
  activePort = port
  postPort({ type: 'consumer-ready', subscriptionId }, port)
  port.onmessage = event => {
    const data = event.data || {}
    if (data.type === 'error') {
      if (subscriptionId !== activeSubscriptionId) return
      clearFirstFrameTimer()
      watchState.status = 'error'
      watchState.error = String(data.message || '浏览器预览连接失败')
      return
    }
    const frame = normalizeBrowserWatchFrame(data)
    if (frame.type !== 'frame' || !frame.bindingId || !frame.jpeg) return
    const decision = frameGuard.accept(frame, {
      subscriptionId,
      activeSubscriptionId,
      expectedBindingId: watchState.bindingId,
      browserPanelExpanded: browserPanelExpanded.value,
      shouldWatch: shouldWatchFocusedBinding(watchPlanState.value),
    })
    if (!decision.accept) {
      if (decision.reason === 'stale') {
        postPort({ type: 'ack', subscriptionId, frameSeq: frame.frameSeq, stale: true }, port)
      }
      return
    }
    framesByBinding[frame.bindingId] = frame
    clearFirstFrameTimer()
    watchState.status = 'live'
    postPort({ type: 'ack', subscriptionId, frameSeq: frame.frameSeq, viewportRevision: frame.viewportRevision }, port)
  }
  port.onmessageerror = () => {
    if (subscriptionId !== activeSubscriptionId) return
    clearFirstFrameTimer()
    watchState.status = 'reconnecting'
  }
  if (typeof port.addEventListener === 'function') {
    port.addEventListener('close', () => {
      if (subscriptionId !== activeSubscriptionId) return
      if (watchState.status === 'live' || watchState.status === 'starting' || watchState.status === 'reconnecting') {
        clearFirstFrameTimer()
        if (watchState.status !== 'error') {
          watchState.status = 'error'
          watchState.error = '浏览器预览连接已断开'
        }
      }
    })
  }
  port.start?.()
}

function postPort(message, targetPort = activePort) {
  try {
    targetPort?.postMessage?.(message)
  } catch {}
}

async function pauseAndOpenRealWindow(bindingId, reason) {
  const safeBindingId = String(bindingId || activeFocusedBindingId.value || '')
  const safeReason = String(reason || '')
  if (!safeBindingId || typeof window.cs?.openBrowserRealWindow !== 'function') return
  try {
    await window.cs.openBrowserRealWindow(safeBindingId, safeReason)
  } catch (error) {
    watchState.status = 'error'
    watchState.error = error?.message || '打开真实 Chrome 失败'
  }
}

function retryWatch() {
  void stopActiveWatch().finally(syncWatch)
}

function beginResize(event) {
  resizeStart = {
    x: event.clientX,
    percent: leftPanePercent.value,
    width: event.currentTarget.parentElement?.getBoundingClientRect?.().width || 1,
  }
  event.currentTarget.setPointerCapture?.(event.pointerId)
  window.addEventListener('pointermove', onResizeMove)
  window.addEventListener('pointerup', endResize, { once: true })
}

function onResizeMove(event) {
  if (!resizeStart) return
  const deltaPercent = ((event.clientX - resizeStart.x) / resizeStart.width) * 100
  const next = updateLeftPanePercent(watchPlanState.value, resizeStart.percent + deltaPercent)
  leftPanePercent.value = next.leftPanePercent
  emit('left-pane-percent-change', leftPanePercent.value)
}

function endResize() {
  resizeStart = null
  window.removeEventListener('pointermove', onResizeMove)
}
</script>

<style scoped>
.browser-workspace {
  height: 100%;
  min-height: 0;
  display: grid;
  /* Use flexible tracks so expanding the browser shrinks chat responsively
     instead of clipping against hard 420/560px floors. */
  grid-template-columns: minmax(0, var(--browser-left-pane)) 7px minmax(0, 1fr);
  grid-template-rows: 1fr;
  overflow: hidden;
  background: var(--bg);
}

.browser-workspace.collapsed {
  grid-template-columns: minmax(0, 1fr);
}

.workspace-control,
.workspace-browser {
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}

.workspace-control {
  display: flex;
  flex-direction: column;
}

.workspace-control > :deep(*) {
  min-width: 0;
  max-width: 100%;
  flex: 1 1 auto;
}

.workspace-browser {
  display: grid;
  grid-template-rows: 52px minmax(0, 1fr);
  border-left: 1px solid var(--border);
  background: var(--bg);
}

.workspace-divider {
  width: 7px;
  min-width: 7px;
  border: 0;
  border-left: 1px solid var(--border);
  border-right: 1px solid rgba(255,255,255,0.02);
  background: var(--bg);
  cursor: col-resize;
}

.workspace-divider:hover,
.workspace-divider:focus-visible {
  outline: none;
  background: var(--orange-bg);
}

.mobile-switch {
  display: none;
}

@media (max-width: 960px) {
  .browser-workspace,
  .browser-workspace.collapsed {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: 42px minmax(0, 1fr);
  }

  .mobile-switch {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    border-bottom: 1px solid var(--border);
    background: var(--bg2);
  }

  .mobile-switch button {
    height: 28px;
    padding: 0 14px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: transparent;
    color: var(--text2);
  }

  .mobile-switch button[aria-selected="true"] {
    border-color: var(--orange);
    background: var(--orange-bg);
    color: var(--orange);
  }

  .workspace-divider {
    display: none;
  }

  .workspace-control,
  .workspace-browser {
    grid-column: 1;
    grid-row: 2;
  }

  .workspace-browser {
    display: none;
    border-left: 0;
  }

  .mobile-browser .workspace-control {
    display: none;
  }

  .mobile-browser .workspace-browser {
    display: grid;
  }
}
</style>
