const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentShellCard.vue')

test('shell card shows status exit code output and truncation state', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /Shell/)
  assert.match(source, /task\.status/)
  assert.match(source, /task\.exit_code/)
  assert.match(source, /task\.output/)
  assert.match(source, /输出已截断/)
})
