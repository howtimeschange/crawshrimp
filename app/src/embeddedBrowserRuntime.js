'use strict'

const crypto = require('node:crypto')
const fs = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const { WebSocketServer } = require('ws')

const TOKEN_HEADER = 'x-crawshrimp-browser-token'
const ALLOWED_PROTOCOLS = new Set(['http:', 'https:'])
const CDP_PROTOCOL_VERSION = '1.3'
const HIDDEN_CAPTURE_BOUNDS = Object.freeze({ x: 0, y: 0, width: 1280, height: 900 })

function buildChromiumUserAgent(options = {}) {
  const suppliedVersion = String(options.chromeVersion || process.versions.chrome || '').trim()
  const chromeVersion = /^\d+(?:\.\d+){0,3}$/.test(suppliedVersion) ? suppliedVersion : '120.0.0.0'
  const platform = String(options.platform || process.platform || '').trim().toLowerCase()
  const platformToken = platform === 'darwin'
    ? 'Macintosh; Intel Mac OS X 10_15_7'
    : platform === 'win32'
      ? 'Windows NT 10.0; Win64; x64'
      : 'X11; Linux x86_64'
  return `Mozilla/5.0 (${platformToken}) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/${chromeVersion} Safari/537.36`
}

function installChromiumUserAgentFallback(app, options = {}) {
  if (!app || typeof app !== 'object') throw new Error('Electron app is required')
  const userAgent = buildChromiumUserAgent(options)
  app.userAgentFallback = userAgent
  return userAgent
}

function sameSenderFrame(left, right) {
  if (!left || !right) return false
  const leftProcess = Number(left.processId)
  const rightProcess = Number(right.processId)
  const leftRouting = Number(left.routingId)
  const rightRouting = Number(right.routingId)
  if (
    Number.isInteger(leftProcess) && Number.isInteger(rightProcess)
    && Number.isInteger(leftRouting) && Number.isInteger(rightRouting)
  ) {
    return leftProcess === rightProcess && leftRouting === rightRouting
  }
  const leftTree = Number(left.frameTreeNodeId)
  const rightTree = Number(right.frameTreeNodeId)
  return Number.isInteger(leftTree) && Number.isInteger(rightTree) && leftTree === rightTree
}

function isAllowedNavigationUrl(rawUrl) {
  const text = String(rawUrl || '').trim()
  if (text === 'about:blank') return true
  try {
    return ALLOWED_PROTOCOLS.has(new URL(text).protocol)
  } catch {
    return false
  }
}

function sanitizeEmbeddedBounds(rawBounds = {}, windowBounds = {}) {
  const values = ['x', 'y', 'width', 'height'].map(key => Number(rawBounds?.[key]))
  const [rawX, rawY, rawWidth, rawHeight] = values
  const windowWidth = Number(windowBounds?.width)
  const windowHeight = Number(windowBounds?.height)
  if (
    !values.every(Number.isFinite)
    || !Number.isFinite(windowWidth)
    || !Number.isFinite(windowHeight)
    || rawX < 0
    || rawY < 0
    || rawWidth <= 0
    || rawHeight <= 0
    || windowWidth <= 0
    || windowHeight <= 0
  ) {
    throw new Error('embedded browser bounds are invalid')
  }
  const x = Math.round(rawX)
  const y = Math.round(rawY)
  if (x >= windowWidth || y >= windowHeight) throw new Error('embedded browser bounds are outside the window')
  return {
    x,
    y,
    width: Math.max(1, Math.min(Math.round(rawWidth), Math.round(windowWidth) - x)),
    height: Math.max(1, Math.min(Math.round(rawHeight), Math.round(windowHeight) - y)),
  }
}

function safeTokenEqual(left, right) {
  const supplied = Buffer.from(String(left || ''), 'utf8')
  const expected = Buffer.from(String(right || ''), 'utf8')
  return supplied.length === expected.length && supplied.length > 0 && crypto.timingSafeEqual(supplied, expected)
}

