<template>
  <section class="agent-thread" aria-live="polite">
    <div v-if="connection.loading" class="agent-state">正在连接智能体运行时...</div>
    <div v-else-if="connection.reconnecting" class="agent-state warning">连接中断，正在按 after cursor 续拉事件...</div>
    <div v-else-if="connection.error" class="agent-state error">
      <strong>连接失败</strong>
      <span>{{ connection.error }}</span>
      <button type="button" @click="$emit('retry-connection')">重试</button>
    </div>
    <template v-else>
      <div v-if="!timelineItems.length" class="agent-empty">
        <p class="agent-assistant-copy">描述任务后发送，智能体会在受控能力边界内规划并执行。</p>
        <p class="agent-empty-hint">回车发送 · Shift+回车换行 · 底部可切换审批模式与模型</p>
      </div>

      <div
        v-for="item in timelineItems"
        :key="item.id"
        :class="timelineItemClass(item)"
      >
        <template v-if="item.kind === 'message' || item.kind === 'result_files'">
          <template v-if="item.payload?.role === 'user'">
        <div
          class="agent-message user"
        >{{ item.payload.text }}</div>
          </template>
          <template v-else-if="item.payload?.role === 'system' || item.kind === 'result_files'">
        <div
          class="agent-message system"
        >
          <p class="agent-system-text">{{ item.payload.text }}</p>
          <div v-if="item.payload?.resultFiles?.length" class="agent-result-files" aria-label="结果附件">
            <div v-for="file in item.payload.resultFiles" :key="file.id || file.output_ref" class="agent-result-file-actions">
              <button
                type="button"
                class="agent-result-file"
                :disabled="openingRef === file.output_ref"
                @click="$emit('open-result-file', file)"
              >
                <span class="agent-result-file-kind">{{ kindLabel(file.kind) }}</span>
                <span class="agent-result-file-name">{{ file.filename || file.label }}</span>
                <span v-if="file.size_bytes" class="agent-result-file-size">{{ formatBytes(file.size_bytes) }}</span>
              </button>
              <button type="button" class="agent-result-analyze" @click="$emit('analyze-result-file', file)">分析此结果</button>
            </div>
          </div>
        </div>
          </template>
          <template v-else>
        <div class="agent-message assistant">
          <div class="agent-md-body" v-html="renderMarkdown(item.payload?.text)"></div>
          <button
            v-if="item.payload?.sourceFile"
            type="button"
            class="agent-report-source"
            @click="$emit('open-result-file', item.payload.sourceFile)"
          >
            <span>分析来源</span>
            <span>{{ item.payload.sourceFile.filename }}</span>
          </button>
        </div>
          </template>
        </template>

        <ol v-else-if="item.kind === 'step'" class="agent-steps" aria-label="执行步骤">
          <li :class="stepClass(item.payload)">
            <span class="agent-step-status"></span>
            <div class="agent-step-body">
              <div class="agent-step-line">
                <span>{{ item.payload.label }}</span>
                <code v-if="item.payload.code">{{ item.payload.code }}</code>
              </div>
              <p v-if="item.payload.detail" class="agent-step-detail">{{ item.payload.detail }}</p>
            </div>
          </li>
        </ol>

        <AgentApprovalCard
          v-else-if="item.kind === 'approval' && item.eventType === 'approval_required'"
          :approval="item.payload"
          @decide="$emit('decide', $event)"
          @update-params="$emit('update-params', $event)"
          @pick-attachment="$emit('pick-attachment')"
        />
        <AgentExploreReviewCard
          v-else-if="item.kind === 'explore'"
          :review="item.payload"
          @choose="$emit('choose-explore', $event)"
        />
        <AgentPermissionCard
          v-else-if="item.kind === 'permission'"
          :permission="item.payload"
          @decide="$emit('decide-permission', $event)"
        />
        <AgentShellCard v-else-if="item.kind === 'shell'" :task="item.payload" />
        <AgentDiffCard v-else-if="item.kind === 'diff'" :diff="item.payload" />
        <AgentInlineScheduleCard
          v-else-if="item.kind === 'schedule'"
          :card="item.payload"
          @schedule-card-action="$emit('schedule-card-action', $event)"
        />
        <AgentInlineHeartbeatCard
          v-else-if="item.kind === 'heartbeat'"
          :card="item.payload"
          @heartbeat-card-action="$emit('heartbeat-card-action', $event)"
        />
        <AgentProgressSummary v-else-if="item.kind === 'progress'" :items="item.payload.items" :active="isRunActive" />
        <AgentInlineOpsReview v-else-if="item.kind === 'ops_review'" :item="item" />
        <AgentInlineMemoryNote v-else-if="item.kind === 'memory'" :item="item" />
      </div>

      <div v-if="showTaskCompleted" class="agent-state ok">任务已完成</div>
    </template>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import AgentApprovalCard from './AgentApprovalCard.vue'
