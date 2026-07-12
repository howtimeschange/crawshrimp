<template>
  <div class="agent-task-strip" aria-label="智能体会话">
    <button
      v-for="session in visibleSessions"
      :key="session.sessionId"
      type="button"
      :class="['agent-session-chip', { active: session.sessionId === activeId }]"
      @click="$emit('select', session.sessionId)"
    >
      <span>{{ session.title || '新会话' }}</span>
      <small>{{ session.runStatus || 'idle' }}</small>
    </button>
    <span v-if="overflowCount" class="agent-task-limit">最多显示 2 个任务，更多任务将在后续版本开放</span>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  sessions: { type: Array, default: () => [] },
  activeId: { type: String, default: '' },
})
defineEmits(['select'])

const visibleSessions = computed(() => props.sessions.slice(0, 2))
const overflowCount = computed(() => Math.max(0, props.sessions.length - visibleSessions.value.length))
</script>

<style scoped>
.agent-task-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.agent-session-chip {
  display: inline-grid;
  grid-template-columns: minmax(0, auto) auto;
  align-items: center;
  gap: 8px;
  max-width: 220px;
  min-height: 30px;
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg2);
  color: var(--text2);
  font-size: 12px;
}

.agent-session-chip span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-session-chip small {
  color: var(--text3);
  font-size: 11px;
}

.agent-session-chip.active {
  border-color: rgba(255, 107, 43, 0.38);
  background: rgba(255, 107, 43, 0.12);
  color: var(--orange);
}

.agent-task-limit {
  color: var(--text3);
  font-size: 12px;
}
</style>
