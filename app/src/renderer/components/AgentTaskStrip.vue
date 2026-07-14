<template>
  <div class="agent-task-strip" aria-label="智能体会话">
    <div class="agent-task-strip-scroll" role="tablist" aria-label="会话列表">
      <div
        v-for="session in visibleSessions"
        :key="session.sessionId"
        :class="['agent-session-chip', { active: session.sessionId === activeId }]"
      >
        <button
          type="button"
          class="agent-session-main"
          role="tab"
          :aria-selected="session.sessionId === activeId"
          @click="$emit('select', session.sessionId)"
        >
          <span>{{ session.title || '新会话' }}</span>
          <small>{{ statusLabel(session.runStatus) }}</small>
        </button>
        <button
          type="button"
          class="agent-session-close"
          :aria-label="`关闭会话 ${session.title || '新会话'}`"
          title="关闭会话"
          @click.stop="$emit('close', session.sessionId)"
        >
          ×
        </button>
      </div>
    </div>
    <button
      type="button"
      class="agent-session-new"
      aria-label="新建会话"
      title="新建会话"
      @click="$emit('create')"
    >
      +
    </button>
    <span v-if="overflowCount" class="agent-task-limit" :title="`还有 ${overflowCount} 个会话未显示`">
      +{{ overflowCount }}
    </span>
  </div>
</template>

<script setup>
import { computed } from 'vue'

/** Soft UI cap for the strip; sessions still exist beyond this in state. */
const AGENT_SESSION_STRIP_LIMIT = 24

const props = defineProps({
  sessions: { type: Array, default: () => [] },
  activeId: { type: String, default: '' },
  limit: { type: Number, default: AGENT_SESSION_STRIP_LIMIT },
})
defineEmits(['select', 'create', 'close'])

const safeLimit = computed(() => {
  const value = Number(props.limit)
  return Number.isFinite(value) && value > 0 ? Math.floor(value) : AGENT_SESSION_STRIP_LIMIT
})
const visibleSessions = computed(() => props.sessions.slice(0, safeLimit.value))
const overflowCount = computed(() => Math.max(0, props.sessions.length - visibleSessions.value.length))

function statusLabel(status) {
  const value = String(status || 'idle').toLowerCase()
  if (value === 'idle') return '空闲'
  if (value === 'queued') return '排队'
  if (value === 'running') return '运行中'
  if (value === 'awaiting_approval') return '待确认'
  if (value === 'completed' || value === 'complete' || value === 'succeeded') return '完成'
  if (value === 'failed' || value === 'error') return '失败'
  if (value === 'cancelled' || value === 'canceled' || value === 'interrupted') return '已中断'
  return value
}
</script>

<style scoped>
.agent-task-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1 1 auto;
}

.agent-task-strip-scroll {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  max-width: 100%;
  overflow-x: auto;
  overflow-y: hidden;
  padding-bottom: 4px;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--text3) 55%, var(--bg) 45%) var(--bg);
}

.agent-task-strip-scroll::-webkit-scrollbar {
  height: 8px;
}

.agent-task-strip-scroll::-webkit-scrollbar-track {
  background: var(--bg);
  border-radius: 999px;
}

.agent-task-strip-scroll::-webkit-scrollbar-thumb {
  background: color-mix(in srgb, var(--text3) 55%, var(--bg) 45%);
  border: 2px solid var(--bg);
  border-radius: 999px;
  background-clip: padding-box;
}

.agent-task-strip-scroll::-webkit-scrollbar-thumb:hover {
  background: var(--text2);
  background-clip: padding-box;
}

.agent-session-chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  max-width: 220px;
  min-height: 30px;
  padding: 2px 4px 2px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--bg2);
  color: var(--text2);
  font-size: 12px;
  flex: 0 0 auto;
}

.agent-session-main {
  display: inline-grid;
  grid-template-columns: minmax(0, auto) auto;
  align-items: center;
  gap: 8px;
  min-width: 0;
  max-width: 180px;
  border: 0;
  background: transparent;
  color: inherit;
  padding: 4px 2px;
  cursor: pointer;
  font: inherit;
}

.agent-session-main span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  text-align: left;
}

.agent-session-main small {
  color: var(--text3);
  font-size: 11px;
  white-space: nowrap;
}

.agent-session-chip.active {
  border-color: rgba(255, 107, 43, 0.38);
  background: rgba(255, 107, 43, 0.12);
  color: var(--orange);
}

.agent-session-chip.active small {
  color: rgba(255, 107, 43, 0.78);
}

.agent-session-close,
.agent-session-new {
  width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--text3);
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
  flex: 0 0 auto;
}

.agent-session-close:hover,
.agent-session-new:hover {
  background: var(--bg3);
  color: var(--text);
}

.agent-session-new {
  width: 28px;
  height: 28px;
  border: 1px solid var(--border);
  background: var(--bg2);
  font-size: 16px;
  font-weight: 600;
}

.agent-task-limit {
  color: var(--text3);
  font-size: 12px;
  white-space: nowrap;
  flex: 0 0 auto;
}
</style>