import AgentExploreReviewCard from './AgentExploreReviewCard.vue'
import AgentPermissionCard from './AgentPermissionCard.vue'
import AgentShellCard from './AgentShellCard.vue'
import AgentDiffCard from './AgentDiffCard.vue'
import AgentInlineScheduleCard from './AgentInlineScheduleCard.vue'
import AgentInlineHeartbeatCard from './AgentInlineHeartbeatCard.vue'
import AgentProgressSummary from './AgentProgressSummary.vue'
import AgentInlineOpsReview from './AgentInlineOpsReview.vue'
import AgentInlineMemoryNote from './AgentInlineMemoryNote.vue'
import { renderAgentMessageMarkdown } from '../utils/agentMessageMarkdown.js'

const props = defineProps({
  connection: { type: Object, required: true },
  messages: { type: Array, default: () => [] },
  steps: { type: Array, default: () => [] },
  resultFiles: { type: Array, default: () => [] },
  approval: { type: Object, default: null },
  exploreReview: { type: Object, default: null },
  permissions: { type: Array, default: () => [] },
  shellTasks: { type: Array, default: () => [] },
  workspaceDiffs: { type: Array, default: () => [] },
  timeline: { type: Array, default: () => [] },
  pendingApproval: { type: Object, default: null },
  runStatus: { type: String, default: 'idle' },
  openingRef: { type: String, default: '' },
})
defineEmits(['retry-connection', 'decide', 'update-params', 'pick-attachment', 'choose-explore', 'decide-permission', 'open-result-file', 'analyze-result-file', 'schedule-card-action', 'heartbeat-card-action'])

const timelineItems = computed(() => groupTimelineItems(rawTimelineItems.value))

