const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentComposer.vue')

test('composer keeps the model picker compact before the mobile footer wraps', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /@container agent-workspace \(max-width: 620px\)[\s\S]*?flex-wrap: nowrap/)
  assert.match(source, /@container agent-workspace \(max-width: 620px\)[\s\S]*?\.agent-model-pill[\s\S]*?max-width: min\(220px, 40vw\)/)
  assert.match(source, /@container agent-workspace \(max-width: 360px\)[\s\S]*?flex-wrap: wrap/)
})
