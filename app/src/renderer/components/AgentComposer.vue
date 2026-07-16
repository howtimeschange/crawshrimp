<template>
  <form class="agent-composer" @submit.prevent="submitComposer">
    <AgentAttachmentTray
      :items="attachments"
      :errors="attachmentErrors"
      @remove="removeAttachment"
      @retry="retryAttachment"
    />
    <div class="agent-composer-input-row">
      <textarea
        ref="textareaRef"
        :value="draft"
        rows="1"
        placeholder="继续描述任务，或补充限制条件..."
        :disabled="busy"
        @input="onDraftInput"
        @keydown="onDraftKeydown"
      ></textarea>
    </div>
    <footer class="agent-composer-footer">
      <div class="agent-composer-footer-left">
        <button type="button" class="agent-compose-tool" aria-label="添加附件" :disabled="busy || picking" @click="pickAttachments">
          <IconPlus :size="18" :stroke="2" aria-hidden="true" />
        </button>
        <label class="agent-pill-select" title="只调整审批松紧，不限制脚本/探查能力；编排由模型脚本优先自主判断">
          <span class="agent-pill-select-label">审批</span>
          <select
            :value="mode"
            class="agent-select agent-mode"
            aria-label="审批偏好"
            :disabled="busy"
            @change="$emit('update:mode', $event.target.value)"
          >
            <option value="auto">自动</option>
            <option value="ask">需确认</option>
            <option value="manual">手动</option>
          </select>
        </label>
      </div>
      <div class="agent-composer-footer-right">
        <label class="agent-pill-select agent-model-pill">
          <select
            :value="modelValue"
            class="agent-select agent-model-combined"
            aria-label="模型"
            :disabled="busy"
            @change="selectCombinedModel"
          >
            <option v-for="option in modelOptions" :key="option.value" :value="option.value">
              {{ option.label }}
            </option>
          </select>
        </label>
        <button
          type="submit"
          class="agent-send"
          :disabled="busy || (!draft.trim() && !attachments.length)"
          aria-label="发送"
          title="回车发送 · Shift+回车换行"
        >
          <IconArrowUp :size="18" :stroke="2.2" aria-hidden="true" />
        </button>
      </div>
    </footer>
  </form>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { IconArrowUp, IconPlus } from '@tabler/icons-vue'
import AgentAttachmentTray from './AgentAttachmentTray.vue'
import {
  attachmentIdsFromSelection,
  clearAgentAttachmentSelection,
  cleanupStagedAgentAttachment,
  cleanupStagedAgentAttachmentSelection,
  mergeAgentAttachmentSelection,
  revokeAttachmentPreviewUrls,
} from '../utils/agentAttachments.js'
import {
  buildCombinedModelOptions,
  parseCombinedModelValue,
  selectedCombinedModelValue,
} from '../utils/agentComposerModels.js'

const props = defineProps({
  draft: { type: String, default: '' },
  busy: { type: Boolean, default: false },
  mode: { type: String, default: 'auto' },
  sessionId: { type: String, default: '' },
  providerLabel: { type: String, default: '1XM' },
  providerId: { type: String, default: '1xm' },
  modelId: { type: String, default: 'gpt-5.6-terra' },
  providers: { type: Array, default: () => [] },
  ensureSession: { type: Function, default: null },
})
const emit = defineEmits(['update:draft', 'update:mode', 'select-provider-model', 'submit', 'attachments-change'])

const attachments = ref([])
const attachmentErrors = ref([])
const picking = ref(false)
const submittedAttachmentIds = ref(new Set())
const textareaRef = ref(null)

const modelValue = computed(() => selectedCombinedModelValue(props.providerId, props.modelId))
const fallbackProviderModelLabel = computed(() => `${props.providerLabel} · ${props.modelId}`)
const modelOptions = computed(() => buildCombinedModelOptions(
  props.providers,
  props.providerId,
  props.modelId,
  props.providerLabel,
  fallbackProviderModelLabel.value,
))
const canSubmit = computed(() => !props.busy && Boolean(props.draft.trim() || attachments.value.length))

watch(attachments, () => {
  emit('attachments-change', attachmentIdsFromSelection(attachments.value))
}, { deep: true, immediate: true })

watch(() => props.draft, async () => {
  await nextTick()
  autoResizeTextarea()
})

function autoResizeTextarea() {
  const el = textareaRef.value
  if (!el) return
  el.style.height = 'auto'
  const next = Math.min(Math.max(el.scrollHeight, 40), 200)
  el.style.height = `${next}px`
}

function onDraftInput(event) {
  emit('update:draft', event.target.value)
  autoResizeTextarea()
}

function onDraftKeydown(event) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing || event.altKey || event.ctrlKey || event.metaKey) {
    return
  }
  event.preventDefault()
  if (!canSubmit.value) return
  submitComposer()
}

async function pickAttachments() {
  if (props.busy || picking.value) return
  picking.value = true
  attachmentErrors.value = []
  try {
    const sessionId = typeof props.ensureSession === 'function' ? await props.ensureSession() : props.sessionId
    const payload = await window.cs?.agent?.selectAttachments?.(sessionId)
    const result = mergeAgentAttachmentSelection(attachments.value, payload || { attachments: [] })
    attachments.value = result.items
    attachmentErrors.value = result.errors
  } catch (error) {
    attachmentErrors.value = [error?.message || '选择附件失败，请重试']
  } finally {
    picking.value = false
  }
}

function retryAttachment() {
  pickAttachments()
}

