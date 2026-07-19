<template>
  <article class="agent-approval-card" :class="{ expired }" :aria-label="approvalAriaLabel">
    <p class="agent-approval-kicker">{{ approvalKicker }}</p>
    <h3>{{ approval.title || '需要确认的操作' }}</h3>
    <p v-if="expired" class="agent-approval-expired-note">{{ resolvedApprovalNote }}</p>
    <ol class="agent-approval-steps" aria-label="执行步骤">
      <li class="done"><span>1</span>查找脚本</li>
      <li :class="{ active: inputState === 'awaiting_input', done: inputState === 'awaiting_approval' }"><span>2</span>检查参数</li>
      <li :class="{ active: inputState === 'awaiting_approval' }"><span>3</span>等待执行确认</li>
    </ol>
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
    <form v-if="!expired && hasEditableParams && editing" class="agent-approval-params agent-approval-form" aria-label="待确认参数" @submit.prevent="submitParams">
      <p class="agent-approval-params-title">参数与配置（可修改）</p>
      <label v-for="field in visibleFields" :key="field.id" class="agent-approval-field">
        <span>{{ field.label || field.id }}<b v-if="field.required">*</b></span>
        <small v-if="field.hint">{{ field.hint }}</small>
        <textarea
          v-if="field.type === 'textarea'"
          :rows="field.rows || 3"
          :value="form.values[field.id]"
          :placeholder="field.placeholder || ''"
          @input="setField(field.id, $event.target.value)"
        />
        <input
          v-else-if="field.type === 'number'"
          type="number"
          :value="form.values[field.id]"
          :min="field.min"
          :placeholder="field.placeholder || ''"
          @input="setField(field.id, $event.target.value)"
        >
        <select v-else-if="field.type === 'select'" :value="form.values[field.id]" @change="setField(field.id, $event.target.value)">
          <option value="">请选择</option>
          <option v-for="option in field.options || []" :key="option.value ?? option" :value="option.value ?? option">{{ option.label || option.value || option }}</option>
        </select>
        <div v-else-if="field.type === 'radio'" class="agent-approval-options">
          <label v-for="option in field.options || []" :key="option.value ?? option">
            <input type="radio" :name="field.id" :value="option.value ?? option" :checked="form.values[field.id] === (option.value ?? option)" @change="setField(field.id, option.value ?? option)">
            {{ option.label || option.value || option }}
          </label>
        </div>
        <div v-else-if="field.type === 'checkbox'" class="agent-approval-options">
          <label v-for="option in field.options || []" :key="option.value ?? option">
            <input type="checkbox" :checked="checkboxChecked(field.id, option.value ?? option)" @change="toggleCheckbox(field.id, option.value ?? option, $event.target.checked)">
            {{ option.label || option.value || option }}
          </label>
        </div>
        <div v-else-if="field.type === 'date_range'" class="agent-approval-date-range">
          <input type="date" :value="form.values[field.id]?.start || ''" @input="setDateRange(field.id, 'start', $event.target.value)">
          <span>至</span>
          <input type="date" :value="form.values[field.id]?.end || ''" @input="setDateRange(field.id, 'end', $event.target.value)">
        </div>
        <div v-else-if="isFileField(field)" class="agent-approval-file-field">
          <select :value="form.values[field.id]" @change="selectAttachment(field.id, $event.target.value)">
            <option value="">请选择已添加的数据表</option>
            <option v-for="attachment in form.attachments" :key="attachment.attachment_id" :value="attachment.attachment_id">{{ attachment.sanitized_name }}</option>
          </select>
          <button type="button" class="agent-add-table" @click="emit('pick-attachment')">添加数据表</button>
        </div>
        <input v-else type="text" :value="form.values[field.id]" :placeholder="field.placeholder || ''" @input="setField(field.id, $event.target.value)">
      </label>
      <p v-if="missingRequired.length" class="agent-approval-form-note">还需要填写：{{ missingRequired.join('、') }}</p>
    </form>
    <div v-else-if="paramEntries.length" class="agent-approval-params" aria-label="待确认参数">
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
    <div v-if="!expired" class="agent-approval-actions">
      <button v-if="hasEditableParams && editing" type="button" class="agent-primary" :disabled="decisionPending || form.submitDisabled" @click="submitParams">确认参数并继续</button>
      <button v-else-if="inputState !== 'awaiting_input'" type="button" class="agent-primary" :disabled="approvalAllowActionDisabled" @click="decideApproval('allow_once')">确认并执行</button>
      <button v-if="hasEditableParams && !editing" type="button" class="agent-secondary" :disabled="decisionPending" @click="editing = true">返回修改</button>
      <button v-if="inputState !== 'awaiting_input' && !editing" type="button" class="agent-secondary" :disabled="approvalAllowActionDisabled || !approvalAllowsSession" @click="decideApproval('allow_session')">本会话允许当前目标同类操作</button>
      <button type="button" class="agent-danger" :disabled="decisionPending" @click="decideApproval('reject')">拒绝</button>
    </div>
  </article>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { createApprovalDecisionState } from '../utils/approvalDecisionState.js'
