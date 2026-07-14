<template>
  <section class="browser-viewport" :class="statusClass">
    <header class="browser-statusbar">
      <div class="browser-status-main">
        <span class="live-dot" :class="{ on: isLive }"></span>
        <strong>{{ mediaLabel }}</strong>
        <span v-if="taskLabel" class="task-state">{{ taskLabel }}</span>
        <span class="browser-title">{{ displayTitle }}</span>
        <span class="browser-url">{{ displayUrl }}</span>
      </div>
      <div class="browser-status-actions">
        <span v-if="latencyLabel" class="browser-latency">{{ latencyLabel }}</span>
        <span class="readonly-badge" :class="{ controlling: isControlling }">{{ controlLabel }}</span>
        <button
          v-if="canRequestControl"
          type="button"
          class="control-button"
          :disabled="controlBusy"
          @click="requestControl"
        >{{ controlBusy ? '正在获取控制…' : '在抓虾内登录' }}</button>
        <button
          v-if="isControlling"
          type="button"
          class="control-button release"
          :disabled="controlBusy"
          @click="releaseControl"
        >结束控制</button>
        <button v-if="takeoverReason" type="button" class="open-real" :disabled="!bindingId" @click="$emit('open-real-window', bindingId, takeoverReason)">
          在真实 Chrome 中继续
        </button>
      </div>
    </header>

    <div class="browser-canvas-shell">
      <canvas
        ref="canvasRef"
        class="browser-canvas"
        :class="{ controllable: isControlling }"
        :tabindex="isControlling ? 0 : -1"
        :aria-label="isControlling ? '你正在控制浏览器预览' : '只读浏览器预览'"
        @pointerdown="sendPointer('down', $event)"
        @pointermove="sendPointer('move', $event)"
        @pointerup="sendPointer('up', $event)"
        @wheel.prevent="sendWheel"
        @keydown="sendKey('keyDown', $event)"
        @keyup="sendKey('keyUp', $event)"
        @compositionend="sendComposition"
      ></canvas>

      <div v-if="devFixture" class="fixture-page" aria-hidden="true">
        <div class="fixture-top">
          <span class="fixture-logo">T</span>
          <strong>Temu 卖家中心</strong>
          <span>首页</span><span class="active">商品</span><span>订单</span><span>活动</span>
          <em>等待确认，尚未执行导出</em>
        </div>
        <div class="fixture-body">
          <aside>
            <span>商品管理</span><span>商品列表</span><strong>商品数据</strong><span>库存管理</span><span>流量分析</span><span>访客分析</span>
          </aside>
          <main>
            <h3>商品数据</h3>
            <div class="fixture-filters">
              <button>今天</button><button class="active">近 7 日</button><button>近 30 日</button><input value="搜索商品 / SKU" readonly />
              <button class="export">导出数据</button>
            </div>
            <table>
              <colgroup>
                <col class="fixture-col-product" />
                <col class="fixture-col-sku" />
                <col class="fixture-col-visitors" />
                <col class="fixture-col-paid" />
                <col class="fixture-col-rate" />
                <col class="fixture-col-stock" />
              </colgroup>
              <thead><tr><th>商品</th><th>SKU</th><th>访客数</th><th>支付件数</th><th>转化率</th><th>库存状态</th></tr></thead>
              <tbody>
                <tr class="warn"><td><div class="fixture-product-line"><b>P1</b><span class="fixture-product-name">便携折叠收纳箱 大号</span></div><small class="fixture-product-code">TM-BX-88421</small></td><td>88421-A</td><td>1,284</td><td>9</td><td>0.70%</td><td><mark>库存紧张</mark></td></tr>
                <tr class="warn"><td><div class="fixture-product-line"><b>P2</b><span class="fixture-product-name">不锈钢厨房置物架</span></div><small class="fixture-product-code">TM-KT-55201</small></td><td>55201-B</td><td>2,041</td><td>18</td><td>0.88%</td><td><mark>即将售罄</mark></td></tr>
                <tr><td><div class="fixture-product-line"><b>P3</b><span class="fixture-product-name">硅胶隔热垫 4 件套</span></div><small class="fixture-product-code">TM-KT-33018</small></td><td>33018-C</td><td>3,562</td><td>146</td><td>4.10%</td><td><mark class="ok">正常</mark></td></tr>
                <tr><td><div class="fixture-product-line"><b>P4</b><span class="fixture-product-name">桌面显示器增高架</span></div><small class="fixture-product-code">TM-OF-19044</small></td><td>19044-A</td><td>2,890</td><td>97</td><td>3.36%</td><td><mark class="ok">正常</mark></td></tr>
                <tr><td><div class="fixture-product-line"><b>P5</b><span class="fixture-product-name">多功能数据线收纳盒</span></div><small class="fixture-product-code">TM-EL-77102</small></td><td>77102-D</td><td>1,956</td><td>72</td><td>3.68%</td><td><mark class="ok">正常</mark></td></tr>
                <tr><td><div class="fixture-product-line"><b>P6</b><span class="fixture-product-name">北欧风陶瓷马克杯</span></div><small class="fixture-product-code">TM-HM-44120</small></td><td>44120-E</td><td>1,120</td><td>41</td><td>3.66%</td><td><mark class="ok">正常</mark></td></tr>
                <tr><td><div class="fixture-product-line"><b>P7</b><span class="fixture-product-name">简约木质手机支架</span></div><small class="fixture-product-code">TM-OF-22091</small></td><td>22091-F</td><td>1,478</td><td>53</td><td>3.59%</td><td><mark class="ok">正常</mark></td></tr>
                <tr><td><div class="fixture-product-line"><b>P8</b><span class="fixture-product-name">防水运动腰包</span></div><small class="fixture-product-code">TM-SP-66310</small></td><td>66310-G</td><td>2,210</td><td>84</td><td>3.80%</td><td><mark class="ok">正常</mark></td></tr>
              </tbody>
            </table>
          </main>
        </div>
      </div>

      <div v-else-if="overlayState" class="viewport-overlay">
        <strong>{{ overlayState.title }}</strong>
        <p>{{ overlayState.copy }}</p>
        <button v-if="overlayState.retry" type="button" @click="$emit('retry', bindingId)">重试</button>
      </div>

      <div v-if="footerLabel" class="frame-footer">{{ footerLabel }}</div>
    </div>
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  browserMediaStatusLabel,
  browserPreviewErrorCopy,
  createBrowserFrameRenderer,
} from '../utils/browserViewport.js'

