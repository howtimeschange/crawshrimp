import test from 'node:test'
import assert from 'node:assert/strict'

import {
  buildCombinedModelOptions,
  parseCombinedModelValue,
  selectedCombinedModelValue,
} from './agentComposerModels.js'

const providers = [
  { id: '1xm', display_name: '1XM', models: [{ id: 'gpt-5.6-terra' }, { id: 'shared-model' }] },
  { id: 'custom', display_name: 'Custom', models: [{ id: 'shared-model' }] },
]

test('combined model value preserves provider identity when model ids duplicate', () => {
  assert.equal(selectedCombinedModelValue('custom', 'shared-model'), 'custom::shared-model')
  assert.deepEqual(parseCombinedModelValue('custom::shared-model'), { providerId: 'custom', modelId: 'shared-model' })
})

test('combined model options include provider and model in stable option values', () => {
  const options = buildCombinedModelOptions(providers, 'custom', 'shared-model', 'Custom')

  assert.ok(options.some(option => option.value === '1xm::shared-model' && option.label === '1XM · shared-model'))
  assert.ok(options.some(option => option.value === 'custom::shared-model' && option.label === 'Custom · shared-model'))
})