import { createApprovalParamForm, isApprovalParamVisible } from '../utils/approvalParamForm.js'

const props = defineProps({
  approval: { type: Object, required: true },
  expired: { type: Boolean, default: false },
  runStatus: { type: String, default: 'idle' },
})
const emit = defineEmits(['decide', 'update-params', 'pick-attachment'])

const evidenceImageUrl = ref('')
const decisionPending = ref(false)
const editing = ref(false)
const form = ref(createApprovalParamForm())
const formVersion = ref(0)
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
const inputState = computed(() => String(props.approval?.input_state || 'awaiting_approval'))
const activeRunStatuses = new Set(['queued', 'running', 'awaiting_input', 'awaiting_approval'])
const terminalRunStatuses = new Set(['completed', 'complete', 'succeeded', 'success', 'failed', 'failure', 'error', 'cancelled', 'canceled', 'aborted', 'interrupted', 'rejected', 'expired'])
const normalizedRunStatus = computed(() => String(props.runStatus || 'idle').trim().toLowerCase())
const approvalKicker = computed(() => {
  if (!props.expired) return '需要确认后继续'
  if (activeRunStatuses.has(normalizedRunStatus.value)) return '已确认，正在执行'
  if (terminalRunStatuses.has(normalizedRunStatus.value)) return '确认记录'
  return '确认已处理'
})
const resolvedApprovalNote = computed(() => {
  if (activeRunStatuses.has(normalizedRunStatus.value)) return '操作已经确认，任务正在继续执行。'
  if (terminalRunStatuses.has(normalizedRunStatus.value)) return '这项确认已经处理，本次任务已结束。'
  return '这项确认已经处理，无需重复操作。'
})
const approvalAriaLabel = computed(() => props.expired ? approvalKicker.value : '需要确认后继续')
const hasEditableParams = computed(() => {
  void formVersion.value
  return form.value.fields.length > 0
})
const visibleFields = computed(() => {
  void formVersion.value
  return form.value.fields.filter(field => isApprovalParamVisible(field, form.value.values))
})
const missingRequired = computed(() => {
  void formVersion.value
  return visibleFields.value
    .filter(field => field.required && isMissingField(field, form.value.values[field.id]))
    .map(field => field.label || field.id)
})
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

function isFileField(field) {
  return ['file', 'file_excel', 'file_csv'].includes(String(field?.type || ''))
}

function isMissingField(field, value) {
  if (isFileField(field)) return !/^att_[A-Za-z0-9_-]{20,}$/.test(String(value || ''))
  if (field.type === 'checkbox') return !Array.isArray(value) || !value.length
  if (field.type === 'date_range') return !value?.start || !value?.end
  return value === null || value === undefined || String(value).trim() === ''
}

function setField(id, value) {
  form.value.setValue(id, value)
  formVersion.value += 1
}

function checkboxChecked(id, value) {
  return Array.isArray(form.value.values[id]) && form.value.values[id].includes(value)
}

function toggleCheckbox(id, value, checked) {
  const existing = Array.isArray(form.value.values[id]) ? form.value.values[id] : []
  setField(id, checked ? [...new Set([...existing, value])] : existing.filter(item => item !== value))
}

function setDateRange(id, key, value) {
  const current = form.value.values[id] && typeof form.value.values[id] === 'object' ? form.value.values[id] : {}
  setField(id, { ...current, [key]: value })
}

