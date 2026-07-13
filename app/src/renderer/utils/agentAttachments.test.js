import test from 'node:test'
import assert from 'node:assert/strict'

import {
  AGENT_ATTACHMENT_LIMIT,
  AGENT_ATTACHMENT_MAX_BYTES,
  attachmentKind,
  buildAttachmentPreviewState,
  formatAttachmentSize,
  mergeAgentAttachmentSelection,
  revokeAttachmentPreviewUrls,
} from './agentAttachments.js'

test('attachment metadata uses safe renderer DTO fields without exposing paths', () => {
  const image = buildAttachmentPreviewState({
    attachment_id: 'img-1',
    sanitized_name: '商品图.png',
    media_type: 'image/png',
    size: 1536,
    preview_url: 'safe://agent-attachment/img-1',
    path: '/Users/private/商品图.png',
  })
  const sheet = buildAttachmentPreviewState({
    attachment_id: 'sheet-1',
    sanitized_name: '异常SKU.xlsx',
    media_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    size: 1024 * 1024 * 2.5,
  })

  assert.equal(attachmentKind(image), 'image')
  assert.equal(attachmentKind(sheet), 'sheet')
  assert.equal(image.name, '商品图.png')
  assert.equal(image.previewUrl, 'safe://agent-attachment/img-1')
  assert.equal(image.path, undefined)
  assert.equal(formatAttachmentSize(1536), '1.5 KB')
  assert.equal(sheet.sizeLabel, '2.5 MB')
})

test('attachment selection preserves valid files while surfacing per-file errors', () => {
  const valid = Array.from({ length: AGENT_ATTACHMENT_LIMIT - 1 }, (_, index) => ({
    attachment_id: `doc-${index}`,
    sanitized_name: `说明-${index}.md`,
    media_type: 'text/markdown',
    size: 1024,
  }))
  const selected = [
    {
      attachment_id: 'oversize',
      sanitized_name: 'too-big.pdf',
      media_type: 'application/pdf',
      size: AGENT_ATTACHMENT_MAX_BYTES + 1,
    },
    {
      attachment_id: 'csv-1',
      sanitized_name: 'report.csv',
      media_type: 'text/csv',
      size: 4096,
    },
    {
      attachment_id: 'xlsx-1',
      sanitized_name: 'sheet.xlsx',
      media_type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      size: 4096,
    },
  ]

  const result = mergeAgentAttachmentSelection(valid, { attachments: selected })

  assert.equal(result.items.length, AGENT_ATTACHMENT_LIMIT)
  assert.ok(result.items.some(item => item.id === 'csv-1'), 'valid csv should be retained')
  assert.ok(result.errors.some(error => error.includes('too-big.pdf') && error.includes('20 MB')))
  assert.ok(result.errors.some(error => error.includes('最多 10 个附件')))
})

test('attachment selection rejects unsupported renderer DTOs and keeps valid attachments', () => {
  const result = mergeAgentAttachmentSelection([], {
    errors: [{ name: 'folder', message: 'attachment must be a regular file' }],
    attachments: [
      {
        attachment_id: 'script-1',
        sanitized_name: 'run.sh',
        media_type: 'text/x-shellscript',
        size: 30,
      },
      {
        attachment_id: 'image-1',
        sanitized_name: 'safe.webp',
        media_type: 'image/webp',
        size: 2048,
      },
    ],
  })

  assert.deepEqual(result.items.map(item => item.id), ['image-1'])
  assert.ok(result.errors.some(error => error.includes('folder') && error.includes('regular file')))
  assert.ok(result.errors.some(error => error.includes('run.sh') && error.includes('不支持')))
})

test('image preview bytes become a renderer-owned object URL without retaining raw bytes', () => {
  const created = []
  const item = buildAttachmentPreviewState({
    attachment_id: 'image-bytes',
    sanitized_name: 'preview.png',
    media_type: 'image/png',
    size: 12,
    preview: {
      mime: 'image/png',
      bytes: 'iVBORw0KGgo=',
    },
  }, {
    createObjectURL(blob) {
      created.push({ blob, type: blob.type })
      return 'blob:preview'
    },
  })

  assert.equal(item.previewUrl, 'blob:preview')
  assert.equal(item.objectUrl, 'blob:preview')
  assert.equal(item.preview?.bytes, undefined)
  assert.deepEqual(created.map(entry => entry.type), ['image/png'])
})

test('attachment picker cancel and retry keep staged items stable', () => {
  const staged = [{
    id: 'existing',
    attachmentId: 'existing',
    name: 'existing.txt',
    mediaType: 'text/plain',
    size: 200,
    sizeLabel: '200 B',
    kind: 'document',
    previewUrl: '',
    error: '',
  }]

  assert.deepEqual(mergeAgentAttachmentSelection(staged, { attachments: [] }).items, staged)
  assert.deepEqual(mergeAgentAttachmentSelection(staged, null).items, staged)

  const retry = mergeAgentAttachmentSelection(staged, {
    attachments: [{ attachment_id: 'retry-ok', sanitized_name: 'retry.pdf', media_type: 'application/pdf', size: 1000 }],
  })
  assert.deepEqual(retry.items.map(item => item.id), ['existing', 'retry-ok'])
})

test('object URL previews are revoked on remove and unmount cleanup', () => {
  const revoked = []
  const items = [
    buildAttachmentPreviewState({ attachment_id: 'img-1', sanitized_name: 'a.png', media_type: 'image/png', size: 100, preview_object_url: 'blob:one' }),
    buildAttachmentPreviewState({ attachment_id: 'doc-1', sanitized_name: 'a.md', media_type: 'text/markdown', size: 100 }),
    buildAttachmentPreviewState({ attachment_id: 'img-2', sanitized_name: 'b.jpg', media_type: 'image/jpeg', size: 100, preview_object_url: 'blob:two' }),
  ]

  revokeAttachmentPreviewUrls([items[0]], url => revoked.push(url))
  revokeAttachmentPreviewUrls(items, url => revoked.push(url))

  assert.deepEqual(revoked, ['blob:one', 'blob:one', 'blob:two'])
})
