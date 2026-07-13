export const AGENT_ATTACHMENT_LIMIT = 10
export const AGENT_ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024

const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/jpg', 'image/webp'])
const DOCUMENT_TYPES = new Set(['application/pdf', 'text/plain', 'text/markdown', 'text/csv'])
const SHEET_TYPES = new Set([
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.ms-excel',
])

export function attachmentKind(item = {}) {
  const mediaType = String(item.mediaType || item.media_type || '').toLowerCase()
  const name = String(item.name || item.sanitized_name || '').toLowerCase()
  if (IMAGE_TYPES.has(mediaType) || /\.(png|jpe?g|webp)$/.test(name)) return 'image'
  if (SHEET_TYPES.has(mediaType) || /\.(xlsx|xls|csv)$/.test(name)) return 'sheet'
  if (DOCUMENT_TYPES.has(mediaType) || /\.(pdf|txt|md)$/.test(name)) return 'document'
  return 'unsupported'
}

export function formatAttachmentSize(size) {
  const bytes = Math.max(0, Number(size || 0) || 0)
  if (bytes < 1024) return `${bytes} B`
  const kilobytes = bytes / 1024
  if (kilobytes < 1024) return `${trimUnit(kilobytes)} KB`
  return `${trimUnit(kilobytes / 1024)} MB`
}

export function buildAttachmentPreviewState(dto = {}, objectUrlFactory = defaultObjectUrlFactory) {
  const attachmentId = String(dto.attachment_id || dto.attachmentId || dto.id || '').trim()
  const sessionId = String(dto.session_id || dto.sessionId || '').trim()
  const name = String(dto.sanitized_name || dto.name || '附件').trim() || '附件'
  const mediaType = String(dto.media_type || dto.mediaType || '').trim()
  const size = Math.max(0, Number(dto.size || 0) || 0)
  const generatedObjectUrl = createPreviewObjectUrl(dto.preview, mediaType, objectUrlFactory)
  const objectUrl = generatedObjectUrl || String(dto.preview_object_url || dto.objectUrl || '').trim()
  const previewUrl = objectUrl || String(dto.preview_url || dto.previewUrl || '').trim()
  const item = {
    id: attachmentId || name,
    attachmentId,
    sessionId,
    name,
    mediaType,
    size,
    sizeLabel: formatAttachmentSize(size),
    previewUrl,
    objectUrl,
    kind: '',
    error: String(dto.error || '').trim(),
  }
  item.kind = attachmentKind(item)
  return item
}

export function mergeAgentAttachmentSelection(currentItems = [], payload = {}) {
  const existing = normalizeCurrentItems(currentItems)
  const selected = Array.isArray(payload?.attachments) ? payload.attachments : []
  const items = [...existing]
  const errors = normalizePayloadErrors(payload?.errors)
  const knownIds = new Set(items.map(item => item.attachmentId || item.id).filter(Boolean))

  for (const dto of selected) {
    const next = buildAttachmentPreviewState(dto)
    const label = next.name || '附件'
    if (!next.attachmentId) {
      errors.push(`${label} 上传失败，请重试`)
      revokeAttachmentPreviewUrls([next])
      continue
    }
    if (next.kind === 'unsupported') {
      errors.push(`${label} 文件类型不支持，未添加`)
      revokeAttachmentPreviewUrls([next])
      continue
    }
    if (next.size > AGENT_ATTACHMENT_MAX_BYTES) {
      errors.push(`${label} 超过 20 MB，未添加`)
      revokeAttachmentPreviewUrls([next])
      continue
    }
    if (items.length >= AGENT_ATTACHMENT_LIMIT) {
      errors.push(`最多 10 个附件，${label} 未添加`)
      revokeAttachmentPreviewUrls([next])
      continue
    }
    if (knownIds.has(next.attachmentId)) {
      revokeAttachmentPreviewUrls([next])
      continue
    }
    items.push(next)
    knownIds.add(next.attachmentId)
  }

  return { items, errors }
}

