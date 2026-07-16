<template>
  <section class="agent-inline-card shell">
    <p class="card-kicker">Shell</p>
    <div class="shell-line">
      <strong>{{ task.status }}</strong>
      <code>exit {{ task.exit_code }}</code>
    </div>
    <pre>{{ task.output }}</pre>
    <p v-if="task.truncated" class="state">输出已截断</p>
  </section>
</template>

<script setup>
defineProps({ task: { type: Object, required: true } })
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
.shell-line {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 4px 0 8px;
}
pre {
  overflow-x: auto;
  margin: 0;
  max-height: 220px;
  white-space: pre-wrap;
  color: var(--text2);
}
</style>