function jsonResponse(response, status, payload) {
  const body = Buffer.from(JSON.stringify(payload), 'utf8')
  response.writeHead(status, {
    'content-type': 'application/json; charset=utf-8',
    'content-length': String(body.length),
    'cache-control': 'no-store',
  })
  response.end(body)
}

function cdpError(message, code = -32000) {
  return { code, message: String(message || 'CDP command failed') }
}

class EmbeddedBrowserRuntime {
  constructor(options = {}) {
    if (typeof options.WebContentsView !== 'function') throw new Error('WebContentsView is required')
    this.WebContentsView = options.WebContentsView
    this.http = options.http || http
    this.WebSocketServer = options.WebSocketServer || WebSocketServer
    this.profilePath = String(options.profilePath || '').trim()
    this.pid = Number(options.pid || process.pid)
    this.partition = String(options.partition || 'persist:crawshrimp-embedded-browser')
    this.browserSession = options.browserSession || null
    this.userAgent = String(options.userAgent || buildChromiumUserAgent()).trim()
    this.downloadPath = String(options.downloadPath || '').trim()
    this.token = String(options.token || crypto.randomBytes(32).toString('hex'))
    this.browserId = `embedded-browser-${crypto.randomUUID()}`
    this.window = null
    this.server = null
    this.webSocketServer = null
    this.port = 0
    this.targets = new Map()
    this.bindings = new Map()
    this.browserClients = new Set()
    this.visibleBindingId = ''
    this.stopping = false
  }

  async start({ window } = {}) {
    if (this.server) return this.getConnectionInfo()
    if (!window || !window.contentView) throw new Error('embedded browser window is required')
    if (!this.profilePath) throw new Error('embedded browser profile path is required')
    if (!Number.isInteger(this.pid) || this.pid <= 0) throw new Error('embedded browser PID is required')
    this.window = window
    this.stopping = false
    this.browserSession?.setUserAgent?.(this.userAgent)
    if (this.downloadPath) fs.mkdirSync(this.downloadPath, { recursive: true })
    this.webSocketServer = new this.WebSocketServer({ noServer: true, maxPayload: 16 * 1024 * 1024 })
    this.server = this.http.createServer((request, response) => {
      void this._handleHttp(request, response).catch(error => {
        if (!response.headersSent) jsonResponse(response, 500, { error: 'embedded browser bridge failure' })
        else response.destroy(error)
      })
    })
    this.server.on('upgrade', (request, socket, head) => this._handleUpgrade(request, socket, head))
    this.server.on('clientError', (_error, socket) => socket.destroy())
    await new Promise((resolve, reject) => {
      const onError = error => {
        this.server?.off('listening', onListening)
        reject(error)
      }
      const onListening = () => {
        this.server?.off('error', onError)
        resolve()
      }
      this.server.once('error', onError)
      this.server.once('listening', onListening)
      this.server.listen(0, '127.0.0.1')
    })
    const address = this.server.address()
    this.port = Number(address?.port || 0)
    if (!this.port) throw new Error('embedded browser bridge did not bind a loopback port')
    return this.getConnectionInfo()
  }

  getConnectionInfo() {
    if (!this.server || !this.port) throw new Error('embedded browser runtime is not started')
    const baseUrl = `http://127.0.0.1:${this.port}`
    return {
      baseUrl,
      token: this.token,
      port: this.port,
      pid: this.pid,
      profilePath: this.profilePath,
      runtimeKind: 'embedded_electron',
      browserWebSocketUrl: this._webSocketUrl('browser', this.browserId),
    }
  }

