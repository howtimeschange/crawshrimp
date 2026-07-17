import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlineOpsReview.vue', import.meta.url), 'utf8')

test('ops review shows outcome counts findings next actions and reusable candidates', () => {
  for (const token of ['outcome', 'evidenceCount', 'outputCount', 'findings', 'nextActions', 'reusableCandidates']) {
    assert.match(source, new RegExp(token))
  }
})

test('ops review expands locally without turn-control emits', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.doesNotMatch(source, /defineEmits/)
})