const props = defineProps({
  binding: { type: Object, default: null },
  watchState: { type: Object, default: () => ({ status: 'idle' }) },
  lastFrame: { type: Object, default: null },
})

defineEmits(['start-watch', 'stop-watch', 'open-real-window', 'retry'])

const canvasRef = ref(null)
const frameRenderer = createBrowserFrameRenderer()
let resizeObserver = null
const controlLease = ref(null)
const controlBusy = ref(false)
const controlError = ref('')
const TAKEOVER_REASONS = new Set(['file_chooser', 'os_permission', 'captcha', 'complex_ime', 'site_blocked'])

const bindingId = computed(() => props.binding?.browser_binding_id || '')
const devFixture = computed(() => props.binding?.devFixture === 'anchor')
const metadata = computed(() => props.lastFrame?.metadata || {})
const displayTitle = computed(() => props.binding?.pageTitle || metadata.value.title || props.binding?.title || '浏览器预览')
const displayUrl = computed(() => props.binding?.url || metadata.value.url || '等待浏览器页面')
const isLive = computed(() => props.watchState?.status === 'live' || devFixture.value)
const sessionId = computed(() => String(props.binding?.session_id || props.binding?.sessionId || '').trim())
const isControlling = computed(() => Boolean(controlLease.value?.lease_id))
const controlLabel = computed(() => isControlling.value ? '你正在控制' : '只读')
const canRequestControl = computed(() => Boolean(
  bindingId.value && sessionId.value && props.lastFrame?.viewportRevision && !devFixture.value && !isControlling.value
))
const takeoverReason = computed(() => {
  const reason = String(props.binding?.takeover_reason || props.binding?.takeoverReason || '').trim()
  return TAKEOVER_REASONS.has(reason) ? reason : ''
})
const mediaLabel = computed(() => browserMediaStatusLabel(isLive.value ? 'live' : props.watchState?.status))
const taskLabel = computed(() => props.binding?.status === 'awaiting_approval' ? '已暂停 · 等待确认' : '')
const latencyLabel = computed(() => {
  const value = props.binding?.latencyMs ?? props.binding?.latency_ms ?? metadata.value.latency_ms ?? metadata.value.latencyMs
  return Number.isFinite(Number(value)) ? `${Number(value)} ms` : ''
})
const footerLabel = computed(() => {
  if (devFixture.value) return '1280×720 · 最新帧 0.1s 前'
  const viewport = metadata.value.viewport || props.binding?.viewport
  if (!viewport && !props.lastFrame) return ''
  const age = props.lastFrame?.receivedAt ? Math.max(0, (Date.now() - props.lastFrame.receivedAt) / 1000).toFixed(1) : ''
  return `${viewport || ''}${viewport && age ? ' · ' : ''}${age ? `最新帧 ${age}s 前` : ''}`
})
const statusClass = computed(() => `state-${props.watchState?.status || 'idle'}`)
const overlayState = computed(() => {
  if (!props.binding) return { title: '暂无浏览器任务', copy: '当前智能体还没有可观看的浏览器绑定。', retry: false }
  const state = String(props.binding.state || props.binding.status || '')
  if (state === 'allocating') return { title: '正在分配浏览器', copy: '任务已创建，正在等待可用的抓虾浏览器。', retry: false }
  if (state === 'invalid') return { title: '浏览器已重启，请重新运行任务', copy: '当前预览对应的浏览器会话已失效。', retry: false }
  if (state === 'closed') return { title: '目标页面已关闭', copy: '任务保留，但当前浏览器页面不可继续观看。', retry: true }
  if (state === 'concurrency_full') return { title: '当前已有 2 个任务运行', copy: '请等待或停止一个任务后再启动新的浏览器任务。', retry: false }
  if (props.watchState?.status === 'error') return { title: '浏览器预览连接失败', copy: browserPreviewErrorCopy(props.watchState.error), retry: true }
  if (props.watchState?.status === 'starting') return { title: '正在连接浏览器预览', copy: '正在建立只读画面流。', retry: false }
  if (props.watchState?.status === 'reconnecting') return { title: '正在重连...', copy: '保留最后一帧，等待媒体流恢复。', retry: false }
  if (!props.lastFrame) return { title: '等待浏览器画面', copy: '收到第一帧后会显示只读预览。', retry: true }
  return null
})

