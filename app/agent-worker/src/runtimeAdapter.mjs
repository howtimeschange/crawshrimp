const FORBIDDEN_TOOL_NAMES = new Set([
  'shell',
  'sh',
  'bash',
  'powershell',
  'read',
  'write',
  'edit',
  'read_file',
  'write_file',
  'edit_file',
  'read-file',
  'write-file',
  'edit-file',
  'readfile',
  'writefile',
  'editfile',
  'pi-coding-agent',
  'pi_coding_agent',
])
const TOOL_ROUND_LIMIT = 12
const ATTACHMENT_TEXT_LIMIT = 64 * 1024
const ATTACHMENT_TOTAL_TEXT_LIMIT = 256 * 1024
const ATTACHMENT_NOTICE_RESERVE = 2 * 1024
const ATTACHMENT_IMAGE_LIMIT = 8 * 1024 * 1024
const ATTACHMENT_TOTAL_IMAGE_LIMIT = 10 * 1024 * 1024

function normalizeToolName(name) {
  return String(name || '').normalize('NFKC').trim().toLowerCase()
}

function validateToolName(name) {
  const raw = String(name || '')
  const canonical = normalizeToolName(raw)
  if (canonical.split('_').some((segment) => FORBIDDEN_TOOL_NAMES.has(segment)) || FORBIDDEN_TOOL_NAMES.has(canonical)) {
    throw new Error(`Forbidden tool name: ${name}`)
  }
  if (raw !== canonical || !/^[a-z][a-z0-9_]{0,127}$/.test(raw)) {
    throw new Error(`Invalid tool name: ${name}`)
  }
}

function isAbortError(error) {
  return error?.name === 'AbortError' || /aborted/i.test(String(error?.message || error))
}

function normalizeToolCallEvent(event) {
  if (event?.type === 'tool_call') {
    return { id: event.id, name: event.name, arguments: event.arguments || {} }
  }
  if (event?.type === 'toolcall_end' && event.toolCall) {
    return {
      id: event.toolCall.id,
      name: event.toolCall.name,
      arguments: event.toolCall.arguments || {},
    }
  }
  return undefined
}

function firstStringField(event, fields) {
  for (const field of fields) {
    if (Object.prototype.hasOwnProperty.call(event || {}, field) && event[field] !== undefined && event[field] !== null) {
      return String(event[field])
    }
  }
  return undefined
}

function normalizeAssistantTextDeltaEvent(event) {
  const type = String(event?.type || '')
  if (type === 'text_delta') return firstStringField(event, ['delta', 'text', 'content'])
  if (type === 'message' || type === 'assistant_message') return firstStringField(event, ['delta', 'text', 'content'])
  return undefined
}

function validateCredentialSelection(input) {
  const credentials = Array.isArray(input.credentials) ? input.credentials : []
  const credentialRef = input.provider?.credentialRef
  if (!credentialRef) {
    if (credentials.length > 0) {
      throw new Error('Bootstrap credentials require provider.credentialRef')
    }
    return { credentials, selectedCredential: undefined }
  }
  if (credentials.length !== 1) {
    throw new Error('Bootstrap must include exactly one selected credential')
  }
  const [selectedCredential] = credentials
  if (selectedCredential?.id !== credentialRef) {
    throw new Error('Bootstrap credentialRef must match the supplied credential id')
  }
  return { credentials, selectedCredential }
}