  buildRuntimeIdentity() {
    const info = this.getConnectionInfo()
    const generation = crypto.createHash('sha256')
      .update(`${info.pid}|${info.profilePath}|${info.port}|${this.browserId}`)
      .digest('hex')
      .slice(0, 16)
    return {
      runtime_id: 'embedded-electron',
      profile_id: 'embedded',
      runtime_generation: `pid-${info.pid}-${generation}`,
      runtime_kind: 'embedded_electron',
      pid: info.pid,
      profile_path: info.profilePath,
      port: info.port,
      cdp_base_url: info.baseUrl,
      browser_ws_url: info.browserWebSocketUrl,
      managed: true,
    }
  }

  async createTarget(rawUrl = 'about:blank', openerId = '') {
    const url = String(rawUrl || 'about:blank').trim() || 'about:blank'
    if (!isAllowedNavigationUrl(url)) throw new Error('embedded browser navigation URL is not allowed')
    const target = this._createTargetRecord(url, openerId)
    this._emitBrowserEvent('Target.targetCreated', { targetInfo: this._targetInfo(target) })
    try {
      const navigation = target.webContents.loadURL(url)
      void Promise.resolve(navigation).catch(async () => {
        if (!target.closed && !this.stopping) await this.closeTarget(target.id)
      })
      return this._publicTarget(target)
    } catch (error) {
      await this.closeTarget(target.id, { emitEvent: false })
      throw error
    }
  }

  _secureWebPreferences(requestedPreferences = {}) {
    const inheritedPreferences = requestedPreferences && typeof requestedPreferences === 'object'
      ? requestedPreferences
      : {}
    const webPreferences = {
      ...inheritedPreferences,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false,
      webSecurity: true,
      allowRunningInsecureContent: false,
      webviewTag: false,
    }
    delete webPreferences.preload
    if (this.browserSession) webPreferences.session = this.browserSession
    else webPreferences.partition = this.partition
    return webPreferences
  }

  _createTargetRecord(url, openerId = '', constructorOptions = {}) {
    if (!this.window || this.window.isDestroyed?.()) throw new Error('embedded browser window is unavailable')
    const providedContents = constructorOptions?.webContents
    let view
    if (providedContents) {
      view = new this.WebContentsView({ webContents: providedContents })
    } else {
      view = new this.WebContentsView({
        webPreferences: this._secureWebPreferences(constructorOptions?.webPreferences),
      })
    }
    const id = `target-${crypto.randomUUID()}`
    const target = {
      id,
      openerId: String(openerId || ''),
      type: 'page',
      url: String(url || 'about:blank'),
      title: '',
      view,
      webContents: view.webContents,
      clients: new Set(),
      automationInputDepth: 0,
      closed: false,
    }
    this.targets.set(id, target)
    this.window.contentView.addChildView(view)
    view.setBounds?.(HIDDEN_CAPTURE_BOUNDS)
    view.setVisible?.(false)
    this._configureTarget(target)
    return target
  }

