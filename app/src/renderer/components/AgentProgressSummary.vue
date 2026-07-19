<template>
  <section class="agent-progress-summary" :class="{ active }">
    <button
      type="button"
      class="agent-progress-toggle"
      :aria-expanded="expanded"
      :aria-label="expanded ? '收起过程详情' : '展开过程详情'"
      @click="expanded = !expanded"
    >
      <span class="agent-progress-indicator" aria-hidden="true"></span>
      <span class="agent-progress-copy-wrap">
        <span class="agent-progress-copy" :class="{ marquee: shouldMarquee }" :title="latestStatus">
          <span>{{ latestStatus }}</span>
          <span v-if="shouldMarquee" aria-hidden="true">&nbsp;&nbsp;·&nbsp;&nbsp;{{ latestStatus }}</span>
        </span>
      </span>
      <span class="agent-progress-meta">{{ expanded ? '收起' : `过程详情 ${details.length}` }}</span>
    </button>

    <ol v-if="expanded" class="agent-progress-details" aria-label="过程详情">
      <li v-for="detail in details" :key="detail.id" class="agent-progress-detail">
        <span class="agent-progress-detail-kind">{{ detail.label }}</span>
        <strong>{{ detail.title }}</strong>
        <p v-if="detail.summary">{{ detail.summary }}</p>
        <ul v-if="detail.items.length">
          <li v-for="item in detail.items" :key="item">{{ item }}</li>
        </ul>
      </li>
    </ol>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  items: { type: Array, default: () => [] },
  active: { type: Boolean, default: false },
})

const expanded = ref(false)
const details = computed(() => (Array.isArray(props.items) ? props.items : [])
  .map(toDetail)
  .filter(detail => detail.title || detail.summary || detail.items.length)
  .slice(-16))
const latestStatus = computed(() => {
  const latest = details.value.at(-1)
  if (!latest) return '正在整理执行过程…'
  const text = latest.summary || latest.title || latest.items.at(-1) || '正在整理执行过程…'
  return clamp(text, 600)
})
const shouldMarquee = computed(() => latestStatus.value.length > 34)

function toDetail(item, index) {
  const rawPayload = item?.payload || {}
  const value = rawPayload.value && typeof rawPayload.value === 'object' ? rawPayload.value : rawPayload
  const eventType = String(item?.eventType || '')
  return {
    id: String(item?.id || `${eventType}-${index}`),
    label: eventLabel(eventType),
    title: clamp(value.title || value.goal || value.name || value.outcome || value.status || value.summary || fallbackTitle(eventType), 240),
    summary: clamp(value.summary || value.detail || value.description || value.message || value.note || '', 600),
    items: publicList(value.steps || value.plan || value.items || value.tools || value.evidence || value.selected_skills || value.constraints || value.findings || value.next_actions || value.nextActions || value.reusable_candidates || value.reusableCandidates),
  }
}

function eventLabel(eventType) {
  return {
    goal_identified: '任务识别',
    plan_created: '执行计划',
    skill_selected: '已选择能力',
    reasoning_summary: '进度说明',
    capability_match_summary: '能力匹配',
    capability_match: '能力匹配',
    toolchain_trace: '工具链',
    evidence_chain: '证据',
    step_started: '执行步骤',
    step_completed: '执行步骤',
    tool_call: '执行步骤',
    tool_result: '执行步骤',
    tool_started: '执行步骤',
    tool_finished: '执行步骤',
    intent_plan: '执行步骤',
    ops_review: '执行复盘',
    memory_search: '记忆',
    memory_updated: '记忆',
  }[eventType] || '执行过程'
}

function fallbackTitle(eventType) {
  return {
    goal_identified: '已识别任务目标',
    plan_created: '执行计划已生成',
    skill_selected: '已选择可执行能力',
    reasoning_summary: '正在分析任务',
    capability_match_summary: '正在匹配可用能力',
    capability_match: '正在匹配可用能力',
    toolchain_trace: '正在调用工具链',
    evidence_chain: '正在整理任务证据',
    step_started: '正在执行任务',
    step_completed: '已完成执行步骤',
    tool_call: '正在调用工具',
    tool_result: '已收到工具结果',
    tool_started: '正在调用工具',
    tool_finished: '已完成工具调用',
    intent_plan: '正在理解任务',
    ops_review: '执行复盘已生成',
    memory_search: '已检索相关记忆',
    memory_updated: '已更新记忆',
  }[eventType] || '正在处理任务'
}

function publicList(value) {
  return (Array.isArray(value) ? value : [])
    .map(item => typeof item === 'string' ? item : (item?.summary || item?.title || item?.name || item?.id || ''))
    .map(item => clamp(item, 240))
    .filter(Boolean)
    .slice(0, 8)
}

function clamp(value, limit) {
  return String(value || '').trim().slice(0, limit)
}
</script>

<style scoped>
.agent-progress-summary {
  border: 1px solid rgba(255, 255, 255, .1);
  border-radius: 10px;
  background: rgba(255, 255, 255, .035);
  overflow: hidden;
}

.agent-progress-summary.active { border-color: rgba(255, 107, 43, .4); }

.agent-progress-toggle {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-width: 0;
  border: 0;
  padding: 10px 12px;
  background: transparent;
  color: var(--text);
  text-align: left;
  cursor: pointer;
}

.agent-progress-toggle:hover { background: rgba(255, 255, 255, .035); }

.agent-progress-indicator {
  width: 7px;
  height: 7px;
  border: 2px solid var(--text3);
  border-radius: 50%;
}

.active .agent-progress-indicator {
  border-color: var(--orange);
  animation: agent-progress-pulse 1.5s ease-in-out infinite;
}

.agent-progress-copy-wrap { min-width: 0; overflow: hidden; }

.agent-progress-copy {
  display: flex;
  width: max-content;
  color: var(--text2);
  font-size: 13px;
  line-height: 1.45;
  white-space: nowrap;
}

.agent-progress-copy.marquee { animation: agent-progress-marquee 14s linear infinite; }

.agent-progress-meta { color: var(--text3); font-size: 12px; white-space: nowrap; }

.agent-progress-details {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0 12px 12px 31px;
  list-style: none;
}

.agent-progress-detail {
  display: grid;
  gap: 3px;
  padding-top: 10px;
  border-top: 1px solid rgba(255, 255, 255, .07);
}

.agent-progress-detail-kind { color: var(--text3); font-size: 11px; }
.agent-progress-detail strong { color: var(--text); font-size: 13px; }
.agent-progress-detail p,
.agent-progress-detail ul { margin: 0; color: var(--text2); font-size: 12px; line-height: 1.55; overflow-wrap: anywhere; }
.agent-progress-detail ul { padding-left: 16px; }

@keyframes agent-progress-pulse { 50% { box-shadow: 0 0 0 4px rgba(255, 107, 43, .12); } }
@keyframes agent-progress-marquee { 0%, 12% { transform: translateX(0); } 88%, 100% { transform: translateX(-50%); } }

@media (prefers-reduced-motion: reduce) {
  .active .agent-progress-indicator,
  .agent-progress-copy { animation: none; }
}
</style>
