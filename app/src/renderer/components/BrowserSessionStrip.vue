<template>
  <div class="browser-session-strip" role="tablist" aria-label="浏览器任务">
    <button
      v-for="binding in visibleBindings"
      :key="binding.browser_binding_id"
      type="button"
      role="tab"
      :aria-selected="binding.browser_binding_id === focusedId"
      :class="['session-tab', statusTone(binding), { active: binding.browser_binding_id === focusedId }]"
      @click="$emit('focus', binding.browser_binding_id)"
    >
      <span class="session-thumb">
        <img v-if="binding.thumbnailUrl" :src="binding.thumbnailUrl" alt="" />
        <span v-else class="empty-thumb" aria-hidden="true"></span>
      </span>
      <span class="session-copy">
        <strong>{{ binding.title || '浏览器任务' }}</strong>
        <span><i></i>{{ statusLabel(binding) }}</span>
      </span>
    </button>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  bindings: { type: Array, default: () => [] },
  focusedId: { type: String, default: '' },
})

defineEmits(['focus'])

const visibleBindings = computed(() => props.bindings.slice(0, 2))

function statusLabel(binding) {
  if (binding.statusLabel) return binding.statusLabel
  const status = String(binding.status || binding.state || '')
  if (status === 'awaiting_approval') return '已暂停 · 等待确认'
  if (status === 'running') return binding.progress ? `运行中 ${binding.progress}` : '运行中'
  if (status === 'allocating') return '正在分配浏览器'
  if (status === 'invalid') return '浏览器已重启'
  if (status === 'closed') return '目标已关闭'
  return status || '待观看'
}

function statusTone(binding) {
  const status = String(binding.status || binding.state || '')
  if (status === 'running') return 'running'
  if (status === 'awaiting_approval') return 'approval'
  return 'paused'
}
</script>

<style scoped>
.browser-session-strip {
  min-height: 52px;
  display: flex;
  align-items: stretch;
  gap: 8px;
  padding: 0 14px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
}

.session-tab {
  min-width: 0;
  width: min(250px, 48%);
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  align-items: center;
  gap: 10px;
  padding: 7px 10px 8px;
  border: 0;
  border-bottom: 3px solid transparent;
  background: transparent;
  color: var(--text2);
  text-align: left;
}

.session-tab.active {
  border-bottom-color: var(--orange);
  color: var(--text);
}

.session-tab:focus-visible {
  outline: 2px solid var(--orange);
  outline-offset: -2px;
}

.session-thumb {
  width: 42px;
  height: 28px;
  display: block;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 3px;
  background: var(--bg2);
}

.session-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.empty-thumb {
  display: block;
  width: 100%;
  height: 100%;
  background:
    linear-gradient(180deg, rgba(255,255,255,0.08), rgba(255,255,255,0.02)),
    var(--bg3);
}

.session-copy {
  min-width: 0;
  display: grid;
  gap: 4px;
}

.session-copy strong,
.session-copy span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-copy strong {
  font-size: 13px;
  font-weight: 600;
}

.session-copy span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text2);
}

.session-copy i {
  width: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--text3);
}

.session-tab.running .session-copy i {
  background: var(--green);
}

.session-tab.approval .session-copy i {
  background: var(--orange);
}
</style>
