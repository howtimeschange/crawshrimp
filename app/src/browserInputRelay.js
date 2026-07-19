'use strict'

const { sameSenderFrame } = require('./browserMediaManager')

function finitePositive(value) {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : 0
}

function mapCssPointToCdp(point = {}, canvas = {}, metadata = {}) {
  const canvasWidth = finitePositive(canvas.width)
  const canvasHeight = finitePositive(canvas.height)
  const deviceWidth = finitePositive(metadata.deviceWidth || metadata.width)
  const deviceHeight = finitePositive(metadata.deviceHeight || metadata.height)
  const dpr = finitePositive(metadata.deviceScaleFactor || metadata.devicePixelRatio || metadata.dpr) || 1
  const x = Number(point.x)
  const y = Number(point.y)
  if (!canvasWidth || !canvasHeight || !deviceWidth || !deviceHeight || !Number.isFinite(x) || !Number.isFinite(y)) {
    throw new Error('browser input coordinates are invalid')
  }
  const width = deviceWidth / dpr
  const height = deviceHeight / dpr
  const scale = Math.min(canvasWidth / width, canvasHeight / height)
  const contentWidth = width * scale
  const contentHeight = height * scale
  const offsetX = (canvasWidth - contentWidth) / 2
  const offsetY = (canvasHeight - contentHeight) / 2
  if (x < offsetX || y < offsetY || x > offsetX + contentWidth || y > offsetY + contentHeight) {
    throw new Error('browser input is outside the preview letterbox')
  }
  return {
    x: (x - offsetX) / scale,
    y: (y - offsetY) / scale,
    width,
    height,
  }
}

function normalizeInput(input = {}, metadata = {}) {
  if (!input || typeof input !== 'object') throw new Error('browser input is invalid')
  const kind = String(input.type || '')
  const viewportRevision = Number(input.viewportRevision || 0)
  if (!Number.isInteger(viewportRevision) || viewportRevision <= 0) throw new Error('browser input viewport revision is invalid')

  if (kind === 'mouse') {
    const phase = String(input.phase || '')
    const cdpType = { move: 'mouseMoved', down: 'mousePressed', up: 'mouseReleased' }[phase]
    if (!cdpType) throw new Error('browser mouse input is invalid')
    const point = mapCssPointToCdp(input, input.canvas, metadata)
    return {
      viewportRevision,
      method: 'Input.dispatchMouseEvent',
      params: {
        type: cdpType,
        x: point.x,
        y: point.y,
        button: phase === 'move' ? 'none' : 'left',
        buttons: phase === 'down' ? 1 : 0,
        clickCount: phase === 'move' ? 0 : 1,
      },
      viewport: { width: point.width, height: point.height },
    }
  }
  if (kind === 'wheel') {
    const point = mapCssPointToCdp(input, input.canvas, metadata)
    const deltaX = Number(input.deltaX || 0)
    const deltaY = Number(input.deltaY || 0)
    if (!Number.isFinite(deltaX) || !Number.isFinite(deltaY)) throw new Error('browser wheel input is invalid')
    return {
      viewportRevision,
      method: 'Input.dispatchMouseEvent',
      params: { type: 'mouseWheel', x: point.x, y: point.y, deltaX, deltaY },
      viewport: { width: point.width, height: point.height },
    }
  }
  if (kind === 'key') {
    const type = String(input.typeCode || '')
    if (!['keyDown', 'keyUp', 'char', 'rawKeyDown'].includes(type)) throw new Error('browser key input is invalid')
    return {
      viewportRevision,
      method: 'Input.dispatchKeyEvent',
      params: {
        type,
        key: String(input.key || ''),
        code: String(input.code || ''),
        text: String(input.text || ''),
        modifiers: Number.isInteger(Number(input.modifiers)) ? Number(input.modifiers) : 0,
      },
      viewport: {},
    }
  }
  if (kind === 'text') {
    const text = String(input.text || '')
    if (!text) throw new Error('browser text input is invalid')
    return {
      viewportRevision,
      method: 'Input.insertText',
      params: { text },
      viewport: {},
    }
  }
  throw new Error('browser input type is not allowed')
}

class BrowserInputRelay {
  constructor({ mediaManager, getSurfaceRuntime, requestLease, authorizeInput, releaseLease } = {}) {
    if (!mediaManager) throw new Error('mediaManager is required')
    if (typeof requestLease !== 'function' || typeof authorizeInput !== 'function' || typeof releaseLease !== 'function') {
      throw new Error('browser input relay Gateway methods are required')
    }
    this.mediaManager = mediaManager
    this.getSurfaceRuntime = typeof getSurfaceRuntime === 'function' ? getSurfaceRuntime : () => null
    this.requestLease = requestLease
    this.authorizeInput = authorizeInput
    this.releaseLease = releaseLease
    this.leases = new Map()
  }