  _configureTarget(target) {
    const contents = target.webContents
    contents.setUserAgent?.(this.userAgent)
    const debug = contents.debugger
    if (!debug?.isAttached?.()) debug?.attach?.(CDP_PROTOCOL_VERSION)
    debug?.on?.('message', (_event, method, params, sessionId) => {
      const event = { method: String(method || ''), params: params || {} }
      if (sessionId) event.sessionId = sessionId
      this._broadcast(target.clients, event)
    })
    debug?.on?.('detach', (_event, reason) => {
      if (target.closed || this.stopping) return
      this._broadcast(target.clients, { method: 'Inspector.detached', params: { reason: String(reason || 'detached') } })
    })
    contents.on?.('did-navigate', (_event, url) => {
      target.url = String(url || contents.getURL?.() || target.url)
      target.title = String(contents.getTitle?.() || '')
      this._emitBrowserEvent('Target.targetInfoChanged', { targetInfo: this._targetInfo(target) })
    })
    contents.on?.('page-title-updated', (_event, title) => {
      target.title = String(title || '')
      this._emitBrowserEvent('Target.targetInfoChanged', { targetInfo: this._targetInfo(target) })
    })
    contents.on?.('will-navigate', (event, url) => {
      if (!isAllowedNavigationUrl(url)) event?.preventDefault?.()
    })
    contents.setWindowOpenHandler?.(details => {
      const popupUrl = String(details?.url || '')
      if (!isAllowedNavigationUrl(popupUrl)) return { action: 'deny' }
      return {
        action: 'allow',
        overrideBrowserWindowOptions: {
          webPreferences: this._secureWebPreferences(),
        },
        createWindow: options => {
          const child = this._createTargetRecord(popupUrl, target.id, options)
          this._emitBrowserEvent('Target.targetCreated', { targetInfo: this._targetInfo(child) })
          this._moveBindingsToPopup(target, child)
          return child.webContents
        },
      }
    })
    const gateNativeInput = event => {
      if (target.automationInputDepth > 0 || this._humanControlAllowed(target.id)) return
      event?.preventDefault?.()
    }
    contents.on?.('before-mouse-event', gateNativeInput)
    contents.on?.('before-input-event', gateNativeInput)
    const targetSession = contents.session
    targetSession?.setPermissionRequestHandler?.((_webContents, _permission, callback) => callback(false))
    targetSession?.on?.('will-download', (_event, item) => {
      if (!this.downloadPath) {
        item?.cancel?.()
        return
      }
      const filename = path.basename(String(item?.getFilename?.() || 'download.bin')).replace(/[^\w.()\-\u4e00-\u9fff]+/g, '_')
      item?.setSavePath?.(path.join(this.downloadPath, filename || 'download.bin'))
    })
    contents.once?.('destroyed', () => {
      if (!target.closed) void this.closeTarget(target.id)
    })
  }

  async closeTarget(targetId, options = {}) {
    const target = this.targets.get(String(targetId || ''))
    if (!target) return false
    target.closed = true
    const childTargetIds = [...this.targets.values()]
      .filter(candidate => !candidate.closed && candidate.openerId === target.id)
      .map(candidate => candidate.id)
    for (const childTargetId of childTargetIds) {
      await this.closeTarget(childTargetId, options)
    }
    const opener = target.openerId ? this.targets.get(target.openerId) : null
    for (const [bindingId, binding] of this.bindings.entries()) {
      if (binding.targetId !== target.id) continue
      if (opener && !opener.closed) {
        binding.targetId = opener.id
        if (binding.bounds) opener.view.setBounds?.(binding.bounds)
        const isVisible = this.visibleBindingId === bindingId
        opener.view.setVisible?.(isVisible)
        if (isVisible && this._humanControlAllowed(opener.id)) opener.webContents.focus?.()
      } else {
        this.bindings.delete(bindingId)
        if (this.visibleBindingId === bindingId) this.visibleBindingId = ''
      }
    }
    for (const client of target.clients) {
      try { client.close(1001, 'target closed') } catch {}
    }
    target.clients.clear()
    try { if (target.webContents.debugger?.isAttached?.()) target.webContents.debugger.detach() } catch {}
    try { target.view.setVisible?.(false) } catch {}
    try { this.window?.contentView?.removeChildView?.(target.view) } catch {}
    try { if (!target.webContents.isDestroyed?.()) target.webContents.close?.() } catch {}
    this.targets.delete(target.id)
    if (options.emitEvent !== false) this._emitBrowserEvent('Target.targetDestroyed', { targetId: target.id })
    return true
  }

  activateTarget(targetId) {
    const target = this._requireTarget(targetId)
    target.webContents.focus?.()
    return true
  }

  hasTarget(targetId) {
    return this.targets.has(String(targetId || '').trim())
  }

