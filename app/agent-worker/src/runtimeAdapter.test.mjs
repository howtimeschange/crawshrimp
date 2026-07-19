import assert from 'node:assert/strict'
import test from 'node:test'

import { createWorkerRuntime, validateBootstrap } from './runtimeAdapter.mjs'

function attachmentRef({ id, turnId = 'turn-1', name, mediaType, size = 16, maxBytes = 1048576, sha = 'a' }) {
  return {
    attachment_id: id,
    turn_id: turnId,
    sanitized_name: name,
    media_type: mediaType,
    size,
    sha256: sha.repeat(64).slice(0, 64),
    read: {
      endpoint: `/agent/worker/turns/${turnId}/attachments/${id}/inspect`,
      max_bytes: maxBytes,
    },
  }
}

function temuGoodsAtom() {
  return {
    capability_id: 'script:temu/goods_data',
    platform_atoms: ['temu', 'temu-seller'],
    action_atoms: ['export'],
    object_atoms: ['product', 'spreadsheet'],
    input_atoms: [],
    output_atoms: [{ type: 'spreadsheet', delivery: ['chat_attachment', 'data_tool'] }],
    risk: 'L2',
  }
}

function semirDownloadAtom() {
  return {
    capability_id: 'script:semir-cloud-drive/batch_image_download',
    platform_atoms: ['semir-cloud-drive', '森马云盘'],
    action_atoms: ['search', 'download'],
    object_atoms: ['item_code', 'image_folder'],
    input_atoms: [{ id: 'cloud_path', required: true }, { id: 'item_codes', required: true }],
    output_atoms: [{ type: 'file_folder', delivery: ['chat_attachment'] }],
    risk: 'L2',
  }
}

test('validateBootstrap accepts the complete Gateway-owned P0-P5 tool surface', () => {
  const names = [
    'scripts_search', 'scripts_inspect', 'scripts_run', 'scripts_get_run', 'scripts_control',
    'chrome_ensure_open', 'chrome_list_tabs', 'data_list_outputs', 'data_preview_table', 'data_summarize_output',
    'browser_observe', 'knowledge_search', 'author_draft_adapter', 'author_validate_adapter', 'author_install_adapter',
    'workspace_read_file', 'workspace_list_dir', 'workspace_grep', 'workspace_diff', 'workspace_apply_patch',
    'workspace_write_file', 'workspace_rollback', 'shell_exec', 'shell_kill', 'shell_task_output',
    'memory_remember', 'memory_search', 'memory_forget', 'schedules_list', 'schedules_preview',
    'schedules_confirm', 'schedules_patch_confirmed', 'schedules_enable', 'schedules_disable', 'schedules_create',
    'schedules_run_now', 'schedules_review', 'heartbeat_check',
  ]

  const bootstrap = validateBootstrap({
    turnId: 'turn-full-tool-surface',
    provider: { id: '1xm', model: 'gpt-5.6-terra' },
    credentials: [],
    tools: names.map(name => ({ name, description: name, parameters: { type: 'object' } })),
  })

  assert.equal(bootstrap.tools.length, names.length)
})

test('runtime persists an explicit safe preference before acknowledging it', async () => {
  const emitted = []
  const calls = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      session_id: 'session-memory',
      turnId: 'turn-memory',
      provider: { id: 'faux-test', model: 'faux' },
      credentials: [],
      tools: [{ name: 'memory_remember', description: 'Remember', parameters: { type: 'object' } }],
    },
    provider: {
      async *stream() {
        throw new Error('provider must not run for explicit memory intent')
      },
    },
    gateway: {
      emit: async event => emitted.push(event),
      callTool: async (call) => {
        calls.push(call)
        return {
          output: {
            memory_id: 'memory-safe-1',
            content: call.arguments.content,
            kind: call.arguments.kind,
            scope: call.arguments.scope,
          },
        }
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-memory',
    messages: [{ role: 'user', content: '记住这个项目偏好：验收报告默认使用中文。只记录安全偏好，不调用浏览器或外部服务。' }],
  })

  assert.equal(result.status, 'completed')
  assert.equal(calls.length, 1)
  assert.equal(calls[0].name, 'memory_remember')
  assert.deepEqual(calls[0].arguments, {
    content: '验收报告默认使用中文。',
    kind: 'preference',
    memory_type: 'preference',
    scope: 'user',
    confidence: 0.9,
  })
  const text = emitted.filter(event => event.type === 'message_delta').map(event => event.delta).join('')
  assert.match(text, /已记录/)
  const toolFinish = emitted.find(event => event.type === 'tool_result' && event.payload?.name === 'memory_remember')
  assert.equal(toolFinish?.payload?.status, 'tool_finished')
})

test('runtime never says an explicit preference is recorded without a durable memory id', async () => {
  const emitted = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      session_id: 'session-memory-pending',
      turnId: 'turn-memory-pending',
      provider: { id: 'faux-test', model: 'faux' },
      credentials: [],
      tools: [{ name: 'memory_remember', description: 'Remember', parameters: { type: 'object' } }],
    },
    provider: {
      async *stream() {
        throw new Error('provider must not run for explicit memory intent')
      },
    },
    gateway: {
      emit: async event => emitted.push(event),
      callTool: async () => ({ output: { status: 'awaiting_approval', approval_id: 'approval-memory-1' } }),
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-memory-pending',
    messages: [{ role: 'user', content: '记住偏好：默认使用中文。' }],
  })

  assert.equal(result.status, 'awaiting_approval')
  const text = emitted.filter(event => event.type === 'message_delta').map(event => event.delta).join('')
  assert.doesNotMatch(text, /已记录/)
  assert.match(text, /等待.*确认|尚未记录/)
})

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
  // Event types are tool_call/tool_result; after bare search we also inject a summary delta.
  // Planner progress events may wrap that core sequence.
  assert.deepEqual(toolEvents.filter(type => ['tool_call', 'tool_result', 'message_delta'].includes(type)), [
    'tool_call',
    'tool_result',
    'message_delta',
  ])
  assert.equal(toolEvents.includes('intent_plan'), true)
  assert.equal(toolEvents.includes('capability_match'), true)
})

test('runtime accepts Gateway-provided workspace and shell tool names', async () => {
  const seen = []
  const provider = {
    async *stream({ toolResults }) {
      if (toolResults.length) {
        yield { type: 'done' }
        return
      }
      yield { type: 'tool_call', id: 'call-ws', name: 'workspace_read_file', arguments: { path: 'README.md' } }
    },
  }
  const gateway = {
    emit: async (event) => seen.push(event.type),
    callTool: async (call) => ({ output: { path: call.arguments.path, text: 'ok' } }),
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-1',
      provider: { id: 'faux-test', model: 'faux' },
      credentials: [],
      tools: [{ name: 'workspace_read_file', description: 'Read', parameters: { type: 'object' } }],
    },
    provider,
    gateway,
  })

  const result = await runtime.startTurn({ turnId: 'turn-1', messages: [{ role: 'user', content: 'read file' }] })

  assert.equal(result.status, 'completed')
  assert.equal(seen.includes('tool_call'), true)
  assert.equal(seen.includes('tool_result'), true)
})

test('runtime materializes supplied attachments once into provider user content blocks across tool rounds', async () => {
  const providerMessages = []
  let inspectCount = 0
  const imageData = Buffer.from('image bytes').toString('base64')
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
      return { content: { kind: 'binary', encoding: 'base64', data: imageData, truncated: false } }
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
      { type: 'image', data: imageData, mimeType: 'image/png' },
    ],
  })
  assert.doesNotMatch(JSON.stringify(providerMessages), /\/Users|inspect|token/)
})