watch(() => props.lastFrame, () => {
  void renderFrame()
})

watch(() => props.lastFrame?.viewportRevision, revision => {
  if (isControlling.value && Number(revision || 0) !== Number(controlLease.value?.viewport_revision || 0)) {
    void releaseControl()
  }
})

onMounted(() => {
  frameRenderer.setMounted(true)
  resizeObserver = new ResizeObserver(() => {
    void renderFrame()
  })
  if (canvasRef.value) resizeObserver.observe(canvasRef.value)
  void nextTick(renderFrame)
})

onUnmounted(() => {
  frameRenderer.setMounted(false)
  resizeObserver?.disconnect()
  void releaseControl()
})

async function renderFrame() {
  const frame = props.lastFrame
  if (!canvasRef.value || !frame?.jpeg || devFixture.value) return
  try {
    await frameRenderer.render(canvasRef.value, frame, bindingId.value)
  } catch (error) {
    console.warn('Failed to draw browser preview frame', error)
  }
}

async function requestControl() {
  if (!canRequestControl.value || typeof window.cs?.requestBrowserControl !== 'function') return
  controlBusy.value = true
  controlError.value = ''
  try {
    controlLease.value = await window.cs.requestBrowserControl(bindingId.value, sessionId.value)
    canvasRef.value?.focus?.()
  } catch (error) {
    controlError.value = error?.message || '无法获取浏览器控制权'
  } finally {
    controlBusy.value = false
  }
}

async function releaseControl() {
  const leaseId = String(controlLease.value?.lease_id || '')
  if (!leaseId) return
  controlBusy.value = true
  try {
    await window.cs?.releaseBrowserControl?.(leaseId)
  } catch (error) {
    controlError.value = error?.message || '结束浏览器控制失败'
  } finally {
    controlLease.value = null
    controlBusy.value = false
  }
}

function canvasPayload(event) {
  const rect = canvasRef.value?.getBoundingClientRect?.()
  const revision = Number(props.lastFrame?.viewportRevision || 0)
  if (!rect || !revision) return null
  return {
    x: Number(event.clientX) - rect.left,
    y: Number(event.clientY) - rect.top,
    canvas: { width: rect.width, height: rect.height },
    viewportRevision: revision,
  }
}

function sendPointer(phase, event) {
  if (!isControlling.value) return
  if (phase === 'down') event.currentTarget?.setPointerCapture?.(event.pointerId)
  const payload = canvasPayload(event)
  if (!payload) return
  void sendBrowserInput({ type: 'mouse', phase, ...payload })
}

function sendWheel(event) {
  if (!isControlling.value) return
  const payload = canvasPayload(event)
  if (!payload) return
  void sendBrowserInput({ type: 'wheel', deltaX: event.deltaX, deltaY: event.deltaY, ...payload })
}

