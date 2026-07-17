<template>
  <section class="agent-inline-card lifecycle-card">
    <p class="card-kicker">记忆</p>
    <h3>{{ title }}</h3>
    <p class="card-summary">{{ sourceLabel }} · {{ confidenceLabel }}</p>
    <button v-if="summary" type="button" class="card-toggle" @click="expanded = !expanded">{{ expanded ? '收起' : '查看内容' }}</button>
    <p v-if="expanded && summary" class="card-detail">{{ summary }}</p>
    <code v-if="safeMemoryId">{{ safeMemoryId }}</code>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ item: { type: Object, default: () => ({}) } })
const expanded = ref(false)
const payload = computed(() => props.item?.payload || {})
const title = computed(() => text(payload.value.title || payload.value.action || (props.item?.eventType === 'memory_search' ? '已检索记忆' : '已更新记忆')))
const sourceLabel = computed(() => text(payload.value.source || payload.value.memory_source || 'memory'))
const confidenceLabel = computed(() => text(payload.value.confidence || payload.value.confidence_label || 'unknown'))
const summary = computed(() => text(payload.value.summary || payload.value.note || payload.value.text || ''))
const safeMemoryId = computed(() => {
  const id = String(payload.value.memory_id || payload.value.id || '').trim()
  return /^[A-Za-z0-9:_-]{1,120}$/.test(id) ? id : ''
})

function text(value) {
  return String(value || '').trim().slice(0, 800)
}
</script>

<style scoped>
.agent-inline-card { border-radius: 8px; border: 1px solid rgba(255,255,255,.08); background: rgba(255,255,255,.04); padding: 12px 14px; }
.card-kicker { margin: 0 0 4px; color: var(--text3); font-size: 12px; }
h3 { margin: 0 0 6px; font-size: 14px; }
.card-summary, .card-detail { margin: 0; color: var(--text2); font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
.card-toggle { margin-top: 8px; border: 1px solid var(--border); border-radius: 8px; background: transparent; color: var(--text); padding: 4px 8px; cursor: pointer; }
.card-detail { margin-top: 8px; }
code { display: inline-block; margin-top: 8px; color: var(--text3); font-size: 11px; }
</style>
