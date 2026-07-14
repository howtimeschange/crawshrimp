import test from 'node:test'
import assert from 'node:assert/strict'

import { parseTaskIntent } from './intentPlanner.mjs'
import { pickHitFromFit, resolveCapabilityFit } from './capabilityBroker.mjs'

const semirHit = {
  adapter_id: 'semir-cloud-drive',
  task_id: 'batch_image_download',
  score: 10,
  capability_atom: {
    capability_id: 'script:semir-cloud-drive/batch_image_download',
    platform_atoms: ['semir-cloud-drive', '森马云盘'],
    action_atoms: ['search', 'download'],
    object_atoms: ['item_code', 'image_folder'],
    input_atoms: [{ id: 'cloud_path', required: true }, { id: 'item_codes', required: true }],
    output_atoms: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
    risk: 'L2',
  },
}

test('resolveCapabilityFit prefers Semir atom over higher keyword score irrelevant hit', () => {
  const intent = parseTaskIntent('帮我在森马云盘找款号 208326102205，下载模拍原图和平拍原图')
  const searchResult = {
    top_hits: [
      {
        adapter_id: 'tmall-ops-assistant',
        task_id: 'tmall_packaging_upload',
        score: 1000,
        capability_atom: {
          capability_id: 'script:tmall-ops-assistant/tmall_packaging_upload',
          platform_atoms: ['tmall'],
          action_atoms: ['upload'],
          object_atoms: ['image_folder'],
          input_atoms: [],
          output_atoms: [{ type: 'task_result' }],
          risk: 'L3',
        },
      },
      semirHit,
    ],
  }

  const fit = resolveCapabilityFit(intent, searchResult)
  assert.equal(fit.fit, 'fully_satisfies')
  assert.equal(fit.capability_id, 'script:semir-cloud-drive/batch_image_download')
  assert.match(fit.reason, /森马云盘|semir-cloud-drive/)
  assert.equal(pickHitFromFit(searchResult, fit).task_id, 'batch_image_download')
})

test('resolveCapabilityFit returns partially_satisfies when one action is missing', () => {
  const intent = parseTaskIntent('下载森马云盘款号 208326102205 的模拍原图，并自动生成主图评分报告')
  const fit = resolveCapabilityFit(intent, { top_hits: [semirHit] })

  assert.equal(fit.fit, 'partially_satisfies')
  assert.deepEqual(fit.missing_capabilities, ['analyze'])
  assert.equal(fit.next_action, 'ask_user')
  assert.match(fit.reason, /缺少|无法完成|部分/)
})

test('resolveCapabilityFit returns no_match when platform does not match', () => {
  const intent = parseTaskIntent('导出 Temu 近7天商品数据')
  const fit = resolveCapabilityFit(intent, { top_hits: [semirHit] })

  assert.equal(fit.fit, 'no_match')
  assert.equal(fit.capability_id, '')
})
