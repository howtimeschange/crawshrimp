import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlinePlanCard.vue', import.meta.url), 'utf8')

test('plan card surfaces selected skill versions and clamps plan rows', () => {
  assert.match(source, /selectedSkills/)
  assert.match(source, /version/)
  assert.match(source, /\.slice\(0, 8\)/)
})

test('plan card expands locally without turn-control emits', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.doesNotMatch(source, /defineEmits/)
})
