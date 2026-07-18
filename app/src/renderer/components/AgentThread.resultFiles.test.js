const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentThread.vue')

test('result file cards expose a separate grounded-analysis action', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /分析此结果/)
  assert.match(source, /analyze-result-file/)
  assert.match(source, /@click="\$emit\('analyze-result-file', file\)"/)
  assert.match(source, /分析来源/)
  assert.match(source, /item\.payload\?\.sourceFile/)
  assert.match(source, /item\.payload\.sourceFile/)
})