function selectAttachment(id, attachmentId) {
  form.value.selectAttachment(id, attachmentId)
  formVersion.value += 1
}

function submitParams() {
  if (decisionPending.value || form.value.submitDisabled) return
  emit('update-params', form.value.publicParams())
}

function resetEditableForm() {
  form.value = createApprovalParamForm({
    schema: props.approval?.params_schema,
    params: props.approval?.params,
    attachments: props.approval?.attachments,
  })
  formVersion.value += 1
  editing.value = inputState.value === 'awaiting_input'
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
  () => [props.approval?.approval_id, props.approval?.input_state, props.approval?.params_schema, props.approval?.params, props.approval?.attachments],
  () => {
    approvalDecisionState.resetForApprovalChange()
    resetEditableForm()
  },
  { immediate: true, deep: true },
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

.agent-approval-steps {
  display: flex;
  gap: 8px;
  margin: 0 0 14px;
  padding: 0;
  list-style: none;
  color: var(--text3);
  font-size: 11px;
}

.agent-approval-steps li {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.agent-approval-steps span {
  display: grid;
  width: 18px;
  height: 18px;
  place-items: center;
  border: 1px solid var(--border);
  border-radius: 50%;
  font-size: 10px;
}

.agent-approval-steps .done {
  color: var(--text2);
}

.agent-approval-steps .done span {
  border-color: rgba(255, 107, 43, 0.5);
  background: rgba(255, 107, 43, 0.14);
  color: var(--orange);
}

.agent-approval-steps .active {
  color: var(--orange);
}

.agent-approval-steps .active span {
  border-color: var(--orange);
  background: var(--orange);
  color: #fff;
}

.agent-approval-card dl {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
  min-width: 0;
}

.agent-approval-card dl > div {
  display: grid;
  grid-template-columns: 128px minmax(0, 1fr);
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
  .agent-approval-card dl > div {
    grid-template-columns: minmax(0, 1fr);
    gap: 3px;
  }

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

.agent-approval-expired-note {
  margin: -2px 0 14px;
  padding: 9px 10px;
  border: 1px solid rgba(248, 113, 113, 0.34);
  border-radius: 8px;
  background: rgba(248, 113, 113, 0.08);
  color: #fecaca;
  font-size: 12px;
  line-height: 1.5;
}

.agent-approval-params dl {
  margin: 0;
}

.agent-approval-form {
  display: grid;
  gap: 10px;
}

.agent-approval-field {
  display: grid;
  gap: 6px;
  color: var(--text2);
  font-size: 12px;
}

.agent-approval-field > span {
  font-weight: 700;
}

.agent-approval-field b {
  margin-left: 3px;
  color: var(--orange);
}

.agent-approval-field small,
.agent-approval-form-note {
  margin: 0;
  color: var(--text3);
  font-size: 11px;
  line-height: 1.45;
}

.agent-approval-field input,
.agent-approval-field textarea,
.agent-approval-field select {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
  border: 1px solid var(--border);
  border-radius: 7px;
  outline: none;
  background: var(--bg);
  color: var(--text);
  font: inherit;
  padding: 8px 9px;
}

.agent-approval-field textarea {
  resize: vertical;
}

.agent-approval-field input:focus,
.agent-approval-field textarea:focus,
.agent-approval-field select:focus {
  border-color: color-mix(in srgb, var(--orange) 65%, var(--border));
  box-shadow: 0 0 0 2px rgba(255, 107, 43, 0.1);
}

.agent-approval-options {
  display: flex;
  flex-wrap: wrap;
  gap: 7px 12px;
}

.agent-approval-options label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.agent-approval-options input {
  width: auto;
  padding: 0;
}

.agent-approval-date-range,
.agent-approval-file-field {
  display: flex;
  align-items: center;
  gap: 7px;
}

.agent-approval-date-range input,
.agent-approval-file-field select {
  flex: 1;
}

.agent-add-table {
  flex: none;
  min-height: 32px;
  border: 1px solid rgba(255, 107, 43, 0.45);
  border-radius: 7px;
  background: rgba(255, 107, 43, 0.08);
  color: var(--orange);
  padding: 0 10px;
  font: inherit;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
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
