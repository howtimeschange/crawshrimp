const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentDiffCard.vue')

test('diff card lists changed files and line counts', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /文件变更/)
  assert.match(source, /diff\.summary/)
  assert.match(source, /file\.path/)
  assert.match(source, /file\.lines_added/)
  assert.match(source, /file\.lines_removed/)
  assert.match(source, /rollbackLabel/)
  assert.match(source, /可回滚/)
  assert.match(source, /已回滚/)
  assert.match(source, /部分文件未回滚/)
  assert.match(source, /无法回滚/)
  assert.doesNotMatch(source, /<button/i)
})
