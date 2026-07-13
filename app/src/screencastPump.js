'use strict'

const { EventEmitter } = require('node:events')

function parseJsonPayload(message) {
  if (typeof message === 'string') return JSON.parse(message)
  if (Buffer.isBuffer(message)) return JSON.parse(message.toString('utf8'))
  if (message instanceof ArrayBuffer) return JSON.parse(Buffer.from(message).toString('utf8'))
  return JSON.parse(Buffer.from(message).toString('utf8'))
}

async function openCdpSocket(webSocketDebuggerUrl) {
  const ws = new WebSocket(webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    let settled = false
    const closeConnectingSocket = () => {
      if (ws.readyState !== WebSocket.CONNECTING) return
      if (typeof ws.close === 'function') ws.close()
      else if (typeof ws.terminate === 'function') ws.terminate()
    }
    const settle = (callback, value) => {
      if (settled) return
      settled = true
      clearTimeout(timeout)
      callback(value)
    }
    const fail = error => {
      closeConnectingSocket()
      settle(reject, error)
    }
    const timeout = setTimeout(() => fail(new Error('timed out connecting to CDP target')), 10_000)
    ws.addEventListener('open', () => {
      settle(resolve)
    }, { once: true })
    ws.addEventListener('error', event => {
      fail(event.error || new Error('failed to connect to CDP target'))
    }, { once: true })
  })
  return ws
}

async function createCdpSession(webSocketDebuggerUrl) {
  const ws = await openCdpSocket(webSocketDebuggerUrl)
  const emitter = new EventEmitter()
  const pending = new Map()
  let nextId = 1
  let fatalEmitted = false

  function rejectPending(error) {
    for (const { reject } of pending.values()) reject(error)
    pending.clear()
  }

  function emitFatal(error) {
    rejectPending(error)
    if (fatalEmitted) return
    fatalEmitted = true
    emitter.emit('fatal', publicError(error))
  }

  ws.addEventListener('message', event => {
    const payload = parseJsonPayload(event.data)
    if (payload.id && pending.has(payload.id)) {
      const { resolve, reject } = pending.get(payload.id)
      pending.delete(payload.id)
      if (payload.error) reject(new Error(payload.error.message || 'CDP command failed'))
      else resolve(payload.result || {})
      return
    }
    if (payload.method) emitter.emit(payload.method, payload.params || {})
  })

  ws.addEventListener('close', () => {
    const error = new Error('CDP socket closed')
    emitFatal(error)
  })

  ws.addEventListener('error', event => {
    emitFatal(event.error || new Error('CDP socket error'))
  })

  emitter.send = (method, params = {}) => {
    if (ws.readyState !== WebSocket.OPEN) {
      return Promise.reject(new Error(`CDP socket is not open for ${method}`))
    }
    const id = nextId
    nextId += 1
    ws.send(JSON.stringify({ id, method, params }))
    return new Promise((resolve, reject) => {
      pending.set(id, { resolve, reject })
    })
  }
  emitter.close = async () => {
    if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) ws.close()
  }
  return emitter
}

