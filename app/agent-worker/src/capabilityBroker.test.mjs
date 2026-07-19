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

function profileHit(adapterId, taskId, actions, entities = ['product'], options = {}) {
  return {
    adapter_id: adapterId,
    task_id: taskId,
    score: options.score || 1,
    capability_profile: {
      capability_id: `script:${adapterId}/${taskId}`,
      platform_aliases: [adapterId],
      supported_actions: actions,
      supported_entities: entities,
      outputs: options.outputs || [{ type: actions.includes('download') ? 'file_folder' : 'spreadsheet' }],
      purpose_summary: options.purpose || taskId,
      risk: 'L2',
    },
  }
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

test('resolveCapabilityFit can match a weakly named script through capability_profile', () => {
  const intent = parseTaskIntent('帮我在森马云盘下载款号 208326102205 的模拍原图')
  const searchResult = {
    top_hits: [{
      adapter_id: 'weak-adapter',
      task_id: 'task_01',
      score: 1,
      capability_atom: {
        capability_id: 'script:weak-adapter/task_01',
        platform_atoms: [],
        action_atoms: [],
        object_atoms: [],
        output_atoms: [],
        risk: 'L2',
      },
      capability_profile: {
        capability_id: 'script:weak-adapter/task_01',
        purpose_summary: '按款号在森马云盘下载图片文件夹',
        platform_aliases: ['semir-cloud-drive', '森马云盘'],
        supported_actions: ['search', 'download'],
        supported_entities: ['item_code', 'image_folder'],
        outputs: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
        required_inputs: [{ id: 'cloud_path', required: true }, { id: 'item_codes', required: true }],
        risk: 'L2',
      },
    }],
  }

  const fit = resolveCapabilityFit(intent, searchResult)

  assert.equal(fit.fit, 'fully_satisfies')
  assert.equal(fit.capability_id, 'script:weak-adapter/task_01')
  assert.match(fit.reason, /能力画像|profile|森马云盘/)
  assert.equal(pickHitFromFit(searchResult, fit).task_id, 'task_01')
})

test('resolveCapabilityFit explains missing analyze capability from profile', () => {
  const intent = parseTaskIntent('下载森马云盘款号 208326102205 的模拍原图，并自动生成主图评分报告')
  const fit = resolveCapabilityFit(intent, {
    top_hits: [{
      adapter_id: 'semir-cloud-drive',
      task_id: 'batch_image_download',
      capability_profile: {
        capability_id: 'script:semir-cloud-drive/batch_image_download',
        platform_aliases: ['semir-cloud-drive', '森马云盘'],
        supported_actions: ['search', 'download'],
        supported_entities: ['item_code', 'image_folder'],
        outputs: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
        risk: 'L2',
      },
    }],
  })

  assert.equal(fit.fit, 'partially_satisfies')
  assert.deepEqual(fit.missing_capabilities, ['analyze'])
  assert.equal(fit.next_action, 'ask_user')
})

test('resolveCapabilityFit routes explicit platform queries to the intended adapter', () => {
  const scenarios = [
    {
      query: 'MOP 云盘下载文件夹',
      expected: 'script:mop-ops-assistant/cloud_folder_download',
      hits: [
        profileHit('semir-cloud-drive', 'batch_image_download', ['search', 'download', 'export'], ['image_folder']),
        profileHit('mop-ops-assistant', 'cloud_folder_download', ['search', 'download', 'export'], ['image_folder']),
      ],
    },
    {
      query: '唯品会导出商品数据',
      expected: 'script:vipshop-ops-assistant/light_supply_goods_report',
      hits: [
        profileHit('temu', 'goods_data', ['search', 'export', 'analyze']),
        profileHit('vipshop-ops-assistant', 'light_supply_goods_report', ['search', 'export', 'generate']),
      ],
    },
    {
      query: '抖音下载商品数据',
      expected: 'script:tiktok-ops-assistant/product_management_export',
      hits: [
        profileHit('temu', 'goods_data', ['search', 'export', 'analyze']),
        profileHit('tiktok-ops-assistant', 'product_management_export', ['search', 'download', 'export', 'analyze']),
      ],
    },
  ]

  for (const scenario of scenarios) {
    const fit = resolveCapabilityFit(parseTaskIntent(scenario.query), { top_hits: scenario.hits })
    assert.equal(fit.fit, 'fully_satisfies', scenario.query)
    assert.equal(fit.capability_id, scenario.expected, scenario.query)
  }
})

test('resolveCapabilityFit penalizes unrequested generation and upload actions', () => {
  const intent = parseTaskIntent('用森马云盘批量下载商品图')
  const searchResult = {
    top_hits: [
      profileHit(
        'semir-cloud-drive',
        'batch_ai_generate',
        ['search', 'download', 'export', 'upload', 'generate'],
        ['image_folder', 'product'],
        { score: 1000 },
      ),
      profileHit(
        'semir-cloud-drive',
        'batch_image_download',
        ['search', 'download', 'export'],
        ['image_folder', 'product'],
      ),
    ],
  }

  const fit = resolveCapabilityFit(intent, searchResult)

  assert.equal(fit.fit, 'fully_satisfies')
  assert.equal(fit.capability_id, 'script:semir-cloud-drive/batch_image_download')
})

test('resolveCapabilityFit does not fully satisfy an unknown current page from a cross-platform export action alone', () => {
  const intent = parseTaskIntent('这个页面以后要能自动导出')
  const fit = resolveCapabilityFit(intent, {
    top_hits: [profileHit(
      'amazon-ops-assistant',
      'amazon_label_batch_process',
      ['export'],
      ['spreadsheet'],
      { outputs: [{ type: 'spreadsheet' }] },
    )],
  })

  assert.notEqual(fit.fit, 'fully_satisfies')
  assert.equal(fit.capability_id, '')
  assert.match(fit.reason, /页面|平台|身份|探查/)
})