  async requestControl({ bindingId, sessionId, windowId } = {}, senderFrame) {
    const safeBindingId = String(bindingId || '').trim()
    const safeSessionId = String(sessionId || '').trim()
    const safeWindowId = String(windowId || '').trim()
    if (!safeBindingId || !safeSessionId || !safeWindowId) throw new Error('browser control request is invalid')
    const surfaceRuntime = this.getSurfaceRuntime()
    const useNativeSurface = Boolean(surfaceRuntime && (
      typeof surfaceRuntime.hasBinding !== 'function' || surfaceRuntime.hasBinding(safeBindingId)
    ))
    const owner = useNativeSurface ? surfaceRuntime : this.mediaManager
    owner.assertBindingOwner(safeBindingId, senderFrame)
    const context = useNativeSurface
      ? surfaceRuntime.getBindingContext(safeBindingId, senderFrame)
      : this.mediaManager.getFrameContext(safeBindingId, senderFrame)
    const revision = Number(context?.viewportRevision || 0)
    if (!Number.isInteger(revision) || revision <= 0) throw new Error('browser preview frame is not ready for control')
    const lease = await this.requestLease({
      binding_id: safeBindingId,
      session_id: safeSessionId,
      window_id: safeWindowId,
      viewport_revision: revision,
      lease_seconds: 300,
    })
    const leaseId = String(lease?.lease_id || '').trim()
    if (!leaseId || String(lease?.browser_binding_id || '') !== safeBindingId) throw new Error('browser control lease was rejected')
    const record = {
      leaseId,
      bindingId: safeBindingId,
      sessionId: safeSessionId,
      windowId: safeWindowId,
      senderFrame,
      viewportRevision: revision,
      cdpSession: null,
      surfaceRuntime: useNativeSurface ? surfaceRuntime : null,
    }
    this.leases.set(leaseId, record)
    if (record.surfaceRuntime) {
      try {
        record.surfaceRuntime.grantControl({
          bindingId: safeBindingId,
          leaseId,
          senderFrame,
          expiresAt: String(lease?.expires_at || ''),
        })
      } catch (error) {
        this.leases.delete(leaseId)
        await this.releaseLease(leaseId, {
          binding_id: safeBindingId,
          session_id: safeSessionId,
          window_id: safeWindowId,
        }).catch(() => {})
        throw error
      }
    }
    return {
      lease_id: leaseId,
      browser_binding_id: safeBindingId,
      viewport_revision: revision,
      expires_at: String(lease?.expires_at || ''),
      state: String(lease?.state || 'active'),
    }
  }

  async sendInput(leaseId, input, senderFrame) {
    const lease = this._ownedLease(leaseId, senderFrame)
    if (lease.surfaceRuntime) {
      throw new Error('native embedded surface accepts input directly while its control lease is active')
    }
    const context = this.mediaManager.getFrameContext(lease.bindingId, senderFrame)
    if (!context || Number(context.viewportRevision || 0) !== lease.viewportRevision) {
      throw new Error('browser input viewport is stale')
    }
    if (Number(input?.viewportRevision || 0) !== lease.viewportRevision) {
      throw new Error('browser input viewport is stale')
    }
    const command = normalizeInput(input, context.metadata || {})
    if (command.viewportRevision !== lease.viewportRevision) throw new Error('browser input viewport is stale')
    await this.authorizeInput(lease.leaseId, {
      binding_id: lease.bindingId,
      session_id: lease.sessionId,
      window_id: lease.windowId,
      viewport_revision: lease.viewportRevision,
      method: command.method,
      params: command.params,
      viewport: command.viewport,
    })
    if (!lease.cdpSession) lease.cdpSession = await this.mediaManager.openInputSession(lease.bindingId, senderFrame)
    await lease.cdpSession.send(command.method, command.params)
    return { ok: true }
  }

  async releaseControl(leaseId, senderFrame) {
    const lease = this._ownedLease(leaseId, senderFrame)
    let result
    try {
      result = await this.releaseLease(lease.leaseId, {
        binding_id: lease.bindingId,
        session_id: lease.sessionId,
        window_id: lease.windowId,
      })
    } finally {
      this.leases.delete(lease.leaseId)
      await this._closeSession(lease)
    }
    return {
      lease_id: lease.leaseId,
      state: String(result?.state || 'released'),
      resume_required: Boolean(result?.resume_required),
    }
  }

  async releaseForSenderFrame(senderFrame) {
    const leases = [...this.leases.values()].filter(lease => sameSenderFrame(lease.senderFrame, senderFrame))
    await Promise.all(leases.map(lease => this.releaseControl(lease.leaseId, senderFrame).catch(() => {
      this.leases.delete(lease.leaseId)
      return this._closeSession(lease)
    })))
  }

  async releaseForBinding(bindingId, senderFrame) {
    const safeBindingId = String(bindingId || '').trim()
    if (!safeBindingId) throw new Error('bindingId is required')
    const leases = [...this.leases.values()].filter(lease => (
      lease.bindingId === safeBindingId && sameSenderFrame(lease.senderFrame, senderFrame)
    ))
    if (!leases.length) return { ok: true, released: false }
    await Promise.all(leases.map(lease => this.releaseControl(lease.leaseId, senderFrame).catch(() => {
      this.leases.delete(lease.leaseId)
      return this._closeSession(lease)
    })))
    return { ok: true, released: true }
  }

  async releaseAll() {
    const leases = [...this.leases.values()]
    await Promise.all(leases.map(lease => this.releaseControl(lease.leaseId, lease.senderFrame).catch(() => {
      this.leases.delete(lease.leaseId)
      return this._closeSession(lease)
    })))
  }

  _ownedLease(leaseId, senderFrame) {
    const lease = this.leases.get(String(leaseId || ''))
    if (!lease) throw new Error('browser control lease is not active')
    if (!sameSenderFrame(lease.senderFrame, senderFrame)) throw new Error('browser control lease owner mismatch')
    return lease
  }

  async _closeSession(lease) {
    if (lease?.surfaceRuntime) {
      try { lease.surfaceRuntime.revokeControl(lease.leaseId, lease.senderFrame) } catch {}
      lease.surfaceRuntime = null
    }
    const session = lease?.cdpSession
    lease.cdpSession = null
    if (session?.close) await session.close()
  }
}

module.exports = { BrowserInputRelay, mapCssPointToCdp, normalizeInput }
