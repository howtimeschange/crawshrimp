<template>
  <section class="agent-inline-card diff">
    <p class="card-kicker">文件变更</p>
    <h3>{{ diff.summary }}</h3>
    <p v-if="rollbackLabel" class="rollback-state">
      {{ rollbackLabel }}
      <span v-if="diff.rollback_status === 'partial_refused'">
        {{ diff.restored_count || 0 }} / {{ diff.refused_count || 0 }}
      </span>
    </p>
    <ul>
      <li v-for="file in diff.files" :key="file.path">
        <code>{{ file.path }}</code>
        <span>+{{ file.lines_added }} / -{{ file.lines_removed }}</span>
      </li>
    </ul>
  </section>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ diff: { type: Object, required: true } })

const rollbackLabel = computed(() => {
  if (props.diff.rollback_status === 'restored') return '已回滚'
  if (props.diff.rollback_status === 'partial_refused') return '部分文件未回滚'
  if (props.diff.rollback_status === 'blocked') return '无法回滚'
  if (props.diff.rollback_available || props.diff.rollback_status === 'available') return '可回滚'
  return ''
})
</script>

<style scoped>
.agent-inline-card {
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.04);
  padding: 12px 14px;
}
.card-kicker {
  margin: 0;
  color: var(--text3);
  font-size: 12px;
}
h3 {
  margin: 4px 0 8px;
  font-size: 14px;
}
.rollback-state {
  margin: 0 0 8px;
  color: var(--text2);
  font-size: 12px;
}
ul {
  display: grid;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}
li {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}
</style>
