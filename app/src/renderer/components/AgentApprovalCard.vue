<template>
  <article class="agent-approval-card" aria-label="需要确认后继续">
    <p class="agent-approval-kicker">需要确认后继续</p>
    <h3>{{ approval.title || '需要确认的操作' }}</h3>
    <dl>
      <div>
        <dt>范围</dt>
        <dd>{{ approval.scope || '范围未提供' }}</dd>
      </div>
      <div>
        <dt>影响</dt>
        <dd>{{ approval.description || approval.summary || '影响未提供' }}</dd>
      </div>
      <div v-if="approval.adapter_label || approval.adapter_id">
        <dt>脚本</dt>
        <dd>{{ approval.adapter_label || approval.adapter_id }} / {{ approval.task_label || approval.task_id || '—' }}</dd>
      </div>
    </dl>
    <div v-if="paramEntries.length" class="agent-approval-params" aria-label="待确认参数">
      <p class="agent-approval-params-title">参数与配置（请确认）</p>
      <dl>
        <div v-for="item in paramEntries" :key="item.key">
          <dt>{{ item.key }}</dt>
          <dd>{{ item.value }}</dd>
        </div>
      </dl>
    </div>
    <div v-if="showsAdapterReview" class="agent-approval-adapter-review">
      <dl>
        <div v-if="approval.adapter_id">
          <dt>适配器</dt>
          <dd>{{ approval.adapter_id }}</dd>
        </div>
        <div v-if="approval.version">
          <dt>版本</dt>
          <dd>{{ approval.version }}</dd>
        </div>
        <div v-if="adapterFiles.length || adapterFileOverflowCount">
          <dt>文件</dt>
          <dd>
            <ul>
              <li v-for="file in adapterFiles" :key="file">{{ file }}</li>
            </ul>
            <span v-if="adapterFileOverflowCount" class="agent-approval-adapter-overflow">+{{ adapterFileOverflowCount }} 个文件</span>
          </dd>
        </div>
        <div v-if="approval.content_hash">
          <dt>内容哈希</dt>
          <dd class="agent-approval-hash">{{ approval.content_hash }}</dd>
        </div>
      </dl>
    </div>
    <div v-if="evidence" class="agent-approval-evidence">
      <img v-if="evidenceImageUrl" :src="evidenceImageUrl" alt="审批截图" loading="lazy">
      <div v-else class="agent-approval-evidence-placeholder">
        {{ evidenceUnavailable ? '证据截图不可用，请拒绝后重试' : '截图证据已记录' }}
      </div>
      <dl>
        <div v-if="evidence.url">
          <dt>页面</dt>
          <dd>{{ evidence.url }}</dd>
        </div>
        <div v-if="evidence.captured_at">
          <dt>时间</dt>
          <dd>{{ evidence.captured_at }}</dd>
        </div>
      </dl>
    </div>
    <div class="agent-approval-actions">
      <button type="button" class="agent-primary" :disabled="approvalAllowActionDisabled" @click="decideApproval('allow_once')">允许一次</button>
      <button type="button" class="agent-secondary" :disabled="approvalAllowActionDisabled || !approvalAllowsSession" @click="decideApproval('allow_session')">本会话允许当前目标同类操作</button>
      <button type="button" class="agent-danger" :disabled="decisionPending" @click="decideApproval('reject')">拒绝</button>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { createApprovalDecisionState } from '../utils/approvalDecisionState.js'

const props = defineProps({
  approval: { type: Object, required: true },
})
const emit = defineEmits(['decide'])

const evidenceImageUrl = ref('')
const decisionPending = ref(false)
let evidenceLoadToken = 0
const approvalDecisionState = createApprovalDecisionState({
  onPendingChange: pending => {
    decisionPending.value = pending
  },
})

const evidence = computed(() => {
  const candidate = props.approval?.evidence || props.approval?.approval_evidence || null
  return candidate && typeof candidate === 'object' ? candidate : null
})

const evidenceHasBytes = computed(() => evidenceBytesToBlobPart(evidence.value?.bytes).byteLength > 0)
const evidenceUnavailable = computed(() => Boolean(props.approval?.evidence_unavailable || evidence.value?.evidence_unavailable))
const approvalRequiresEvidence = computed(() => props.approval?.canonical_tool !== 'author.install_adapter')
const approvalAllowsSession = computed(() => props.approval?.canonical_tool !== 'author.install_adapter')
const approvalAllowDisabled = computed(() => approvalRequiresEvidence.value && (evidenceUnavailable.value || !evidenceHasBytes.value))
const approvalAllowActionDisabled = computed(() => decisionPending.value || approvalAllowDisabled.value)
const showsAdapterReview = computed(() => props.approval?.canonical_tool === 'author.install_adapter')
const safeAdapterFiles = computed(() => (
  Array.isArray(props.approval?.files)
    ? props.approval.files
      .filter(item => typeof item === 'string')
      .map(item => item.trim())
      .filter(isSafeRelativeAdapterFile)
    : []
))
const adapterFiles = computed(() => safeAdapterFiles.value.slice(0, 20))
const adapterFileOverflowCount = computed(() => Math.max(0, safeAdapterFiles.value.length - 20))
const paramEntries = computed(() => {
  const params = props.approval?.params
  if (!params || typeof params !== 'object' || Array.isArray(params)) return []
  return Object.entries(params)
    .slice(0, 30)
    .map(([key, value]) => ({
      key: String(key),
      value: value === null || value === undefined ? '—' : String(value),
    }))
})