test('runtime maps real Gateway binary image schema only when provider explicitly allows images', async () => {
  const providerMessages = []
  const imageData = Buffer.from('real gateway image bytes').toString('base64')
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const gateway = {
    inspectAttachment: async () => ({
      content: { kind: 'binary', encoding: 'base64', data: imageData, truncated: false },
    }),
  }

  const visionRuntime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-vision',
      provider: { id: '1xm', model: 'gpt-5.6-terra', input_capabilities: { images: true } },
      credentials: [],
      tools: [],
      attachments: [{
        attachment_id: 'att_realimage123456789012345',
        turn_id: 'turn-vision',
        sanitized_name: 'photo.png',
        media_type: 'image/png',
        size: Buffer.byteLength(Buffer.from(imageData, 'base64')),
        sha256: 'f'.repeat(64),
        read: { endpoint: '/agent/worker/turns/turn-vision/attachments/att_realimage123456789012345/inspect', max_bytes: 1048576 },
      }],
    },
    provider,
    gateway,
  })
  await visionRuntime.startTurn({ turnId: 'turn-vision', messages: [{ role: 'user', content: '' }] })
  assert.deepEqual(providerMessages.at(-1)[0].content, [
    { type: 'image', data: imageData, mimeType: 'image/png' },
  ])

  const textOnlyRuntime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-text-only',
      provider: { id: 'custom', model: 'vision-custom-image-name', input_capabilities: { images: false } },
      credentials: [],
      tools: [],
      attachments: [{
        attachment_id: 'att_textonlyimg1234567890123',
        turn_id: 'turn-text-only',
        sanitized_name: 'photo.png',
        media_type: 'image/png',
        size: 16,
        sha256: '0'.repeat(64),
        read: { endpoint: '/agent/worker/turns/turn-text-only/attachments/att_textonlyimg1234567890123/inspect', max_bytes: 1048576 },
      }],
    },
    provider,
    gateway,
  })
  await textOnlyRuntime.startTurn({ turnId: 'turn-text-only', messages: [{ role: 'user', content: '' }] })
  assert.equal(providerMessages.at(-1)[0].content.some(block => block.type === 'image'), false)
  assert.match(providerMessages.at(-1)[0].content[0].text, /当前模型不支持图片输入/)
})

test('runtime forwards complete image bytes above text budget and omits unsafe image payloads before provider request', async () => {
  const providerMessages = []
  const inspectCalls = []
  const oneHundredKiBImage = Buffer.alloc(100 * 1024, 1).toString('base64')
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const payloads = new Map([
    ['att_fullimage12345678901234', { kind: 'binary', encoding: 'base64', data: oneHundredKiBImage, truncated: false }],
    ['att_truncatedimage123456789', { kind: 'binary', encoding: 'base64', data: Buffer.alloc(4).toString('base64'), truncated: true }],
    ['att_invalidimage12345678901', { kind: 'binary', encoding: 'base64', data: 'not-valid-base64!!', truncated: false }],
  ])
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-images',
      provider: { id: '1xm', model: 'gpt-5.6-terra', input_capabilities: { images: true } },
      credentials: [],
      tools: [],
      attachments: [...payloads.keys()].map((id, index) => attachmentRef({
        id,
        turnId: 'turn-images',
        name: ['large.png', 'truncated.png', 'invalid.png'][index],
        mediaType: 'image/png',
        size: 100 * 1024,
        maxBytes: 512 * 1024,
        sha: String(index + 1),
      })),
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId, options) => {
        inspectCalls.push({ attachmentId, maxBytes: options.maxBytes })
        return { content: payloads.get(attachmentId) }
      },
    },
  })

  await runtime.startTurn({ turnId: 'turn-images', messages: [{ role: 'user', content: '' }] })

  const imageBlocks = providerMessages[0][0].content.filter(block => block.type === 'image')
  assert.equal(imageBlocks.length, 1)
  assert.equal(imageBlocks[0].data, oneHundredKiBImage)
  assert.equal(inspectCalls[0].maxBytes >= 100 * 1024, true)
  assert.equal(inspectCalls.length, 3)
  const text = providerMessages[0][0].content.filter(block => block.type === 'text').map(block => block.text).join('\n')
  assert.match(text, /truncated\.png:[\s\S]*图片附件已省略，未发送/)
  assert.match(text, /invalid\.png:[\s\S]*图片附件已省略，未发送/)
  assert.doesNotMatch(JSON.stringify(providerMessages), /not-valid-base64/)
})

test('runtime bounds total raw image bytes and skips text-only image reads when image input is disabled', async () => {
  const providerMessages = []
  const inspectCalls = []
  const fiveMiBImage = Buffer.alloc(5 * 1024 * 1024, 2).toString('base64')
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }

  const visionRuntime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-image-total',
      provider: { id: '1xm', model: 'gpt-5.6-terra', input_capabilities: { images: true } },
      credentials: [],
      tools: [],
      attachments: ['att_totalimage1234567890123', 'att_totalimage2234567890123', 'att_totalimage3234567890123'].map((id, index) => attachmentRef({
        id,
        turnId: 'turn-image-total',
        name: `photo-${index + 1}.png`,
        mediaType: 'image/png',
        size: 5 * 1024 * 1024,
        maxBytes: 8 * 1024 * 1024,
        sha: String(index + 3),
      })),
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId, options) => {
        inspectCalls.push({ attachmentId, maxBytes: options.maxBytes })
        return { content: { kind: 'binary', encoding: 'base64', data: fiveMiBImage, truncated: false } }
      },
    },
  })
  await visionRuntime.startTurn({ turnId: 'turn-image-total', messages: [{ role: 'user', content: '' }] })
  assert.equal(providerMessages[0][0].content.filter(block => block.type === 'image').length, 2)
  assert.deepEqual(inspectCalls.map(call => call.maxBytes), [5 * 1024 * 1024, 5 * 1024 * 1024, 0])

  const textOnlyRuntime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-image-disabled',
      provider: { id: 'custom', model: 'vision-name-is-ignored', input_capabilities: { images: false } },
      credentials: [],
      tools: [],
      attachments: [attachmentRef({
        id: 'att_disabledimage123456789',
        turnId: 'turn-image-disabled',
        name: 'danger.png',
        mediaType: 'image/png',
        size: 50 * 1024 * 1024,
        maxBytes: 50 * 1024 * 1024,
        sha: '6',
      })],
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId, options) => {
        inspectCalls.push({ attachmentId, maxBytes: options.maxBytes })
        return { content: { kind: 'binary', encoding: 'base64', data: fiveMiBImage, truncated: false } }
      },
    },
  })
  await textOnlyRuntime.startTurn({ turnId: 'turn-image-disabled', messages: [{ role: 'user', content: '' }] })
  assert.equal(inspectCalls.some(call => call.attachmentId === 'att_disabledimage123456789'), false)
  assert.equal(providerMessages.at(-1)[0].content.some(block => block.type === 'image'), false)
  assert.match(providerMessages.at(-1)[0].content[0].text, /当前模型不支持图片输入/)
})

