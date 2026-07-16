'use strict'

const crypto = require('node:crypto')
const { ScreencastPump, createCdpSession } = require('./screencastPump')

function sameSenderFrame(left, right) {
  if (!left || !right) return false
  const leftProcessId = Number(left.processId)
  const rightProcessId = Number(right.processId)
  const leftRoutingId = Number(left.routingId)
  const rightRoutingId = Number(right.routingId)
  if (
    Number.isInteger(leftProcessId) && Number.isInteger(rightProcessId) &&
    Number.isInteger(leftRoutingId) && Number.isInteger(rightRoutingId)
  ) {
    return leftProcessId === rightProcessId && leftRoutingId === rightRoutingId
  }
  const leftFrameTreeNodeId = Number(left.frameTreeNodeId)
  const rightFrameTreeNodeId = Number(right.frameTreeNodeId)
  return Number.isInteger(leftFrameTreeNodeId) && Number.isInteger(rightFrameTreeNodeId) &&
    leftFrameTreeNodeId === rightFrameTreeNodeId
}

function isSenderDestroyed(senderFrame) {
  try {
    return Boolean(senderFrame?.isDestroyed?.())
  } catch {
    return true
  }
}

function normalizeBindingId(bindingId) {
  const text = String(bindingId || '').trim()
  if (!text) throw new Error('bindingId is required')
  return text
}

function clonePublicMetadata(metadata = {}) {
  return JSON.parse(JSON.stringify(metadata || {}))
}

async function resolveTargetWebSocket(bootstrap, fetchImpl = fetch) {
  const direct = String(bootstrap?.webSocketDebuggerUrl || bootstrap?.target_ws_url || '').trim()
  if (direct) return direct
  const cdpBaseUrl = String(bootstrap?.cdp_base_url || '').trim()
  const targetId = String(bootstrap?.target_id || '').trim()
  if (!cdpBaseUrl || !targetId) throw new Error('media bootstrap is missing target connection metadata')
  const response = await fetchImpl(new URL('/json/list', cdpBaseUrl))
  if (!response.ok) throw new Error(`failed to resolve private CDP target: ${response.status}`)
  const targets = await response.json()
  const target = Array.isArray(targets) ? targets.find(item => String(item.id || '') === targetId) : null
  const wsUrl = String(target?.webSocketDebuggerUrl || '').trim()
  if (!wsUrl) throw new Error('private CDP target WebSocket was not found')
  return wsUrl
}

class BrowserMediaManager {
  constructor({
    fetchMediaBootstrap,
    createPump,
    isTrustedSender = () => true,
    fetchImpl = fetch,
    createInputSession = createCdpSession,
    now = () => Date.now(),
    handoffLeaseTtlMs = 3000,
  } = {}) {
    if (typeof fetchMediaBootstrap !== 'function') throw new Error('fetchMediaBootstrap is required')
    this.fetchMediaBootstrap = fetchMediaBootstrap
    this.createPump = createPump || (options => new ScreencastPump(options))
    this.isTrustedSender = isTrustedSender
    this.fetchImpl = fetchImpl
    this.createInputSession = createInputSession
    this.now = now
    this.handoffLeaseTtlMs = Math.max(1, Number(handoffLeaseTtlMs || 3000) || 3000)
    this.active = null
    this.subscriptions = new Map()
    this.handoffLeases = new Map()
  }

  async startWatch(bindingId, port, senderFrame) {
    const safeBindingId = normalizeBindingId(bindingId)
    this.assertTrusted(senderFrame)
    if (!port || typeof port.postMessage !== 'function') throw new Error('MessagePort is required')
    if (this.active) await this.stopSubscription(this.active, { allowAnySender: true })

    const subscriptionId = `bs_${crypto.randomUUID()}`
    const subscription = {
      subscriptionId,
      id: subscriptionId,
      bindingId: safeBindingId,
      port,
      senderFrame,
      active: true,
      pump: null,
    }
    this.subscriptions.set(subscriptionId, subscription)
    this.active = subscription

    try {
      const bootstrap = await this.fetchMediaBootstrap(safeBindingId)
      this.assertCurrentSubscription(subscription)
      const webSocketDebuggerUrl = await resolveTargetWebSocket(bootstrap, this.fetchImpl)
      this.assertCurrentSubscription(subscription)
      const viewportRevision = Number(bootstrap?.target_generation || bootstrap?.viewport_revision || 1) || 1
      const pump = this.createPump({
        bindingId: safeBindingId,
        viewportRevision,
        onFrameReady: frame => this.deliverFrame(subscriptionId, frame),
        onError: error => this.handlePumpError(subscriptionId, error),
      })
      subscription.pump = pump
      this.assertCurrentSubscription(subscription)
      this.armPort(subscription)
      await pump.start({ webSocketDebuggerUrl })
      if (!this.isCurrentSubscription(subscription)) {
        await this.stopPumpQuietly(subscription, pump)
        this.assertCurrentSubscription(subscription)
      }
      return subscription
    } catch (error) {
      await this.stopSubscription(subscription, { allowAnySender: true })
      throw error
    }
  }

