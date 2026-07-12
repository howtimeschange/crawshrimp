const PUBLIC_METADATA_KEYS = new Set([
  'title',
  'url',
  'latency_ms',
  'latencyMs',
  'status',
  'state',
  'viewport',
  'width',
  'height',
  'captured_at',
  'capturedAt',
])

export function computeContainRect(containerWidth, containerHeight, sourceWidth, sourceHeight) {
  const cw = Math.max(0, Number(containerWidth) || 0)
  const ch = Math.max(0, Number(containerHeight) || 0)
  const sw = Math.max(1, Number(sourceWidth) || 1)
  const sh = Math.max(1, Number(sourceHeight) || 1)
  if (!cw || !ch) return { x: 0, y: 0, width: 0, height: 0 }
  const scale = Math.min(cw / sw, ch / sh)
  const width = sw * scale
  const height = sh * scale
  return {
    x: (cw - width) / 2,
    y: (ch - height) / 2,
    width,
    height,
  }
}

export function resizeCanvasForDpr(canvas, dpr = globalThis.devicePixelRatio || 1) {
  const safeDpr = Math.max(1, Number(dpr) || 1)
  const width = Math.max(1, Math.round((Number(canvas?.clientWidth) || 0) * safeDpr))
  const height = Math.max(1, Math.round((Number(canvas?.clientHeight) || 0) * safeDpr))
  if (canvas) {
    canvas.width = width
    canvas.height = height
  }
  return { width, height, dpr: safeDpr }
}

export function isFreshFrame(nextFrame, currentFrame) {
  const nextRevision = Number(nextFrame?.viewportRevision || 0) || 0
  const currentRevision = Number(currentFrame?.viewportRevision || 0) || 0
  if (nextRevision < currentRevision) return false
  if (nextRevision > currentRevision) return true
  return (Number(nextFrame?.frameSeq || 0) || 0) > (Number(currentFrame?.frameSeq || 0) || 0)
}

export function normalizeBrowserWatchFrame(message = {}) {
  const metadata = {}
  const source = message.metadata && typeof message.metadata === 'object' ? message.metadata : {}
  for (const [key, value] of Object.entries(source)) {
    if (PUBLIC_METADATA_KEYS.has(key)) metadata[key] = value
  }
  return {
    type: String(message.type || ''),
    bindingId: String(message.bindingId || message.browser_binding_id || ''),
    frameSeq: Number(message.frameSeq || message.frame_seq || 0) || 0,
    viewportRevision: Number(message.viewportRevision || message.viewport_revision || 0) || 0,
    jpeg: message.jpeg || null,
    metadata,
    receivedAt: Date.now(),
  }
}

export async function drawJpegFrame(canvas, arrayBuffer, metadata = {}) {
  if (!canvas || !arrayBuffer) return null
  const bitmap = await createImageBitmap(new Blob([arrayBuffer], { type: 'image/jpeg' }))
  const dpr = globalThis.devicePixelRatio || 1
  resizeCanvasForDpr(canvas, dpr)
  const rect = computeContainRect(canvas.clientWidth, canvas.clientHeight, bitmap.width, bitmap.height)
  const ctx = canvas.getContext('2d')
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.save()
  ctx.scale(dpr, dpr)
  ctx.drawImage(bitmap, rect.x, rect.y, rect.width, rect.height)
  ctx.restore()
  bitmap.close()
  return { rect, metadata }
}
