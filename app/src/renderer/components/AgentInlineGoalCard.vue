<template>
  <section class="agent-inline-card lifecycle-card">
    <p class="card-kicker">目标</p>
    <h3>{{ title }}</h3>
    <p v-if="summary" class="card-summary">{{ summary }}</p>
    <button v-if="details.length" type="button" class="card-toggle" @click="expanded = !expanded">{{ expanded ? '收起' : '展开' }}</button>
    <ul v-if="expanded && details.length">
      <li v-for="item in details" :key="item">{{ item }}</li>
    </ul>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ item: { type: Object, default: () => ({}) } })
const expanded = ref(false)
const payload = computed(() => props.item?.payload || {})
const title = computed(() => text(payload.value.title || payload.value.goal || payload.value.summary || '已识别任务目标'))
const summary = computed(() => text(payload.value.summary || payload.value.description || ''))
const details = computed(() => safeList(payload.value.selected_skills || payload.value.constraints || payload.value.details).slice(0, 6))

function text(value) {
  return String(value || '').trim().slice(0, 600)
}

function safeList(value) {
  return (Array.isArray(value) ? value : [])
    .map(item => typeof item === 'string' ? item : (item?.name || item?.summary || item?.title || ''))
    .map(text)
    .filter(Boolean)
}
</script>

<style scoped>
.agent-inline-card { border-radius: 8px; border: 1px solid rgba(255,255,255,.08); background: rgba(255,255,255,.04); padding: 12px 14px; }
.card-kicker { margin: 0 0 4px; color: var(--text3); font-size: 12px; }
h3 { margin: 0 0 6px; font-size: 14px; }
.card-summary, li { color: var(--text2); font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
.card-summary { margin: 0; }
.card-toggle { margin-top: 8px; border: 1px solid var(--border); border-radius: 8px; background: transparent; color: var(--text); padding: 4px 8px; cursor: pointer; }
ul { margin: 8px 0 0; padding-left: 18px; }
</style>
