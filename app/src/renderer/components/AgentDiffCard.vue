<template>
  <section class="agent-inline-card diff">
    <p class="card-kicker">文件变更</p>
    <h3>{{ diff.summary }}</h3>
    <ul>
      <li v-for="file in diff.files" :key="file.path">
        <code>{{ file.path }}</code>
        <span>+{{ file.lines_added }} / -{{ file.lines_removed }}</span>
      </li>
    </ul>
  </section>
</template>

<script setup>
defineProps({ diff: { type: Object, required: true } })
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
