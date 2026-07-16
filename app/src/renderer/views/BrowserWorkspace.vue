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
        @open-real-window="pauseAndOpenRealWindow"
      />
    </section>
  </div>
</template>

<script setup>
import { computed, onUnmounted, ref, watch } from 'vue'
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
  stateWithRuns,
  updateLeftPanePercent,
} from '../utils/browserWorkspaceState.js'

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
let resizeStart = null

const normalizedBindings = computed(() => normalizeBrowserBindings(props.bindings))
const browserPanelExpanded = computed(() => localExpanded.value)
const focusedBinding = computed(() => normalizedBindings.value.find(binding => publicBindingId(binding) === activeFocusedBindingId.value) || normalizedBindings.value[0] || null)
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
    return
  }
  if (!bindings.some(binding => publicBindingId(binding) === activeFocusedBindingId.value)) {
    activeFocusedBindingId.value = publicBindingId(bindings[0])
  }
}, { immediate: true })

watch([browserPanelExpanded, leftPanePercent], () => {
  saveBrowserWorkspacePreferences(globalThis.localStorage, {
    browserPanelExpanded: browserPanelExpanded.value,
    leftPanePercent: leftPanePercent.value,
  })
})

onUnmounted(() => {
  window.removeEventListener('pointermove', onResizeMove)
  window.removeEventListener('pointerup', endResize)
})

function handleFocus(bindingId) {
  const next = focusBinding(watchPlanState.value, bindingId)
  if (next.focusedBindingId === activeFocusedBindingId.value) return
  activeFocusedBindingId.value = next.focusedBindingId
  emit('focus-binding', next.focusedBindingId)
}

function setExpanded(expanded) {
  const next = setBrowserPanelExpanded(watchPlanState.value, expanded)
  localExpanded.value = next.browserPanelExpanded
  emit('browser-panel-expanded-change', next.browserPanelExpanded)
}

defineExpose({ setExpanded })

async function pauseAndOpenRealWindow(bindingId, reason) {
  const safeBindingId = String(bindingId || activeFocusedBindingId.value || '')
  const safeReason = String(reason || '')
  if (!safeBindingId || typeof window.cs?.openBrowserRealWindow !== 'function') return
  try {
    await window.cs.openBrowserRealWindow(safeBindingId, safeReason)
  } catch (error) {
    console.warn('Failed to focus embedded browser', error)
  }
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
