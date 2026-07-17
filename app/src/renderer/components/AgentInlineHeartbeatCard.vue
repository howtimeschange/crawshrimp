<template>
  <article class="agent-inline-card heartbeat-card">
    <header class="agent-inline-card-header">
      <div>
        <p class="agent-inline-card-kicker">心跳复核</p>
        <h3>{{ classificationLabel }}</h3>
      </div>
      <span :class="['agent-inline-badge', card.severity || 'info']">{{ card.action || card.status }}</span>
    </header>
    <dl class="agent-inline-grid">
      <div>
        <dt>运行</dt>
        <dd>{{ card.run_id || card.run_uid || '-' }}</dd>
      </div>
      <div>
        <dt>心跳</dt>
        <dd>{{ card.heartbeat_age_seconds }}s</dd>
      </div>
      <div v-if="card.phase">
        <dt>阶段</dt>
        <dd>{{ card.phase }}</dd>
      </div>
      <div v-if="card.output_ref">
        <dt>输出</dt>
        <dd>{{ card.output_ref }}</dd>
      </div>
    </dl>
    <p v-if="card.reason" class="agent-inline-note">{{ card.reason }}</p>
  </article>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  card: { type: Object, required: true },
})

const card = computed(() => props.card || {})
const LABELS = {
  healthy: 'healthy',
  slow: 'slow',
  stale: 'stale',
  skipped: 'skipped',
  require_login: 'require_login',
  blocked: 'blocked',
  failed: 'failed',
  completed: 'completed',
  orphaned: 'orphaned',
}
const classificationLabel = computed(() => LABELS[card.value.classification] || card.value.classification || 'heartbeat')
</script>

<style scoped>
.agent-inline-card {
  border: 1px solid rgba(148, 163, 184, 0.28);
  border-radius: 8px;
  padding: 12px;
  background: rgba(15, 23, 42, 0.02);
}
.agent-inline-card-header {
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
.agent-inline-badge.warning {
  background: #fef3c7;
}
.agent-inline-badge.error {
  background: #fee2e2;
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
  margin: 0;
  color: #475569;
  font-size: 13px;
}
</style>