  showBinding({ bindingId, targetId, senderFrame, bounds } = {}) {
    const safeBindingId = String(bindingId || '').trim()
    if (!safeBindingId || !senderFrame) throw new Error('embedded browser binding owner is required')
    const target = this._requireTarget(targetId)
    const windowBounds = this.window?.getContentBounds?.() || {}
    const safeBounds = sanitizeEmbeddedBounds(bounds, windowBounds)
    const existing = this.bindings.get(safeBindingId)
    const existingRootTargetId = existing?.rootTargetId || existing?.targetId
    if (existing && (!sameSenderFrame(existing.senderFrame, senderFrame) || existingRootTargetId !== target.id)) {
      throw new Error('embedded browser binding owner or target mismatch')
    }
    if (this.visibleBindingId && this.visibleBindingId !== safeBindingId) {
      const previous = this.bindings.get(this.visibleBindingId)
      const previousTarget = previous ? this.targets.get(previous.targetId) : null
      previousTarget?.view?.setVisible?.(false)
      if (previous) previous.control = null
    }
    const changed = !existing || JSON.stringify(existing.bounds) !== JSON.stringify(safeBounds)
    const binding = existing || {
      bindingId: safeBindingId,
      rootTargetId: target.id,
      targetId: target.id,
      senderFrame,
      viewportRevision: 0,
      bounds: null,
      control: null,
    }
    binding.bounds = safeBounds
    binding.senderFrame = senderFrame
    if (changed) binding.viewportRevision += 1
    this.bindings.set(safeBindingId, binding)
    const surfaceTarget = this.targets.get(binding.targetId) || target
    binding.targetId = surfaceTarget.id
    surfaceTarget.view.setBounds?.(safeBounds)
    surfaceTarget.view.setVisible?.(true)
    this.visibleBindingId = safeBindingId
    return {
      ok: true,
      browser_binding_id: safeBindingId,
      viewport_revision: binding.viewportRevision,
      visible: true,
    }
  }

  hideBinding(bindingId, senderFrame) {
    const binding = this._ownedBinding(bindingId, senderFrame)
    const target = this.targets.get(binding.targetId)
    target?.view?.setVisible?.(false)
    binding.control = null
    if (this.visibleBindingId === binding.bindingId) this.visibleBindingId = ''
    return { ok: true, browser_binding_id: binding.bindingId, visible: false }
  }

  forgetBinding(bindingId) {
    const safeBindingId = String(bindingId || '').trim()
    const binding = this.bindings.get(safeBindingId)
    if (!binding) return false
    const target = this.targets.get(binding.targetId)
    target?.view?.setVisible?.(false)
    this.bindings.delete(safeBindingId)
    if (this.visibleBindingId === safeBindingId) this.visibleBindingId = ''
    return true
  }

  assertBindingOwner(bindingId, senderFrame) {
    this._ownedBinding(bindingId, senderFrame)
  }

  hasBinding(bindingId) {
    return this.bindings.has(String(bindingId || '').trim())
  }

  getBindingContext(bindingId, senderFrame) {
    const binding = this._ownedBinding(bindingId, senderFrame)
    return {
      viewportRevision: binding.viewportRevision,
      metadata: {
        deviceWidth: binding.bounds.width,
        deviceHeight: binding.bounds.height,
        deviceScaleFactor: 1,
      },
    }
  }

  grantControl({ bindingId, leaseId, senderFrame, expiresAt } = {}) {
    const binding = this._ownedBinding(bindingId, senderFrame)
    const safeLeaseId = String(leaseId || '').trim()
    const expiresAtMs = Date.parse(String(expiresAt || ''))
    if (!safeLeaseId || !Number.isFinite(expiresAtMs) || expiresAtMs <= Date.now()) {
      throw new Error('embedded browser control lease is invalid')
    }
    binding.control = { leaseId: safeLeaseId, expiresAtMs, senderFrame }
    const target = this.targets.get(binding.targetId)
    target?.webContents?.focus?.()
    return true
  }

  revokeControl(leaseId, senderFrame) {
    const safeLeaseId = String(leaseId || '').trim()
    for (const binding of this.bindings.values()) {
      if (binding.control?.leaseId !== safeLeaseId) continue
      if (!sameSenderFrame(binding.control.senderFrame, senderFrame)) throw new Error('embedded browser control lease owner mismatch')
      binding.control = null
      return true
    }
    return false
  }