function redactPrivateText(value) {
  return String(value || '')
    .replace(/wss?:\/\/[^\s'"`]+/gi, '[redacted-ws]')
    .replace(/https?:\/\/127\.0\.0\.1:\d+[^\s'"`]*/gi, '[redacted-local-url]')
    .replace(/https?:\/\/localhost:\d+[^\s'"`]*/gi, '[redacted-local-url]')
}

function publicError(error, fallback = 'screencast failed') {
  const next = new Error(redactPrivateText(error?.message || fallback))
  next.cause = error
  return next
}

class ScreencastPump {
  constructor({
    bindingId,
    viewportRevision = 1,
    connect = createCdpSession,
    onFrameReady,
    onError = () => {},
  } = {}) {
    if (!bindingId) throw new Error('bindingId is required')
    if (typeof onFrameReady !== 'function') throw new Error('onFrameReady is required')
    this.bindingId = bindingId
    this.viewportRevision = Number(viewportRevision || 1)
    this.connect = connect
    this.onFrameReady = onFrameReady
    this.onError = onError
    this.session = null
    this.acceptingFrames = false
    this.screencastStarted = false
    this.stopped = false
    this.stopping = null
    this.starting = false
    this.sessionCleanups = new WeakMap()
    this.latestFrame = null
    this.transferInFlight = false
    this.frameSeq = 0
    this.maxQueuedFrames = 0
    this.fatalHandled = false
    this._onFrame = params => this.onFrame(params)
    this._onFatal = error => this.onFatal(error)
  }

  async start(bootstrap = {}) {
    if (this.session || this.starting) throw new Error('screencast pump already started')
    const wsUrl = String(bootstrap.webSocketDebuggerUrl || bootstrap.target_ws_url || '').trim()
    if (!wsUrl) throw new Error('target WebSocket URL is required')
    this.stopped = false
    this.stopping = null
    this.starting = true
    this.fatalHandled = false
    let session = null
    try {
      session = await this.connect(wsUrl)
      this.session = session
      if (typeof session.on === 'function') session.on('Page.screencastFrame', this._onFrame)
      if (typeof session.on === 'function') session.on('fatal', this._onFatal)
      await this.abortStartIfStopped(session)
      await session.send('Page.enable')
      await this.abortStartIfStopped(session)
      await session.send('Runtime.enable')
      await this.abortStartIfStopped(session)
      await session.send('Page.startScreencast', {
        format: 'jpeg',
        quality: 55,
        maxWidth: 1280,
        maxHeight: 720,
        everyNthFrame: 1,
      })
      this.screencastStarted = true
      await this.abortStartIfStopped(session)
      this.acceptingFrames = true
      this.starting = false
      return
    } catch (error) {
      await this.stop()
      throw publicError(error)
    } finally {
      this.starting = false
    }
  }

  onFatal(error) {
    if (this.fatalHandled || this.stopped) return
    this.fatalHandled = true
    this.acceptingFrames = false
    this.latestFrame = null
    try {
      this.onError(publicError(error, 'screencast socket failed'))
    } finally {
      this.stop().catch(() => {})
    }
  }

  onFrame(params = {}) {
    if (!this.acceptingFrames || this.stopped) return
    if (params.sessionId && this.session?.send) {
      this.session.send('Page.screencastFrameAck', { sessionId: params.sessionId }).catch(error => {
        if (this.acceptingFrames) this.onError(publicError(error, 'screencast ack failed'))
      })
    }
    const bytes = Buffer.from(String(params.data || ''), 'base64')
    this.latestFrame = {
      type: 'frame',
      bindingId: this.bindingId,
      frameSeq: ++this.frameSeq,
      viewportRevision: this.viewportRevision,
      metadata: { ...(params.metadata || {}) },
      jpeg: bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
    }
    this.maxQueuedFrames = Math.max(this.maxQueuedFrames, this.latestFrame ? 1 : 0)
    this.flushLatest()
  }

  flushLatest() {
    if (!this.latestFrame || this.transferInFlight || this.stopped) return
    const frame = this.latestFrame
    this.latestFrame = null
    this.transferInFlight = true
    Promise.resolve()
      .then(() => this.onFrameReady(frame))
      .catch(error => {
        if (!this.stopped) this.onError(publicError(error, 'screencast frame delivery failed'))
      })
      .finally(() => {
        this.transferInFlight = false
        this.flushLatest()
      })
  }

  async stop() {
    if (this.stopping) return this.stopping
    this.stopping = this._stop()
    try {
      return await this.stopping
    } finally {
      this.stopping = null
    }
  }

  async _stop() {
    if (this.stopped && !this.session) return
    this.stopped = true
    this.acceptingFrames = false
    this.latestFrame = null
    const session = this.session
    this.session = null
    if (!session) return
    await this.cleanupSession(session)
  }

  async abortStartIfStopped(session) {
    if (!this.stopped) return
    this.acceptingFrames = false
    this.latestFrame = null
    if (this.session === session) this.session = null
    await this.cleanupSession(session)
    this.screencastStarted = false
    throw new Error('screencast start cancelled because pump was stopped')
  }

  async cleanupSession(session) {
    if (!session) return
    const existing = this.sessionCleanups.get(session)
    if (existing) return existing
    const cleanup = this._cleanupSession(session)
    this.sessionCleanups.set(session, cleanup)
    return cleanup
  }

  async _cleanupSession(session) {
    if (typeof session.off === 'function') session.off('Page.screencastFrame', this._onFrame)
    if (typeof session.off === 'function') session.off('fatal', this._onFatal)
    const errors = []
    if (this.screencastStarted) {
      try {
        await session.send('Page.stopScreencast')
      } catch (error) {
        errors.push(error)
      }
    }
    this.screencastStarted = false
    try {
      await session.close()
    } catch (error) {
      errors.push(error)
    }
    if (errors.length === 1) throw publicError(errors[0], 'screencast cleanup failed')
    if (errors.length > 1) throw publicError(new AggregateError(errors), 'screencast cleanup failed')
  }
}

module.exports = {
  ScreencastPump,
  createCdpSession,
  redactPrivateText,
}
