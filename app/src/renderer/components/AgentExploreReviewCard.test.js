const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentExploreReviewCard.vue')

test('explore review card presents evidence and mutually exclusive one-off or solidify actions', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /目标与站点/)
  assert.match(source, /观察到的约束/)
  assert.match(source, /测试证据/)
  assert.match(source, /本次任务结束/)
  assert.match(source, /固化为抓虾脚本/)
  assert.match(source, /emit\('choose', 'one_off'\)/)
  assert.match(source, /emit\('choose', 'solidify'\)/)
  assert.match(source, /review\.state === 'exploring'/)
})