function validateAttachmentRef(ref = {}, turnId = '') {
  const serialized = JSON.stringify(ref)
  if (/(^|")(\w*path\w*)"\s*:/.test(serialized)) {
    throw new Error('Bootstrap attachment refs must not include filesystem path fields')
  }
  const attachmentId = String(ref.attachment_id || '')
  if (!/^att_[A-Za-z0-9_-]{20,}$/.test(attachmentId)) {
    throw new Error('Bootstrap attachment id is invalid')
  }
  const refTurnId = String(ref.turn_id || '')
  if (turnId && refTurnId && refTurnId !== String(turnId)) {
    throw new Error('Bootstrap attachment turn binding mismatch')
  }
  const read = ref.read && typeof ref.read === 'object' ? ref.read : {}
  if (!String(read.endpoint || '').startsWith(`/agent/worker/turns/${encodeURIComponent(refTurnId || turnId)}/attachments/${encodeURIComponent(attachmentId)}/inspect`)) {
    throw new Error('Bootstrap attachment read endpoint is invalid')
  }
  return {
    attachment_id: attachmentId,
    session_id: String(ref.session_id || ''),
    turn_id: refTurnId || String(turnId || ''),
    sanitized_name: String(ref.sanitized_name || ''),
    media_type: String(ref.media_type || ''),
    size: Math.max(0, Number(ref.size || 0) || 0),
    sha256: String(ref.sha256 || ''),
    state: String(ref.state || ''),
    read: {
      endpoint: String(read.endpoint || ''),
      max_bytes: Math.max(0, Number(read.max_bytes || 0) || 0),
      token_ref: String(read.token_ref || 'turn_worker_token'),
    },
  }
}

function providerAcceptsImages(provider = {}) {
  const caps = provider.input_capabilities || provider.inputCapabilities || provider.capabilities || {}
  if (Object.prototype.hasOwnProperty.call(caps, 'images')) return caps.images === true
  if (Object.prototype.hasOwnProperty.call(caps, 'image')) return caps.image === true
  if (Object.prototype.hasOwnProperty.call(caps, 'vision')) return caps.vision === true
  return /vision|image/i.test(String(provider.model || provider.model_id || ''))
}

function utf8Clip(text, maxBytes) {
  const limit = Math.max(0, Number(maxBytes || 0) || 0)
  let used = 0
  let out = ''
  const input = String(text || '')
  for (const char of input) {
    const bytes = Buffer.byteLength(char, 'utf8')
    if (used + bytes > limit) return { text: out, truncated: true }
    out += char
    used += bytes
  }
  return { text: out, truncated: false }
}

function safeSheetValue(value) {
  if (value === undefined || value === null) return { value: '', truncated: false }
  const normalized = String(value).replace(/\s+/g, ' ')
  return { value: normalized.slice(0, 120), truncated: normalized.length > 120 }
}

function spreadsheetText(content) {
  if (content.error) {
    return { text: '表格预览失败：已省略不安全错误详情。', truncated: true }
  }
  const reason = String(content.reason || '')
  if (reason) {
    return {
      text: /zip|invalid/i.test(reason) ? '表格预览已省略：文件结构超出安全限制。' : '表格预览已省略：无法安全提取表格内容。',
      truncated: true,
    }
  }
  const allSheets = Array.isArray(content.sheets) ? content.sheets : []
  const sheets = allSheets.slice(0, 3)
  const lines = []
  let locallyTruncated = allSheets.length > sheets.length
  for (const sheet of sheets) {
    const rawName = String(sheet?.name || 'Sheet')
    locallyTruncated = locallyTruncated || rawName.length > 80
    lines.push(`Sheet: ${rawName.slice(0, 80)}`)
    const allRows = Array.isArray(sheet?.rows) ? sheet.rows : []
    const rows = allRows.slice(0, 20)
    locallyTruncated = locallyTruncated || allRows.length > rows.length
    for (const row of rows) {
      const allCells = Array.isArray(row) ? row : []
      const cells = allCells.slice(0, 10).map((value) => {
        const safe = safeSheetValue(value)
        locallyTruncated = locallyTruncated || safe.truncated
        return safe.value
      })
      locallyTruncated = locallyTruncated || allCells.length > cells.length
      lines.push(cells.join('\t'))
    }
  }
  return {
    text: lines.join('\n') || '表格预览为空。',
    truncated: Boolean(content.truncated) || locallyTruncated,
  }
}

function attachmentContentText(attachment, content) {
  const kind = String(content.kind || '')
  if (kind === 'pdf_text') {
    const pages = Math.max(0, Number(content.page_count || 0) || 0)
    return { text: `PDF 文本预览（${pages} 页）\n${String(content.text || '')}`, truncated: Boolean(content.truncated || content.error) }
  }
  if (kind === 'spreadsheet_preview') return spreadsheetText(content)
  if (kind === 'metadata_only') return { text: '仅提供元数据：不支持内容提取。', truncated: false }
  if (kind === 'binary') return { text: `二进制附件 ${attachment.sanitized_name || attachment.attachment_id} 已省略。`, truncated: Boolean(content.truncated) }
  return { text: String(content.text || content.preview || ''), truncated: Boolean(content.truncated) }
}

async function materializeAttachmentMessages({ messages, attachments, readAttachment, provider }) {
  if (!attachments.length) return Array.isArray(messages) ? messages : []
  const blocks = []
  let totalTextBytes = 0
  let totalImageBytes = 0
  const allowImages = providerAcceptsImages(provider)
  const decodedBase64ByteLength = (data) => {
    const normalized = String(data || '').replace(/\s+/g, '')
    if (!normalized || normalized.length % 4 === 1 || !/^[A-Za-z0-9+/]*={0,2}$/.test(normalized)) return undefined
    const decoded = Buffer.from(normalized, 'base64')
    const recoded = decoded.toString('base64').replace(/=+$/, '')
    if (recoded !== normalized.replace(/=+$/, '')) return undefined
    return decoded.length
  }
  const isImageAttachment = (attachment) => String(attachment.media_type || '').startsWith('image/')
  const appendTextBlock = (name, body, truncated, { reserveNotice = false } = {}) => {
    const suffix = truncated ? '\n[内容已截断]' : ''
    const prefix = name ? `附件 ${name}:\n` : '附件:\n'
    const remaining = ATTACHMENT_TOTAL_TEXT_LIMIT - totalTextBytes
    const usableRemaining = reserveNotice ? Math.max(0, remaining - ATTACHMENT_NOTICE_RESERVE) : remaining
    if (usableRemaining <= 0) return false
    const fixedBytes = Buffer.byteLength(prefix + suffix, 'utf8')
    const clipped = utf8Clip(body || '(无可用文本内容)', Math.max(0, usableRemaining - fixedBytes))
    const block = { type: 'text', text: `${prefix}${clipped.text || '(无可用文本内容)'}${suffix || (clipped.truncated ? '\n[内容已截断]' : '')}` }
    const blockBytes = Buffer.byteLength(block.text, 'utf8')
    if (blockBytes > usableRemaining) {
      const fallback = { type: 'text', text: utf8Clip('[内容已省略]', usableRemaining).text }
      if (fallback.text) {
        blocks.push(fallback)
        totalTextBytes += Buffer.byteLength(fallback.text, 'utf8')
      }
      return false
    }
    blocks.push(block)
    totalTextBytes += blockBytes
    return true
  }
  const appendImageOmissionBlock = (name, reason) => appendTextBlock(
    name,
    `图片附件已省略，未发送：${reason}。`,
    true,
  )
  for (let index = 0; index < attachments.length; index += 1) {
    const attachment = attachments[index]
    const name = attachment.sanitized_name || attachment.attachment_id
    try {
      if (isImageAttachment(attachment) && !allowImages) {
        appendTextBlock(name, `图片附件 ${name} 已省略；当前模型不支持图片输入。`, false)
        continue
      }
      const remaining = Math.max(0, ATTACHMENT_TOTAL_TEXT_LIMIT - totalTextBytes)
      const fixedTextOverhead = Buffer.byteLength(`附件 ${name}:\n\n[内容已截断]`, 'utf8')
      const readableBudget = remaining > fixedTextOverhead ? remaining - fixedTextOverhead : 0
      const imageRemaining = Math.max(0, ATTACHMENT_TOTAL_IMAGE_LIMIT - totalImageBytes)
      const readMaxBytes = isImageAttachment(attachment) && allowImages
        ? Math.min(attachment.read.max_bytes || ATTACHMENT_IMAGE_LIMIT, ATTACHMENT_IMAGE_LIMIT, imageRemaining, attachment.size || ATTACHMENT_IMAGE_LIMIT)
        : Math.min(attachment.read.max_bytes || ATTACHMENT_TEXT_LIMIT, ATTACHMENT_TEXT_LIMIT, readableBudget)
      const inspected = await readAttachment(attachment.attachment_id, {
        maxBytes: readMaxBytes,
      })
      const content = inspected?.content && typeof inspected.content === 'object' ? inspected.content : {}
      const kind = String(content.kind || '')
      const isGatewayImage = kind === 'binary' &&
        String(content.encoding || '').toLowerCase() === 'base64' &&
        String(attachment.media_type || '').startsWith('image/') &&
        content.data
      const isLegacyImage = kind === 'image' && isImageAttachment(attachment) && content.data
      if (kind === 'image' && !isImageAttachment(attachment)) {
        appendTextBlock(name, `二进制附件 ${name} 已省略。`, false)
        continue
      }
      if (isImageAttachment(attachment) && allowImages && readMaxBytes <= 0) {
        appendImageOmissionBlock(name, '图片输入总量已达上限')
        continue
      }
      if ((isGatewayImage || isLegacyImage) && allowImages) {
        if (content.truncated) {
          appendImageOmissionBlock(name, '读取内容已截断')
          continue
        }
        const decodedBytes = decodedBase64ByteLength(content.data)
        if (decodedBytes === undefined) {
          appendImageOmissionBlock(name, '图片内容编码无效')
          continue
        }
        if (decodedBytes > readMaxBytes || decodedBytes > imageRemaining) {
          appendImageOmissionBlock(name, '图片大小超出安全限制')
          continue
        }
        blocks.push({ type: 'image', data: String(content.data), mimeType: String(content.mimeType || content.mime || attachment.media_type || 'image/png') })
        totalImageBytes += decodedBytes
        continue
      }
      if ((isGatewayImage || isLegacyImage) && content.data) {
        appendTextBlock(name, `图片附件 ${name} 已省略；当前模型不支持图片输入。`, Boolean(content.truncated))
        continue
      }
      const materialized = attachmentContentText(attachment, content)
      const reserveNotice = attachments.slice(index + 1).some(isImageAttachment)
      appendTextBlock(name, materialized.text, materialized.truncated, { reserveNotice })
    } catch (error) {
      appendTextBlock(name, '附件读取失败：无法安全提取内容。', true)
    }
  }
  const base = (Array.isArray(messages) ? messages : []).filter(message => message?.role !== 'user' || String(message.content || '').trim())
  const firstUser = (Array.isArray(messages) ? messages : []).find(message => message?.role === 'user' && String(message.content || '').trim())
  const content = []
  if (firstUser) content.push({ type: 'text', text: String(firstUser.content || '') })
  content.push(...blocks)
  return [{ role: 'user', content }, ...base.filter(message => message !== firstUser)]
}

export function adaptProviderPayload(provider, payload) {
  const compat = provider?.compat || {}
  if (compat.tool_choice_style !== 'flat_name') return payload
  const choice = payload?.tool_choice
  if (!choice || typeof choice !== 'object' || !choice.function?.name) return payload
  return { ...payload, tool_choice: { type: choice.type, name: choice.function.name } }
}

export function validateBootstrap(input = {}) {
  const tools = Array.isArray(input.tools) ? input.tools : []
  if (tools.length > 15) throw new Error('Bootstrap has too many tools')
  for (const tool of tools) {
    if (!tool?.name) throw new Error('Bootstrap tool name is required')
    validateToolName(tool.name)
  }
  if (!input.provider?.id) throw new Error('Bootstrap provider is required')
  const { credentials, selectedCredential } = validateCredentialSelection(input)
  const attachments = (Array.isArray(input.attachments) ? input.attachments : [])
    .map((ref) => validateAttachmentRef(ref, input.turnId || input.turn_id || input.turn?.turn_id || ''))
  return {
    ...input,
    tools,
    credentials,
    selectedCredential,
    attachments,
  }
}

export function createWorkerRuntime({ bootstrap, provider, gateway }) {
  const safeBootstrap = validateBootstrap(bootstrap)
  const suppliedToolNames = new Set(safeBootstrap.tools.map((tool) => tool.name))
  const activeTurns = new Map()

  async function startTurn({ turnId, messages = [] }) {
    if (!turnId) throw new Error('turnId is required')
    if (activeTurns.has(turnId)) throw new Error(`Turn already active: ${turnId}`)

    const controller = new AbortController()
    const state = { aborted: false, controller }
    activeTurns.set(turnId, state)

    const toolResults = []
    let toolRounds = 0
    let messageDeltaSequence = 0
    const messageId = `assistant-${turnId}`
    const readAttachment = async (attachmentId, options = {}) => {
      const ref = safeBootstrap.attachments.find((item) => item.attachment_id === String(attachmentId || ''))
      if (!ref) throw new Error(`Attachment was not supplied by Gateway: ${attachmentId}`)
      const maxBytes = Math.min(Number(options.maxBytes ?? options.max_bytes ?? ref.read.max_bytes ?? 0) || 0, ref.read.max_bytes || 0)
      if (!gateway.inspectAttachment) throw new Error('Gateway attachment inspect is unavailable')
      return gateway.inspectAttachment(ref.attachment_id, { maxBytes, endpoint: ref.read.endpoint })
    }
    try {
      const materializedMessages = await materializeAttachmentMessages({
        messages,
        attachments: safeBootstrap.attachments,
        readAttachment,
        provider: safeBootstrap.provider,
      })
      // Prefer pi-ai context.systemPrompt (not a fake user/system message row).
      const systemPrompt = String(safeBootstrap.system_prompt || safeBootstrap.systemPrompt || '').trim()
      const messagesForProvider = (Array.isArray(materializedMessages) ? materializedMessages : [])
        .filter((message) => String(message?.role || '').toLowerCase() !== 'system')
      const piTools = (Array.isArray(safeBootstrap.tools) ? safeBootstrap.tools : []).map((tool) => ({
        name: tool.name,
        description: String(tool.description || tool.canonical_id || tool.name || ''),
        parameters: tool.parameters && typeof tool.parameters === 'object'
          ? tool.parameters
          : { type: 'object', properties: {} },
      }))
      while (!state.aborted) {
        const stream = provider.stream({
          model: safeBootstrap.provider,
          messages: messagesForProvider,
          tools: piTools,
          systemPrompt,
          toolResults: [...toolResults],
          attachments: safeBootstrap.attachments,
          readAttachment,
          signal: controller.signal,
        })
        let sawToolCall = false
        for await (const event of stream) {
          if (state.aborted) return { turnId, status: 'aborted', toolRounds }
          const textDelta = normalizeAssistantTextDeltaEvent(event)
          if (textDelta !== undefined && textDelta.length > 0) {
            messageDeltaSequence += 1
            const eventId = `${messageId}-delta-${messageDeltaSequence}`
            await gateway.emit?.({
              type: 'message_delta',
              turnId,
              event_id: eventId,
              idempotency_key: eventId,
              message_id: messageId,
              role: 'assistant',
              delta: textDelta,
              payload: {
                message_id: messageId,
                role: 'assistant',
                delta: textDelta,
              },
            }, { signal: controller.signal })
            continue
          }
          const toolCall = normalizeToolCallEvent(event)
          if (!toolCall) continue
          sawToolCall = true
          if (!suppliedToolNames.has(toolCall.name)) {
            throw new Error(`Tool was not supplied by Gateway: ${toolCall.name}`)
          }
          if (toolRounds >= TOOL_ROUND_LIMIT) {
            return { turnId, status: 'tool_round_limit', toolRounds }
          }
          const startEventId = `tool-start-${toolCall.id || toolRounds + 1}`
          await gateway.emit?.({
            type: 'tool_call',
            turnId,
            event_id: startEventId,
            idempotency_key: startEventId,
            payload: {
              tool_call_id: toolCall.id,
              name: toolCall.name,
              label: toolCall.name,
              status: 'tool_started',
              arguments: toolCall.arguments || {},
            },
          }, { signal: controller.signal })
          let result
          try {
            result = await gateway.callTool(toolCall, { signal: controller.signal })
          } catch (error) {
            if (state.aborted || isAbortError(error)) return { turnId, status: 'aborted', toolRounds }
            throw error
          }
          if (state.aborted) return { turnId, status: 'aborted', toolRounds }
          toolRounds += 1
          toolResults.push({ toolCallId: toolCall.id, name: toolCall.name, result })
          const finishEventId = `tool-finish-${toolCall.id || toolRounds}`
          await gateway.emit?.({
            type: 'tool_result',
            turnId,
            event_id: finishEventId,
            idempotency_key: finishEventId,
            payload: {
              tool_call_id: toolCall.id,
              name: toolCall.name,
              label: toolCall.name,
              status: 'tool_finished',
              result,
            },
          }, { signal: controller.signal })
          if (toolRounds >= TOOL_ROUND_LIMIT) {
            return { turnId, status: 'tool_round_limit', toolRounds }
          }
        }
        if (state.aborted) return { turnId, status: 'aborted', toolRounds }
        if (!sawToolCall) {
          return { turnId, status: 'completed', toolRounds }
        }
      }
      return { turnId, status: 'aborted', toolRounds }
    } finally {
      activeTurns.delete(turnId)
    }
  }

  async function abortTurn(turnId) {
    const turn = activeTurns.get(turnId)
    if (!turn) return { turnId, status: 'not_found' }
    turn.aborted = true
    turn.controller.abort()
    return { turnId, status: 'accepted' }
  }

  return { startTurn, abortTurn, tools: safeBootstrap.tools }
}

export function makeRuntime(options) {
  return createWorkerRuntime(options)
}
