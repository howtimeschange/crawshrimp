'use strict'

const path = require('path')

const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])

function protectAgentAttachmentForRenderer(item = {}) {
  const protectedItem = {
    attachment_id: String(item.attachment_id || ''),
    session_id: String(item.session_id || ''),
    sanitized_name: String(item.sanitized_name || ''),
    media_type: String(item.media_type || ''),
    size: Number(item.size || 0) || 0,
    sha256: String(item.sha256 || ''),
    state: String(item.state || ''),
  }
  const preview = protectPreviewForRenderer(item.preview, protectedItem.media_type)
  if (preview) protectedItem.preview = preview
  return protectedItem
}

async function protectAgentAttachmentSelectionForRenderer(payload = {}, options = {}) {
  const attachments = Array.isArray(payload?.attachments) ? payload.attachments : []
  const selectedPaths = Array.isArray(options?.selectedPaths) ? options.selectedPaths : []
  const errors = normalizeAttachmentErrors(payload?.errors)
  const knownErrors = new Set(errors.map(error => `${error.code}:${error.name}`))
  if (selectedPaths.length > 10) {
    for (const selectedPath of selectedPaths.slice(10)) {
      const name = path.basename(String(selectedPath || 'attachment')) || 'attachment'
      if (knownErrors.has(`too_many_attachments:${name}`)) continue
      errors.push({
        name,
        code: 'too_many_attachments',
        message: `最多 10 个附件，${name} 未添加`,
      })
    }
  }
  return {
    attachments: attachments.map(protectAgentAttachmentForRenderer).filter(item => item.attachment_id),
    errors,
  }
}

function protectPreviewForRenderer(preview = {}, mediaType = '') {
  const mime = String(preview?.mime || '').toLowerCase()
  const bytes = String(preview?.bytes || '').trim()
  if (!bytes || !IMAGE_TYPES.has(mime) || mime !== String(mediaType || '').toLowerCase()) return null
  return { mime, bytes }
}

function normalizeAttachmentErrors(errors = []) {
  return (Array.isArray(errors) ? errors : []).map(error => ({
    name: path.basename(String(error?.name || 'attachment')) || 'attachment',
    code: String(error?.code || 'attachment_rejected'),
    message: String(error?.message || error?.detail || '附件未添加'),
  }))
}

module.exports = {
  protectAgentAttachmentForRenderer,
  protectAgentAttachmentSelectionForRenderer,
}