const rawTimelineItems = computed(() => {
  const explicit = Array.isArray(props.timeline) ? props.timeline.filter(isVisibleTimelineItem) : []
  if (explicit.length) return explicit
  const rows = []
  for (const message of props.messages || []) {
    rows.push({
      id: message.timelineId || message.id,
      sequence: Number(message.sequence || 0) || 0,
      kind: message.resultFiles?.length ? 'result_files' : 'message',
      eventType: message.role === 'user' ? 'user_message' : 'message_delta',
      payload: message,
    })
  }
  for (const step of props.steps || []) {
    rows.push({ id: step.id, sequence: Number(step.sequence || 0) || 0, kind: 'step', eventType: step.status || 'step', payload: step })
  }
  const embedded = new Set()
  for (const message of props.messages || []) {
    for (const file of message.resultFiles || []) {
      if (file?.output_ref) embedded.add(file.output_ref)
    }
  }
  for (const file of props.resultFiles || []) {
    if (!file?.output_ref || embedded.has(file.output_ref)) continue
    rows.push({
      id: `result-files-${file.id || file.output_ref}`,
      sequence: Number(file.sequence || 0) || 0,
      kind: 'result_files',
      eventType: 'result_files',
      payload: {
        id: `result-files-${file.id || file.output_ref}`,
        role: 'system',
        text: `附件：${file.filename || file.label || '结果文件'}`,
        resultFiles: [file],
      },
    })
  }
  if (props.approval) rows.push({ id: `approval-${props.approval.approval_id || 'pending'}`, sequence: 0, kind: 'approval', eventType: 'approval_required', payload: props.approval })
  if (props.exploreReview) rows.push({ id: `explore-${props.exploreReview.review_id || 'review'}`, sequence: 0, kind: 'explore', eventType: 'explore_review', payload: props.exploreReview })
  for (const permission of props.permissions || []) rows.push({ id: `permission-${permission.permission_id}`, sequence: 0, kind: 'permission', eventType: 'permission_request', payload: permission })
  for (const task of props.shellTasks || []) rows.push({ id: `shell-${task.shell_task_id}`, sequence: 0, kind: 'shell', eventType: 'shell_task', payload: task })
  for (const diff of props.workspaceDiffs || []) rows.push({ id: `diff-${diff.checkpoint_id}`, sequence: 0, kind: 'diff', eventType: 'workspace_diff', payload: diff })
  return rows.filter(isVisibleTimelineItem)
})

function groupTimelineItems(items) {
  const rows = []
  let progressItems = []
  const flushProgress = () => {
    if (!progressItems.length) return
    const first = progressItems[0]
    const last = progressItems.at(-1)
    rows.push({
      id: `progress-${first.id}`,
      sequence: last.sequence,
      kind: 'progress',
      eventType: 'progress',
      payload: { items: progressItems },
    })
    progressItems = []
  }

  for (const item of items) {
    if (['goal', 'plan', 'trace'].includes(item.kind)) {
      progressItems.push(item)
      continue
    }
    flushProgress()
    rows.push(item)
  }
  flushProgress()
  return rows
}

function isVisibleTimelineItem(item) {
  if (!item?.id) return false
  if (item.kind === 'message' || item.kind === 'result_files') return true
  if (item.kind === 'step') return true
  if (item.kind === 'approval') return item.eventType === 'approval_required'
  return ['explore', 'permission', 'shell', 'diff', 'schedule', 'heartbeat', 'goal', 'plan', 'trace', 'ops_review', 'memory'].includes(item.kind)
}

function timelineItemClass(item) {
  if (item.kind === 'message' || item.kind === 'result_files') {
    return ['agent-message-row', item.payload?.role === 'user' ? 'user' : 'assistant']
  }
  return ['agent-timeline-card-row']
}

const isRunActive = computed(() => !['idle', 'completed', 'failed', 'cancelled', 'interrupted'].includes(String(props.runStatus || 'idle')))

// Green banner only when the turn actually produced a user-visible outcome.
// Empty completion / search-only-with-no-text should not look like success.
const showTaskCompleted = computed(() => {
  if (props.pendingApproval) return false
  const status = String(props.runStatus || '')
  if (status === 'failed' || status === 'cancelled' || status === 'interrupted') return false
  if (status !== 'completed') return false
  const hasAssistantText = (props.messages || []).some(
    (message) => message?.role === 'assistant' && String(message.text || '').trim(),
  )
  const hasResultFiles = Array.isArray(props.resultFiles) && props.resultFiles.length > 0
  // Require a written report or result attachments — steps alone are not enough.
  return hasAssistantText || hasResultFiles
})

function renderMarkdown(text) {
  return renderAgentMessageMarkdown(text)
}

function stepClass(step) {
  return {
    done: ['completed', 'tool_result', 'tool_finished'].includes(step.status),
    pending: ['pending', 'approval_required', 'idle'].includes(step.status),
    running: ['running', 'step_started', 'tool_call', 'tool_started'].includes(step.status),
  }
}