function sendKey(typeCode, event) {
  if (!isControlling.value) return
  if (event.isComposing) return
  void sendBrowserInput({
    type: 'key', typeCode, key: event.key, code: event.code,
    text: typeCode === 'keyDown' && event.key.length === 1 ? event.key : '',
    modifiers: (event.altKey ? 1 : 0) | (event.ctrlKey ? 2 : 0) | (event.metaKey ? 4 : 0) | (event.shiftKey ? 8 : 0),
    viewportRevision: Number(props.lastFrame?.viewportRevision || 0),
  })
}

function sendComposition(event) {
  if (!isControlling.value) return
  const text = String(event.data || '')
  if (text) void sendBrowserInput({ type: 'text', text, viewportRevision: Number(props.lastFrame?.viewportRevision || 0) })
}

async function sendBrowserInput(payload) {
  const leaseId = String(controlLease.value?.lease_id || '')
  if (!leaseId || typeof window.cs?.sendBrowserInput !== 'function') return
  try {
    await window.cs.sendBrowserInput(leaseId, payload)
  } catch (error) {
    controlError.value = error?.message || '浏览器输入未送达'
    if (/lease|viewport|owner/i.test(controlError.value)) controlLease.value = null
  }
}

</script>

<style scoped>
.browser-viewport {
  min-height: 0;
  display: grid;
  grid-template-rows: 42px minmax(0, 1fr);
  background: var(--bg);
}

.browser-statusbar {
  height: 42px;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 14px;
  border-bottom: 1px solid var(--border);
  background: var(--bg2);
  white-space: nowrap;
}

.browser-status-main,
.browser-status-actions {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}

.browser-status-main {
  flex: 1;
  overflow: hidden;
}

.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  background: var(--text3);
}

.live-dot.on {
  background: var(--green);
  box-shadow: 0 0 6px rgba(74, 222, 128, 0.55);
}

.browser-status-main strong {
  color: var(--green);
  font-size: 12px;
}

.task-state {
  color: var(--orange);
  font-size: 12px;
}

.browser-title {
  min-width: 80px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text);
}

.browser-url {
  flex: 1 1 auto;
  min-width: 100px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text2);
  font-size: 12px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.browser-latency,
.readonly-badge {
  color: var(--text2);
  font-size: 12px;
}

.readonly-badge.controlling {
  border-color: var(--green);
  color: var(--green);
}

.control-button {
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--green);
  border-radius: 8px;
  background: rgba(74, 222, 128, 0.08);
  color: var(--green);
  font-size: 12px;
}

.control-button.release {
  border-color: var(--border);
  background: transparent;
  color: var(--text2);
}

.readonly-badge {
  padding: 4px 8px;
  border: 1px solid var(--border);
  border-radius: 7px;
}

.open-real {
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: transparent;
  color: var(--text2);
  font-size: 12px;
}

.open-real:not(:disabled):hover,
.open-real:not(:disabled):focus-visible {
  color: var(--text);
  border-color: var(--orange);
  outline: none;
}

.browser-canvas-shell {
  position: relative;
  min-height: 0;
  overflow: hidden;
  background: #0f0f13;
  container-name: browser-fixture;
  container-type: inline-size;
}

.browser-canvas {
  width: 100%;
  height: 100%;
  display: block;
  pointer-events: none;
}

.browser-canvas.controllable {
  pointer-events: auto;
  cursor: default;
}

.viewport-overlay {
  position: absolute;
  inset: 0;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 10px;
  padding: 24px;
  background: rgba(20, 20, 24, 0.78);
  color: var(--text2);
  text-align: center;
}

.viewport-overlay strong {
  color: var(--text);
  font-size: 16px;
}

.viewport-overlay button {
  height: 30px;
  padding: 0 13px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg3);
  color: var(--text);
}

.frame-footer {
  position: absolute;
  right: 0;
  bottom: 0;
  padding: 5px 8px;
  border-radius: 6px 0 0 0;
  background: rgba(20, 20, 24, 0.58);
  color: rgba(226, 224, 240, 0.72);
  font-size: 11px;
}

.fixture-page {
  position: absolute;
  inset: 0;
  overflow: hidden;
  background: #f8fafc;
  color: #2b2f36;
  font-size: 12px;
}

.fixture-top {
  height: 44px;
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 16px;
  border-bottom: 1px solid #e5e7eb;
  background: #fff;
}

.fixture-logo {
  width: 22px;
  height: 22px;
  display: inline-grid;
  place-items: center;
  border-radius: 5px;
  background: #f97316;
  color: white;
  font-weight: 700;
}

.fixture-top strong,
.fixture-top .active {
  color: #f97316;
}

.fixture-top em {
  margin-left: auto;
  padding: 6px 12px;
  border-radius: 6px;
  background: #2f2932;
  color: #fff;
  font-style: normal;
}

