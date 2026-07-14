const FILE_TYPES = new Set(['file', 'file_excel', 'file_csv'])

function safeSchema(schema) {
  return (Array.isArray(schema) ? schema : [])
    .filter(item => item && typeof item === 'object')
    .map(item => ({ ...item, id: String(item.id || '').trim(), type: String(item.type || 'text').trim().toLowerCase() }))
    .filter(item => /^[A-Za-z][A-Za-z0-9_]{0,127}$/.test(item.id) && !item.hidden)
}

function safeAttachments(attachments) {
  return (Array.isArray(attachments) ? attachments : [])
    .filter(item => item && typeof item === 'object')
    .map(item => ({
      attachment_id: String(item.attachment_id || '').trim(),
      sanitized_name: String(item.sanitized_name || item.name || '附件').trim() || '附件',
      media_type: String(item.media_type || item.mediaType || '').trim(),
      size: Math.max(0, Number(item.size || 0) || 0),
    }))
    .filter(item => /^att_[A-Za-z0-9_-]{20,}$/.test(item.attachment_id))
}

function visible(spec, values) {
  const rule = spec.visible_when
  if (!rule || typeof rule !== 'object') return true
  const field = String(rule.field || '').trim()
  if (!field) return true
  if (Object.hasOwn(rule, 'equals')) return values[field] === rule.equals
  if (Array.isArray(rule.in)) return rule.in.includes(values[field])
  return true
}

function normalizeDateRange(value) {
  const source = value && typeof value === 'object' && !Array.isArray(value) ? value : {}
  return {
    ...(source.start ? { start: String(source.start) } : {}),
    ...(source.end ? { end: String(source.end) } : {}),
  }
}

function initialValue(spec, params) {
  if (Object.hasOwn(params, spec.id)) return params[spec.id]
  if (Object.hasOwn(spec, 'default') && spec.default !== null && spec.default !== undefined) return spec.default
  if (spec.type === 'checkbox') return []
  if (spec.type === 'date_range') return {}
  return ''
}

function missingRequired(spec, value) {
  if (!spec.required) return false
  if (FILE_TYPES.has(spec.type)) return !/^att_[A-Za-z0-9_-]{20,}$/.test(String(value || ''))
  if (spec.type === 'checkbox') return !Array.isArray(value) || value.length === 0
  if (spec.type === 'date_range') return !value?.start || !value?.end
  return value === null || value === undefined || String(value).trim() === ''
}

export function createApprovalParamForm({ schema = [], params = {}, attachments = [] } = {}) {
  const fields = safeSchema(schema)
  const attachmentItems = safeAttachments(attachments)
  const values = {}
  for (const spec of fields) {
    let value = initialValue(spec, params && typeof params === 'object' ? params : {})
    if (FILE_TYPES.has(spec.type) && !/^att_[A-Za-z0-9_-]{20,}$/.test(String(value || ''))) {
      const matchedAttachment = attachmentItems.find(item => item.sanitized_name === String(value || ''))
      if (matchedAttachment) value = matchedAttachment.attachment_id
    }
    values[spec.id] = value
  }

  const form = {
    fields,
    attachments: attachmentItems,
    values,
    setValue(id, value) {
      const field = fields.find(item => item.id === String(id || ''))
      if (!field) return
      if (field.type === 'number') {
        values[field.id] = value === '' || value === null ? '' : Number(value)
      } else if (field.type === 'checkbox') {
        values[field.id] = Array.isArray(value) ? value.filter(item => typeof item === 'string' || typeof item === 'number' || typeof item === 'boolean') : []
      } else if (field.type === 'date_range') {
        values[field.id] = normalizeDateRange(value)
      } else {
        values[field.id] = value === null || value === undefined ? '' : String(value)
      }
    },
    selectAttachment(id, attachmentId) {
      const field = fields.find(item => item.id === String(id || ''))
      const safeId = String(attachmentId || '').trim()
      if (!field || !FILE_TYPES.has(field.type) || !attachmentItems.some(item => item.attachment_id === safeId)) return
      values[field.id] = safeId
    },
    publicParams() {
      const result = {}
      for (const field of fields) {
        if (!visible(field, values)) continue
        const value = values[field.id]
        if (FILE_TYPES.has(field.type)) {
          if (/^att_[A-Za-z0-9_-]{20,}$/.test(String(value || ''))) result[field.id] = String(value)
          continue
        }
        if (field.type === 'date_range') {
          const range = normalizeDateRange(value)
          if (range.start || range.end) result[field.id] = range
          continue
        }
        if (field.type === 'number') {
          if (typeof value === 'number' && Number.isFinite(value)) result[field.id] = value
          continue
        }
        if (field.type === 'checkbox') {
          result[field.id] = Array.isArray(value) ? value.slice() : []
          continue
        }
        if (value !== undefined && value !== null) result[field.id] = String(value)
      }
      return result
    },
  }
  Object.defineProperty(form, 'submitDisabled', {
    enumerable: true,
    get: () => fields.some(field => visible(field, values) && missingRequired(field, values[field.id])),
  })
  return form
}

export function isApprovalParamVisible(spec, values) {
  return visible(spec || {}, values || {})
}
