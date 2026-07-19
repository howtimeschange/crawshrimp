'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const source = fs.readFileSync(path.join(__dirname, 'AgentWorkbench.vue'), 'utf8')

test('workbench grid constrains conversation and composer to the available split-pane width', () => {
  assert.match(
    source,
    /\.agent-workbench\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/,
  )
  assert.match(source, /\.agent-conversation-rail\s*\{[^}]*width:\s*100%[^}]*max-width:\s*100%/)
  assert.match(source, /\.agent-composer-dock \.agent-conversation-rail\s*\{[^}]*max-width:\s*100%/)
})