.fixture-body {
  height: calc(100% - 44px);
  display: grid;
  grid-template-columns: 132px 1fr;
}

.fixture-body aside {
  display: grid;
  align-content: start;
  gap: 0;
  border-right: 1px solid #e5e7eb;
  background: #fff;
}

.fixture-body aside span,
.fixture-body aside strong {
  padding: 12px 18px;
  font-weight: 500;
}

.fixture-body aside strong {
  border-right: 3px solid #f97316;
  background: #fff7ed;
  color: #f97316;
}

.fixture-body main {
  min-width: 0;
  padding: 18px;
}

.fixture-body h3 {
  margin: 0 0 14px;
  font-size: 16px;
}

.fixture-filters {
  display: flex;
  align-items: center;
  flex-wrap: nowrap;
  gap: 9px;
  margin-bottom: 14px;
}

.fixture-filters button,
.fixture-filters input {
  height: 30px;
  border: 1px solid #d8dee7;
  border-radius: 5px;
  background: #fff;
  padding: 0 13px;
  color: #64748b;
}

.fixture-filters button.active {
  border-color: #f97316;
  color: #f97316;
}

.fixture-filters input {
  width: 190px;
}

.fixture-filters .export {
  margin-left: auto;
  border-color: #f97316;
  background: #f97316;
  color: #fff;
}

.fixture-page table {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
  border: 1px solid #e5e7eb;
  border-radius: 6px;
  overflow: hidden;
  background: #fff;
}

.fixture-col-product {
  width: 35%;
}

.fixture-col-sku {
  width: 13%;
}

.fixture-col-visitors {
  width: 12%;
}

.fixture-col-paid {
  width: 12%;
}

.fixture-col-rate {
  width: 13%;
}

.fixture-col-stock {
  width: 15%;
}

.fixture-page th,
.fixture-page td {
  min-width: 0;
  padding: 7px 10px;
  border-bottom: 1px solid #e5e7eb;
  text-align: left;
  line-height: 1.2;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.fixture-page th {
  color: #64748b;
  font-weight: 600;
}

.fixture-page tr.warn {
  background: #fff7f2;
  color: #fb5200;
}

.fixture-page b {
  display: inline-grid;
  place-items: center;
  width: 28px;
  height: 28px;
  margin-right: 8px;
  border-radius: 4px;
  background: #4f7feb;
  color: #fff;
  font-size: 11px;
}

.fixture-page small {
  color: #94a3b8;
}

.fixture-product-line {
  min-width: 0;
  display: flex;
  align-items: center;
  overflow: hidden;
}

.fixture-product-name,
.fixture-product-code {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fixture-product-name {
  display: block;
}

.fixture-product-code {
  display: block;
  margin-top: 2px;
}

.fixture-page mark {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: middle;
  border-radius: 4px;
  padding: 2px 5px;
  background: #ffedd5;
  color: #f97316;
}

.fixture-page mark.ok {
  background: #dcfce7;
  color: #16a34a;
}

@container browser-fixture (max-width: 700px) {
  .fixture-top {
    gap: 10px;
    padding: 0 12px;
    font-size: 11px;
  }

  .fixture-body {
    grid-template-columns: 104px 1fr;
  }

  .fixture-body aside span,
  .fixture-body aside strong {
    padding: 10px 12px;
    font-size: 11px;
  }

  .fixture-body main {
    padding: 12px;
  }

  .fixture-filters {
    gap: 5px;
    margin-bottom: 10px;
  }

  .fixture-filters button,
  .fixture-filters input {
    height: 27px;
    padding: 0 8px;
    font-size: 11px;
  }

  .fixture-filters input {
    width: 126px;
  }

  .fixture-page table {
    font-size: 10.5px;
  }

  .fixture-page th,
  .fixture-page td {
    padding: 6px 7px;
    line-height: 1.2;
  }

  .fixture-page b {
    width: 22px;
    height: 22px;
    margin-right: 6px;
  }
}

@media (max-width: 960px) {
  .browser-viewport {
    grid-template-rows: auto minmax(0, 1fr);
  }

  .browser-statusbar {
    min-height: 42px;
    flex-wrap: wrap;
    padding: 8px 12px;
  }

  .browser-status-actions {
    width: 100%;
    justify-content: flex-end;
  }
}

@media (max-width: 760px) {
  .fixture-body {
    grid-template-columns: 100px 1fr;
  }

  .fixture-filters {
    flex-wrap: nowrap;
  }

  .fixture-page td {
    line-height: 1.2;
  }
}
</style>
