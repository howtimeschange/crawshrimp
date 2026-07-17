import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlineTraceCard.vue', import.meta.url), 'utf8')

test('trace card handles reasoning capability toolchain and evidence kinds', () => {
  for (const token of ['reasoning_summary', 'capability_match', 'toolchain_trace', 'evidence']) {
    assert.match(source, new RegExp(token))
  }
  assert.match(source, /safeList/)
})

test('trace card expands locally without turn-control emits', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.doesNotMatch(source, /defineEmits/)
})
