import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const root = path.dirname(fileURLToPath(import.meta.url))

test('worker streams tools via pi-ai context.tools not options.tools only', () => {
  const source = readFileSync(path.join(root, 'index.mjs'), 'utf8')
  assert.match(source, /context\s*=\s*\{[\s\S]*tools:\s*Array\.isArray\(tools\)\s*\?\s*tools/)
  assert.match(source, /systemPrompt/)
  assert.doesNotMatch(
    source,
    /streamSimple\(model,\s*context,\s*\{[\s\S]*tools,\s*onPayload/,
  )
})

test('runtime adapter forwards systemPrompt and rich tool parameters', () => {
  const source = readFileSync(path.join(root, 'runtimeAdapter.mjs'), 'utf8')
  assert.match(source, /systemPrompt/)
  assert.match(source, /parameters:\s*tool\.parameters/)
  assert.match(source, /filter\(\(message\) => String\(message\?\.role/)
})
