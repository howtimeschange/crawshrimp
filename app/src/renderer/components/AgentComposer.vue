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
        :value="draft"
        rows="1"
        placeholder="继续描述任务，或补充限制条件..."
        :disabled="busy"
        @input="$emit('update:draft', $event.target.value)"
      ></textarea>
    </div>
    <footer class="agent-composer-footer">
      <button type="button" class="agent-compose-tool" aria-label="添加附件" :disabled="busy || picking" @click="pickAttachments">
        <IconPlus :size="18" :stroke="2" aria-hidden="true" />
      </button>
      <select :value="mode" class="agent-select agent-mode" aria-label="运行模式" :disabled="busy" @change="$emit('update:mode', $event.target.value)">
        <option value="auto">auto</option>
        <option value="ask">ask</option>
        <option value="manual">manual</option>
      </select>
      <select :value="modelValue" class="agent-select agent-model-combined" aria-label="模型" :disabled="busy" @change="selectCombinedModel">
        <option v-for="option in modelOptions" :key="option.value" :value="option.value">
          {{ option.label }}
        </option>
      </select>
      <button type="submit" class="agent-send" :disabled="busy || (!draft.trim() && !attachments.length)" aria-label="发送">
        <IconArrowUp :size="18" :stroke="2.2" aria-hidden="true" />
      </button>
    </footer>
  </form>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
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

const modelValue = computed(() => selectedCombinedModelValue(props.providerId, props.modelId))
const fallbackProviderModelLabel = computed(() => `${props.providerLabel} · ${props.modelId}`)
const modelOptions = computed(() => buildCombinedModelOptions(
  props.providers,
  props.providerId,
  props.modelId,
  props.providerLabel,
  fallbackProviderModelLabel.value,
))

watch(attachments, () => {
  emit('attachments-change', attachmentIdsFromSelection(attachments.value))
}, { deep: true, immediate: true })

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
  border-radius: 10px;
  background: var(--bg2);
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.22);
}

.agent-composer-input-row {
  min-height: 52px;
  padding: 10px 12px 0;
}

.agent-composer textarea {
  width: 100%;
  min-height: 38px;
  max-height: 112px;
  resize: vertical;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  line-height: 1.45;
}

.agent-composer textarea::placeholder {
  color: var(--text3);
}

.agent-composer-footer {
  display: grid;
  grid-template-columns: 32px auto minmax(160px, auto) 32px;
  align-items: center;
  gap: 8px;
  padding: 0 10px 10px;
}

.agent-select {
  height: 30px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg);
  color: var(--text2);
  padding: 0 9px;
  font-size: 12px;
  min-width: 0;
}

.agent-model-combined {
  justify-self: start;
  max-width: 250px;
}

.agent-compose-tool,
.agent-send {
  width: 30px;
  height: 30px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 8px;
  background: var(--bg3);
  color: var(--text2);
}

.agent-compose-tool:disabled,
.agent-send:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.agent-send:not(:disabled) {
  background: var(--orange);
  color: white;
}

@container agent-workspace (max-width: 620px) {
  .agent-composer-footer {
    grid-template-columns: 32px 72px minmax(0, 1fr) 32px;
  }

  .agent-model-combined {
    width: 100%;
    max-width: none;
  }
}
</style>