  revokeControlForBinding(bindingId, senderFrame) {
    const binding = this._ownedBinding(bindingId, senderFrame)
    binding.control = null
    return true
  }

  _humanControlAllowed(targetId) {
    for (const binding of this.bindings.values()) {
      if (binding.targetId !== targetId || !binding.control) continue
      if (binding.control.expiresAtMs > Date.now()) return true
      binding.control = null
    }
    return false
  }

  _moveBindingsToPopup(opener, child) {
    for (const binding of this.bindings.values()) {
      if (binding.targetId !== opener.id) continue
      opener.view.setVisible?.(false)
      binding.targetId = child.id
      if (binding.bounds) child.view.setBounds?.(binding.bounds)
      const isVisible = this.visibleBindingId === binding.bindingId
      child.view.setVisible?.(isVisible)
      if (isVisible && this._humanControlAllowed(child.id)) child.webContents.focus?.()
    }
  }

  _ownedBinding(bindingId, senderFrame) {
    const binding = this.bindings.get(String(bindingId || '').trim())
    if (!binding) throw new Error('embedded browser binding was not shown')
    if (!sameSenderFrame(binding.senderFrame, senderFrame)) throw new Error('embedded browser binding owner mismatch')
    return binding
  }

  _requireTarget(targetId) {
    const target = this.targets.get(String(targetId || '').trim())
    if (!target || target.closed) throw new Error('embedded browser target was not found')
    return target
  }

  _targetInfo(target) {
    return {
      targetId: target.id,
      type: target.type,
      title: String(target.title || target.webContents.getTitle?.() || ''),
      url: String(target.url || target.webContents.getURL?.() || 'about:blank'),
      attached: target.clients.size > 0,
      canAccessOpener: Boolean(target.openerId),
      openerId: target.openerId || undefined,
    }
  }

  _publicTarget(target) {
    const info = this._targetInfo(target)
    return {
      id: target.id,
      type: target.type,
      title: info.title,
      url: info.url,
      ...(target.openerId ? { openerId: target.openerId } : {}),
      webSocketDebuggerUrl: this._webSocketUrl('page', target.id),
      devtoolsFrontendUrl: '',
    }
  }

  _webSocketUrl(kind, id) {
    if (!this.port) throw new Error('embedded browser bridge is not started')
    return `ws://127.0.0.1:${this.port}/devtools/${kind}/${encodeURIComponent(id)}?token=${encodeURIComponent(this.token)}`
  }

  _requestToken(request, parsedUrl) {
    return String(request.headers?.[TOKEN_HEADER] || parsedUrl.searchParams.get('token') || '')
  }

  _isAuthorized(request, parsedUrl) {
    return safeTokenEqual(this._requestToken(request, parsedUrl), this.token)
  }

