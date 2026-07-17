import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlineGoalCard.vue', import.meta.url), 'utf8')

test('goal card tolerates missing fields and clamps long lists', () => {
  assert.match(source, /const props = defineProps/)
  assert.match(source, /safeList/)
  assert.match(source, /\.slice\(0, 6\)/)
})

test('goal card expands locally without turn-control emits', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.doesNotMatch(source, /defineEmits/)
})
