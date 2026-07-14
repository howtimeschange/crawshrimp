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
      <div v-if="!messages.length" class="agent-empty">
        <p class="agent-assistant-copy">描述任务后发送，智能体会在受控能力边界内规划并执行。</p>
        <p class="agent-empty-hint">回车发送 · Shift+回车换行 · 底部可切换审批模式与模型</p>
      </div>

      <div
        v-for="message in messages"
        :key="message.id"
        :class="['agent-message-row', message.role === 'user' ? 'user' : 'assistant']"
      >
        <div
          v-if="message.role === 'user'"
          class="agent-message user"
        >{{ message.text }}</div>
        <div
          v-else
          class="agent-message assistant agent-md-body"
          v-html="renderMarkdown(message.text)"
        ></div>
      </div>

      <ol v-if="steps.length" class="agent-steps" aria-label="执行步骤">
        <li v-for="step in steps" :key="step.id" :class="stepClass(step)">
          <span class="agent-step-status"></span>
          <span>{{ step.label }}</span>
          <code>{{ step.code }}</code>
        </li>
      </ol>

      <AgentApprovalCard
        v-if="approval"
        :approval="approval"
        @decide="$emit('decide', $event)"
      />

      <div v-if="showTaskCompleted" class="agent-state ok">任务已完成</div>
    </template>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import AgentApprovalCard from './AgentApprovalCard.vue'
import { renderAgentMessageMarkdown } from '../utils/agentMessageMarkdown.js'

const props = defineProps({
  connection: { type: Object, required: true },
  messages: { type: Array, default: () => [] },
  steps: { type: Array, default: () => [] },
  approval: { type: Object, default: null },
  pendingApproval: { type: Object, default: null },
  runStatus: { type: String, default: 'idle' },
})
defineEmits(['retry-connection', 'decide'])

// Pure chat / greetings should not show a big "任务已完成" banner.
const showTaskCompleted = computed(() => {
  if (props.pendingApproval) return false
  if (String(props.runStatus || '') !== 'completed') return false
  if (Array.isArray(props.steps) && props.steps.length > 0) return true
  // Tool-less turns that only exchanged short chat stay silent.
  return false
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
</script>

<style scoped>
.agent-thread {
  height: 100%;
  min-height: 0;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 4px 2px 28px;
  scroll-behavior: smooth;
}

.agent-thread > * {
  flex: 0 0 auto;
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
  grid-template-columns: 14px minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  min-height: 40px;
  padding: 0 14px;
  border-bottom: 1px solid var(--border);
  color: var(--text2);
  font-size: 13px;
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
