<template>
  <button
    type="button"
    class="browser-panel-toggle"
    :aria-label="label"
    :title="label"
    :aria-expanded="expanded ? 'true' : 'false'"
    aria-controls="agent-browser-panel"
    @click="$emit('toggle-browser-panel')"
  >
    <IconLayoutSidebarRightCollapse v-if="expanded" :size="18" :stroke="1.8" aria-hidden="true" />
    <IconLayoutSidebarRightExpand v-else :size="18" :stroke="1.8" aria-hidden="true" />
  </button>
</template>

<script setup>
import {
  IconLayoutSidebarRightCollapse,
  IconLayoutSidebarRightExpand,
} from '@tabler/icons-vue'
import { computed } from 'vue'

const props = defineProps({
  expanded: { type: Boolean, default: true },
})

defineEmits(['toggle-browser-panel'])

const label = computed(() => props.expanded ? '收起浏览器预览' : '展开浏览器预览')
</script>

<style scoped>
.browser-panel-toggle {
  width: 32px;
  height: 32px;
  min-width: 32px;
  min-height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text2);
  -webkit-app-region: no-drag;
}

.browser-panel-toggle:hover {
  border-color: var(--border);
  background: var(--bg3);
  color: var(--text);
}

.browser-panel-toggle:focus-visible {
  outline: 2px solid var(--orange);
  outline-offset: 1px;
  color: var(--text);
}
</style>