function isSafeRelativeAdapterFile(value) {
  if (typeof value !== 'string') return false
  const candidate = value.trim()
  if (!candidate) return false
  if (/[\u0000-\u001f\u007f]/.test(candidate)) return false
  if (candidate.startsWith('/') || candidate.startsWith('~') || candidate.startsWith('\\')) return false
  if (candidate.includes('\\')) return false
  if (/^[A-Za-z]:/.test(candidate)) return false
  if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(candidate)) return false
  if (/^[A-Za-z0-9.-]+\.[A-Za-z]{2,}\//.test(candidate)) return false
  return candidate.split('/').every(segment => segment && segment !== '.' && segment !== '..')
}

function revokeEvidenceImageUrl() {
  if (!evidenceImageUrl.value) return
  URL.revokeObjectURL(evidenceImageUrl.value)
  evidenceImageUrl.value = ''
}

function evidenceBytesToBlobPart(bytes) {
  if (bytes instanceof Uint8Array) return bytes
  if (Array.isArray(bytes)) return new Uint8Array(bytes)
  if (bytes?.data && Array.isArray(bytes.data)) return new Uint8Array(bytes.data)
  return new Uint8Array()
}

function setEvidenceImageFromPayload(payload) {
  const bytes = evidenceBytesToBlobPart(payload?.bytes)
  if (!bytes.byteLength) return
  const blob = new Blob([bytes], { type: String(payload?.mime || 'image/png') })
  evidenceImageUrl.value = URL.createObjectURL(blob)
}

async function decideApproval(decision) {
  approvalDecisionState.run(decision, nextDecision => emit('decide', nextDecision), {
    approvalId: props.approval?.approval_id,
  })
}

watch(
  () => evidence.value,
  async (currentEvidence) => {
    const token = ++evidenceLoadToken
    revokeEvidenceImageUrl()
    if (currentEvidence?.bytes) {
      setEvidenceImageFromPayload(currentEvidence)
      return
    }
  },
  { immediate: true },
)

watch(
  () => props.approval?.approval_id,
  () => {
    approvalDecisionState.resetForApprovalChange()
  },
)

onBeforeUnmount(() => {
  evidenceLoadToken += 1
  approvalDecisionState.dispose()
  revokeEvidenceImageUrl()
})
</script>

<style scoped>
.agent-approval-card {
  width: 100%;
  max-width: 100%;
  min-width: 0;
  box-sizing: border-box;
  border: 1px solid var(--border);
  border-left: 3px solid var(--orange);
  border-radius: 14px;
  background: linear-gradient(180deg, rgba(255, 107, 43, 0.06), transparent 48%), var(--bg2);
  padding: 16px 16px 14px;
  box-shadow: 0 18px 38px rgba(0, 0, 0, 0.22);
}

.agent-approval-kicker {
  margin: 0 0 8px;
  color: var(--orange);
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.02em;
}

.agent-approval-card h3 {
  margin: 0 0 12px;
  font-size: 15px;
  line-height: 1.4;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.agent-approval-card dl {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
  min-width: 0;
}

.agent-approval-card dl > div {
  display: grid;
  grid-template-columns: 56px minmax(0, 1fr);
  gap: 10px;
  min-width: 0;
}

.agent-approval-card dt {
  color: var(--text3);
  font-size: 12px;
}

.agent-approval-card dd {
  margin: 0;
  color: var(--text2);
  font-size: 12px;
  line-height: 1.5;
  min-width: 0;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.agent-approval-evidence {
  display: grid;
  grid-template-columns: minmax(96px, 180px) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
  margin: 0 0 14px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  min-width: 0;
}

@media (max-width: 520px) {
  .agent-approval-evidence {
    grid-template-columns: minmax(0, 1fr);
  }
}

.agent-approval-adapter-review,
.agent-approval-params {
  margin: 0 0 14px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.03);
}

.agent-approval-params-title {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--text3);
}

.agent-approval-params dl {
  margin: 0;
}

.agent-approval-adapter-review dl {
  margin: 0;
}

.agent-approval-adapter-review ul {
  display: grid;
  gap: 3px;
  margin: 0;
  padding-left: 16px;
}

.agent-approval-adapter-review li,
.agent-approval-adapter-overflow,
.agent-approval-hash {
  overflow-wrap: anywhere;
}

.agent-approval-adapter-overflow {
  display: inline-block;
  margin-top: 4px;
  color: var(--text3);
}

.agent-approval-evidence img,
.agent-approval-evidence-placeholder {
  width: 100%;
  aspect-ratio: 16 / 10;
  border-radius: 6px;
  object-fit: cover;
  background: var(--bg);
}

.agent-approval-evidence-placeholder {
  display: grid;
  place-items: center;
  color: var(--text3);
  font-size: 12px;
}

.agent-approval-evidence dl {
  margin: 0;
}

.agent-approval-evidence dd {
  overflow-wrap: anywhere;
}

.agent-approval-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding-top: 2px;
}

.agent-primary,
.agent-secondary,
.agent-danger {
  min-height: 34px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 800;
  cursor: pointer;
}

.agent-primary {
  border: 0;
  padding: 0 16px;
  background: var(--orange);
  color: white;
}

.agent-secondary,
.agent-danger {
  border: 1px solid var(--border);
  padding: 0 14px;
  background: var(--bg);
}

.agent-secondary {
  color: var(--text2);
}

.agent-primary:disabled,
.agent-secondary:disabled,
.agent-danger:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.agent-danger {
  color: #f87171;
  margin-left: auto;
}
</style>