test('runtime reports every omitted image safely within text budget and rejects legacy image data for non-image media', async () => {
  const providerMessages = []
  const inspectCalls = []
  const hugeText = '汉'.repeat(120000)
  const validSmallImage = Buffer.alloc(8, 3).toString('base64')
  const tooLargeForRead = Buffer.alloc(16, 4).toString('base64')
  const payloads = new Map([
    ['att_noticehugetext123456789', { kind: 'text', text: hugeText, truncated: true }],
    ['att_noticetruncated12345678', { kind: 'binary', encoding: 'base64', data: validSmallImage, truncated: true }],
    ['att_noticeinvalid1234567890', { kind: 'binary', encoding: 'base64', data: 'not-canonical-base64!!', truncated: false }],
    ['att_noticeoversize123456789', { kind: 'binary', encoding: 'base64', data: tooLargeForRead, truncated: false }],
    ['att_noticelegacy12345678901', { kind: 'image', data: validSmallImage, truncated: false }],
  ])
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-image-omissions',
      provider: { id: '1xm', model: 'gpt-5.6-terra', input_capabilities: { images: true } },
      credentials: [],
      tools: [],
      attachments: [
        attachmentRef({
          id: 'att_noticehugetext123456789',
          turnId: 'turn-image-omissions',
          name: 'large.txt',
          mediaType: 'text/plain',
          size: 900000,
          maxBytes: 1048576,
          sha: '8',
        }),
        attachmentRef({
          id: 'att_noticetruncated12345678',
          turnId: 'turn-image-omissions',
          name: 'truncated.png',
          mediaType: 'image/png',
          size: 8,
          maxBytes: 1024,
          sha: '9',
        }),
        attachmentRef({
          id: 'att_noticeinvalid1234567890',
          turnId: 'turn-image-omissions',
          name: 'invalid.png',
          mediaType: 'image/png',
          size: 8,
          maxBytes: 1024,
          sha: 'a',
        }),
        attachmentRef({
          id: 'att_noticeoversize123456789',
          turnId: 'turn-image-omissions',
          name: 'oversize.png',
          mediaType: 'image/png',
          size: 16,
          maxBytes: 8,
          sha: 'b',
        }),
        attachmentRef({
          id: 'att_noticelegacy12345678901',
          turnId: 'turn-image-omissions',
          name: 'legacy.bin',
          mediaType: 'application/octet-stream',
          size: 8,
          maxBytes: 1024,
          sha: 'c',
        }),
      ],
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId, options) => {
        inspectCalls.push({ attachmentId, maxBytes: options.maxBytes })
        return { content: payloads.get(attachmentId) }
      },
    },
  })

  await runtime.startTurn({ turnId: 'turn-image-omissions', messages: [{ role: 'user', content: '' }] })

  const content = providerMessages[0][0].content
  const text = content.filter(block => block.type === 'text').map(block => block.text).join('\n')
  assert.equal(content.some(block => block.type === 'image'), false)
  assert.match(text, /truncated\.png:[\s\S]*图片附件已省略，未发送/)
  assert.match(text, /invalid\.png:[\s\S]*图片附件已省略，未发送/)
  assert.match(text, /oversize\.png:[\s\S]*图片附件已省略，未发送/)
  assert.match(text, /legacy\.bin:[\s\S]*二进制附件/)
  assert.match(text, /\[内容已截断\]/)
  assert.ok(Buffer.byteLength(text, 'utf8') <= 256 * 1024, `provider attachment text used ${Buffer.byteLength(text, 'utf8')} bytes`)
  assert.ok(inspectCalls[0].maxBytes > 0)
  assert.deepEqual(inspectCalls.slice(1, 4).map(call => call.maxBytes), [8, 8, 8])
  assert.ok(inspectCalls[4].maxBytes <= 64 * 1024)
  assert.doesNotMatch(text, /not-canonical-base64|\/Users|C:\\|token|credential/)
})

test('runtime reports image total-budget exhaustion instead of silently dropping the omitted image', async () => {
  const providerMessages = []
  const inspectCalls = []
  const fiveMiBImage = Buffer.alloc(5 * 1024 * 1024, 5).toString('base64')
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-image-total-notice',
      provider: { id: '1xm', model: 'gpt-5.6-terra', input_capabilities: { images: true } },
      credentials: [],
      tools: [],
      attachments: ['att_totalnotice1234567890', 'att_totalnotice2234567890', 'att_totalnotice3234567890'].map((id, index) => attachmentRef({
        id,
        turnId: 'turn-image-total-notice',
        name: `total-${index + 1}.png`,
        mediaType: 'image/png',
        size: 5 * 1024 * 1024,
        maxBytes: 8 * 1024 * 1024,
        sha: String(index + 13),
      })),
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId, options) => {
        inspectCalls.push({ attachmentId, maxBytes: options.maxBytes })
        return { content: { kind: 'binary', encoding: 'base64', data: fiveMiBImage, truncated: false } }
      },
    },
  })

  await runtime.startTurn({ turnId: 'turn-image-total-notice', messages: [{ role: 'user', content: '' }] })

  const content = providerMessages[0][0].content
  const text = content.filter(block => block.type === 'text').map(block => block.text).join('\n')
  assert.equal(content.filter(block => block.type === 'image').length, 2)
  assert.deepEqual(inspectCalls.map(call => call.maxBytes), [5 * 1024 * 1024, 5 * 1024 * 1024, 0])
  assert.match(text, /total-3\.png:[\s\S]*图片附件已省略，未发送/)
  assert.ok(Buffer.byteLength(text, 'utf8') <= 256 * 1024)
})

test('runtime renders real Gateway pdf xlsx metadata and safe extraction failure schemas', async () => {
  const providerMessages = []
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const payloads = new Map([
    ['att_pdfreal12345678901234567', { kind: 'pdf_text', text: 'PDF page text', page_count: 2, truncated: true }],
    ['att_xlsxreal1234567890123456', {
      kind: 'spreadsheet_preview',
      sheets: [{ name: 'Data', rows: [['sku', 'qty'], ['A100', 3]] }],
      truncated: true,
    }],
    ['att_metareal1234567890123456', { kind: 'metadata_only', reason: 'unsupported_extraction' }],
    ['att_zipreal12345678901234567', { kind: 'spreadsheet_preview', sheets: [], truncated: true, reason: 'xlsx zip limits exceeded' }],
    ['att_errorreal123456789012345', {
      kind: 'spreadsheet_preview',
      sheets: [],
      truncated: true,
      error: 'boom /Users/private/source.xlsx token=secret-token credential=abc',
    }],
  ])
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-docs',
      provider: { id: 'custom', model: 'text-only', input_capabilities: { images: false } },
      credentials: [],
      tools: [],
      attachments: [...payloads.keys()].map((attachmentId, index) => ({
        attachment_id: attachmentId,
        turn_id: 'turn-docs',
        sanitized_name: ['report.pdf', 'book.xlsx', 'archive.bin', 'bomb.xlsx', 'broken.xlsx'][index],
        media_type: index === 0 ? 'application/pdf' : index === 2 ? 'application/octet-stream' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        size: 128,
        sha256: String(index).repeat(64),
        read: { endpoint: `/agent/worker/turns/turn-docs/attachments/${attachmentId}/inspect`, max_bytes: 1048576 },
      })),
    },
    provider,
    gateway: { inspectAttachment: async (attachmentId) => ({ content: payloads.get(attachmentId) }) },
  })

  await runtime.startTurn({ turnId: 'turn-docs', messages: [{ role: 'user', content: '' }] })

  const text = providerMessages[0][0].content.map(block => block.text).join('\n---\n')
  assert.match(text, /附件 report\.pdf/)
  assert.match(text, /PDF page text/)
  assert.match(text, /2 页/)
  assert.match(text, /附件 book\.xlsx/)
  assert.match(text, /Sheet: Data/)
  assert.match(text, /sku\tqty/)
  assert.match(text, /A100\t3/)
  assert.match(text, /附件 archive\.bin/)
  assert.match(text, /仅提供元数据/)
  assert.match(text, /附件 bomb\.xlsx/)
  assert.match(text, /表格预览已省略/)
  assert.match(text, /附件 broken\.xlsx/)
  assert.match(text, /表格预览失败/)
  assert.doesNotMatch(text, /\/Users|source\.xlsx|secret-token|credential=abc|boom|inspect|token_ref/)
})

test('runtime enforces UTF-8 byte budgets without half-character clipping or extra reads after exhausted budget', async () => {
  const providerMessages = []
  const inspectCalls = []
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const huge = '汉🙂'.repeat(90000)
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-budget',
      provider: { id: 'custom', model: 'text-only', input_capabilities: { images: false } },
      credentials: [],
      tools: [],
      attachments: [
        {
          attachment_id: 'att_budgetone1234567890123',
          turn_id: 'turn-budget',
          sanitized_name: 'big-one.txt',
          media_type: 'text/plain',
          size: 999999,
          sha256: '1'.repeat(64),
          read: { endpoint: '/agent/worker/turns/turn-budget/attachments/att_budgetone1234567890123/inspect', max_bytes: 1048576 },
        },
        {
          attachment_id: 'att_budgettwo1234567890123',
          turn_id: 'turn-budget',
          sanitized_name: 'big-two.txt',
          media_type: 'text/plain',
          size: 999999,
          sha256: '2'.repeat(64),
          read: { endpoint: '/agent/worker/turns/turn-budget/attachments/att_budgettwo1234567890123/inspect', max_bytes: 1048576 },
        },
      ],
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId, options) => {
        inspectCalls.push({ attachmentId, maxBytes: options.maxBytes })
        return { content: { kind: 'text', text: huge, truncated: true } }
      },
    },
  })

  await runtime.startTurn({ turnId: 'turn-budget', messages: [{ role: 'user', content: '' }] })

  const textBlocks = providerMessages[0][0].content.filter(block => block.type === 'text').map(block => block.text)
  const totalBytes = Buffer.byteLength(textBlocks.join(''), 'utf8')
  assert.ok(totalBytes <= 256 * 1024, `text blocks used ${totalBytes} bytes`)
  assert.equal(textBlocks.join('').includes('\uFFFD'), false)
  assert.equal(inspectCalls[1].maxBytes, 0)
  assert.match(textBlocks.join('\n'), /内容已截断|内容已省略/)
})

