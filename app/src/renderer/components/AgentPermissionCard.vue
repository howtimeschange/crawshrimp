<template>
  <section class="agent-inline-card permission">
    <p class="card-kicker">权限请求</p>
    <h3>{{ permission.tool_name }}</h3>
    <p>{{ permission.summary }}</p>
    <div class="actions" v-if="permission.state === 'pending'">
      <button v-if="decisionOptions.has('allow_once')" type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'allow_once' })">允许一次</button>
      <button v-if="decisionOptions.has('allow_session')" type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'allow_session' })">本会话允许</button>
      <button v-if="decisionOptions.has('allow_project')" type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'allow_project' })">本项目允许</button>
      <button v-if="decisionOptions.has('deny')" type="button" @click="$emit('decide', { permission_id: permission.permission_id, decision: 'deny' })">拒绝</button>
    </div>
    <p v-else class="state">已处理：{{ permission.state }}</p>
  </section>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ permission: { type: Object, required: true } })
defineEmits(['decide'])

const decisionOptions = computed(() => {
  const options = Array.isArray(props.permission?.decision_options)
    ? props.permission.decision_options.map(String)
    : ['allow_once', 'allow_session', 'allow_project', 'deny']
  return new Set(options)
})
</script>

<style scoped>
.agent-inline-card {
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.08);
  background: rgba(255, 255, 255, 0.04);
  padding: 12px 14px;
}
.card-kicker,
.state {
  margin: 0;
  color: var(--text3);
  font-size: 12px;
}
h3 {
  margin: 4px 0 6px;
  font-size: 14px;
}
p {
  margin: 0;
  color: var(--text2);
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}
button {
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.06);
  color: var(--text);
  padding: 6px 10px;
  cursor: pointer;
}
</style>
