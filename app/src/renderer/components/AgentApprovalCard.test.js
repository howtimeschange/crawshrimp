const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'AgentApprovalCard.vue')
const formModuleUrl = `data:text/javascript;base64,${Buffer.from(
  readFileSync(path.join(__dirname, '../utils/approvalParamForm.js'), 'utf8'),
).toString('base64')}`

async function createApprovalParamForm(options) {
  const module = await import(formModuleUrl)
  return module.createApprovalParamForm(options)
}

test('required editable fields remain disabled until a safe value and staged table are selected', async () => {
  const form = await createApprovalParamForm({
    schema: [
      { id: 'cloud_path', type: 'text', label: '云盘路径', required: true },
      { id: 'item_codes_attachment_id', type: 'file_excel', label: '商品表', required: true },
    ],
    params: {},
    attachments: [
      { attachment_id: 'att_valid12345678901234567890', sanitized_name: 'items.xlsx', media_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', size: 24 },
    ],
  })

  assert.equal(form.submitDisabled, true)
  form.setValue('cloud_path', '/safe-logical-value')
  assert.equal(form.submitDisabled, true)
  form.selectAttachment('item_codes_attachment_id', 'att_valid12345678901234567890')
  assert.equal(form.submitDisabled, false)
  assert.deepEqual(form.publicParams(), {
    cloud_path: '/safe-logical-value',
    item_codes_attachment_id: 'att_valid12345678901234567890',
  })
})

test('returning to edit restores a displayed staged-table name to its attachment ID', async () => {
  const form = await createApprovalParamForm({
    schema: [
      { id: 'item_codes_attachment_id', type: 'file_excel', label: '商品表', required: true },
    ],
    params: { item_codes_attachment_id: 'items.xlsx' },
    attachments: [
      { attachment_id: 'att_return1234567890123456789', sanitized_name: 'items.xlsx', size: 24 },
    ],
  })

  assert.equal(form.submitDisabled, false)
  assert.deepEqual(form.publicParams(), {
    item_codes_attachment_id: 'att_return1234567890123456789',
  })
})

test('approval card keeps the compact confirmation flow while emitting schema-normalized params', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /agent-approval-steps/)
  assert.match(source, /agent-approval-form/)
  assert.match(source, /返回修改/)
  assert.match(source, /添加数据表/)
  assert.match(source, /emit\('update-params'/)
  assert.match(source, /border-left:\s*3px solid var\(--orange\)/)
  assert.match(source, /class="agent-primary"/)
  assert.match(source, /class="agent-danger"/)
})

test('resolved approval copy distinguishes an active run from a terminal confirmation record', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /runStatus/)
  assert.match(source, /已确认，正在执行/)
  assert.match(source, /操作已经确认，任务正在继续执行/)
  assert.match(source, /确认记录/)
  assert.doesNotMatch(source, /本次执行已结束，原确认已失效。请重新发起任务。/)
})

test('approval card reserves a readable label column and stacks parameter rows on narrow surfaces', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /grid-template-columns:\s*128px minmax\(0, 1fr\)/)
  assert.match(source, /@media \(max-width: 520px\)[\s\S]*?\.agent-approval-card dl > div\s*\{[\s\S]*?grid-template-columns:\s*minmax\(0, 1fr\)/)
})
