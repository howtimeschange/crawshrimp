import assert from 'node:assert/strict'
import test from 'node:test'

import { createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'

test('validateBootstrap accepts only safe turn-scoped attachment refs without paths', () => {
  const bootstrap = validateBootstrap({
    turnId: 'turn-1',
    provider: { id: 'faux-test', model: 'faux' },
    credentials: [],
    tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
    attachments: [{
      attachment_id: 'att_safe12345678901234567890',
      turn_id: 'turn-1',
      sanitized_name: 'report.csv',
      media_type: 'text/csv',
      size: 12,
      sha256: 'a'.repeat(64),
      read: {
        endpoint: '/agent/worker/turns/turn-1/attachments/att_safe12345678901234567890/inspect',
        max_bytes: 1048576,
      },
    }],
  })

  assert.equal(bootstrap.attachments.length, 1)
  assert.equal(bootstrap.attachments[0].sanitized_name, 'report.csv')
  assert.doesNotMatch(JSON.stringify(bootstrap), /\/Users|C:\\|relative_path|absolute_path|file_path|path":/)
})

test('validateBootstrap rejects attachment refs that expose filesystem paths', () => {
  assert.throws(() => validateBootstrap({
    turnId: 'turn-1',
    provider: { id: 'faux-test', model: 'faux' },
    credentials: [],
    tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
    attachments: [{
      attachment_id: 'att_bad12345678901234567890',
      turn_id: 'turn-1',
      sanitized_name: 'secret.txt',
      media_type: 'text/plain',
      size: 6,
      sha256: 'b'.repeat(64),
      path: '/Users/xingyicheng/secret.txt',
    }],
  }), /attachment.*path/i)
})

test('runtime passes safe attachment metadata and inspect helper but no generic file reader', async () => {
  const toolEvents = []
  const provider = {
    async *stream({ attachments, readAttachment, readFile, toolResults }) {
      if (toolResults.length > 0) {
        yield { type: 'done' }
        return
      }
      assert.equal(readFile, undefined)
      assert.equal(attachments[0].attachment_id, 'att_safe12345678901234567890')
      assert.doesNotMatch(JSON.stringify(attachments), /\/Users|C:\\|path":/)
      const inspected = await readAttachment('att_safe12345678901234567890', { maxBytes: 32 })
      assert.equal(inspected.content.text, 'hello attachment')
      yield {
        type: 'tool_call',
        id: 'call-1',
        name: 'scripts_search',
        arguments: { query: attachments[0].sanitized_name },
      }
    },
  }
  const gateway = {
    inspectAttachment: async (attachmentId, options) => {
      assert.equal(attachmentId, 'att_safe12345678901234567890')
      assert.equal(options.maxBytes, 32)
      return { content: { kind: 'text', text: 'hello attachment' } }
    },
    emit: async (event) => toolEvents.push(event.type),
    callTool: async () => ({ ok: true }),
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-1',
      provider: { id: 'faux-test', model: 'faux' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [{
        attachment_id: 'att_safe12345678901234567890',
        turn_id: 'turn-1',
        sanitized_name: 'notes.txt',
        media_type: 'text/plain',
        size: 16,
        sha256: 'c'.repeat(64),
        read: {
          endpoint: '/agent/worker/turns/turn-1/attachments/att_safe12345678901234567890/inspect',
          max_bytes: 1048576,
        },
      }],
    },
    provider,
    gateway,
  })

  const result = await runtime.startTurn({ turnId: 'turn-1', messages: [{ role: 'user', content: 'use file' }] })

  assert.equal(result.status, 'completed')
  assert.deepEqual(toolEvents, ['tool_started', 'tool_finished'])
})

test('runtime materializes supplied attachments once into provider user content blocks across tool rounds', async () => {
  const providerMessages = []
  let inspectCount = 0
  const provider = {
    async *stream({ messages, toolResults }) {
      providerMessages.push(messages)
      if (toolResults.length === 0) {
        yield { type: 'tool_call', id: 'call-1', name: 'scripts_search', arguments: { query: 'after attachments' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const gateway = {
    inspectAttachment: async (attachmentId) => {
      inspectCount += 1
      if (attachmentId === 'att_text12345678901234567890') {
        return { content: { kind: 'text', text: 'extracted text body', truncated: false } }
      }
      return { content: { kind: 'image', data: 'base64-image-body', mime: 'image/png', truncated: false } }
    },
    emit: async () => {},
    callTool: async () => ({ ok: true }),
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-1',
      provider: { id: '1xm', model: 'vision', input_capabilities: { images: true } },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [
        {
          attachment_id: 'att_text12345678901234567890',
          turn_id: 'turn-1',
          sanitized_name: 'notes.txt',
          media_type: 'text/plain',
          size: 16,
          sha256: 'd'.repeat(64),
          read: {
            endpoint: '/agent/worker/turns/turn-1/attachments/att_text12345678901234567890/inspect',
            max_bytes: 1048576,
          },
        },
        {
          attachment_id: 'att_image1234567890123456789',
          turn_id: 'turn-1',
          sanitized_name: 'photo.png',
          media_type: 'image/png',
          size: 16,
          sha256: 'e'.repeat(64),
          read: {
            endpoint: '/agent/worker/turns/turn-1/attachments/att_image1234567890123456789/inspect',
            max_bytes: 1048576,
          },
        },
      ],
    },
    provider,
    gateway,
  })

  const result = await runtime.startTurn({ turnId: 'turn-1', messages: [{ role: 'user', content: '' }] })

  assert.equal(result.status, 'completed')
  assert.equal(inspectCount, 2)
  assert.equal(providerMessages.length, 2)
  assert.deepEqual(providerMessages[0], providerMessages[1])
  assert.deepEqual(providerMessages[0][0], {
    role: 'user',
    content: [
      { type: 'text', text: '附件 notes.txt:\nextracted text body' },
      { type: 'image', data: 'base64-image-body', mimeType: 'image/png' },
    ],
  })
  assert.doesNotMatch(JSON.stringify(providerMessages), /\/Users|inspect|token/)
})