  async _handleHttp(request, response) {
    const parsed = new URL(String(request.url || '/'), `http://127.0.0.1:${this.port || 0}`)
    if (!this._isAuthorized(request, parsed)) {
      jsonResponse(response, 401, { error: 'Unauthorized' })
      return
    }
    const pathname = parsed.pathname
    if ((request.method === 'GET' || request.method === 'PUT') && (pathname === '/json' || pathname === '/json/list')) {
      jsonResponse(response, 200, [...this.targets.values()].filter(target => !target.closed).map(target => this._publicTarget(target)))
      return
    }
    if (request.method === 'GET' && pathname === '/json/version') {
      jsonResponse(response, 200, {
        Browser: 'Crawshrimp/EmbeddedElectron',
        'Protocol-Version': CDP_PROTOCOL_VERSION,
        'User-Agent': 'Crawshrimp Embedded Browser',
        webSocketDebuggerUrl: this._webSocketUrl('browser', this.browserId),
      })
      return
    }
    if ((request.method === 'PUT' || request.method === 'GET') && pathname === '/json/new') {
      const rawQuery = String(request.url || '').split('?').slice(1).join('?')
      const rawUrl = parsed.searchParams.get('url') || (rawQuery && !rawQuery.includes('=') ? decodeURIComponent(rawQuery) : 'about:blank')
      try {
        jsonResponse(response, 200, await this.createTarget(rawUrl || 'about:blank'))
      } catch (error) {
        jsonResponse(response, 400, { error: String(error?.message || error) })
      }
      return
    }
    const activateMatch = pathname.match(/^\/json\/activate\/([^/]+)$/)
    if (request.method === 'GET' && activateMatch) {
      try {
        this.activateTarget(decodeURIComponent(activateMatch[1]))
        jsonResponse(response, 200, { ok: true })
      } catch (error) {
        jsonResponse(response, 404, { error: String(error?.message || error) })
      }
      return
    }
    const closeMatch = pathname.match(/^\/json\/close\/([^/]+)$/)
    if (request.method === 'GET' && closeMatch) {
      const closed = await this.closeTarget(decodeURIComponent(closeMatch[1]))
      jsonResponse(response, closed ? 200 : 404, { ok: closed })
      return
    }
    jsonResponse(response, 404, { error: 'Not found' })
  }

  _handleUpgrade(request, socket, head) {
    let parsed
    try {
      parsed = new URL(String(request.url || '/'), `http://127.0.0.1:${this.port || 0}`)
    } catch {
      socket.destroy()
      return
    }
    if (!this._isAuthorized(request, parsed)) {
      socket.write('HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n')
      socket.destroy()
      return
    }
    const browserMatch = parsed.pathname.match(/^\/devtools\/browser\/([^/]+)$/)
    const pageMatch = parsed.pathname.match(/^\/devtools\/page\/([^/]+)$/)
    const browserId = browserMatch ? decodeURIComponent(browserMatch[1]) : ''
    const targetId = pageMatch ? decodeURIComponent(pageMatch[1]) : ''
    if ((browserId && browserId !== this.browserId) || (targetId && !this.targets.has(targetId)) || (!browserId && !targetId)) {
      socket.write('HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n')
      socket.destroy()
      return
    }
    this.webSocketServer.handleUpgrade(request, socket, head, client => {
      if (browserId) this._attachBrowserClient(client)
      else this._attachTargetClient(this.targets.get(targetId), client)
    })
  }

  _attachBrowserClient(client) {
    this.browserClients.add(client)
    client.on('message', data => { void this._handleBrowserCommand(client, data) })
    client.once('close', () => this.browserClients.delete(client))
    client.once('error', () => this.browserClients.delete(client))
  }

  _attachTargetClient(target, client) {
    target.clients.add(client)
    client.on('message', data => { void this._handleTargetCommand(target, client, data) })
    const cleanup = () => target.clients.delete(client)
    client.once('close', cleanup)
    client.once('error', cleanup)
  }

  async _handleTargetCommand(target, client, raw) {
    let message
    try {
      message = JSON.parse(String(raw))
      if (!Number.isInteger(Number(message.id)) || !String(message.method || '')) throw new Error('invalid CDP request')
      const method = String(message.method)
      const isInput = method.startsWith('Input.')
      if (isInput) target.automationInputDepth += 1
      try {
        const result = method === 'Page.captureScreenshot'
          ? await this._captureTargetScreenshot(target, message.params || {})
          : await target.webContents.debugger.sendCommand(method, message.params || {}, message.sessionId)
        this._send(client, {
          id: Number(message.id),
          result: result || {},
          ...(message.sessionId ? { sessionId: message.sessionId } : {}),
        })
      } finally {
        if (isInput) target.automationInputDepth = Math.max(0, target.automationInputDepth - 1)
      }
    } catch (error) {
      if (message?.id !== undefined) this._send(client, { id: Number(message.id), error: cdpError(error?.message || error) })
    }
  }

