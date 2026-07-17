<template>
  <section class="agent-inline-card lifecycle-card">
    <p class="card-kicker">执行复盘</p>
    <h3>{{ outcome }}</h3>
    <div class="metric-row">
      <span>证据 {{ evidenceCount }}</span>
      <span>输出 {{ outputCount }}</span>
    </div>
    <button v-if="hasDetails" type="button" class="card-toggle" @click="expanded = !expanded">{{ expanded ? '收起' : '查看复盘' }}</button>
    <div v-if="expanded" class="review-grid">
      <section v-if="findings.length"><strong>发现</strong><ul><li v-for="item in findings" :key="item">{{ item }}</li></ul></section>
      <section v-if="nextActions.length"><strong>下一步</strong><ul><li v-for="item in nextActions" :key="item">{{ item }}</li></ul></section>
      <section v-if="reusableCandidates.length"><strong>可复用</strong><ul><li v-for="item in reusableCandidates" :key="item">{{ item }}</li></ul></section>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ item: { type: Object, default: () => ({}) } })
const expanded = ref(false)
const payload = computed(() => props.item?.payload || {})
const outcome = computed(() => text(payload.value.outcome || payload.value.status || payload.value.summary || '复盘已生成'))
const evidenceCount = computed(() => count(payload.value.evidence_count ?? payload.value.evidenceCount ?? payload.value.evidence?.length))
const outputCount = computed(() => count(payload.value.output_count ?? payload.value.outputCount ?? payload.value.outputs?.length))
const findings = computed(() => safeList(payload.value.findings).slice(0, 20))
const nextActions = computed(() => safeList(payload.value.next_actions || payload.value.nextActions).slice(0, 20))
const reusableCandidates = computed(() => safeList(payload.value.reusable_candidates || payload.value.reusableCandidates).slice(0, 20))
const hasDetails = computed(() => findings.value.length || nextActions.value.length || reusableCandidates.value.length)

function count(value) {
  return Math.max(0, Number(value || 0) || 0)
}

function text(value) {
  return String(value || '').trim().slice(0, 800)
}

function safeList(value) {
  return (Array.isArray(value) ? value : [])
    .map(item => typeof item === 'string' ? item : (item?.summary || item?.name || item?.title || item?.id || ''))
    .map(text)
    .filter(Boolean)
}
</script>

<style scoped>
.agent-inline-card { border-radius: 8px; border: 1px solid rgba(255,255,255,.08); background: rgba(255,255,255,.04); padding: 12px 14px; }
.card-kicker { margin: 0 0 4px; color: var(--text3); font-size: 12px; }
h3 { margin: 0 0 8px; font-size: 14px; }
.metric-row { display: flex; gap: 8px; color: var(--text3); font-size: 12px; }
.card-toggle { margin-top: 8px; border: 1px solid var(--border); border-radius: 8px; background: transparent; color: var(--text); padding: 4px 8px; cursor: pointer; }
.review-grid { display: grid; gap: 10px; margin-top: 10px; }
strong, li { font-size: 13px; line-height: 1.5; }
li { color: var(--text2); overflow-wrap: anywhere; }
ul { margin: 4px 0 0; padding-left: 18px; }
</style>
