<template>
  <article class="agent-approval-card" aria-label="需要确认后继续">
    <p class="agent-approval-kicker">需要确认后继续</p>
    <h3>{{ approval.title || '运行 Temu 商品数据导出' }}</h3>
    <dl>
      <div>
        <dt>范围</dt>
        <dd>{{ approval.scope || '近 7 天；当前登录账号；预计生成 1 个 Excel 文件' }}</dd>
      </div>
      <div>
        <dt>影响</dt>
        <dd>{{ approval.description || approval.summary || '读取业务数据，并写入本地数据目录' }}</dd>
      </div>
    </dl>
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
  border: 1px solid var(--border);
  border-left: 3px solid var(--orange);
  border-radius: 8px;
  background: var(--bg2);
  padding: 14px 16px 16px;
  box-shadow: 0 18px 38px rgba(0, 0, 0, 0.22);
}

.agent-approval-kicker {
  margin: 0 0 8px;
  color: var(--orange);
  font-size: 12px;
  font-weight: 800;
}

.agent-approval-card h3 {
  margin: 0 0 12px;
  font-size: 15px;
}

.agent-approval-card dl {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
}

.agent-approval-card dl > div {
  display: grid;
  grid-template-columns: 56px minmax(0, 1fr);
  gap: 10px;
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
}

.agent-approval-evidence {
  display: grid;
  grid-template-columns: minmax(120px, 180px) minmax(0, 1fr);
  gap: 12px;
  align-items: start;
  margin: 0 0 14px;
  padding: 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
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
}

.agent-primary,
.agent-secondary,
.agent-danger {
  min-height: 32px;
  border-radius: 8px;
  font-size: 12px;
  font-weight: 800;
}

.agent-primary {
  border: 0;
  padding: 0 15px;
  background: var(--orange);
  color: white;
}

.agent-secondary,
.agent-danger {
  border: 1px solid var(--border);
  padding: 0 12px;
  background: transparent;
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
}
</style>
