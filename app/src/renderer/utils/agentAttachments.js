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
  return 'document'
}

export function formatAttachmentSize(size) {
  const bytes = Math.max(0, Number(size || 0) || 0)
  if (bytes < 1024) return `${bytes} B`
  const kilobytes = bytes / 1024
  if (kilobytes < 1024) return `${trimUnit(kilobytes)} KB`
  return `${trimUnit(kilobytes / 1024)} MB`
}

export function buildAttachmentPreviewState(dto = {}) {
  const attachmentId = String(dto.attachment_id || dto.attachmentId || dto.id || '').trim()
  const name = String(dto.sanitized_name || dto.name || '附件').trim() || '附件'
  const mediaType = String(dto.media_type || dto.mediaType || '').trim()
  const size = Math.max(0, Number(dto.size || 0) || 0)
  const objectUrl = String(dto.preview_object_url || dto.objectUrl || '').trim()
  const previewUrl = objectUrl || String(dto.preview_url || dto.previewUrl || '').trim()
  const item = {
    id: attachmentId || name,
    attachmentId,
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
  const errors = []
  const knownIds = new Set(items.map(item => item.attachmentId || item.id).filter(Boolean))

  for (const dto of selected) {
    const next = buildAttachmentPreviewState(dto)
    const label = next.name || '附件'
    if (!next.attachmentId) {
      errors.push(`${label} 上传失败，请重试`)
      continue
    }
    if (next.size > AGENT_ATTACHMENT_MAX_BYTES) {
      errors.push(`${label} 超过 20 MB，未添加`)
      continue
    }
    if (items.length >= AGENT_ATTACHMENT_LIMIT) {
      errors.push(`最多 10 个附件，${label} 未添加`)
      continue
    }
    if (knownIds.has(next.attachmentId)) continue
    items.push(next)
    knownIds.add(next.attachmentId)
  }

  return { items, errors }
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

function trimUnit(value) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1).replace(/\.0$/, '')
}

function defaultRevokeObjectUrl(url) {
  if (typeof URL?.revokeObjectURL === 'function') URL.revokeObjectURL(url)
}