  async _captureTargetScreenshot(target, params = {}) {
    if (typeof target.webContents.capturePage !== 'function') {
      throw new Error('embedded browser screenshot capture is unavailable')
    }
    const rawClip = params?.clip
    const clip = rawClip && typeof rawClip === 'object'
      && ['x', 'y', 'width', 'height'].every(key => Number.isFinite(Number(rawClip[key])))
      && Number(rawClip.width) > 0 && Number(rawClip.height) > 0
      ? {
          x: Math.round(Number(rawClip.x)),
          y: Math.round(Number(rawClip.y)),
          width: Math.round(Number(rawClip.width)),
          height: Math.round(Number(rawClip.height)),
        }
      : undefined
    // Electron keeps an offscreen page eligible for a copy-from-surface capture only
    // while its capture count is active. Explicitly keep it hidden so this evidence
    // request neither flashes over the renderer nor relies on a visible binding.
    const image = await target.webContents.capturePage(clip, { stayHidden: true, stayAwake: true })
    const png = image?.toPNG?.()
    if (!png?.length) throw new Error('embedded browser screenshot payload is empty')
    return { data: Buffer.from(png).toString('base64') }
  }

  async _handleBrowserCommand(client, raw) {
    let message
    try {
      message = JSON.parse(String(raw))
      const id = Number(message.id)
      const method = String(message.method || '')
      const params = message.params || {}
      if (!Number.isInteger(id) || !method) throw new Error('invalid CDP request')
      let result
      if (method === 'Target.getTargets') {
        result = { targetInfos: [...this.targets.values()].map(target => this._targetInfo(target)) }
      } else if (method === 'Target.createTarget') {
        const target = await this.createTarget(params.url || 'about:blank')
        result = { targetId: target.id }
      } else if (method === 'Target.closeTarget') {
        result = { success: await this.closeTarget(params.targetId) }
      } else if (method === 'Target.activateTarget') {
        this.activateTarget(params.targetId)
        result = {}
      } else if (method === 'Target.setDiscoverTargets') {
        result = {}
      } else if (method === 'Browser.getVersion') {
        result = {
          protocolVersion: CDP_PROTOCOL_VERSION,
          product: 'Crawshrimp/EmbeddedElectron',
          revision: '',
          userAgent: 'Crawshrimp Embedded Browser',
          jsVersion: process.versions.v8 || '',
        }
      } else {
        throw new Error(`Browser command is not supported: ${method}`)
      }
      this._send(client, { id, result })
    } catch (error) {
      if (message?.id !== undefined) this._send(client, { id: Number(message.id), error: cdpError(error?.message || error) })
    }
  }

  _emitBrowserEvent(method, params) {
    this._broadcast(this.browserClients, { method, params: params || {} })
  }

  _broadcast(clients, payload) {
    for (const client of clients) this._send(client, payload)
  }

  _send(client, payload) {
    try {
      if (client?.readyState === 1) client.send(JSON.stringify(payload))
    } catch {}
  }

  async stop() {
    if (this.stopping) return
    this.stopping = true
    for (const binding of this.bindings.values()) binding.control = null
    this.bindings.clear()
    this.visibleBindingId = ''
    for (const targetId of [...this.targets.keys()]) await this.closeTarget(targetId, { emitEvent: false })
    for (const client of this.browserClients) {
      try { client.close(1001, 'runtime stopped') } catch {}
    }
    this.browserClients.clear()
    try { this.webSocketServer?.close?.() } catch {}
    if (this.server) {
      const server = this.server
      this.server = null
      await new Promise(resolve => server.close(() => resolve()))
    }
    this.webSocketServer = null
    this.window = null
    this.port = 0
    this.stopping = false
  }
}

module.exports = {
  EmbeddedBrowserRuntime,
  buildChromiumUserAgent,
  installChromiumUserAgentFallback,
  isAllowedNavigationUrl,
  sameSenderFrame,
  sanitizeEmbeddedBounds,
}
