<template>
  <section class="agent-inline-card lifecycle-card">
    <p class="card-kicker">计划</p>
    <h3>{{ title }}</h3>
    <ol>
      <li v-for="step in steps" :key="step">{{ step }}</li>
    </ol>
    <button v-if="selectedSkills.length" type="button" class="card-toggle" @click="expanded = !expanded">{{ expanded ? '收起技能' : '查看技能' }}</button>
    <ul v-if="expanded && selectedSkills.length">
      <li v-for="skill in selectedSkills" :key="skill">{{ skill }}</li>
    </ul>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({ item: { type: Object, default: () => ({}) } })
const expanded = ref(false)
const payload = computed(() => props.item?.payload || {})
const title = computed(() => text(payload.value.title || payload.value.summary || '执行计划已生成'))
const steps = computed(() => safeList(payload.value.steps || payload.value.plan || payload.value.items).map(rowText).slice(0, 8))
const selectedSkills = computed(() => safeList(payload.value.selected_skills || payload.value.skills).map(skill => {
  if (typeof skill === 'string') return text(skill)
  return text(`${skill?.name || skill?.id || 'skill'}${skill?.version ? `@${skill.version}` : ''}`)
}).filter(Boolean).slice(0, 8))

function text(value) {
  return String(value || '').trim().slice(0, 600)
}

function safeList(value) {
  return (Array.isArray(value) ? value : [])
}

function rowText(item) {
  return typeof item === 'string' ? text(item) : text(item?.summary || item?.title || item?.name || item?.id || '')
}
</script>

<style scoped>
.agent-inline-card { border-radius: 8px; border: 1px solid rgba(255,255,255,.08); background: rgba(255,255,255,.04); padding: 12px 14px; }
.card-kicker { margin: 0 0 4px; color: var(--text3); font-size: 12px; }
h3 { margin: 0 0 8px; font-size: 14px; }
ol, ul { margin: 0; padding-left: 18px; display: grid; gap: 4px; }
li { color: var(--text2); font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
.card-toggle { margin-top: 8px; border: 1px solid var(--border); border-radius: 8px; background: transparent; color: var(--text); padding: 4px 8px; cursor: pointer; }
ul { margin-top: 8px; }
</style>