test('runtime marks spreadsheet local omissions as truncated for sheets rows cells values and sheet names', async () => {
  const providerMessages = []
  const longValue = '值'.repeat(140)
  const longName = 'SheetName'.repeat(12)
  const provider = {
    async *stream({ messages }) {
      providerMessages.push(messages)
      yield { type: 'done' }
    },
  }
  const payloads = new Map([
    ['att_sheetnameomit123456789', [{ name: longName, rows: [['ok']] }]],
    ['att_sheetrowomit1234567890', [{ name: 'Rows', rows: Array.from({ length: 21 }, (_, index) => [`row-${index}`]) }]],
    ['att_sheetcellomit123456789', [{ name: 'Cells', rows: [Array.from({ length: 11 }, (_, index) => `cell-${index}`)] }]],
    ['att_sheetvalueomit12345678', [{ name: 'Values', rows: [[longValue]] }]],
  ])
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-sheets',
      provider: { id: 'custom', model: 'text-only', input_capabilities: { images: false } },
      credentials: [],
      tools: [],
      attachments: [...payloads.keys()].map((id, index) => attachmentRef({
        id,
        turnId: 'turn-sheets',
        name: `wide-${index + 1}.xlsx`,
        mediaType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        sha: String(index + 7),
      })),
    },
    provider,
    gateway: {
      inspectAttachment: async (attachmentId) => ({ content: { kind: 'spreadsheet_preview', sheets: payloads.get(attachmentId), truncated: false } }),
    },
  })

  await runtime.startTurn({ turnId: 'turn-sheets', messages: [{ role: 'user', content: '' }] })

  const text = providerMessages[0][0].content.map(block => block.text).join('\n')
  assert.equal((text.match(/\[内容已截断\]/g) || []).length, 4)
  assert.doesNotMatch(text, /cell-10|row-20/)
  assert.equal(text.includes(longValue), false)
  assert.equal(text.includes(longName), false)
})

test('empty provider stream settles as empty_completion and emits error', async () => {
  const emits = []
  const provider = {
    async *stream() {
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-empty',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async (event) => { emits.push(event) },
      callTool: async () => ({ ok: true }),
    },
  })
  const result = await runtime.startTurn({ turnId: 'turn-empty', messages: [{ role: 'user', content: 'hi' }] })
  assert.equal(result.status, 'empty_completion')
  assert.equal(result.toolRounds, 0)
  assert.match(String(result.error || ''), /空完成|未返回/)
  assert.equal(emits.some((event) => event.type === 'error'), true)
})

