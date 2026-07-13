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
      <p v-if="!messages.length" class="agent-assistant-copy">等待智能体运行事件...</p>
      <p
        v-for="message in messages"
        :key="message.id"
        :class="['agent-message', message.role === 'user' ? 'user' : 'assistant']"
      >
        {{ message.text }}
      </p>

      <ol class="agent-steps" aria-label="执行步骤">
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

      <div v-if="!pendingApproval && runStatus === 'completed'" class="agent-state ok">任务已完成</div>
    </template>
  </section>
</template>

<script setup>
import AgentApprovalCard from './AgentApprovalCard.vue'

defineProps({
  connection: { type: Object, required: true },
  messages: { type: Array, default: () => [] },
  steps: { type: Array, default: () => [] },
  approval: { type: Object, default: null },
  pendingApproval: { type: Object, default: null },
  runStatus: { type: String, default: 'idle' },
})
defineEmits(['retry-connection', 'decide'])

function stepClass(step) {
  return {
    done: ['completed', 'tool_result'].includes(step.status),
    pending: ['pending', 'approval_required', 'idle'].includes(step.status),
    running: ['running', 'step_started', 'tool_call'].includes(step.status),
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
  gap: 14px;
  padding-bottom: 18px;
}

.agent-thread > * {
  flex: 0 0 auto;
}

.agent-assistant-copy,
.agent-message {
  width: 100%;
  margin: 0;
  color: var(--text);
  line-height: 1.6;
  font-size: 13px;
}

.agent-message.user {
  align-self: flex-end;
  width: min(520px, 96%);
  max-width: 520px;
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--bg3);
}

.agent-steps {
  width: 100%;
  list-style: none;
  display: grid;
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
}

.agent-steps li {
  display: grid;
  grid-template-columns: 14px minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  min-height: 38px;
  padding: 0 12px;
  border-bottom: 1px solid var(--border);
  color: var(--text2);
}

.agent-steps li:last-child {
  border-bottom: 0;
}

.agent-steps li.pending {
  background: rgba(255, 107, 43, 0.1);
  color: var(--text);
}

.agent-step-status {
  width: 12px;
  height: 12px;
  border: 1px solid currentColor;
  border-radius: 50%;
}

.agent-steps li.done .agent-step-status {
  background: var(--text2);
}

.agent-steps code {
  color: var(--text3);
  font-size: 11px;
}

.agent-state {
  width: 100%;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 14px;
  background: var(--bg2);
  color: var(--text2);
}

.agent-state.error {
  display: flex;
  align-items: center;
  gap: 12px;
  color: #f87171;
}

.agent-state.warning {
  color: var(--orange);
}

.agent-state.ok {
  color: #4ade80;
}
</style>