export function attachmentIdsFromSelection(items = []) {
  return (Array.isArray(items) ? items : [])
    .map(item => String(item?.attachmentId || '').trim())
    .filter(Boolean)
}

export function clearAgentAttachmentSelection(items = [], revoke = defaultRevokeObjectUrl) {
  revokeAttachmentPreviewUrls(items, revoke)
  return { items: [], errors: [] }
}

export async function cleanupStagedAgentAttachment(sessionId, item = {}, options = {}) {
  const deleteAttachment = options.deleteAttachment || defaultDeleteStagedAttachment
  const revoke = options.revoke || defaultRevokeObjectUrl
  const attachmentId = String(item?.attachmentId || item?.attachment_id || '').trim()
  const safeSessionId = String(sessionId || item?.sessionId || item?.session_id || '').trim()
  let error = ''
  if (safeSessionId && attachmentId) {
    try {
      await deleteAttachment(safeSessionId, attachmentId)
    } catch (exc) {
      error = exc?.message || '附件清理失败'
    }
  }
  revokeAttachmentPreviewUrls([item], revoke)
  return { ok: !error, error, attachmentId }
}

export async function cleanupStagedAgentAttachmentSelection(sessionId, items = [], options = {}) {
  const safeItems = Array.isArray(items) ? items : []
  const errors = []
  for (const item of safeItems) {
    const result = await cleanupStagedAgentAttachment(sessionId, item, options)
    if (result.error) errors.push(result.error)
  }
  return { items: [], errors }
}

export function revokeAttachmentPreviewUrls(items = [], revoke = defaultRevokeObjectUrl) {
  for (const item of Array.isArray(items) ? items : []) {
    const url = String(item?.objectUrl || '').trim()
    if (url) revoke(url)
  }
}

function normalizeCurrentItems(items) {
  return (Array.isArray(items) ? items : [])
    .map(item => item?.attachmentId ? item : buildAttachmentPreviewState(item))
    .filter(item => item?.attachmentId || item?.id)
}

function normalizePayloadErrors(errors = []) {
  return (Array.isArray(errors) ? errors : [])
    .map(error => {
      const name = String(error?.name || '').trim()
      const message = String(error?.message || error?.detail || '').trim()
      if (name && message) return `${name}: ${message}`
      return message || name
    })
    .filter(Boolean)
}

function createPreviewObjectUrl(preview = {}, mediaType = '', objectUrlFactory = defaultObjectUrlFactory) {
  const mime = String(preview?.mime || '').toLowerCase()
  const bytes = String(preview?.bytes || '').trim()
  if (!bytes || !IMAGE_TYPES.has(mime) || mime !== String(mediaType || '').toLowerCase()) return ''
  const raw = decodeBase64(bytes)
  if (!raw.length) return ''
  return objectUrlFactory.createObjectURL(new Blob([raw], { type: mime }))
}

function decodeBase64(value) {
  try {
    if (typeof atob === 'function') {
      const binary = atob(value)
      return Uint8Array.from(binary, char => char.charCodeAt(0))
    }
    if (typeof Buffer !== 'undefined') {
      return Uint8Array.from(Buffer.from(value, 'base64'))
    }
  } catch {
    return new Uint8Array()
  }
  return new Uint8Array()
}

function trimUnit(value) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1).replace(/\.0$/, '')
}

function defaultRevokeObjectUrl(url) {
  if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') URL.revokeObjectURL(url)
}

function defaultDeleteStagedAttachment(sessionId, attachmentId) {
  if (typeof window === 'undefined') return undefined
  return window?.cs?.agent?.deleteStagedAttachment?.(sessionId, attachmentId)
}

const defaultObjectUrlFactory = {
  createObjectURL(blob) {
    if (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
      return URL.createObjectURL(blob)
    }
    return ''
  },
}
