<template>
  <div v-if="items.length || errors.length" class="agent-attachment-tray" aria-label="已添加附件">
    <div v-if="items.length" class="agent-attachment-list">
      <article
        v-for="item in items"
        :key="item.id"
        :class="['agent-attachment-card', `attachment-kind-${item.kind}`]"
      >
        <div class="agent-attachment-preview">
          <img v-if="item.kind === 'image' && item.previewUrl" :src="item.previewUrl" :alt="item.name" loading="lazy">
          <IconPhoto v-else-if="item.kind === 'image'" :size="22" :stroke="1.8" aria-hidden="true" />
          <IconTable v-else-if="item.kind === 'sheet'" :size="22" :stroke="1.8" aria-hidden="true" />
          <IconFileText v-else :size="22" :stroke="1.8" aria-hidden="true" />
        </div>
        <div class="agent-attachment-meta">
          <strong :title="item.name">{{ item.name }}</strong>
          <span>{{ typeLabel(item) }} · {{ item.sizeLabel }}</span>
        </div>
        <button type="button" class="agent-attachment-remove" :aria-label="`移除 ${item.name}`" @click="$emit('remove', item.id)">
          <IconX :size="15" :stroke="2" aria-hidden="true" />
          <span>移除</span>
        </button>
      </article>
    </div>
    <div v-if="errors.length" class="agent-attachment-errors" role="status">
      <p v-for="error in errors" :key="error">{{ error }}</p>
      <button type="button" @click="$emit('retry')">重试</button>
    </div>
  </div>
</template>

<script setup>
import { IconFileText, IconPhoto, IconTable, IconX } from '@tabler/icons-vue'

defineProps({
  items: { type: Array, default: () => [] },
  errors: { type: Array, default: () => [] },
})
defineEmits(['remove', 'retry'])

function typeLabel(item = {}) {
  if (item.kind === 'image') return '图片'
  if (item.kind === 'sheet') return '表格'
  return item.mediaType?.includes('pdf') ? 'PDF' : '文档'
}
</script>

<style scoped>
.agent-attachment-tray {
  display: grid;
  gap: 8px;
  padding: 10px 10px 0;
}

.agent-attachment-list {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  padding-bottom: 2px;
}

.agent-attachment-card {
  flex: 0 0 auto;
  width: min(210px, 44vw);
  min-height: 62px;
  display: grid;
  grid-template-columns: 46px minmax(0, 1fr) auto;
  align-items: center;
  gap: 9px;
  padding: 8px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.035);
}

.attachment-kind-document,
.attachment-kind-sheet {
  width: min(230px, 52vw);
}

.agent-attachment-preview {
  width: 46px;
  height: 46px;
  border: 1px solid var(--border);
  border-radius: 7px;
  display: grid;
  place-items: center;
  overflow: hidden;
  color: var(--text2);
  background: var(--bg);
}

.agent-attachment-preview img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.agent-attachment-meta {
  min-width: 0;
  display: grid;
  gap: 3px;
}

.agent-attachment-meta strong,
.agent-attachment-meta span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.agent-attachment-meta strong {
  color: var(--text);
  font-size: 12px;
}

.agent-attachment-meta span {
  color: var(--text3);
  font-size: 11px;
}

.agent-attachment-remove {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text3);
}

.agent-attachment-remove span {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
}

.agent-attachment-remove:hover {
  background: var(--bg3);
  color: var(--text);
}

.agent-attachment-errors {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  color: #fca5a5;
  font-size: 11px;
}

.agent-attachment-errors p {
  margin: 0;
}

.agent-attachment-errors button {
  height: 24px;
  border: 1px solid rgba(252, 165, 165, 0.45);
  border-radius: 7px;
  background: transparent;
  color: #fca5a5;
  font-size: 11px;
}
</style>
