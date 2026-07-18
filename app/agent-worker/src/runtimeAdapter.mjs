import { pickHitFromFit, resolveCapabilityFit } from './capabilityBroker.mjs'
import { parseContinuationDecision, parseTaskIntent } from './intentPlanner.mjs'
import {
  canAutoContinueExecute,
  createOrchestrationState,
  didInspect,
  didRun,
  hasSearchResult,
  reduceOrchestrationState,
  shouldForceToolChoice,
} from './orchestrationState.mjs'

const FORBIDDEN_TOOL_NAMES = new Set([
  'sh',
  'bash',
  'powershell',
  'read-file',
  'read_file',
  'write-file',
  'write_file',
  'edit-file',
  'edit_file',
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
const EMPTY_COMPLETION_MESSAGE = '模型未返回任何内容或工具调用（空完成）。请重试，或换模型/缩短指令后再试。'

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

function isToolAllowedByBootstrap(name, tools = []) {
  const wanted = String(name || '')
  return (Array.isArray(tools) ? tools : []).some(tool => String(tool?.name || '') === wanted)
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

function isScriptsSearchToolName(name) {
  const raw = String(name || '').trim().toLowerCase()
  return raw === 'scripts_search' || raw === 'scripts.search'
}

function isScriptsInspectToolName(name) {
  const raw = String(name || '').trim().toLowerCase()
  return raw === 'scripts_inspect' || raw === 'scripts.inspect'
}

function isScriptsRunToolName(name) {
  const raw = String(name || '').trim().toLowerCase()
  return raw === 'scripts_run' || raw === 'scripts.run'
}

function isScriptsLifecycleToolName(name) {
  return isScriptsSearchToolName(name) || isScriptsInspectToolName(name) || isScriptsRunToolName(name)
}

function collectUserText(messages) {
  return (Array.isArray(messages) ? messages : [])
    .filter((message) => String(message?.role || '').toLowerCase() === 'user')
    .map((message) => {
      if (typeof message.content === 'string') return message.content
      if (Array.isArray(message.content)) {
        return message.content.map((part) => (typeof part === 'string' ? part : String(part?.text || ''))).join('\n')
      }
      return String(message.content || '')
    })
    .join('\n')
}

function isExecuteIntent(messages) {
  const text = collectUserText(messages)
  // Search-only requests should not auto-continue into run.
  if (/(只搜索|仅搜索|列出脚本|有哪些脚本|不要执行|不要\s*run|only\s*search)/i.test(text)) {
    return false
  }
  return /(执行|导出|抓取|运行|跑|下载|同步|开始任务|scripts_run|goods_data)/i.test(text)
}

function unwrapToolOutput(result) {
  return result && typeof result === 'object' && result.output && typeof result.output === 'object'
    ? result.output
    : (result && typeof result === 'object' ? result : {})
}

function parseAnalysisIntent(messages) {
  const text = collectUserText(messages)
  if (!/(分析此结果|分析(?:这个|该)?(?:结果|文件)|汇总(?:这个|该)?(?:结果|文件))/i.test(text)) {
    return { requested: false, outputRef: '' }
  }
  const match = text.match(/\boutref-[A-Za-z0-9_-]{1,200}\b/)
  return { requested: true, outputRef: String(match?.[0] || '') }
}

function findListedAnalysisOutput(result, outputRef) {
  const outputs = Array.isArray(unwrapToolOutput(result).outputs) ? unwrapToolOutput(result).outputs : []
  return outputs.find(item => String(item?.output_ref || item?.outputRef || '').trim() === outputRef) || null
}

function parseParamsFromUserText(text) {
  const params = {}
  const source = String(text || '')
  // Stop values at whitespace / CJK punctuation so trailing prose is not absorbed.
  const re = /([a-zA-Z_][\w]*)\s*[=：:]\s*([^\s,，、;；。．.!！?？]+)/g
  let match
  while ((match = re.exec(source))) {
    params[match[1]] = match[2]
  }
  if (params.item_codes === undefined) {
    const codes = []
    const codeRe = /(?:款号|款色(?:编码)?|货号|style\s*code|item\s*codes?)\s*[：:=是为]?\s*((?:[A-Za-z0-9][A-Za-z0-9-]{4,})(?:[\s,，、;；\n]+[A-Za-z0-9][A-Za-z0-9-]{4,}){0,20})/gi
    let codeMatch
    while ((codeMatch = codeRe.exec(source))) {
      for (const token of String(codeMatch[1] || '').split(/[\s,，、;；\n]+/)) {
        const code = token.trim()
        if (/^[A-Za-z0-9][A-Za-z0-9-]{4,}$/.test(code) && !codes.includes(code)) codes.push(code)
      }
    }
    if (codes.length) params.item_codes = codes.join('\n')
  }
  // Prefer explicit phrase matches over free-form capture when present.
  if (/近\s*7\s*日|近7天/.test(source)) params.time_range = '近7日'
  else if (/近\s*30\s*日|近30天/.test(source)) params.time_range = '近30日'
  if (/(mode\s*=\s*current|当前页面|已登录)/i.test(source)) params.mode = 'current'
  else if (/(mode\s*=\s*new|全新页面)/i.test(source)) params.mode = 'new'
  return params
}

function defaultParamsFromInspectSchema(paramsSchema, userParams = {}) {
  const result = { ...userParams }
  const missingRequired = []
  for (const item of Array.isArray(paramsSchema) ? paramsSchema : []) {
    if (!item || typeof item !== 'object') continue
    const id = String(item.id || '').trim()
    if (!id || result[id] !== undefined) continue
    if (item.default !== undefined && item.default !== null) {
      result[id] = item.default
      continue
    }
    if (item.required) missingRequired.push(id)
  }
  return { params: result, missingRequired }
}

function pickPreferredSearchHit(result, messages) {
  const nested = result && typeof result === 'object'
    ? (result.output && typeof result.output === 'object' ? result.output : result)
    : {}
  const hits = Array.isArray(nested.top_hits)
    ? nested.top_hits
    : (Array.isArray(nested.results) ? nested.results : [])
  if (!hits.length) return null
  const text = collectUserText(messages).toLowerCase()
  const scored = hits.map((hit) => {
    const adapterId = String(hit?.adapter_id || '').toLowerCase()
    const taskId = String(hit?.task_id || '').toLowerCase()
    let score = Number(hit?.score || 0) || 0
    if (adapterId && text.includes(adapterId)) score += 50
    if (taskId && text.includes(taskId)) score += 80
    if (taskId.includes('goods_data') && /商品数据|goods/.test(text)) score += 40
    if (adapterId === 'temu' && /temu/.test(text)) score += 30
    return { hit, score }
  })
  scored.sort((a, b) => b.score - a.score)
  return scored[0]?.hit || hits[0]
}

function normalizeGatewayCapabilityMatch(value) {
  if (!value || typeof value !== 'object') return null
  const allowedFits = new Set(['fully_satisfies', 'partially_satisfies', 'no_match'])
  const matches = Array.isArray(value.matches) ? value.matches : []
  const first = matches.find(item => item && typeof item === 'object' && item.capability_id)
  const capabilityId = String(value.capability_id || first?.capability_id || '')
  const rawFit = String(value.fit || (capabilityId ? 'fully_satisfies' : 'no_match'))
  const malformed = !allowedFits.has(rawFit) || (rawFit === 'fully_satisfies' && !capabilityId)
  const fit = malformed ? 'no_match' : rawFit
  return {
    fit,
    capability_id: fit === 'no_match' ? '' : capabilityId,
    confidence: Math.max(0, Math.min(0.99, Number(value.confidence ?? first?.confidence ?? 0) || 0)),
    matched_atoms: {},
    missing_inputs: [],
    missing_capabilities: Array.isArray(value.missing_capabilities) ? value.missing_capabilities : [],
    requires_approval: Boolean(value.requires_approval),
    reason: malformed
      ? 'Gateway 能力匹配格式无效，已停止自动执行。'
      : String(value.reason || value.summary || first?.reason || ''),
    next_action: fit === 'no_match'
      ? 'enter_observe_author_mode'
      : fit === 'partially_satisfies'
        ? 'ask_user'
        : 'inspect_script',
    matches,
    catalog_revision: String(value.catalog_revision || ''),
    malformed,
    gateway_owned: true,
  }
}

function buildSearchSummaryText(result, { executeIntent = false } = {}) {
  const payload = result && typeof result === 'object' ? result : {}
  const nested = payload.output && typeof payload.output === 'object' ? payload.output : payload
  const count = Number(nested.result_count ?? nested.returned_count ?? 0) || 0
  const hits = Array.isArray(nested.top_hits)
    ? nested.top_hits
    : (Array.isArray(nested.results) ? nested.results : [])
  const lines = hits.slice(0, 10).map((item, index) => {
    const adapterId = String(item?.adapter_id || '').trim()
    const taskId = String(item?.task_id || '').trim()
    const adapterName = String(item?.adapter_name || adapterId).trim()
    const taskName = String(item?.task_name || taskId).trim()
    return `${index + 1}. \`${adapterId}/${taskId}\` — ${adapterName} / ${taskName}`
  })
  if (!count && !lines.length) {
    return '脚本搜索未命中。可换关键词再搜，或说明站点/任务进入探查模式。'
  }
  const head = `脚本搜索命中 **${count}** 个任务（展示 top ${lines.length || Math.min(count, 10)}）：`
  const tail = nested.truncated
    ? '\n\n（结果已截断，仅展示 top 命中；`search_token` 仍覆盖全部命中，可 inspect 任一结果。）'
    : ''
  const next = executeIntent
    ? '\n\n检测到执行意图：将继续 `scripts_inspect` → `scripts_run`（使用你提供的参数或任务默认值）。'
    : '\n\n若要**执行**：回复确认参数或说「继续执行」；若只要列表，以上即搜索结果。'
  return `${head}\n${lines.join('\n')}${tail}${next}`
}

function publicToolResultSummary(toolName, result) {
  const payload = result && typeof result === 'object' ? result : {}
  const nested = payload.output && typeof payload.output === 'object' ? payload.output : payload
  if (isScriptsSearchToolName(toolName)) {
    const hits = Array.isArray(nested.top_hits)
      ? nested.top_hits
      : (Array.isArray(nested.results) ? nested.results : [])
    const topHits = hits.slice(0, 10).map((item) => ({
      adapter_id: String(item?.adapter_id || ''),
      adapter_name: String(item?.adapter_name || item?.adapter_id || ''),
      task_id: String(item?.task_id || ''),
      task_name: String(item?.task_name || item?.task_id || ''),
      score: item?.score,
    })).filter((item) => item.adapter_id && item.task_id)
    return {
      result_count: Number(nested.result_count ?? topHits.length) || topHits.length,
      returned_count: Number(nested.returned_count ?? topHits.length) || topHits.length,
      truncated: Boolean(nested.truncated),
      top_hits: topHits,
      message: String(nested.message || '').slice(0, 500),
    }
  }
  // Generic safe summary for other tools (no paths).
  const summary = {}
  if (nested.result_count !== undefined) summary.result_count = nested.result_count
  if (nested.status !== undefined) summary.status = String(nested.status).slice(0, 80)
  if (nested.success !== undefined) summary.success = Boolean(nested.success)
  if (nested.run_ref) summary.run_ref = String(nested.run_ref).slice(0, 120)
  if (Array.isArray(nested.result_files)) summary.result_file_count = nested.result_files.length
  if (Array.isArray(nested.outputs)) summary.output_count = nested.outputs.length
  if (nested.message) summary.message = String(nested.message).slice(0, 500)
  return Object.keys(summary).length ? summary : { ok: true }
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
  if (input.provider?.proxyBaseUrl && selectedCredential?.apiKey) {
    throw new Error('Bootstrap proxy credentials must not include apiKey')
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
  if (tools.length > 15) throw new Error('Too many tools supplied by bootstrap')
  for (const tool of tools) {
    if (!tool?.name) throw new Error('Bootstrap tool name is required')
    validateToolName(tool.name)
  }
  if (!input.provider?.id) throw new Error('Bootstrap provider is required')
  const { credentials, selectedCredential } = validateCredentialSelection(input)
  const attachments = (Array.isArray(input.attachments) ? input.attachments : [])
    .map((ref) => validateAttachmentRef(ref, input.turnId || input.turn_id || input.turn?.turn_id || ''))
  const hasGatewayMatch = Object.prototype.hasOwnProperty.call(input, 'capability_match') ||
    Object.prototype.hasOwnProperty.call(input, 'capabilityMatch')
  return {
    ...input,
    tools,
    credentials,
    selectedCredential,
    attachments,
    continuationState: input.continuation_state || input.continuationState || null,
    capabilityMatch: hasGatewayMatch
      ? normalizeGatewayCapabilityMatch(input.capability_match || input.capabilityMatch || {})
      : null,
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

    let orchestration = createOrchestrationState(safeBootstrap.continuationState || {})
    let messageDeltaSequence = 0
    let sawAssistantText = false
    const executeIntent = isExecuteIntent(messages)
    const gatewayCapabilityMatch = safeBootstrap.capabilityMatch
    const taskIntent = parseTaskIntent(messages, {
      sessionId: safeBootstrap.session_id || safeBootstrap.sessionId || safeBootstrap.session?.session_id,
      turnId,
    })
    const analysisIntent = parseAnalysisIntent(messages)
    const messageId = `assistant-${turnId}`
    const readAttachment = async (attachmentId, options = {}) => {
      const ref = safeBootstrap.attachments.find((item) => item.attachment_id === String(attachmentId || ''))
      if (!ref) throw new Error(`Attachment was not supplied by Gateway: ${attachmentId}`)
      const maxBytes = Math.min(Number(options.maxBytes ?? options.max_bytes ?? ref.read.max_bytes ?? 0) || 0, ref.read.max_bytes || 0)
      if (!gateway.inspectAttachment) throw new Error('Gateway attachment inspect is unavailable')
      return gateway.inspectAttachment(ref.attachment_id, { maxBytes, endpoint: ref.read.endpoint })
    }
    const emitAssistantText = async (text) => {
      const delta = String(text || '')
      if (!delta) return
      sawAssistantText = true
      messageDeltaSequence += 1
      // Unique per turn + sequence (and random suffix) to avoid cross-turn 409 conflicts.
      const eventId = `${messageId}-delta-${messageDeltaSequence}-${Date.now().toString(36)}`
      await gateway.emit?.({
        type: 'message_delta',
        turnId,
        event_id: eventId,
        idempotency_key: eventId,
        message_id: messageId,
        role: 'assistant',
        delta,
        payload: {
          message_id: messageId,
          role: 'assistant',
          delta,
        },
      }, { signal: controller.signal })
    }
    const emitTurnError = async (message, code = 'empty_completion') => {
      const eventId = `error-${turnId}-${code}`
      try {
        await gateway.emit?.({
          type: 'error',
          turnId,
          event_id: eventId,
          idempotency_key: eventId,
          payload: {
            code,
            message: String(message || EMPTY_COMPLETION_MESSAGE),
            error: String(message || EMPTY_COMPLETION_MESSAGE),
            status: 'failed',
          },
        }, { signal: controller.signal })
      } catch {
        // best-effort for UI visibility
      }
    }
    const scriptsLockedByContinuation = () => Boolean(orchestration.blockedResume && didRun(orchestration))
    const rejectBlockedResumeScriptTool = async (name) => {
      await emitTurnError(
        `Blocked resume cannot rerun ${String(name || 'scripts tool')}. 请重新发起独立新运行，并通过 Gateway 验证新运行参数后再执行。`,
        'blocked_resume_requires_new_run',
      )
      return { turnId, status: 'error', toolRounds: orchestration.toolRounds, error: 'blocked_resume_requires_new_run' }
    }
    const emitIntentPlan = async () => {
      if (!taskIntent.goal || state.aborted) return
      await gateway.emit?.({
        type: 'intent_plan',
        turnId,
        event_id: `intent-plan-${turnId}`,
        idempotency_key: `intent-plan:${turnId}`,
        payload: {
          label: '理解任务',
          code: 'intent.plan',
          status: taskIntent.requires_clarification ? 'needs_input' : 'completed',
          intent: taskIntent,
          summary: taskIntent.goal,
        },
      }, { signal: controller.signal })
    }
    const recordSearchResult = async (result, toolCallId) => {
      const nested = result && typeof result === 'object'
        ? (result.output && typeof result.output === 'object' ? result.output : result)
        : {}
      const capabilityFit = gatewayCapabilityMatch || resolveCapabilityFit(taskIntent, result)
      orchestration = reduceOrchestrationState(orchestration, {
        type: 'search_recorded',
        result,
        searchToken: String(nested.search_token || result?.search_token || '').trim(),
        capabilityFit,
      })
      await gateway.emit?.({
        type: 'capability_match',
        turnId,
        event_id: `capability-match-${toolCallId}`,
        idempotency_key: `capability-match:${toolCallId}`,
        payload: {
          label: '匹配可用能力',
          code: 'capability.match',
          status: orchestration.lastCapabilityFit.fit,
          fit: orchestration.lastCapabilityFit,
          summary: orchestration.lastCapabilityFit.reason,
        },
      }, { signal: controller.signal })
    }
    const runGatewayTool = async (name, args = {}) => {
      if (scriptsLockedByContinuation() && isScriptsLifecycleToolName(name)) {
        return rejectBlockedResumeScriptTool(name)
      }
      if (!isToolAllowedByBootstrap(name, safeBootstrap.tools)) {
        throw new Error(`Tool not in Gateway bootstrap: ${name}`)
      }
      if (orchestration.toolRounds >= TOOL_ROUND_LIMIT) {
        return { limited: true }
      }
      // Include turnId so event_id / idempotency keys never collide across turns (409).
      const toolCallId = `auto-${String(turnId).slice(-12)}-${name.replace(/\W+/g, '_')}-${orchestration.toolRounds + 1}`
      const startEventId = `tool-start-${toolCallId}`
      await gateway.emit?.({
        type: 'tool_call',
        turnId,
        event_id: startEventId,
        idempotency_key: startEventId,
        payload: {
          tool_call_id: toolCallId,
          name,
          label: name,
          status: 'tool_started',
          arguments: args || {},
        },
      }, { signal: controller.signal })
      let result
      try {
        result = await gateway.callTool({ id: toolCallId, name, arguments: args || {} }, { signal: controller.signal })
      } catch (error) {
        if (state.aborted || isAbortError(error)) throw error
        throw error
      }
      orchestration = reduceOrchestrationState(orchestration, {
        type: 'tool_completed',
        toolCallId,
        name,
        result,
      })
      if (isScriptsSearchToolName(name)) {
        await recordSearchResult(result, toolCallId)
      }
      const summary = publicToolResultSummary(name, result)
      const finishEventId = `tool-finish-${toolCallId}`
      await gateway.emit?.({
        type: 'tool_result',
        turnId,
        event_id: finishEventId,
        idempotency_key: finishEventId,
        payload: {
          tool_call_id: toolCallId,
          name,
          label: name,
          status: 'tool_finished',
          result,
          result_count: summary.result_count,
          returned_count: summary.returned_count,
          truncated: summary.truncated,
          top_hits: summary.top_hits,
          summary,
        },
      }, { signal: controller.signal })
      return { result, summary }
    }

    const autoContinueExecuteChain = async () => {
      if (!canAutoContinueExecute(orchestration, {
        executeIntent,
        aborted: state.aborted,
        limit: TOOL_ROUND_LIMIT,
      })) return { continued: false }
      if (orchestration.lastCapabilityFit?.fit === 'partially_satisfies') {
        await emitAssistantText(
          `${orchestration.lastCapabilityFit.reason || '现有能力只能完成部分目标。'}\n\n请确认是先执行可完成部分，还是进入探查/编写模式补齐剩余能力。`,
        )
        return { continued: true }
      }
      if (orchestration.lastCapabilityFit?.fit === 'no_match') {
        await emitAssistantText(
          `${orchestration.lastCapabilityFit.reason || '现有脚本没有匹配该目标。'}\n\n可以进入探查/编写模式：先观察当前网页，再生成一次性自动化方案，确认后可固化为抓虾脚本。`,
        )
        return { continued: true }
      }
      const gatewayMatchIsAuthoritative = Boolean(orchestration.lastCapabilityFit?.gateway_owned)
      const brokerPreferred = orchestration.lastCapabilityFit && orchestration.lastCapabilityFit.fit === 'fully_satisfies'
        ? pickHitFromFit(orchestration.lastSearchResult, orchestration.lastCapabilityFit)
        : null
      if (gatewayMatchIsAuthoritative && orchestration.lastCapabilityFit.fit === 'fully_satisfies' && !brokerPreferred) {
        await emitAssistantText(
          `Gateway 已选择能力 \`${orchestration.lastCapabilityFit.capability_id}\`，但当前 scripts_search 结果未包含该能力。我会停止自动执行，请重新搜索或刷新能力目录后再继续。`,
        )
        return { continued: true }
      }
      const preferred = brokerPreferred || pickPreferredSearchHit(orchestration.lastSearchResult, messages)
      if (!preferred) return { continued: false }
      const adapterId = String(preferred.adapter_id || '').trim()
      const taskId = String(preferred.task_id || '').trim()
      const token = orchestration.lastSearchToken
      if (!adapterId || !taskId || !token) return { continued: false }

      await emitAssistantText(
        buildSearchSummaryText(orchestration.lastSearchResult, { executeIntent: true })
        + `\n\n自动继续：对 \`${adapterId}/${taskId}\` 执行 inspect → run。`,
      )

      if (!didInspect(orchestration) && suppliedToolNames.has('scripts_inspect')) {
        const inspected = await runGatewayTool('scripts_inspect', {
          search_token: token,
          adapter_id: adapterId,
          task_id: taskId,
        })
        if (inspected?.limited) return { continued: true }
      }

      if (!didRun(orchestration) && suppliedToolNames.has('scripts_run')) {
        // Find capability_ref from last inspect tool result.
        let capabilityRef = ''
        let paramsSchema = []
        for (let i = orchestration.toolResults.length - 1; i >= 0; i -= 1) {
          const item = orchestration.toolResults[i]
          if (!isScriptsInspectToolName(item.name)) continue
          const body = item.result && typeof item.result === 'object'
            ? (item.result.output && typeof item.result.output === 'object' ? item.result.output : item.result)
            : {}
          capabilityRef = String(body.capability_ref || '').trim()
          paramsSchema = Array.isArray(body.params) ? body.params : []
          if (capabilityRef) break
        }
        if (!capabilityRef) {
          await emitAssistantText('自动 inspect 后未拿到 capability_ref，无法继续 scripts_run。')
          return { continued: true }
        }
        const userParams = parseParamsFromUserText(collectUserText(messages))
        const { params, missingRequired } = defaultParamsFromInspectSchema(paramsSchema, userParams)
        // Prefer navigating via entry_url only when the script did not declare
        // its own mode default; otherwise respect the adapter's UX contract.
        if (params.mode === undefined && paramsSchema.some(item => String(item?.id || '') === 'mode')) {
          params.mode = 'new'
        }
        if (missingRequired.length) {
          const labels = missingRequired.map((id) => {
            const spec = paramsSchema.find(item => String(item?.id || '') === id)
            return String(spec?.label || id)
          })
          await emitAssistantText(
            `执行前还需要你确认：${labels.join('、')}。我会先打开参数确认卡，补充后再等待你批准执行。`,
          )
        }
        if (!missingRequired.length) {
          await emitAssistantText(
            `开始执行 \`${adapterId}/${taskId}\`，参数：\`${JSON.stringify(params)}\`。`,
          )
        }
        const ran = await runGatewayTool('scripts_run', {
          capability_ref: capabilityRef,
          params,
        })
        if (ran?.limited) return { continued: true }
        const body = ran?.result && typeof ran.result === 'object'
          ? (ran.result.output && typeof ran.result.output === 'object' ? ran.result.output : ran.result)
          : {}
        if (body.status === 'awaiting_input' || body.input_state === 'awaiting_input' || Array.isArray(body.missing_required)) {
          await emitAssistantText(
            body.message || '已进入参数确认卡；请补充必填配置后确认，智能体会继续执行。',
          )
        }
        if (body.run_ref || body.success || body.terminal) {
          await emitAssistantText(
            body.message
              || `脚本执行结束：status=${body.status || 'unknown'} success=${Boolean(body.success)} run_ref=${body.run_ref || '—'}。`,
          )
        }
      }
      return { continued: true }
    }

    const prepareAnalysisEvidence = async () => {
      const continuationOutputRef = orchestration.blockedResume && didRun(orchestration)
        ? String(orchestration.outputRefs?.[0] || '')
        : ''
      const requested = analysisIntent.requested || Boolean(continuationOutputRef) || Boolean(orchestration.blockedResume && didRun(orchestration))
      const outputRef = analysisIntent.outputRef || continuationOutputRef
      if (!requested) return { handled: false, ready: false }
      if (!outputRef) {
        const message = orchestration.blockedResume
          ? '无法继续分析：父任务没有可复用的当前会话结果引用。'
          : '无法读取所选结果：请从当前会话的“分析此结果”按钮发起。'
        await emitAssistantText(message)
        return { handled: true, ready: false }
      }
      if (!suppliedToolNames.has('data_list_outputs')) {
        await emitAssistantText('当前智能体未提供结果分析能力，无法读取所选结果。')
        return { handled: true, ready: false }
      }
      const listed = await runGatewayTool('data_list_outputs', { limit: 50 })
      if (listed?.limited) return { handled: true, ready: false }
      const selected = findListedAnalysisOutput(listed?.result, outputRef)
      if (!selected) {
        await emitAssistantText('无法读取所选结果：它不属于当前会话，或已过期。')
        return { handled: true, ready: false }
      }
      const kind = String(selected.kind || '').toLowerCase()
      const evidenceTool = (kind === 'sheet' || kind === 'json' || !suppliedToolNames.has('data_summarize_output'))
        ? 'data_preview_table'
        : 'data_summarize_output'
      if (!suppliedToolNames.has(evidenceTool)) {
        await emitAssistantText('当前结果没有可用的读取工具，无法开始分析。')
        return { handled: true, ready: false }
      }
      const args = evidenceTool === 'data_preview_table'
        ? { output_ref: outputRef, max_rows: 20 }
        : { output_ref: outputRef }
      const evidence = await runGatewayTool(evidenceTool, args)
      if (evidence?.limited) return { handled: true, ready: false }
      const body = unwrapToolOutput(evidence?.result)
      if (body.requires_approval) {
        await emitAssistantText('读取结果需要审批后才能继续分析。')
        return { handled: true, ready: false }
      }
      if (evidenceTool === 'data_preview_table' && (!Array.isArray(body.rows) || body.rows.length === 0)) {
        await emitAssistantText('当前结果没有可用的表格预览；不会报告具体行内容。')
        return { handled: true, ready: false }
      }
      const source = {
        output_ref: outputRef,
        filename: String(selected.filename || selected.label || 'result').split(/[\\/]/).pop().slice(0, 240) || 'result',
        kind: String(selected.kind || 'file').replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40) || 'file',
      }
      const sourceEventId = `analysis-source-${String(turnId).slice(-12)}-${outputRef.slice(-32)}`
      await gateway.emit?.({
        type: 'analysis_source',
        turnId,
        event_id: sourceEventId,
        idempotency_key: sourceEventId,
        payload: source,
      }, { signal: controller.signal })
      return { handled: true, ready: true, evidenceTool }
    }
    const handlePendingContinuation = async () => {
      const pendingIntent = safeBootstrap.pending_intent || safeBootstrap.pendingIntent || null
      if (!pendingIntent || !pendingIntent.approval_id) return { handled: false }
      const decision = parseContinuationDecision(collectUserText(messages), pendingIntent)
      if (decision.action === 'update_params') {
        if (typeof gateway.updateApprovalParamsForTurn !== 'function') {
          throw new Error('Gateway pending approval params API is unavailable')
        }
        const updated = await gateway.updateApprovalParamsForTurn(
          turnId,
          pendingIntent.approval_id,
          decision.params || {},
          { signal: controller.signal },
        )
        await emitAssistantText(updated?.message || '参数已更新，正在准备执行确认。')
        return { handled: true }
      }
      if (decision.action === 'decide_approval') {
        if (typeof gateway.decideApprovalForTurn !== 'function') {
          throw new Error('Gateway approval decision API is unavailable')
        }
        const decided = await gateway.decideApprovalForTurn(
          turnId,
          pendingIntent.approval_id,
          decision.decision,
          { signal: controller.signal },
        )
        await emitAssistantText(decided?.message || '已提交确认，任务将继续执行。')
        return { handled: true }
      }
      return { handled: false }
    }
    try {
      const pending = await handlePendingContinuation()
      if (pending.handled) {
        return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
      }
      await emitIntentPlan()
      const materializedMessages = await materializeAttachmentMessages({
        messages,
        attachments: safeBootstrap.attachments,
        readAttachment,
        provider: safeBootstrap.provider,
      })
      // Prefer pi-ai context.systemPrompt (not a fake user/system message row).
      const systemPrompt = String(safeBootstrap.system_prompt || safeBootstrap.systemPrompt || '').trim()
      let messagesForProvider = (Array.isArray(materializedMessages) ? materializedMessages : [])
        .filter((message) => String(message?.role || '').toLowerCase() !== 'system')
      const piTools = (Array.isArray(safeBootstrap.tools) ? safeBootstrap.tools : [])
        .filter(tool => !(scriptsLockedByContinuation() && isScriptsLifecycleToolName(tool.name)))
        .map((tool) => ({
          name: tool.name,
          description: String(tool.description || tool.canonical_id || tool.name || ''),
          parameters: tool.parameters && typeof tool.parameters === 'object'
            ? tool.parameters
            : { type: 'object', properties: {} },
        }))
      const analysis = await prepareAnalysisEvidence()
      if (analysis.handled && !analysis.ready) {
        return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
      }
      while (!state.aborted) {
        // After search (or a continue nudge), force tool calls until inspect+run when execute intent.
        const forceTools = shouldForceToolChoice(orchestration, {
          executeIntent,
          aborted: state.aborted,
          hasTools: piTools.length > 0,
          limit: TOOL_ROUND_LIMIT,
        })
        const stream = provider.stream({
          model: safeBootstrap.provider,
          messages: messagesForProvider,
          tools: piTools,
          systemPrompt,
          toolResults: [...orchestration.toolResults],
          attachments: safeBootstrap.attachments,
          readAttachment,
          signal: controller.signal,
          toolChoice: forceTools ? 'required' : undefined,
        })
        let sawToolCall = false
        let sawStreamEvent = false
        for await (const event of stream) {
          if (state.aborted) return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
          sawStreamEvent = true
          const textDelta = normalizeAssistantTextDeltaEvent(event)
          if (textDelta !== undefined && textDelta.length > 0) {
            await emitAssistantText(textDelta)
            continue
          }
          const toolCall = normalizeToolCallEvent(event)
          if (!toolCall) continue
          sawToolCall = true
          if (scriptsLockedByContinuation() && isScriptsLifecycleToolName(toolCall.name)) {
            return rejectBlockedResumeScriptTool(toolCall.name)
          }
          if (!isToolAllowedByBootstrap(toolCall.name, safeBootstrap.tools)) {
            throw new Error(`Tool not in Gateway bootstrap: ${toolCall.name}`)
          }
          if (orchestration.toolRounds >= TOOL_ROUND_LIMIT) {
            return { turnId, status: 'tool_round_limit', toolRounds: orchestration.toolRounds }
          }
          const startEventId = `tool-start-${toolCall.id || orchestration.toolRounds + 1}`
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
            if (state.aborted || isAbortError(error)) return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
            throw error
          }
          if (state.aborted) return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
          orchestration = reduceOrchestrationState(orchestration, {
            type: 'tool_completed',
            toolCallId: toolCall.id,
            name: toolCall.name,
            result,
          })
          if (isScriptsSearchToolName(toolCall.name)) {
            await recordSearchResult(result, toolCall.id || orchestration.toolRounds)
          }
          const summary = publicToolResultSummary(toolCall.name, result)
          const finishEventId = `tool-finish-${toolCall.id || orchestration.toolRounds}`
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
              // Keep full result for worker-internal consumers; public DTO will
              // allowlist summary fields only.
              result,
              result_count: summary.result_count,
              returned_count: summary.returned_count,
              truncated: summary.truncated,
              top_hits: summary.top_hits,
              summary,
            },
          }, { signal: controller.signal })
          if (orchestration.toolRounds >= TOOL_ROUND_LIMIT) {
            return { turnId, status: 'tool_round_limit', toolRounds: orchestration.toolRounds }
          }
        }
        if (state.aborted) return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
        if (!sawToolCall) {
          // Provider stream ended without more tools.
          if (!sawAssistantText && orchestration.toolRounds === 0) {
            // Truly empty: no tools, no text (silent provider completion).
            console.error('[agent-worker] empty_completion', { turnId, sawStreamEvent })
            await emitTurnError(EMPTY_COMPLETION_MESSAGE, 'empty_completion')
            return {
              turnId,
              status: 'empty_completion',
              toolRounds: orchestration.toolRounds,
              error: EMPTY_COMPLETION_MESSAGE,
            }
          }

          // Execute intent: after search, auto-chain inspect→run when the model stalls.
          if (canAutoContinueExecute(orchestration, {
            executeIntent,
            aborted: state.aborted,
            limit: TOOL_ROUND_LIMIT,
          })) {
            try {
              const auto = await autoContinueExecuteChain()
              if (auto.continued) {
                return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
              }
            } catch (error) {
              if (state.aborted || isAbortError(error)) return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
              console.error('[agent-worker] auto_execute_chain_failed', error)
              await emitTurnError(String(error?.message || error || '自动执行失败'), 'auto_execute_failed')
              return {
                turnId,
                status: 'error',
                toolRounds: orchestration.toolRounds,
                error: String(error?.message || error || '自动执行失败'),
              }
            }
          }

          if (hasSearchResult(orchestration) && !sawAssistantText) {
            await emitAssistantText(buildSearchSummaryText(orchestration.lastSearchResult, { executeIntent }))
            return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
          }
          if (!sawAssistantText && orchestration.toolRounds > 0) {
            await emitAssistantText(
              `已执行 ${orchestration.toolRounds} 个工具步骤，但模型未输出说明。请继续补充参数，或明确「执行 / 只列出结果」。`,
            )
            return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
          }
          return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
        }

        // Model called tools this round; if execute intent still incomplete after search, auto-chain.
        if (canAutoContinueExecute(orchestration, {
          executeIntent,
          aborted: state.aborted,
          limit: TOOL_ROUND_LIMIT,
        })) {
          // Give model one more natural round first only if it already inspected.
          if (!didInspect(orchestration)) {
            try {
              const auto = await autoContinueExecuteChain()
              if (auto.continued) {
                return { turnId, status: 'completed', toolRounds: orchestration.toolRounds }
              }
            } catch (error) {
              if (state.aborted || isAbortError(error)) return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
              console.error('[agent-worker] auto_execute_chain_failed', error)
              await emitTurnError(String(error?.message || error || '自动执行失败'), 'auto_execute_failed')
              return {
                turnId,
                status: 'error',
                toolRounds: orchestration.toolRounds,
                error: String(error?.message || error || '自动执行失败'),
              }
            }
          }
        }
      }
      return { turnId, status: 'aborted', toolRounds: orchestration.toolRounds }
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