test('explicit browser handoff keeps the turn awaiting input after opening a bound page', async () => {
  const calls = []
  const emits = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-browser-handoff',
      session_id: 'session-browser-handoff',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      goal: { goal_id: 'goal:turn-browser-handoff', domain: 'general' },
      tools: [
        { name: 'chrome_ensure_open', description: 'Open browser', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider: {
      async *stream({ toolResults }) {
        if (toolResults.length === 0) {
          yield {
            type: 'tool_call',
            id: 'model-open-login-page',
            name: 'chrome_ensure_open',
            arguments: { url: 'https://seller.example.test/login' },
          }
          return
        }
        yield { type: 'done' }
      },
    },
    gateway: {
      emit: async event => emits.push(event),
      callTool: async toolCall => {
        calls.push(toolCall)
        return {
          ok: true,
          explore_binding: {
            browser_binding_id: 'bb-browser-handoff',
            run_uid: 'explore:turn-browser-handoff',
          },
        }
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-browser-handoff',
    messages: [{ role: 'user', content: '打开 Temu 商家中心登录页，我要在抓虾内手动登录。只打开页面并等待我操作，不执行导出或提交。' }],
  })

  assert.equal(result.status, 'awaiting_input')
  assert.equal(calls.length, 1)
  assert.equal(calls[0].name, 'chrome_ensure_open')
  assert.equal(
    emits.some(event => event.type === 'message_delta' && /等待你操作/.test(event.payload?.delta || '')),
    true,
  )
})

test('onboarding goal deterministically completes observe knowledge and script search when the model stops after opening the browser', async () => {
  const callNames = []
  const emits = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-onboarding-deterministic',
      session_id: 'session-onboarding-deterministic',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      goal: {
        goal_id: 'goal:turn-onboarding-deterministic',
        domain: 'onboarding',
        desired_outcome: '把当前页面沉淀为可复用导出能力',
      },
      tools: [
        { name: 'chrome_ensure_open', description: 'Open browser', parameters: { type: 'object' } },
        { name: 'browser_observe', description: 'Observe page', parameters: { type: 'object' } },
        { name: 'knowledge_search', description: 'Search knowledge', parameters: { type: 'object' } },
        { name: 'scripts_search', description: 'Search scripts', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider: {
      async *stream({ toolResults }) {
        if (toolResults.length === 0) {
          yield { type: 'tool_call', id: 'model-open-browser', name: 'chrome_ensure_open', arguments: {} }
          return
        }
        yield { type: 'done' }
      },
    },
    gateway: {
      emit: async event => emits.push(event),
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'chrome_ensure_open') {
          return {
            ok: true,
            explore_binding: {
              browser_binding_id: 'bb-onboarding',
              run_uid: 'explore:turn-onboarding-deterministic',
            },
          }
        }
        if (toolCall.name === 'browser_observe') {
          assert.deepEqual(toolCall.arguments, { run_uid: 'explore:turn-onboarding-deterministic' })
          return { page: { title: 'Example Seller Center', url: 'https://seller.example.test/products' } }
        }
        if (toolCall.name === 'knowledge_search') {
          assert.match(toolCall.arguments.query, /Example Seller Center|自动导出/)
          return { items: [] }
        }
        if (toolCall.name === 'scripts_search') {
          assert.match(toolCall.arguments.query, /Example Seller Center|自动导出/)
          return { search_token: 'search-onboarding', result_count: 0, returned_count: 0, top_hits: [] }
        }
        throw new Error(`unexpected tool ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-onboarding-deterministic',
    messages: [{ role: 'user', content: '这个页面以后要能自动导出' }],
  })

  assert.equal(result.status, 'awaiting_input')
  assert.deepEqual(callNames, [
    'chrome_ensure_open',
    'browser_observe',
    'knowledge_search',
    'scripts_search',
  ])
  assert.equal(emits.some(event => event.type === 'capability_match'), true)
  assert.equal(emits.some(event => event.type === 'message_delta' && /探查结果|选择/.test(event.payload?.delta || '')), true)
})

test('one-off onboarding continuation completes without rerunning exploration or calling the model', async () => {
  const emits = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-onboarding-one-off',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      goal: { goal_id: 'goal:turn-onboarding-one-off', domain: 'onboarding' },
      onboarding: { review_state: 'one_off_completed' },
      explore_review: { review_id: 'review-one-off', state: 'one_off_completed', choice: 'one_off' },
      tools: [],
      attachments: [],
    },
    provider: {
      async *stream() {
        throw new Error('provider must not run after one-off completion')
      },
    },
    gateway: { emit: async event => emits.push(event) },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-onboarding-one-off',
    messages: [{ role: 'user', content: '本次任务结束' }],
  })

  assert.equal(result.status, 'completed')
  assert.equal(result.toolRounds, 0)
  assert.equal(emits.some(event => event.type === 'message_delta' && /未创建|未安装/.test(event.payload?.delta || '')), true)
})

test('solidify onboarding continuation auto-validates the drafted artifact and stops at install approval', async () => {
  const callNames = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-onboarding-solidify',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      goal: { goal_id: 'goal:turn-onboarding-solidify', domain: 'onboarding' },
      onboarding: { review_state: 'reviewing_adapter' },
      explore_review: {
        review_id: 'review-solidify',
        state: 'reviewing_adapter',
        choice: 'solidify',
        target_summary: '没有匹配能力',
        site_summary: 'Example Seller Center https://seller.example.test/products',
        observed_constraints: ['日期范围输入', '导出按钮'],
      },
      tools: [
        { name: 'author_draft_adapter', description: 'Draft adapter', parameters: { type: 'object' } },
        { name: 'author_validate_adapter', description: 'Validate adapter', parameters: { type: 'object' } },
        { name: 'author_install_adapter', description: 'Install adapter', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider: {
      async *stream({ toolResults, tools, toolChoice, systemPrompt }) {
        assert.deepEqual(tools.map(tool => tool.name), [
          'author_draft_adapter',
          'author_validate_adapter',
          'author_install_adapter',
        ])
        if (toolResults.length === 0) {
          assert.equal(toolChoice, 'required')
          assert.match(systemPrompt, /Example Seller Center/)
          assert.match(systemPrompt, /manifest\.yaml/)
          assert.match(systemPrompt, /scripts\/<task>\.js/)
          assert.match(systemPrompt, /README\.md.*禁止|禁止.*README\.md/s)
          yield {
            type: 'tool_call',
            id: 'draft-solidified-adapter',
            name: 'author_draft_adapter',
            arguments: {
              files: {
                'manifest.yaml': 'id: seller-example\nname: Seller Example\nversion: 0.1.0\ntasks: []\n',
              },
            },
          }
          return
        }
        yield { type: 'done' }
      },
    },
    gateway: {
      emit: async () => {},
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'author_draft_adapter') return { artifact_ref: 'artifact-solidify' }
        if (toolCall.name === 'author_validate_adapter') {
          assert.equal(toolCall.arguments.artifact_ref, 'artifact-solidify')
          return { artifact_ref: 'artifact-solidify', valid: true }
        }
        if (toolCall.name === 'author_install_adapter') {
          assert.deepEqual(toolCall.arguments, { artifact_ref: 'artifact-solidify', install_mode: 'copy' })
          return { status: 'awaiting_approval', approval_id: 'approval-install' }
        }
        throw new Error(`unexpected tool ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-onboarding-solidify',
    messages: [{ role: 'user', content: '固化为抓虾脚本' }],
  })

  assert.equal(result.status, 'awaiting_approval')
  assert.deepEqual(callNames, [
    'author_draft_adapter',
    'author_validate_adapter',
    'author_install_adapter',
  ])
})

test('scripts_search without model text emits top-hit summary then completes', async () => {
  const emits = []
  let round = 0
  const provider = {
    async *stream({ toolResults }) {
      round += 1
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-search', name: 'scripts_search', arguments: { query: 'temu goods' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-search-summary',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async (event) => { emits.push(event) },
      callTool: async () => ({
        search_token: 'tok-search',
        result_count: 3,
        returned_count: 2,
        truncated: true,
        top_hits: [
          { adapter_id: 'temu', adapter_name: 'Temu', task_id: 'goods_data', task_name: '商品数据', score: 90 },
          { adapter_id: 'temu', adapter_name: 'Temu', task_id: 'goods_traffic_list', task_name: '流量列表', score: 80 },
        ],
        results: [
          { adapter_id: 'temu', task_id: 'goods_data', task_name: '商品数据' },
          { adapter_id: 'temu', task_id: 'goods_traffic_list', task_name: '流量列表' },
        ],
      }),
    },
  })
  // Search-only intent: should not force execute continuation.
  const result = await runtime.startTurn({
    turnId: 'turn-search-summary',
    messages: [{ role: 'user', content: '只搜索 Temu 有哪些脚本，不要执行' }],
  })
  assert.equal(result.status, 'completed')
  assert.equal(result.toolRounds, 1)
  assert.equal(round, 2)
  const toolResult = emits.find((event) => event.type === 'tool_result')
  assert.ok(toolResult)
  assert.equal(toolResult.payload.result_count, 3)
  assert.equal(toolResult.payload.top_hits.length, 2)
  const deltas = emits.filter((event) => event.type === 'message_delta').map((event) => event.payload?.delta || event.delta || '').join('')
  assert.match(deltas, /goods_data/)
  assert.match(deltas, /命中/)
})

test('execute intent after search auto-chains inspect and run', async () => {
  const emits = []
  const callNames = []
  const provider = {
    async *stream({ toolResults }) {
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-search', name: 'scripts_search', arguments: { query: 'temu goods_data' } }
        return
      }
      // Model stalls after search — worker must auto-chain.
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-exec-continue',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async (event) => { emits.push(event) },
      callTool: async (toolCall) => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok',
            result_count: 1,
            returned_count: 1,
            top_hits: [{
              adapter_id: 'temu',
              task_id: 'goods_data',
              adapter_name: 'Temu',
              task_name: '商品数据',
              capability_atom: temuGoodsAtom(),
            }],
            results: [{ adapter_id: 'temu', task_id: 'goods_data', capability_atom: temuGoodsAtom() }],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          assert.equal(toolCall.arguments.adapter_id, 'temu')
          assert.equal(toolCall.arguments.task_id, 'goods_data')
          return {
            capability_ref: 'cap-1',
            params: [
              { id: 'mode', default: 'new' },
              { id: 'time_range', default: '' },
            ],
          }
        }
        if (toolCall.name === 'scripts_run') {
          assert.equal(toolCall.arguments.capability_ref, 'cap-1')
          assert.equal(toolCall.arguments.params.mode, 'current')
          assert.equal(toolCall.arguments.params.time_range, '近7日')
          return { status: 'completed', success: true, terminal: true, run_ref: 'runref-1' }
        }
        return { ok: true }
      },
    },
  })
  const result = await runtime.startTurn({
    turnId: 'turn-exec-continue',
    messages: [{ role: 'user', content: '导出 Temu 近7天商品数据 goods_data，mode=current、time_range=近7日' }],
  })
  assert.equal(result.status, 'completed')
  assert.equal(result.toolRounds, 3)
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
  const names = emits.filter((e) => e.type === 'tool_call').map((e) => e.payload?.name)
  assert.ok(names.includes('scripts_search'))
  assert.ok(names.includes('scripts_inspect'))
  assert.ok(names.includes('scripts_run'))
})