  async stopWatch(subscriptionId, senderFrame) {
    const subscription = this.subscriptions.get(String(subscriptionId || ''))
    if (!subscription) return { ok: true }
    this.assertTrusted(senderFrame)
    if (!sameSenderFrame(subscription.senderFrame, senderFrame)) {
      throw new Error('subscription owner sender mismatch')
    }
    await this.stopSubscription(subscription)
    return { ok: true }
  }

  assertBindingOwner(bindingId, senderFrame) {
    const safeBindingId = normalizeBindingId(bindingId)
    this.assertTrusted(senderFrame)
    const subscription = this.active
    if (!subscription) throw new Error('no active watch subscription')
    if (subscription.bindingId !== safeBindingId || !sameSenderFrame(subscription.senderFrame, senderFrame)) {
      throw new Error('binding owner mismatch')
    }
    return true
  }

  getFrameContext(bindingId, senderFrame) {
    this.assertBindingOwner(bindingId, senderFrame)
    const context = this.active?.frameContext
    if (!context || !Number.isInteger(Number(context.viewportRevision)) || Number(context.viewportRevision) <= 0) return null
    return {
      viewportRevision: Number(context.viewportRevision),
      metadata: clonePublicMetadata(context.metadata || {}),
    }
  }

  async openInputSession(bindingId, senderFrame) {
    const safeBindingId = normalizeBindingId(bindingId)
    this.assertBindingOwner(safeBindingId, senderFrame)
    const bootstrap = await this.fetchMediaBootstrap(safeBindingId)
    const webSocketDebuggerUrl = await resolveTargetWebSocket(bootstrap, this.fetchImpl)
    return this.createInputSession(webSocketDebuggerUrl)
  }

  beginHandoff(bindingId, senderFrame) {
    const safeBindingId = normalizeBindingId(bindingId)
    this.assertTrusted(senderFrame)
    const subscription = this.active
    if (!subscription) throw new Error('no active watch subscription')
    if (subscription.bindingId !== safeBindingId || !sameSenderFrame(subscription.senderFrame, senderFrame)) {
      throw new Error('binding owner mismatch')
    }
    const token = `bh_${crypto.randomUUID()}`
    const lease = {
      token,
      bindingId: subscription.bindingId,
      subscriptionId: subscription.subscriptionId,
      senderFrame: subscription.senderFrame,
      expiresAt: this.now() + this.handoffLeaseTtlMs,
    }
    this.handoffLeases.set(safeBindingId, lease)
    return {
      token,
      bindingId: lease.bindingId,
      subscriptionId: lease.subscriptionId,
    }
  }

  consumeHandoffLease(bindingId, senderFrame, token) {
    const safeBindingId = normalizeBindingId(bindingId)
    this.assertTrusted(senderFrame)
    const lease = this.handoffLeases.get(safeBindingId)
    if (!lease) throw new Error('no browser handoff lease')
    if (lease.token !== String(token || '')) throw new Error('browser handoff token mismatch')
    if (lease.expiresAt <= this.now()) {
      this.handoffLeases.delete(safeBindingId)
      throw new Error('browser handoff lease expired')
    }
    if (!sameSenderFrame(lease.senderFrame, senderFrame)) throw new Error('browser handoff owner mismatch')
    if (isSenderDestroyed(lease.senderFrame)) throw new Error('browser handoff owner destroyed')
    this.handoffLeases.delete(safeBindingId)
    return {
      bindingId: lease.bindingId,
      subscriptionId: lease.subscriptionId,
    }
  }

  clearHandoffLease(handoff) {
    const bindingId = String(handoff?.bindingId || '')
    if (!bindingId) return
    const lease = this.handoffLeases.get(bindingId)
    if (!lease) return
    if (!handoff?.token || lease.token === handoff.token) this.handoffLeases.delete(bindingId)
  }

  async forceStopWatch(subscriptionId) {
    const subscription = this.subscriptions.get(String(subscriptionId || ''))
    if (!subscription) return { ok: true }
    await this.stopSubscription(subscription, { allowAnySender: true })
    return { ok: true }
  }

  async stopMatchingActiveWatch(bindingId, senderFrame) {
    const safeBindingId = normalizeBindingId(bindingId)
    this.assertTrusted(senderFrame)
    if (isSenderDestroyed(senderFrame)) throw new Error('browser handoff sender destroyed')

    const subscription = this.active
    if (!subscription || subscription.bindingId !== safeBindingId || !sameSenderFrame(subscription.senderFrame, senderFrame)) {
      return { ok: true, stopped: false }
    }

    await this.stopSubscription(subscription, { allowAnySender: true })
    return {
      ok: true,
      stopped: true,
      subscriptionId: subscription.subscriptionId,
    }
  }