function kindLabel(kind) {
  const value = String(kind || 'file').toLowerCase()
  if (value === 'sheet' || value === 'xlsx' || value === 'csv') return '表格'
  if (value === 'image') return '图片'
  if (value === 'pdf') return 'PDF'
  if (value === 'json') return 'JSON'
  if (value === 'document') return '文档'
  return '文件'
}

function formatBytes(size) {
  const n = Math.max(0, Number(size || 0) || 0)
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}
</script>

<style scoped>
.agent-thread {
  height: 100%;
  min-height: 0;
  min-width: 0;
  width: 100%;
  overflow-x: hidden;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 2px 28px;
  scroll-behavior: smooth;
  box-sizing: border-box;
}

.agent-thread > * {
  flex: 0 0 auto;
  min-width: 0;
  max-width: 100%;
}

.agent-empty {
  display: grid;
  gap: 8px;
  padding: 28px 8px 12px;
  text-align: center;
}

.agent-assistant-copy,
.agent-empty-hint {
  margin: 0;
  color: var(--text2);
  line-height: 1.6;
  font-size: 13px;
}

.agent-empty-hint {
  color: var(--text3);
  font-size: 12px;
}

.agent-message-row {
  display: flex;
  width: 100%;
  min-width: 0;
  max-width: 100%;
}

.agent-message-row.user {
  justify-content: flex-end;
}

.agent-message-row.assistant {
  justify-content: flex-start;
}

.agent-message {
  margin: 0;
  color: var(--text);
  line-height: 1.65;
  font-size: 14px;
  overflow-wrap: anywhere;
  word-break: break-word;
  min-width: 0;
  max-width: 100%;
  box-sizing: border-box;
}

.agent-message.user {
  width: fit-content;
  max-width: min(640px, 88%);
  padding: 12px 16px;
  border-radius: 18px 18px 6px 18px;
  background: var(--bg3);
  border: 1px solid rgba(255, 255, 255, 0.04);
  white-space: pre-wrap;
}

.agent-message.assistant {
  width: 100%;
  max-width: 100%;
  padding: 2px 4px;
}

.agent-message.system {
  width: 100%;
  max-width: min(640px, 100%);
  padding: 10px 12px;
  border-radius: 12px;
  background: rgba(124, 92, 255, 0.08);
  border: 1px solid rgba(124, 92, 255, 0.18);
}

.agent-system-text {
  margin: 0 0 8px;
  color: var(--text2);
  font-size: 13px;
}

.agent-result-files {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.agent-result-file-actions {
  display: inline-flex;
  align-items: stretch;
  max-width: 100%;
}

.agent-result-files-block {
  padding: 10px 4px;
}

.agent-result-files-title {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--text3);
}

.agent-result-file {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  padding: 8px 12px;
  border-radius: 10px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: var(--bg3);
  color: var(--text);
  cursor: pointer;
  font-size: 13px;
}

.agent-result-file:hover:not(:disabled) {
  border-color: rgba(124, 92, 255, 0.45);
}

.agent-result-file:disabled {
  opacity: 0.6;
  cursor: wait;
}

.agent-result-analyze {
  border: 1px solid rgba(124, 92, 255, 0.38);
  border-left: 0;
  border-radius: 0 10px 10px 0;
  padding: 0 10px;
  background: rgba(124, 92, 255, 0.1);
  color: #d6ccff;
  cursor: pointer;
  font-size: 12px;
  white-space: nowrap;
}

.agent-result-file-actions .agent-result-file { border-radius: 10px 0 0 10px; }
.agent-result-analyze:hover { background: rgba(124, 92, 255, 0.2); }

.agent-result-file-kind {
  flex: 0 0 auto;
  padding: 2px 6px;
  border-radius: 6px;
  background: rgba(124, 92, 255, 0.18);
  color: #d6ccff;
  font-size: 11px;
}

.agent-result-file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 280px;
}

.agent-result-file-size {
  color: var(--text3);
  font-size: 12px;
}

