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

export function frameIdentity(frame = {}, bindingId = '') {
  return {
    bindingId: String(frame.bindingId || bindingId || ''),
    viewportRevision: Number(frame.viewportRevision || 0) || 0,
    frameSeq: Number(frame.frameSeq || 0) || 0,
  }
}

export function sameFrameIdentity(left = {}, right = {}) {
  return String(left.bindingId || '') === String(right.bindingId || '') &&
    (Number(left.viewportRevision || 0) || 0) === (Number(right.viewportRevision || 0) || 0) &&
    (Number(left.frameSeq || 0) || 0) === (Number(right.frameSeq || 0) || 0)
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

export function createBrowserFrameRenderer() {
  let renderGeneration = 0
  let mounted = true
  let currentIdentity = null

  return {
    setMounted(value) {
      mounted = value !== false
      if (!mounted) renderGeneration += 1
    },
    isCurrent(token) {
      return Boolean(
        mounted &&
        token &&
        token.generation === renderGeneration &&
        sameFrameIdentity(token.identity, currentIdentity)
      )
    },
    async render(canvas, frame = {}, bindingId = '') {
      const token = {
        generation: renderGeneration + 1,
        identity: frameIdentity(frame, bindingId),
      }
      renderGeneration = token.generation
      currentIdentity = token.identity
      if (!frame?.jpeg) return null
      return drawJpegFrame(canvas, frame.jpeg, frame.metadata || {}, {
        shouldDraw: () => this.isCurrent(token),
      })
    },
  }
}

export function acceptBrowserWatchFrame(frame = {}, plan = {}, latestBySubscription = new Map()) {
  const subscriptionId = String(plan.subscriptionId || '')
  const activeSubscriptionId = String(plan.activeSubscriptionId || '')
  const bindingId = String(frame.bindingId || '')
  const expectedBindingId = String(plan.expectedBindingId || '')
  if (!subscriptionId || subscriptionId !== activeSubscriptionId) return { accept: false, reason: 'subscription' }
  if (!plan.browserPanelExpanded) return { accept: false, reason: 'collapsed' }
  if (!plan.shouldWatch) return { accept: false, reason: 'inactive' }
  if (!bindingId || bindingId !== expectedBindingId) return { accept: false, reason: 'binding' }

  const key = `${subscriptionId}:${bindingId}`
  const current = latestBySubscription.get(key)
  if (!isFreshFrame(frame, current)) return { accept: false, reason: 'stale' }
  latestBySubscription.set(key, {
    frameSeq: frame.frameSeq,
    viewportRevision: frame.viewportRevision,
  })
  return { accept: true, reason: 'fresh' }
}

export function createBrowserWatchFrameGuard() {
  const latestBySubscription = new Map()
  return {
    accept(frame, plan) {
      return acceptBrowserWatchFrame(frame, plan, latestBySubscription)
    },
    clearSubscription(subscriptionId) {
      const prefix = `${String(subscriptionId || '')}:`
      for (const key of latestBySubscription.keys()) {
        if (key.startsWith(prefix)) latestBySubscription.delete(key)
      }
    },
    reset() {
      latestBySubscription.clear()
    },
  }
}

export function createBrowserWatchPortBuffer({ ttlMs = 3000, now = () => Date.now() } = {}) {
  const ports = new Map()

  function closePort(port) {
    try { port?.close?.() } catch {}
  }

  function prune() {
    const current = now()
    for (const [subscriptionId, entry] of ports.entries()) {
      if (entry.expiresAt <= current) {
        ports.delete(subscriptionId)
        closePort(entry.port)
      }
    }
  }

  return {
    receive(subscriptionId, port) {
      const safeSubscriptionId = String(subscriptionId || '')
      if (!safeSubscriptionId || !port) {
        closePort(port)
        return false
      }
      prune()
      const existing = ports.get(safeSubscriptionId)
      if (existing) closePort(existing.port)
      ports.set(safeSubscriptionId, {
        port,
        expiresAt: now() + Math.max(1, Number(ttlMs || 3000) || 3000),
      })
      return true
    },
    claim(subscriptionId) {
      const safeSubscriptionId = String(subscriptionId || '')
      if (!safeSubscriptionId) return null
      prune()
      const entry = ports.get(safeSubscriptionId)
      if (!entry) return null
      ports.delete(safeSubscriptionId)
      if (entry.expiresAt <= now()) {
        closePort(entry.port)
        return null
      }
      return entry.port
    },
    clear() {
      for (const entry of ports.values()) closePort(entry.port)
      ports.clear()
    },
  }
}

export function browserMediaStatusLabel(status) {
  if (status === 'live') return '直播中 · 浏览器画面'
  if (status === 'starting') return '连接中'
  if (status === 'reconnecting') return '重连中'
  if (status === 'error') return '预览错误'
  return '未直播'
}

export function browserPreviewErrorCopy(error) {
  const message = String(error || '').trim()
  if (!message) return '浏览器预览暂时不可用，请重试。'
  if (/cdp|screencast|websocket|target|targetid|debugger|private|127\.0\.0\.1|localhost|ws:|wss:/i.test(message)) {
    return '浏览器预览暂时不可用，请重试或在真实 Chrome 中打开。'
  }
  return message
}

export async function drawJpegFrame(canvas, arrayBuffer, metadata = {}, options = {}) {
  if (!canvas || !arrayBuffer) return null
  const bitmap = await createImageBitmap(new Blob([arrayBuffer], { type: 'image/jpeg' }))
  try {
    if (typeof options.shouldDraw === 'function' && !options.shouldDraw()) return null
    const dpr = globalThis.devicePixelRatio || 1
    resizeCanvasForDpr(canvas, dpr)
    const rect = computeContainRect(canvas.clientWidth, canvas.clientHeight, bitmap.width, bitmap.height)
    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('Missing 2d canvas context')
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    ctx.save()
    ctx.scale(dpr, dpr)
    ctx.drawImage(bitmap, rect.x, rect.y, rect.width, rect.height)
    ctx.restore()
    return { rect, metadata }
  } finally {
    bitmap.close?.()
  }
}