  async stopAll() {
    const active = Array.from(this.subscriptions.values())
    for (const subscription of active) await this.stopSubscription(subscription, { allowAnySender: true })
  }

  async stopForSenderFrame(senderFrame) {
    const active = Array.from(this.subscriptions.values()).filter(subscription => sameSenderFrame(subscription.senderFrame, senderFrame))
    for (const subscription of active) await this.stopSubscription(subscription, { allowAnySender: true })
    this.clearHandoffLeasesForSender(senderFrame)
  }

  assertTrusted(senderFrame) {
    if (!this.isTrustedSender(senderFrame)) throw new Error('untrusted browser watch sender')
    if (isSenderDestroyed(senderFrame)) throw new Error('browser watch sender destroyed')
  }

  isCurrentSubscription(subscription) {
    return Boolean(
      subscription?.active &&
      this.active === subscription &&
      this.subscriptions.get(subscription.subscriptionId) === subscription
    )
  }

  assertCurrentSubscription(subscription) {
    if (!this.isCurrentSubscription(subscription)) throw new Error('watch subscription was superseded')
  }

  async stopPumpQuietly(subscription, pump) {
    try {
      await pump?.stop?.()
    } catch (error) {
      subscription.cleanupError = error
    }
  }

  clearHandoffLeasesForSender(senderFrame) {
    for (const [bindingId, lease] of this.handoffLeases.entries()) {
      if (sameSenderFrame(lease.senderFrame, senderFrame)) this.handoffLeases.delete(bindingId)
    }
  }

  armPort(subscription) {
    const stop = () => {
      this.stopSubscription(subscription, { allowAnySender: true }).catch(() => {})
    }
    if (typeof subscription.port.once === 'function') subscription.port.once('close', stop)
    if (typeof subscription.port.on === 'function') subscription.port.on('messageerror', stop)
    if (typeof subscription.port.start === 'function') subscription.port.start()
  }

  handlePumpError(subscriptionId, error) {
    const subscription = this.subscriptions.get(subscriptionId)
    if (!subscription || this.active !== subscription) return
    this.postPortError(subscription, error?.message || 'screencast failed')
    this.stopSubscription(subscription, { allowAnySender: true }).catch(() => {})
  }

  postPortError(subscription, message) {
    if (!subscription?.port || typeof subscription.port.postMessage !== 'function') return
    try {
      subscription.port.postMessage({
        type: 'error',
        bindingId: subscription.bindingId,
        message: String(message || '浏览器预览连接失败'),
      })
    } catch {
      // Port may already be closed; renderer will also observe close.
    }
  }

  deliverFrame(subscriptionId, frame) {
    const subscription = this.subscriptions.get(subscriptionId)
    if (!subscription || !subscription.active || this.active !== subscription) return
    if (isSenderDestroyed(subscription.senderFrame)) {
      void this.stopSubscription(subscription, { allowAnySender: true })
      return
    }
    const jpeg = frame.jpeg instanceof ArrayBuffer
      ? frame.jpeg
      : frame.jpeg.buffer.slice(frame.jpeg.byteOffset, frame.jpeg.byteOffset + frame.jpeg.byteLength)
    // Prefer structured clone without transfer: Electron MessagePort transfer of
    // detached ArrayBuffers has dropped first frames in production, leaving the UI
    // stuck on "正在连接浏览器预览" when Chrome only paints infrequently.
    const payload = {
      type: 'frame',
      bindingId: subscription.bindingId,
      frameSeq: Number(frame.frameSeq || 0),
      viewportRevision: Number(frame.viewportRevision || 0),
      metadata: clonePublicMetadata(frame.metadata || {}),
      jpeg,
    }
    subscription.frameContext = {
      viewportRevision: payload.viewportRevision,
      metadata: clonePublicMetadata(payload.metadata || {}),
    }
    try {
      subscription.port.postMessage(payload)
    } catch (error) {
      this.handlePumpError(subscriptionId, error)
    }
  }

  async stopSubscription(subscription, { allowAnySender = false } = {}) {
    if (!subscription || !subscription.active) return
    subscription.active = false
    subscription.frameContext = null
    if (this.active === subscription) this.active = null
    this.subscriptions.delete(subscription.subscriptionId)
    try {
      subscription.port?.close?.()
    } catch {}
    try {
      await subscription.pump?.stop?.()
    } catch (error) {
      subscription.cleanupError = error
    }
  }
}

module.exports = {
  BrowserMediaManager,
  resolveTargetWebSocket,
  sameSenderFrame,
}
