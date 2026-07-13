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
      while (!state.aborted) {
        const stream = provider.stream({
          model: safeBootstrap.provider,
          messages,
          tools: safeBootstrap.tools,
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
          await gateway.emit?.({ type: 'tool_started', turnId, toolCall }, { signal: controller.signal })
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
          await gateway.emit?.({ type: 'tool_finished', turnId, toolCall, result }, { signal: controller.signal })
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
