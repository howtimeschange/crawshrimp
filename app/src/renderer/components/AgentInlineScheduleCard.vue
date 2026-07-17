<template>
  <article class="agent-inline-card schedule-card">
    <header class="agent-inline-card-header">
      <div>
        <p class="agent-inline-card-kicker">定时任务</p>
        <h3>{{ card.title }}</h3>
      </div>
      <span :class="['agent-inline-badge', card.enabled ? 'ok' : 'muted']">{{ card.enabled ? 'enabled' : 'disabled' }}</span>
    </header>
    <dl class="agent-inline-grid">
      <div>
        <dt>频率</dt>
        <dd>{{ scheduleText }}</dd>
      </div>
      <div>
        <dt>下次运行</dt>
        <dd>{{ card.next_run || nextRunFallback }}</dd>
      </div>
      <div v-if="card.classification">
        <dt>状态</dt>
        <dd>{{ card.classification }}</dd>
      </div>
      <div v-if="card.requires_confirmation">
        <dt>确认</dt>
        <dd>requires_confirmation</dd>
      </div>
    </dl>
    <p v-if="card.reason" class="agent-inline-note">{{ card.reason }}</p>
    <footer class="agent-inline-actions">
      <button type="button" @click="runNow">立即运行</button>
      <button type="button" @click="toggleSchedule">{{ card.enabled ? '停用' : '启用' }}</button>
      <button type="button" @click="openTaskCenter">任务中心</button>
    </footer>
  </article>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  card: { type: Object, required: true },
})
const emit = defineEmits(['schedule-card-action'])

const card = computed(() => props.card || {})
const scheduleText = computed(() => {
  const weekday = card.value.weekday ? ` / ${card.value.weekday}` : ''
  return `${card.value.frequency || 'daily'} ${card.value.time_of_day || ''}${weekday}`.trim()
})
const nextRunFallback = computed(() => card.value.next_run_source || 'scheduler_projection_unavailable')

function runNow() {
  window.cs?.runTaskScheduleNow?.(card.value.schedule_uid)
  emit('schedule-card-action', { action: 'run_now', schedule_uid: card.value.schedule_uid })
}

function toggleSchedule() {
  window.cs?.updateTaskSchedule?.(card.value.schedule_uid, { enabled: !card.value.enabled })
  emit('schedule-card-action', { action: card.value.enabled ? 'disable' : 'enable', schedule_uid: card.value.schedule_uid })
}

function openTaskCenter() {
  window.cs?.openTaskCenter?.({ schedule_uid: card.value.schedule_uid })
  emit('schedule-card-action', { action: 'open_task_center', schedule_uid: card.value.schedule_uid })
}
</script>

<style scoped>
.agent-inline-card {
  border: 1px solid rgba(148, 163, 184, 0.28);
  border-radius: 8px;
  padding: 12px;
  background: rgba(15, 23, 42, 0.02);
}
.agent-inline-card-header,
.agent-inline-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.agent-inline-card-kicker {
  margin: 0 0 2px;
  color: #64748b;
  font-size: 12px;
}
h3 {
  margin: 0;
  font-size: 14px;
}
.agent-inline-badge {
  font-size: 12px;
  border-radius: 999px;
  padding: 2px 8px;
  background: #e2e8f0;
}
.agent-inline-badge.ok {
  background: #dcfce7;
}
.agent-inline-badge.muted {
  color: #64748b;
}
.agent-inline-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 8px;
  margin: 10px 0;
}
dt {
  color: #64748b;
  font-size: 12px;
}
dd {
  margin: 0;
  font-size: 13px;
}
.agent-inline-note {
  margin: 0 0 10px;
  color: #475569;
  font-size: 13px;
}
button {
  border: 1px solid rgba(100, 116, 139, 0.35);
  border-radius: 6px;
  background: white;
  padding: 5px 8px;
}
</style>
