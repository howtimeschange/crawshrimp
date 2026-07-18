import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentProgressSummary.vue', import.meta.url), 'utf8')

test('progress summary is collapsed by default and exposes a public live status', () => {
  assert.match(source, /const expanded = ref\(false\)/)
  assert.match(source, /class="agent-progress-copy"/)
  assert.match(source, /animation/)
})

test('progress summary reads only public lifecycle DTO fields', () => {
  assert.doesNotMatch(source, /browser_binding_id|credential|token|websocket|runtime_generation/i)
})

test('progress summary accepts replayed public payloads with or without a value wrapper', () => {
  assert.match(source, /item\?\.payload \|\| \{\}/)
  assert.match(source, /rawPayload\.value/)
})
