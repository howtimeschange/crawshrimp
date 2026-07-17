import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./AgentInlineHeartbeatCard.vue', import.meta.url), 'utf8')

test('heartbeat card renders all review classifications and public action fields', () => {
  for (const token of ['healthy', 'slow', 'stale', 'skipped', 'require_login', 'blocked', 'failed', 'completed', 'orphaned']) {
    assert.match(source, new RegExp(token))
  }
  for (const token of ['heartbeat_age_seconds', 'action', 'reason', 'output_ref']) {
    assert.match(source, new RegExp(token))
  }
})

test('heartbeat card avoids private runtime fields', () => {
  assert.doesNotMatch(source, /browser_binding_id|websocket|target_generation|runtime_generation|params_json/i)
})
