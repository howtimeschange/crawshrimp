import test from 'node:test'
import assert from 'node:assert/strict'

import {
  collectUserText,
  parseContinuationDecision,
  parseTaskIntent,
} from './intentPlanner.mjs'

test('parseTaskIntent extracts Semir cloud-drive download intent', () => {
  const intent = parseTaskIntent([
    { id: 'msg-1', role: 'user', content: '帮我在森马云盘找款号 208326102205，下载这个款的模拍原图和平拍原图两个文件夹' },
  ], { sessionId: 'session-1', turnId: 'turn-1' })

  assert.equal(intent.intent_id, 'intent-turn-1')
  assert.equal(intent.session_id, 'session-1')
  assert.equal(intent.turn_id, 'turn-1')
  assert.equal(intent.goal, '下载森马云盘中指定款号的图片文件夹')
  assert.deepEqual(intent.platforms, ['semir-cloud-drive'])
  assert.deepEqual(intent.actions, ['search', 'download'])
  assert.deepEqual(intent.inputs.item_codes, ['208326102205'])
  assert.deepEqual(intent.inputs.folder_targets, ['模拍原图', '平拍原图'])
  assert.deepEqual(intent.missing_inputs, ['cloud_path'])
  assert.equal(intent.risk.side_effect, 'read_download')
  assert.equal(intent.requires_clarification, false)
  assert.deepEqual(intent.source_message_ids, ['msg-1'])
})

test('parseTaskIntent asks for action when user only sends an item code', () => {
  const intent = parseTaskIntent([{ role: 'user', content: '208326102205 这个款号' }])

  assert.equal(intent.requires_clarification, true)
  assert.deepEqual(intent.platforms, [])
  assert.deepEqual(intent.actions, [])
  assert.deepEqual(intent.entities[0], { type: 'item_code', values: ['208326102205'], confidence: 0.9 })
  assert.deepEqual(intent.missing_inputs, ['action'])
})

test('parseTaskIntent leaves empty turns without task intent', () => {
  const intent = parseTaskIntent([])

  assert.equal(intent.goal, '')
  assert.equal(intent.requires_clarification, false)
  assert.deepEqual(intent.platforms, [])
  assert.deepEqual(intent.actions, [])
  assert.deepEqual(intent.missing_inputs, [])
})

test('parseTaskIntent extracts Temu goods export intent', () => {
  const intent = parseTaskIntent('导出 Temu 近7天商品数据，mode=current')

  assert.deepEqual(intent.platforms, ['temu'])
  assert.deepEqual(intent.actions, ['export'])
  assert.equal(intent.inputs.time_range, '近7日')
  assert.equal(intent.inputs.mode, 'current')
  assert.equal(intent.outputs[0].type, 'spreadsheet')
})

test('parseTaskIntent ignores an export action that the user explicitly forbids', () => {
  const intent = parseTaskIntent(
    '打开 Temu 商家中心登录页，只等待我操作，不要执行数据导出。',
  )

  assert.deepEqual(intent.platforms, ['temu'])
  assert.deepEqual(intent.actions, [])
  assert.deepEqual(intent.outputs, [])
  assert.equal(intent.risk.side_effect, 'read_only')
})

test('parseTaskIntent classifies only explicit platform aliases', () => {
  const cases = [
    ['MOP 云盘下载文件夹', ['mop-ops-assistant'], ['download']],
    ['唯品会导出商品数据', ['vipshop-ops-assistant'], ['export']],
    ['抖音下载商品数据', ['tiktok-ops-assistant'], ['download']],
    ['用森马云盘批量下载商品图', ['semir-cloud-drive'], ['download']],
  ]

  for (const [text, platforms, actions] of cases) {
    const intent = parseTaskIntent(text)
    assert.deepEqual(intent.platforms, platforms, text)
    assert.deepEqual(intent.actions, actions, text)
  }

  assert.deepEqual(parseTaskIntent('从云盘下载文件夹').platforms, [])
  assert.deepEqual(parseTaskIntent('导出商品数据').platforms, [])
})

test('parseContinuationDecision turns pending input text into params', () => {
  const decision = parseContinuationDecision('款号是 208326102205', {
    state: 'awaiting_input',
    missing_inputs: ['item_codes'],
  })

  assert.equal(decision.action, 'update_params')
  assert.deepEqual(decision.params, { item_codes: '208326102205' })
})

test('parseContinuationDecision turns continue text into approval', () => {
  const decision = parseContinuationDecision('继续执行', {
    state: 'awaiting_approval',
    approval_id: 'ap-1',
  })

  assert.equal(decision.action, 'decide_approval')
  assert.equal(decision.decision, 'allow_once')
})

test('parseContinuationDecision rejects negated execution before positive keyword matching', () => {
  for (const text of [
    '先不要执行',
    '不要继续',
    '不执行',
    '别执行',
    '可以不执行吗',
    '好的，但先不要执行',
  ]) {
    const decision = parseContinuationDecision(text, {
      state: 'awaiting_approval',
      approval_id: 'ap-1',
    })

    assert.equal(decision.action, 'decide_approval', text)
    assert.equal(decision.decision, 'reject', text)
  }
})

test('parseContinuationDecision updates params while awaiting approval when user changes item code', () => {
  const decision = parseContinuationDecision('改成款号 208326102206', {
    state: 'awaiting_approval',
    approval_id: 'ap-1',
  })

  assert.equal(decision.action, 'update_params')
  assert.deepEqual(decision.params, { item_codes: '208326102206' })
})

test('collectUserText accepts mixed message content blocks', () => {
  const text = collectUserText([
    { role: 'system', content: 'ignored' },
    { role: 'user', content: [{ text: '下载' }, { text: '森马云盘' }] },
  ])

  assert.equal(text, '下载\n森马云盘')
})

test('parseTaskIntent treats an explicit safe preference as memory instead of report analysis', () => {
  const intent = parseTaskIntent([
    {
      id: 'msg-memory-1',
      role: 'user',
      content: '记住这个项目偏好：验收报告默认使用中文。只记录安全偏好，不调用浏览器或外部服务。',
    },
  ], { sessionId: 'session-memory', turnId: 'turn-memory' })

  assert.equal(intent.goal, '记录安全运营偏好')
  assert.deepEqual(intent.actions, ['remember'])
  assert.deepEqual(intent.inputs, {
    memory_content: '验收报告默认使用中文。',
    memory_kind: 'preference',
    memory_scope: 'user',
  })
  assert.deepEqual(intent.platforms, [])
  assert.deepEqual(intent.outputs, [])
  assert.equal(intent.risk.side_effect, 'local_write')
  assert.equal(intent.requires_clarification, false)
})
