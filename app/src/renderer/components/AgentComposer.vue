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
  mergeAgentAttachmentSelection,
  revokeAttachmentPreviewUrls,
} from '../utils/agentAttachments.js'

const props = defineProps({
  draft: { type: String, default: '' },
  busy: { type: Boolean, default: false },
  mode: { type: String, default: 'auto' },
  sessionId: { type: String, default: '' },
  providerLabel: { type: String, default: '1XM' },
  modelId: { type: String, default: 'gpt-5.6-terra' },
  providers: { type: Array, default: () => [] },
  ensureSession: { type: Function, default: null },
})
const emit = defineEmits(['update:draft', 'update:mode', 'select-provider-model', 'submit', 'attachments-change'])

const attachments = ref([])
const attachmentErrors = ref([])
const picking = ref(false)

const modelValue = computed(() => `${selectedProviderId.value}::${props.modelId}`)
const selectedProviderId = computed(() => {
  const matched = props.providers.find(provider => (provider.models || []).some(model => model.id === props.modelId))
  return matched?.id || props.providers[0]?.id || '1xm'
})
const modelOptions = computed(() => {
  const options = []
  for (const provider of props.providers) {
    const label = provider.display_name || provider.id
    for (const model of provider.models || []) {
      options.push({ value: `${provider.id}::${model.id}`, label: `${label} · ${model.id}` })
    }
  }
  return options.length ? options : [{ value: modelValue.value, label: `${props.providerLabel} · ${props.modelId}` }]
})

watch(attachments, () => {
  emit('attachments-change', attachments.value.map(item => item.attachmentId).filter(Boolean))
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

function removeAttachment(id) {
  const target = attachments.value.find(item => item.id === id)
  if (target) revokeAttachmentPreviewUrls([target])
  attachments.value = attachments.value.filter(item => item.id !== id)
}

function clearAttachments() {
  revokeAttachmentPreviewUrls(attachments.value)
  attachments.value = []
  attachmentErrors.value = []
}

function submitComposer() {
  emit('submit', {
    content: props.draft,
    attachmentIds: attachments.value.map(item => item.attachmentId).filter(Boolean),
  })
}

function selectCombinedModel(event) {
  const [providerId, modelId] = String(event.target.value || '').split('::')
  emit('select-provider-model', { providerId, modelId })
}

onBeforeUnmount(() => {
  revokeAttachmentPreviewUrls(attachments.value)
})

defineExpose({ clearAttachments, pickAttachments })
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
