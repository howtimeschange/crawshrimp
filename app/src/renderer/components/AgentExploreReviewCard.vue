<template>
  <article class="agent-explore-review" aria-label="探索结果评审">
    <p class="agent-explore-kicker">探索结果待你决定</p>
    <h3>{{ review.target_summary || '未命中现有脚本' }}</h3>

    <dl class="agent-explore-summary">
      <div v-if="review.site_summary">
        <dt>目标与站点</dt>
        <dd>{{ review.site_summary }}</dd>
      </div>
      <div v-if="constraints.length">
        <dt>观察到的约束</dt>
        <dd><ul><li v-for="item in constraints" :key="item">{{ item }}</li></ul></dd>
      </div>
      <div v-if="paramEntries.length">
        <dt>建议参数</dt>
        <dd><span v-for="item in paramEntries" :key="item.key" class="agent-explore-param">{{ item.key }}：{{ item.value }}</span></dd>
      </div>
      <div v-if="risks.length">
        <dt>风险</dt>
        <dd><ul><li v-for="item in risks" :key="item">{{ item }}</li></ul></dd>
      </div>
      <div v-if="evidence.length">
        <dt>测试证据</dt>
        <dd><ul><li v-for="item in evidence" :key="item">{{ item }}</li></ul></dd>
      </div>
    </dl>

    <p v-if="review.recommendation === 'reuse'" class="agent-explore-state">已有能力可直接复用，无需创建新脚本。</p>
    <div v-if="review.state === 'exploring' && allowedChoices.length" class="agent-explore-actions">
      <button v-if="allowedChoices.includes('one_off')" type="button" class="agent-secondary" @click="emit('choose', 'one_off')">本次任务结束</button>
      <button v-if="canChooseSolidify" type="button" class="agent-primary" @click="emit('choose', 'solidify')">固化为抓虾脚本</button>
    </div>
    <p v-else-if="review.state !== 'exploring'" class="agent-explore-state">{{ stateCopy }}</p>
  </article>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  review: { type: Object, required: true },
})
const emit = defineEmits(['choose'])

const constraints = computed(() => safeList(props.review?.observed_constraints))
const risks = computed(() => safeList(props.review?.risks))
const evidence = computed(() => safeList(props.review?.test_evidence))
const allowedChoices = computed(() => safeList(props.review?.choices)
  .filter(choice => choice === 'one_off' || choice === 'solidify'))
const canChooseSolidify = computed(() => allowedChoices.value.includes('solidify') && props.review?.solidify_available === true)
const paramEntries = computed(() => Object.entries(props.review?.proposed_params || {})
  .map(([key, value]) => ({ key: String(key), value: String(value ?? '') }))
  .filter(item => item.key && item.value)
  .slice(0, 20))
const stateCopy = computed(() => ({
  reviewing_one_off: '正在结束本次任务，不会创建或安装脚本。',
  one_off_completed: '本次探索已结束，未创建或安装脚本。',
  reviewing_adapter: '已进入草稿 → 校验 → 审批安装流程；尚未创建或安装脚本。',
  installed: '脚本已在审批后安装。',
}[String(props.review?.state || '')] || '探索状态已更新。'))

function safeList(value) {
  return (Array.isArray(value) ? value : [])
    .map(item => String(item || '').trim())
    .filter(Boolean)
    .slice(0, 20)
}
</script>

<style scoped>
.agent-explore-review {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid rgba(124, 92, 255, 0.38);
  border-left: 3px solid var(--purple, #7c5cff);
  border-radius: 14px;
  padding: 16px;
  background: linear-gradient(180deg, rgba(124, 92, 255, 0.1), transparent 58%), var(--bg2);
}

.agent-explore-kicker { margin: 0 0 8px; color: #b9a8ff; font-size: 12px; font-weight: 800; }
.agent-explore-review h3 { margin: 0 0 14px; font-size: 15px; overflow-wrap: anywhere; }
.agent-explore-summary { display: grid; gap: 10px; margin: 0; }
.agent-explore-summary > div { display: grid; grid-template-columns: 92px minmax(0, 1fr); gap: 10px; }
.agent-explore-summary dt { color: var(--text3); font-size: 12px; }
.agent-explore-summary dd { margin: 0; color: var(--text2); font-size: 13px; overflow-wrap: anywhere; }
.agent-explore-summary ul { margin: 0; padding-left: 16px; }
.agent-explore-param { display: block; }
.agent-explore-actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
.agent-primary, .agent-secondary { min-height: 32px; padding: 0 12px; border-radius: 8px; font-size: 13px; }
.agent-primary { border: 1px solid var(--purple, #7c5cff); background: var(--purple, #7c5cff); color: white; }
.agent-secondary { border: 1px solid var(--border); background: transparent; color: var(--text); }
.agent-explore-state { margin: 14px 0 0; color: var(--text2); font-size: 13px; }
</style>