.agent-report-source {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  border: 1px solid rgba(124, 92, 255, 0.32);
  border-radius: 999px;
  padding: 4px 9px;
  background: rgba(124, 92, 255, 0.08);
  color: var(--text2);
  cursor: pointer;
  font-size: 11px;
}

.agent-report-source span:first-child { color: #d6ccff; }

.agent-md-body :deep(p) {
  margin: 0 0 0.7em;
}

.agent-md-body :deep(p:last-child) {
  margin-bottom: 0;
}

.agent-md-body :deep(ul),
.agent-md-body :deep(ol) {
  margin: 0.35em 0 0.85em;
  padding-left: 1.35em;
}

.agent-md-body :deep(li) {
  margin: 0.2em 0;
}

.agent-md-body :deep(h3),
.agent-md-body :deep(h4),
.agent-md-body :deep(h5) {
  margin: 0.85em 0 0.4em;
  font-size: 14px;
  font-weight: 700;
  color: var(--text);
}

.agent-md-body :deep(code) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 0.9em;
  padding: 0.1em 0.35em;
  border-radius: 5px;
  background: rgba(255, 255, 255, 0.06);
  color: #f0e9ff;
}

.agent-md-body :deep(pre.agent-md-code) {
  margin: 0.55em 0 0.9em;
  padding: 12px 14px;
  border-radius: 12px;
  border: 1px solid var(--border);
  background: #101014;
  overflow-x: auto;
}

.agent-md-body :deep(pre.agent-md-code code) {
  padding: 0;
  background: transparent;
  font-size: 12.5px;
  line-height: 1.55;
  white-space: pre;
}

.agent-md-body :deep(a) {
  color: #8ab4ff;
  text-decoration: none;
}

.agent-md-body :deep(a:hover) {
  text-decoration: underline;
}

.agent-md-body :deep(strong) {
  font-weight: 700;
  color: var(--text);
}

.agent-steps {
  width: 100%;
  list-style: none;
  display: grid;
  margin: 0;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
  background: rgba(255, 255, 255, 0.015);
}

.agent-steps li {
  display: grid;
  grid-template-columns: 14px minmax(0, 1fr);
  align-items: start;
  gap: 12px;
  min-height: 40px;
  padding: 10px 14px;
  border-bottom: 1px solid var(--border);
  color: var(--text2);
  font-size: 13px;
}

.agent-step-body {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.agent-step-line {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  min-width: 0;
}

.agent-step-line > span {
  min-width: 0;
  flex: 1 1 auto;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.agent-step-detail {
  margin: 0;
  color: var(--text3);
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.agent-steps li:last-child {
  border-bottom: 0;
}

.agent-steps li.pending {
  background: rgba(255, 107, 43, 0.1);
  color: var(--text);
}

.agent-steps li.running {
  color: var(--text);
}

.agent-step-status {
  width: 10px;
  height: 10px;
  border: 1.5px solid currentColor;
  border-radius: 50%;
}

.agent-steps li.done .agent-step-status {
  background: var(--text2);
  border-color: var(--text2);
}

.agent-steps li.running .agent-step-status {
  border-color: var(--orange);
  background: var(--orange);
  box-shadow: 0 0 0 3px rgba(255, 107, 43, 0.18);
}

.agent-steps code {
  color: var(--text3);
  font-size: 11px;
  flex: 0 1 auto;
  min-width: 0;
  max-width: 46%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-state {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
  background: var(--bg2);
  color: var(--text2);
  font-size: 13px;
}

.agent-state.error {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  color: #f87171;
}

.agent-state.error button {
  margin-left: auto;
  height: 30px;
  padding: 0 12px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: transparent;
  color: var(--text);
  cursor: pointer;
}

.agent-state.warning {
  color: var(--orange);
}

.agent-state.ok {
  color: #4ade80;
  text-align: center;
  background: rgba(74, 222, 128, 0.06);
  border-color: rgba(74, 222, 128, 0.22);
}
</style>
