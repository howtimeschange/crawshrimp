<template>
  <section class="agent-inline-card lifecycle-card">
    <p class="card-kicker">{{ label }}</p>
    <h3>{{ title }}</h3>
    <p v-if="summary" class="card-summary">{{ summary }}</p>
    <button v-if="details.length" type="button" class="card-toggle" @click="expanded = !expanded">{{ expanded ? '收起' : '查看细节' }}</button>
    <ul v-if="expanded && details.length">
      <li v-for="detail in details" :key="detail">{{ detail }}</li>
    </ul>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ item: { type: Object, default: () => ({}) } })
const expanded = ref(false)
const payload = computed(() => props.item?.payload || {})
const label = computed(() => ({
  reasoning_summary: '推理摘要',
  capability_match_summary: '能力匹配',
  capability_match: '能力匹配',
  toolchain_trace: '工具链',
  evidence_chain: '证据',
})[props.item?.eventType] || '过程')
const title = computed(() => text(payload.value.title || payload.value.name || payload.value.summary || label.value))
const summary = computed(() => text(payload.value.summary || payload.value.description || payload.value.message || ''))
const details = computed(() => safeList(payload.value.tools || payload.value.evidence || payload.value.items || payload.value.top_hits).slice(0, 12))

function text(value) {
  return String(value || '').trim().slice(0, 800)
}

function safeList(value) {
  return (Array.isArray(value) ? value : [])
    .map(item => typeof item === 'string' ? item : (item?.summary || item?.name || item?.tool || item?.adapter_id || item?.id || ''))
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
