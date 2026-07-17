import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlineMemoryNote.vue', import.meta.url), 'utf8')

test('memory note surfaces public source and confidence', () => {
  assert.match(source, /sourceLabel/)
  assert.match(source, /confidenceLabel/)
  assert.match(source, /safeMemoryId/)
})

test('memory note expands locally without turn-control emits', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.doesNotMatch(source, /defineEmits/)
})