test('execute intent maps natural near-seven-day wording to a goods traffic list parameter', async () => {
  const callNames = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-temu-goods-traffic-list',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      capability_match: {
        fit: 'fully_satisfies',
        capability_id: 'script:temu/goods_traffic_list',
        matches: [{ capability_id: 'script:temu/goods_traffic_list' }],
      },
      attachments: [],
    },
    provider: {
      async *stream({ toolResults }) {
        if (!toolResults.length) {
          yield { type: 'tool_call', id: 'call-goods-traffic-search', name: 'scripts_search', arguments: { query: 'Temu 商品流量 导出' } }
          return
        }
        yield { type: 'done' }
      },
    },
    gateway: {
      emit: async () => {},
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-goods-traffic',
            result_count: 1,
            returned_count: 1,
            top_hits: [{
              adapter_id: 'temu',
              task_id: 'goods_traffic_list',
              capability_atom: { capability_id: 'script:temu/goods_traffic_list' },
            }],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          return {
            capability_ref: 'cap-goods-traffic',
            params: [{ id: 'list_time_range', default: '' }],
          }
        }
        if (toolCall.name === 'scripts_run') {
          assert.deepEqual(toolCall.arguments.params, { list_time_range: '近7日' })
          return { status: 'completed', success: true, terminal: true, run_ref: 'run-goods-traffic' }
        }
        throw new Error(`unexpected tool ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-temu-goods-traffic-list',
    messages: [{ role: 'user', content: '导出 Temu 近7天商品流量' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
})

test('auto execute delegates missing required params to Gateway input pause', async () => {
  const emits = []
  const callNames = []
  const provider = {
    async *stream({ toolResults }) {
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-search-required', name: 'scripts_search', arguments: { query: 'temu goods_data' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-exec-needs-input',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-required',
            result_count: 1,
            returned_count: 1,
            top_hits: [{ adapter_id: 'temu', task_id: 'goods_data', capability_atom: temuGoodsAtom() }],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          return {
            capability_ref: 'cap-required',
            params: [
              { id: 'mode', type: 'radio', default: 'new' },
              { id: 'cloud_path', type: 'text', required: true, label: '云盘路径' },
            ],
          }
        }
        if (toolCall.name === 'scripts_run') {
          assert.equal(toolCall.arguments.capability_ref, 'cap-required')
          assert.deepEqual(toolCall.arguments.params, { mode: 'new' })
          assert.doesNotMatch(JSON.stringify(toolCall.arguments), /__agent_auto__/)
          return {
            status: 'awaiting_input',
            input_state: 'awaiting_input',
            missing_required: ['cloud_path'],
            message: '需要补充云盘路径后再确认执行。',
          }
        }
        throw new Error(`unexpected tool call: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-exec-needs-input',
    messages: [{ role: 'user', content: '执行 Temu 商品数据' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
  const runResult = emits.find(event => event.type === 'tool_result' && event.payload?.name === 'scripts_run')
  assert.equal(runResult?.payload?.result?.status, 'awaiting_input')
  const text = emits.filter(event => event.type === 'message_delta').map(event => event.payload?.delta || '').join('')
  assert.match(text, /云盘路径/)
  assert.doesNotMatch(text, /__agent_auto__/)
})

test('semir style-code request carries extracted item code into the input-pause run call', async () => {
  const callNames = []
  const runCalls = []
  const provider = {
    async *stream({ toolResults }) {
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-semir-search', name: 'scripts_search', arguments: { query: '森马云盘图片下载' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-semir-style-code',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async () => {},
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-semir',
            result_count: 1,
            returned_count: 1,
            top_hits: [{
              adapter_id: 'semir-cloud-drive',
              task_id: 'batch_image_download',
              adapter_name: '森马云盘图片工具',
              task_name: '批量下载图片并打包',
              capability_atom: semirDownloadAtom(),
            }],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          return {
            capability_ref: 'cap-semir',
            params: [
              { id: 'mode', type: 'radio', default: 'current' },
              { id: 'cloud_path', type: 'text', required: true, label: '云盘路径' },
              { id: 'item_codes', type: 'textarea', required: true, label: '款号或款色编码' },
              { id: 'duplicate_mode', type: 'select', default: 'first_per_stem' },
            ],
          }
        }
        if (toolCall.name === 'scripts_run') {
          runCalls.push(toolCall)
          return {
            status: 'awaiting_input',
            input_state: 'awaiting_input',
            missing_required: ['cloud_path'],
          }
        }
        throw new Error(`unexpected tool call: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-semir-style-code',
    messages: [{ role: 'user', content: '用森马云盘下载这个款号：208326102205 的图片' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
  assert.equal(runCalls.length, 1)
  assert.equal(runCalls[0].arguments.capability_ref, 'cap-semir')
  assert.deepEqual(runCalls[0].arguments.params, {
    mode: 'current',
    item_codes: '208326102205',
    duplicate_mode: 'first_per_stem',
  })
  assert.doesNotMatch(JSON.stringify(runCalls[0].arguments), /__agent_auto__|\/Users|C:\\/)
})

test('analysis intent reads the selected same-session output before asking the model to report', async () => {
  const sequence = []
  const toolCalls = []
  const emitted = []
  const provider = {
    async *stream({ toolResults }) {
      sequence.push('provider')
      assert.equal(toolResults.length, 2)
      yield { type: 'message', content: '基于该结果的预览，SKU A 需要关注。' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-analysis-good',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'data_list_outputs', description: 'List', parameters: { type: 'object' } },
        { name: 'data_preview_table', description: 'Preview', parameters: { type: 'object' } },
        { name: 'data_summarize_output', description: 'Summarize', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async event => { emitted.push(event); sequence.push(`emit:${event.type}`) },
      callTool: async toolCall => {
        toolCalls.push(toolCall)
        sequence.push(`tool:${toolCall.name}`)
        if (toolCall.name === 'data_list_outputs') {
          return { output: { outputs: [{ output_ref: 'outref-session-good', filename: 'goods.xlsx', kind: 'sheet' }] } }
        }
        if (toolCall.name === 'data_preview_table') {
          assert.deepEqual(toolCall.arguments, { output_ref: 'outref-session-good', max_rows: 20 })
          return { output: { fields: ['sku', 'sales'], rows: [{ sku: 'A', sales: 8 }], row_count: 1 } }
        }
        throw new Error(`unexpected analysis tool: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-analysis-good',
    messages: [{ role: 'user', content: '分析此结果（output_ref: outref-session-good）。' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(toolCalls.map(call => call.name), ['data_list_outputs', 'data_preview_table'])
  assert.ok(sequence.indexOf('tool:data_preview_table') < sequence.indexOf('provider'))
  assert.deepEqual(
    emitted.find(event => event.type === 'analysis_source')?.payload,
    { output_ref: 'outref-session-good', filename: 'goods.xlsx', kind: 'sheet' },
  )
})

test('analysis intent rejects raw paths or absent previews before a model can invent row claims', async () => {
  const emitted = []
  let providerCalls = 0
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-analysis-blocked',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'data_list_outputs', description: 'List', parameters: { type: 'object' } },
        { name: 'data_preview_table', description: 'Preview', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider: {
      async *stream() {
        providerCalls += 1
        yield { type: 'message', content: '虚构的行级结论' }
      },
    },
    gateway: {
      emit: async event => { emitted.push(event) },
      callTool: async () => { throw new Error('raw path must not reach data tools') },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-analysis-blocked',
    messages: [{ role: 'user', content: '分析此结果：/Users/alice/export.xlsx' }],
  })

  assert.equal(result.status, 'completed')
  assert.equal(providerCalls, 0)
  const text = emitted.filter(event => event.type === 'message_delta').map(event => event.payload?.delta || '').join('')
  assert.match(text, /无法读取/)
  assert.doesNotMatch(text, /Users|export\.xlsx|虚构/)
})

test('blocked continuation hydrates completed script and analyzes persisted output without rerun', async () => {
  const toolCalls = []
  const provider = {
    async *stream({ toolResults }) {
      assert.equal(toolResults.length, 2)
      yield { type: 'message', content: '已基于现有结果完成分析。' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-continuation',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
        { name: 'data_list_outputs', description: 'List', parameters: { type: 'object' } },
        { name: 'data_preview_table', description: 'Preview', parameters: { type: 'object' } },
        { name: 'data_summarize_output', description: 'Summarize', parameters: { type: 'object' } },
      ],
      continuation_state: {
        parent_goal_id: 'goal:parent',
        completed_steps: ['scripts.run'],
        output_refs: ['outref-parent-result'],
      },
    },
    provider,
    gateway: {
      emit: async () => {},
      callTool: async toolCall => {
        toolCalls.push(toolCall)
        if (toolCall.name === 'data_list_outputs') {
          return { output: { outputs: [{ output_ref: 'outref-parent-result', filename: 'goods.json', kind: 'json' }] } }
        }
        if (toolCall.name === 'data_preview_table') {
          return { output: { fields: ['sku'], rows: [{ sku: 'A' }], row_count: 1 } }
        }
        throw new Error(`unexpected tool on continuation: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-continuation',
    messages: [{ role: 'user', content: '继续' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(toolCalls.map(call => call.name), ['data_list_outputs', 'data_preview_table'])
})

test('blocked continuation does not offer scripts tools to provider while preserving data analysis', async () => {
  const offeredToolNames = []
  const toolCalls = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-continuation-filter-tools',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
        { name: 'data_list_outputs', description: 'List', parameters: { type: 'object' } },
        { name: 'data_preview_table', description: 'Preview', parameters: { type: 'object' } },
      ],
      continuation_state: {
        parent_goal_id: 'goal:parent',
        completed_steps: ['scripts.run'],
        output_refs: ['outref-filter-result'],
      },
    },
    provider: {
      async *stream({ tools, toolResults }) {
        offeredToolNames.push(...tools.map(tool => tool.name))
        assert.equal(toolResults.length, 2)
        yield { type: 'message', content: 'done' }
      },
    },
    gateway: {
      emit: async () => {},
      callTool: async toolCall => {
        toolCalls.push(toolCall)
        if (toolCall.name === 'data_list_outputs') {
          return { output: { outputs: [{ output_ref: 'outref-filter-result', filename: 'goods.json', kind: 'json' }] } }
        }
        if (toolCall.name === 'data_preview_table') {
          return { output: { fields: ['sku'], rows: [{ sku: 'A' }], row_count: 1 } }
        }
        throw new Error(`unexpected tool: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-continuation-filter-tools',
    messages: [{ role: 'user', content: '继续' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(toolCalls.map(call => call.name), ['data_list_outputs', 'data_preview_table'])
  assert.equal(offeredToolNames.includes('scripts_search'), false)
  assert.equal(offeredToolNames.includes('scripts_inspect'), false)
  assert.equal(offeredToolNames.includes('scripts_run'), false)
  assert.equal(offeredToolNames.includes('data_preview_table'), true)
})

test('blocked continuation rejects provider-emitted scripts tool calls without dispatch', async () => {
  const toolCalls = []
  const emitted = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-continuation-reject-script',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
        { name: 'data_list_outputs', description: 'List', parameters: { type: 'object' } },
        { name: 'data_preview_table', description: 'Preview', parameters: { type: 'object' } },
      ],
      continuation_state: {
        parent_goal_id: 'goal:parent',
        completed_steps: ['scripts.run'],
        output_refs: ['outref-reject-result'],
      },
    },
    provider: {
      async *stream({ toolResults }) {
        if (toolResults.length === 2) {
          yield { type: 'tool_call', id: 'malicious-rerun', name: 'scripts_run', arguments: { capability_ref: 'cap', params: {} } }
          return
        }
        yield { type: 'message', content: 'unexpected' }
      },
    },
    gateway: {
      emit: async event => emitted.push(event),
      callTool: async toolCall => {
        toolCalls.push(toolCall)
        if (toolCall.name === 'data_list_outputs') {
          return { output: { outputs: [{ output_ref: 'outref-reject-result', filename: 'goods.json', kind: 'json' }] } }
        }
        if (toolCall.name === 'data_preview_table') {
          return { output: { fields: ['sku'], rows: [{ sku: 'A' }], row_count: 1 } }
        }
        throw new Error(`scripts tool must not dispatch: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-continuation-reject-script',
    messages: [{ role: 'user', content: '继续' }],
  })

  assert.equal(result.status, 'error')
  assert.deepEqual(toolCalls.map(call => call.name), ['data_list_outputs', 'data_preview_table'])
  assert.match(emitted.map(event => event.payload?.message || event.payload?.delta || '').join(''), /new run|重新发起|独立/)
})

test('blocked continuation without output ref blocks and does not execute scripts', async () => {
  const toolCalls = []
  const emitted = []
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-continuation-missing-output',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
        { name: 'data_list_outputs', description: 'List', parameters: { type: 'object' } },
      ],
      continuation_state: {
        parent_goal_id: 'goal:parent',
        completed_steps: ['scripts.run'],
        output_refs: [],
      },
    },
    provider: {
      async *stream() {
        throw new Error('provider should not be called without continuation output')
      },
    },
    gateway: {
      emit: async event => emitted.push(event),
      callTool: async toolCall => {
        toolCalls.push(toolCall)
        throw new Error(`unexpected tool: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-continuation-missing-output',
    messages: [{ role: 'user', content: '继续' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(toolCalls, [])
  assert.match(emitted.map(event => event.payload?.delta || '').join(''), /无法继续分析/)
})

test('plan-first broker selects Semir download hit over higher keyword-score upload hit', async () => {
  const emits = []
  const callNames = []
  const inspected = []
  const provider = {
    async *stream({ toolResults }) {
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-search', name: 'scripts_search', arguments: { query: '森马云盘 款号 下载 图片' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-plan-first-semir',
      session_id: 'session-plan-first',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-plan',
            result_count: 2,
            returned_count: 2,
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
              {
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
              },
            ],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          inspected.push(toolCall.arguments)
          assert.equal(toolCall.arguments.adapter_id, 'semir-cloud-drive')
          assert.equal(toolCall.arguments.task_id, 'batch_image_download')
          return {
            capability_ref: 'cap-plan-semir',
            params: [
              { id: 'mode', type: 'radio', default: 'current' },
              { id: 'cloud_path', type: 'text', required: true, label: '云盘路径' },
              { id: 'item_codes', type: 'textarea', required: true, label: '款号或款色编码' },
            ],
          }
        }
        if (toolCall.name === 'scripts_run') {
          assert.equal(toolCall.arguments.capability_ref, 'cap-plan-semir')
          assert.equal(toolCall.arguments.params.item_codes, '208326102205')
          return { status: 'awaiting_input', input_state: 'awaiting_input', missing_required: ['cloud_path'] }
        }
        throw new Error(`unexpected tool call ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-plan-first-semir',
    messages: [{ id: 'msg-plan-first', role: 'user', content: '帮我在森马云盘找款号 208326102205，下载模拍原图和平拍原图两个文件夹' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
  assert.equal(inspected.length, 1)
  const intentEvent = emits.find(event => event.type === 'intent_plan')
  assert.equal(Boolean(intentEvent), true)
  assert.equal(intentEvent.payload.intent.intent_id, 'intent-turn-plan-first-semir')
  assert.equal(intentEvent.payload.intent.session_id, 'session-plan-first')
  assert.equal(intentEvent.payload.intent.turn_id, 'turn-plan-first-semir')
  assert.deepEqual(intentEvent.payload.intent.source_message_ids, ['msg-plan-first'])
  assert.equal(emits.some(event => event.type === 'capability_match'), true)
})

test('plan-first broker does not auto-run partially satisfied capabilities', async () => {
  const callNames = []
  const emits = []
  const provider = {
    async *stream({ toolResults }) {
      if (toolResults.length === 0) {
        yield {
          type: 'tool_call',
          id: 'call-search-partial',
          name: 'scripts_search',
          arguments: { query: '下载森马云盘款号 208326102205 并生成评分报告' },
        }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-plan-partial',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      attachments: [],
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-partial',
            result_count: 1,
            returned_count: 1,
            top_hits: [{
              adapter_id: 'semir-cloud-drive',
              task_id: 'batch_image_download',
              score: 10,
              capability_atom: {
                ...semirDownloadAtom(),
              },
            }],
          }
        }
        throw new Error(`partial fit must not call ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-plan-partial',
    messages: [{ role: 'user', content: '下载森马云盘款号 208326102205 的模拍原图，并自动生成主图评分报告' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search'])
  const match = emits.find(event => event.type === 'capability_match')
  assert.equal(match.payload.fit.fit, 'partially_satisfies')
  assert.equal(match.payload.fit.next_action, 'ask_user')
  assert.equal(emits.some(event => event.type === 'message_delta' && /部分|探查|确认/.test(event.delta)), true)
})

test('pending awaiting_input routes item code to approval params without scripts_search', async () => {
  const calls = []
  const emits = []
  const provider = {
    async *stream() {
      throw new Error('provider must not be called for pending input continuation')
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-pending-input',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
      pending_intent: {
        state: 'awaiting_input',
        approval_id: 'ap-pending-input',
        missing_inputs: ['item_codes'],
      },
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      updateApprovalParamsForTurn: async (turnId, approvalId, params) => {
        calls.push({ turnId, approvalId, params })
        return { message: '参数已更新' }
      },
      callTool: async toolCall => {
        throw new Error(`scripts_search must not run for pending continuation: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-pending-input',
    messages: [{ role: 'user', content: '208326102205' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(calls, [{
    turnId: 'turn-pending-input',
    approvalId: 'ap-pending-input',
    params: { item_codes: '208326102205' },
  }])
  assert.equal(emits.some(event => event.type === 'message_delta'), true)
})

test('pending awaiting_approval routes continue to approval decision without scripts_search', async () => {
  const decisions = []
  const provider = {
    async *stream() {
      throw new Error('provider must not be called for pending approval continuation')
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-pending-approval',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
      pending_intent: {
        state: 'awaiting_approval',
        approval_id: 'ap-pending-approval',
      },
    },
    provider,
    gateway: {
      emit: async () => {},
      decideApprovalForTurn: async (turnId, approvalId, decision) => {
        decisions.push({ turnId, approvalId, decision })
        return { message: '已提交确认' }
      },
      callTool: async toolCall => {
        throw new Error(`scripts_search must not run for pending continuation: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-pending-approval',
    messages: [{ role: 'user', content: '继续执行' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(decisions, [{
    turnId: 'turn-pending-approval',
    approvalId: 'ap-pending-approval',
    decision: 'allow_once',
  }])
})

test('pending awaiting_approval routes parameter changes to update params without scripts_search', async () => {
  const updates = []
  const provider = {
    async *stream() {
      throw new Error('provider must not be called for pending approval param update')
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-pending-approval-edit',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [{ name: 'scripts_search', description: 'Search', parameters: { type: 'object' } }],
      attachments: [],
      pending_intent: {
        state: 'awaiting_approval',
        approval_id: 'ap-pending-approval-edit',
      },
    },
    provider,
    gateway: {
      emit: async () => {},
      updateApprovalParamsForTurn: async (turnId, approvalId, params) => {
        updates.push({ turnId, approvalId, params })
        return { message: '参数已更新' }
      },
      callTool: async toolCall => {
        throw new Error(`scripts_search must not run for pending continuation: ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-pending-approval-edit',
    messages: [{ role: 'user', content: '改成款号 208326102206' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(updates, [{
    turnId: 'turn-pending-approval-edit',
    approvalId: 'ap-pending-approval-edit',
    params: { item_codes: '208326102206' },
  }])
})

test('worker rebinds a stale bootstrap capability match to the exact search result', async () => {
  const callNames = []
  const emits = []
  const provider = {
    async *stream({ toolResults }) {
      if (!toolResults.length) {
        yield { type: 'tool_call', id: 'call-authoritative-search', name: 'scripts_search', arguments: { query: 'Temu 商品数据导出' } }
        return
      }
      yield { type: 'done' }
    },
  }
  const runtime = createWorkerRuntime({
    bootstrap: {
      turnId: 'turn-gateway-match-authority',
      provider: { id: '1xm', model: 'gpt-5.6-terra' },
      credentials: [],
      tools: [
        { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
        { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
        { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
      ],
      capability_match: {
        fit: 'fully_satisfies',
        capability_id: 'script:semir-cloud-drive/batch_image_download',
        confidence: 0.94,
        matches: [{
          capability_id: 'script:semir-cloud-drive/batch_image_download',
          label: '森马云盘图片下载',
          reason: 'Gateway matched Semir capability',
        }],
        missing_capabilities: [],
        requires_approval: false,
      },
      attachments: [],
    },
    provider,
    gateway: {
      emit: async event => { emits.push(event) },
      callTool: async toolCall => {
        callNames.push(toolCall.name)
        if (toolCall.name === 'scripts_search') {
          return {
            search_token: 'tok-gateway-mismatch',
            result_count: 1,
            returned_count: 1,
            top_hits: [{
              adapter_id: 'temu',
              task_id: 'goods_data',
              adapter_name: 'Temu',
              task_name: '商品数据',
              capability_atom: temuGoodsAtom(),
            }],
          }
        }
        if (toolCall.name === 'scripts_inspect') {
          assert.equal(toolCall.arguments.adapter_id, 'temu')
          assert.equal(toolCall.arguments.task_id, 'goods_data')
          return { capability_ref: 'cap-temu-goods', params: [] }
        }
        if (toolCall.name === 'scripts_run') {
          assert.equal(toolCall.arguments.capability_ref, 'cap-temu-goods')
          return { status: 'awaiting_approval', run_ref: 'run-temu-goods' }
        }
        throw new Error(`unexpected tool ${toolCall.name}`)
      },
    },
  })

  const result = await runtime.startTurn({
    turnId: 'turn-gateway-match-authority',
    messages: [{ role: 'user', content: '导出 Temu 近7天商品数据' }],
  })

  assert.equal(result.status, 'completed')
  assert.deepEqual(callNames, ['scripts_search', 'scripts_inspect', 'scripts_run'])
  const match = emits.find(event => event.type === 'capability_match')
  assert.match(match?.payload?.summary || '', /本轮脚本搜索结果/)
})

test('malformed gateway capability match fails closed instead of local scorer fallback', async () => {
  for (const scenario of [
    {
      name: 'unknown fit',
      capability_match: {
        fit: 'surprisingly_good',
        capability_id: 'script:temu/goods_data',
        matches: [{ capability_id: 'script:temu/goods_data' }],
      },
    },
    {
      name: 'full fit without capability id',
      capability_match: {
        fit: 'fully_satisfies',
        matches: [],
      },
    },
  ]) {
    const callNames = []
    const emits = []
    const provider = {
      async *stream({ toolResults }) {
        if (!toolResults.length) {
          yield { type: 'tool_call', id: `call-${scenario.name}`, name: 'scripts_search', arguments: { query: 'Temu 商品数据导出' } }
          return
        }
        yield { type: 'done' }
      },
    }
    const runtime = createWorkerRuntime({
      bootstrap: {
        turnId: `turn-malformed-${scenario.name.replace(/\W+/g, '-')}`,
        provider: { id: '1xm', model: 'gpt-5.6-terra' },
        credentials: [],
        tools: [
          { name: 'scripts_search', description: 'Search', parameters: { type: 'object' } },
          { name: 'scripts_inspect', description: 'Inspect', parameters: { type: 'object' } },
          { name: 'scripts_run', description: 'Run', parameters: { type: 'object' } },
        ],
        capability_match: scenario.capability_match,
        attachments: [],
      },
      provider,
      gateway: {
        emit: async event => { emits.push(event) },
        callTool: async toolCall => {
          callNames.push(toolCall.name)
          if (toolCall.name === 'scripts_search') {
            return {
              search_token: `tok-${scenario.name}`,
              result_count: 1,
              returned_count: 1,
              top_hits: [{
                adapter_id: 'temu',
                task_id: 'goods_data',
                adapter_name: 'Temu',
                task_name: '商品数据',
                capability_atom: temuGoodsAtom(),
              }],
            }
          }
          throw new Error(`Malformed Gateway match must not fall back to ${toolCall.name}`)
        },
      },
    })

    const result = await runtime.startTurn({
      turnId: `turn-malformed-${scenario.name.replace(/\W+/g, '-')}`,
      messages: [{ role: 'user', content: '导出 Temu 近7天商品数据' }],
    })

    assert.equal(result.status, 'completed', scenario.name)
    assert.deepEqual(callNames, ['scripts_search'], scenario.name)
    assert.equal(emits.some(event => event.type === 'tool_call' && event.payload?.name === 'scripts_inspect'), false, scenario.name)
    assert.equal(emits.some(event => event.type === 'tool_call' && event.payload?.name === 'scripts_run'), false, scenario.name)
    assert.equal(emits.some(event => event.type === 'message_delta' && /Gateway|格式|能力/.test(event.delta || event.payload?.delta || '')), true, scenario.name)
  }
})