async function removeAttachment(id) {
  const target = attachments.value.find(item => item.id === id)
  attachments.value = attachments.value.filter(item => item.id !== id)
  if (!target) return
  if (submittedAttachmentIds.value.has(target.attachmentId)) {
    revokeAttachmentPreviewUrls([target])
    return
  }
  const cleanup = await cleanupStagedAgentAttachment(props.sessionId, target)
  if (cleanup.error) attachmentErrors.value = [cleanup.error]
}

async function clearAttachments() {
  const submitted = submittedAttachmentIds.value
  const staged = attachments.value.filter(item => !submitted.has(item.attachmentId))
  const submittedItems = attachments.value.filter(item => submitted.has(item.attachmentId))
  revokeAttachmentPreviewUrls(submittedItems)
  const next = staged.length
    ? await cleanupStagedAgentAttachmentSelection(props.sessionId, staged)
    : clearAgentAttachmentSelection([])
  attachments.value = next.items
  attachmentErrors.value = next.errors
  submittedAttachmentIds.value = new Set()
}

function submitComposer() {
  if (!canSubmit.value) return
  const attachmentIds = attachmentIdsFromSelection(attachments.value)
  submittedAttachmentIds.value = new Set(attachmentIds)
  emit('submit', {
    content: props.draft,
    attachmentIds,
  })
}

function markSubmitFailed() {
  submittedAttachmentIds.value = new Set()
}

function selectCombinedModel(event) {
  const { providerId, modelId } = parseCombinedModelValue(event.target.value)
  emit('select-provider-model', { providerId, modelId })
}

onBeforeUnmount(() => {
  const submitted = submittedAttachmentIds.value
  const staged = attachments.value.filter(item => !submitted.has(item.attachmentId))
  const submittedItems = attachments.value.filter(item => submitted.has(item.attachmentId))
  revokeAttachmentPreviewUrls(submittedItems)
  cleanupStagedAgentAttachmentSelection(props.sessionId, staged)
})

defineExpose({ clearAttachments, pickAttachments, markSubmitFailed })
</script>

<style scoped>
.agent-composer {
  width: 100%;
  display: grid;
  border: 1px solid var(--border);
  border-radius: 16px;
  background: var(--bg2);
  box-shadow: 0 16px 40px rgba(0, 0, 0, 0.28);
  overflow: hidden;
}

.agent-composer-input-row {
  min-height: 52px;
  padding: 14px 16px 4px;
}

.agent-composer textarea {
  width: 100%;
  min-height: 40px;
  max-height: 200px;
  resize: none;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  line-height: 1.55;
  font: inherit;
  font-size: 14px;
  overflow-y: auto;
}

.agent-composer textarea::placeholder {
  color: var(--text3);
}

.agent-composer-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 12px 12px;
}

.agent-composer-footer-left,
.agent-composer-footer-right {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.agent-composer-footer-right {
  justify-content: flex-end;
  flex: 1 1 auto;
}

.agent-pill-select {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  height: 32px;
  padding: 0 4px 0 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--bg);
}

.agent-pill-select-label {
  color: var(--text3);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.agent-model-pill {
  max-width: min(260px, 44vw);
  padding-left: 12px;
}

.agent-select {
  height: 28px;
  border: 0;
  outline: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--text2);
  padding: 0 22px 0 0;
  font-size: 12px;
  font-weight: 600;
  min-width: 0;
  max-width: 100%;
  appearance: none;
  background-image:
    linear-gradient(45deg, transparent 50%, var(--text3) 50%),
    linear-gradient(135deg, var(--text3) 50%, transparent 50%);
  background-position:
    calc(100% - 10px) 12px,
    calc(100% - 5px) 12px;
  background-size: 5px 5px, 5px 5px;
  background-repeat: no-repeat;
  cursor: pointer;
}

.agent-mode {
  width: 72px;
}

.agent-model-combined {
  width: 100%;
  min-width: 120px;
  color: var(--text);
  text-overflow: ellipsis;
}

.agent-compose-tool,
.agent-send {
  width: 32px;
  height: 32px;
  flex: 0 0 auto;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 999px;
  background: var(--bg3);
  color: var(--text2);
  cursor: pointer;
}

.agent-compose-tool:hover:not(:disabled),
.agent-send:hover:not(:disabled) {
  filter: brightness(1.08);
}

.agent-compose-tool:disabled,
.agent-send:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.agent-send:not(:disabled) {
  background: var(--orange);
  color: white;
}

@container agent-workspace (max-width: 620px) {
  .agent-composer-footer {
    flex-wrap: nowrap;
    gap: 8px;
    padding: 8px 10px 10px;
  }

  .agent-composer-footer-left {
    flex: 0 0 auto;
    gap: 6px;
  }

  .agent-composer-footer-right {
    flex: 1 1 auto;
    gap: 6px;
    justify-content: flex-end;
  }

  .agent-mode {
    width: 64px;
  }

  .agent-model-pill {
    flex: 0 1 auto;
    max-width: min(220px, 40vw);
    min-width: 150px;
    padding-left: 10px;
  }
}

@container agent-workspace (max-width: 360px) {
  .agent-composer-footer {
    flex-wrap: wrap;
  }

  .agent-composer-footer-left,
  .agent-composer-footer-right {
    width: 100%;
  }

  .agent-composer-footer-right {
    justify-content: space-between;
  }

  .agent-model-pill {
    flex: 1 1 auto;
    max-width: none;
  }
}
</style>
