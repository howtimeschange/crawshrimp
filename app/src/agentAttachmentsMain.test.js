import test from 'node:test'
import assert from 'node:assert/strict'

import {
  protectAgentAttachmentForRenderer,
  protectAgentAttachmentSelectionForRenderer,
} from './agentAttachmentsMain.js'

test('main attachment protection keeps structured errors and strips private fields', async () => {
  const payload = await protectAgentAttachmentSelectionForRenderer({
    attachments: [{
      attachment_id: 'att-safe',
      session_id: 'sess-1',
      sanitized_name: 'safe.png',
      media_type: 'image/png',
      size: 20,
      sha256: 'hash',
      state: 'staged',
      path: '/private/source/safe.png',
      target_url: 'https://seller.example/private',
      preview: { mime: 'image/png', bytes: 'iVBORw0KGgo=' },
    }],
    errors: [{ name: '/private/source/run.sh', code: 'unsupported_type', message: 'attachment type is not allowed' }],
  })

  assert.equal(payload.attachments.length, 1)
  assert.equal(payload.attachments[0].preview.mime, 'image/png')
  assert.equal(payload.attachments[0].session_id, undefined)
  assert.equal(payload.attachments[0].sha256, undefined)
  assert.equal(payload.attachments[0].state, undefined)
  assert.equal(payload.attachments[0].path, undefined)
  assert.equal(payload.attachments[0].target_url, undefined)
  assert.deepEqual(payload.errors, [{ name: 'run.sh', code: 'unsupported_type', message: 'attachment type is not allowed' }])
  assert.doesNotMatch(JSON.stringify(payload), /private\/source/)
})

test('main attachment protection reports picker count errors without truncating backend payload', async () => {
  const paths = Array.from({ length: 12 }, (_, index) => `/tmp/file-${index}.txt`)
  const payload = await protectAgentAttachmentSelectionForRenderer(
    { attachments: [], errors: [] },
    { selectedPaths: paths },
  )

  assert.ok(payload.errors.some(error => error.code === 'too_many_attachments' && error.name === 'file-10.txt'))
  assert.ok(payload.errors.some(error => error.code === 'too_many_attachments' && error.name === 'file-11.txt'))
})

test('main attachment protection does not duplicate backend count errors', async () => {
  const paths = Array.from({ length: 11 }, (_, index) => `/tmp/file-${index}.txt`)
  const payload = await protectAgentAttachmentSelectionForRenderer(
    { attachments: [], errors: [{ name: 'file-10.txt', code: 'too_many_attachments', message: 'too many' }] },
    { selectedPaths: paths },
  )

  assert.equal(payload.errors.filter(error => error.code === 'too_many_attachments' && error.name === 'file-10.txt').length, 1)
})


test('single attachment protection does not expose unsafe preview fields', () => {
  const item = protectAgentAttachmentForRenderer({
    attachment_id: 'att-doc',
    session_id: 'sess-1',
    sanitized_name: 'safe.txt',
    media_type: 'text/plain',
    size: 4,
    sha256: 'hash',
    state: 'staged',
    preview: { mime: 'text/plain', bytes: 'bad' },
  })

  assert.equal(item.preview, undefined)
  assert.equal(item.session_id, undefined)
  assert.equal(item.sha256, undefined)
  assert.equal(item.state, undefined)
})
