const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentPermissionCard.vue')

test('permission card presents inline approval choices and emits decisions', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /权限请求/)
  assert.match(source, /允许一次/)
  assert.match(source, /本会话允许/)
  assert.match(source, /本项目允许/)
  assert.match(source, /拒绝/)
  assert.match(source, /decisionOptions\.has\('allow_project'\)/)
  assert.match(source, /decision: 'allow_project'/)
  assert.match(source, /\$emit\('decide'/)
  assert.match(source, /permission\.permission_id/)
})
