import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const source = readFileSync(new URL('./App.vue', import.meta.url), 'utf8')

test('browser workspace shell allows its content grid track to shrink', () => {
  assert.match(source, /\.layout\s*\{[\s\S]*grid-template-columns:\s*168px\s+minmax\(0,\s*1fr\)/)
  assert.match(source, /\.content\s*\{[^}]*min-width:\s*0/)
})
