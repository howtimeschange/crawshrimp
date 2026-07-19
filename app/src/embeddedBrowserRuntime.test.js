'use strict'

const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { readFileSync } = require('node:fs')
const http = require('node:http')
const path = require('node:path')
const test = require('node:test')
const { WebSocket } = require('ws')

const {
  EmbeddedBrowserRuntime,
  buildChromiumUserAgent,
  installChromiumUserAgentFallback,
  sanitizeEmbeddedBounds,
} = require('./embeddedBrowserRuntime')

class FakeDebugger extends EventEmitter {
  constructor(webContents) {
    super()
    this.webContents = webContents
    this.attached = false
    this.commands = []
  }

  attach() {
    this.attached = true
  }

  isAttached() {
    return this.attached
  }

  detach() {
    this.attached = false
    this.emit('detach', {}, 'target closed')
  }

  async sendCommand(method, params = {}) {
    this.commands.push([method, params])
    if (method.startsWith('Input.')) {
      const event = { prevented: false, preventDefault() { this.prevented = true } }
      this.webContents.emit('before-mouse-event', event, { type: 'mouseDown' })
      this.webContents.lastAutomationInputPrevented = event.prevented
    }
    if (method === 'Runtime.evaluate') {
      return { result: { type: 'number', value: 2 } }
    }
    return { ok: true }
  }
}

class FakeWebContents extends EventEmitter {
  constructor() {
    super()
    this.url = 'about:blank'
    this.title = ''
    this.focused = false
    this.destroyed = false
    this.debugger = new FakeDebugger(this)
    this.session = {
      permissionHandler: null,
      downloadHandler: null,
      setPermissionRequestHandler: handler => { this.session.permissionHandler = handler },
      on: (name, handler) => {
        if (name === 'will-download') this.session.downloadHandler = handler
      },
    }
  }

  async loadURL(url, options) {
    this.url = url
    this.loadURLOptions = options
    if (FakeWebContents.pendingLoad) await FakeWebContents.pendingLoad
    this.emit('did-navigate', {}, url)
  }

  getURL() { return this.url }
  getTitle() { return this.title }
  setUserAgent(value) { this.userAgent = value }
  focus() { this.focused = true }
  async capturePage(rect, options) {
    this.captureRect = rect
    this.captureOptions = options
    return { toPNG: () => Buffer.from('embedded-png') }
  }
  isDestroyed() { return this.destroyed }
  close() { this.destroyed = true; this.emit('destroyed') }
  setWindowOpenHandler(handler) { this.windowOpenHandler = handler }
}

class FakeWebContentsView {
  static instances = []

  constructor(options = {}) {
    this.options = options
    this.webContents = options.webContents || new FakeWebContents()
    this.bounds = null
    this.visible = false
    FakeWebContentsView.instances.push(this)
  }

  setBounds(bounds) { this.bounds = { ...bounds } }
  getBounds() { return this.bounds ? { ...this.bounds } : null }
  setVisible(visible) { this.visible = Boolean(visible) }
}

function fakeWindow() {
  const children = []
  return {
    children,
    contentView: {
      addChildView(view) { children.push(view) },
      removeChildView(view) {
        const index = children.indexOf(view)
        if (index >= 0) children.splice(index, 1)
      },
    },
    getContentBounds: () => ({ x: 0, y: 0, width: 1000, height: 700 }),
    isDestroyed: () => false,
  }
}

function sender(id = 'renderer-a') {
  return { processId: 11, routingId: id === 'renderer-a' ? 21 : 22, frameTreeNodeId: 31, url: 'http://127.0.0.1:5173/' }
}

function requestJson(baseUrl, pathname, token = '', method = 'GET') {
  return new Promise((resolve, reject) => {
    const url = new URL(pathname, baseUrl)
    const req = http.request(url, {
      method,
      headers: token ? { 'X-Crawshrimp-Browser-Token': token } : {},
    }, response => {
      const chunks = []
      response.on('data', chunk => chunks.push(chunk))
      response.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8')
        let body = text
        try { body = JSON.parse(text) } catch {}
        resolve({ status: response.statusCode, body })
      })
    })
    req.on('error', reject)
    req.end()
  })
}

function openWebSocket(url) {
  return new Promise((resolve, reject) => {
    const socket = new WebSocket(url)
    socket.once('open', () => resolve(socket))
    socket.once('error', reject)
  })
}

function nextWebSocketMessage(socket) {
  return new Promise((resolve, reject) => {
    socket.once('message', data => {
      try { resolve(JSON.parse(String(data))) } catch (error) { reject(error) }
    })
    socket.once('error', reject)
  })
}

function makeRuntime() {
  FakeWebContentsView.instances = []
  return new EmbeddedBrowserRuntime({
    WebContentsView: FakeWebContentsView,
    http,
    profilePath: '/private/crawshrimp/embedded-browser-profile',
    pid: 4321,
    partition: 'persist:crawshrimp-embedded-browser',
    userAgent: buildChromiumUserAgent({ chromeVersion: '150.0.7871.47', platform: 'darwin' }),
    token: 'test-browser-token-1234567890',
  })
}

test('builds a Chromium-compatible user agent without Electron or app product tokens', () => {
  const userAgent = buildChromiumUserAgent({ chromeVersion: '150.0.7871.47', platform: 'darwin' })

  assert.match(userAgent, /Chrome\/150\.0\.7871\.47/)
  assert.match(userAgent, /Macintosh; Intel Mac OS X 10_15_7/)
  assert.doesNotMatch(userAgent, /Electron|crawshrimp/i)
})

test('installs the Chromium user agent as Electron fallback before web contents are created', () => {
  const app = { userAgentFallback: 'Electron/43.1.0 crawshrimp/2.1.4' }

  const userAgent = installChromiumUserAgentFallback(app, {
    chromeVersion: '150.0.7871.47',
    platform: 'darwin',
  })

  assert.equal(app.userAgentFallback, userAgent)
  assert.match(userAgent, /Chrome\/150\.0\.7871\.47/)
  assert.doesNotMatch(userAgent, /Electron|crawshrimp/i)
})

test('main installs the Chromium fallback before registering browser-facing Electron services', () => {
  const source = readFileSync(path.join(__dirname, 'main.js'), 'utf8')
  const installIndex = source.indexOf('installChromiumUserAgentFallback(app)')
  const browserServiceIndex = source.indexOf('protocol.registerSchemesAsPrivileged')

  assert.notEqual(installIndex, -1)
  assert.notEqual(browserServiceIndex, -1)
  assert.ok(installIndex < browserServiceIndex)
})

test('sanitizes renderer bounds to finite non-negative window-contained integers', () => {
  assert.deepEqual(
    sanitizeEmbeddedBounds({ x: 100.4, y: 50.6, width: 1200, height: 900 }, { width: 1000, height: 700 }),
    { x: 100, y: 51, width: 900, height: 649 },
  )
  assert.throws(() => sanitizeEmbeddedBounds({ x: -1, y: 0, width: 100, height: 100 }, { width: 1000, height: 700 }), /bounds/i)
  assert.throws(() => sanitizeEmbeddedBounds({ x: 0, y: 0, width: Infinity, height: 100 }, { width: 1000, height: 700 }), /bounds/i)
})

test('tokenized loopback HTTP creates, lists, activates, and closes isolated targets', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  const info = runtime.getConnectionInfo()

  assert.match(info.baseUrl, /^http:\/\/127\.0\.0\.1:\d+$/)
  assert.equal(info.token, 'test-browser-token-1234567890')
  assert.equal((await requestJson(info.baseUrl, '/json')).status, 401)
  assert.equal((await requestJson(info.baseUrl, '/json', 'wrong-token')).status, 401)

  const created = await requestJson(info.baseUrl, '/json/new?https%3A%2F%2Fexample.com%2Fseller', info.token, 'PUT')
  assert.equal(created.status, 200)
  assert.equal(created.body.type, 'page')
  assert.equal(created.body.url, 'https://example.com/seller')
  assert.match(created.body.webSocketDebuggerUrl, /^ws:\/\/127\.0\.0\.1:\d+\/devtools\/page\//)
  assert.match(created.body.webSocketDebuggerUrl, /token=/)
  assert.equal(FakeWebContentsView.instances[0].options.webPreferences.partition, 'persist:crawshrimp-embedded-browser')
  assert.match(FakeWebContentsView.instances[0].webContents.userAgent, /Chrome\/150\.0\.7871\.47/)
  assert.deepEqual(FakeWebContentsView.instances[0].bounds, { x: 0, y: 0, width: 1280, height: 900 })
  assert.equal(FakeWebContentsView.instances[0].visible, false)

  const listed = await requestJson(info.baseUrl, '/json', info.token)
  assert.deepEqual(listed.body.map(item => item.id), [created.body.id])

  const activated = await requestJson(info.baseUrl, `/json/activate/${created.body.id}`, info.token)
  assert.equal(activated.status, 200)
  assert.equal(FakeWebContentsView.instances[0].webContents.focused, true)

  const closed = await requestJson(info.baseUrl, `/json/close/${created.body.id}`, info.token)
  assert.equal(closed.status, 200)
  assert.deepEqual((await requestJson(info.baseUrl, '/json', info.token)).body, [])
})

test('target creation returns before a slow remote navigation finishes', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  let finishLoad
  FakeWebContents.pendingLoad = new Promise(resolve => { finishLoad = resolve })
  t.after(() => { FakeWebContents.pendingLoad = null })

  const result = await Promise.race([
    runtime.createTarget('https://slow.example.com/'),
    new Promise(resolve => setImmediate(() => resolve('still-waiting'))),
  ])

  assert.notEqual(result, 'still-waiting')
  assert.match(result.id, /^target-/)
  assert.equal(runtime.hasTarget(result.id), true)
  finishLoad()
  await Promise.resolve()
})

test('target websocket forwards CDP responses and events while rejecting an invalid token', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  const target = await runtime.createTarget('https://example.com/')

  await assert.rejects(
    () => openWebSocket(target.webSocketDebuggerUrl.replace(/token=[^&]+/, 'token=wrong')),
    /401|unexpected server response/i,
  )

  const socket = await openWebSocket(target.webSocketDebuggerUrl)
  t.after(() => socket.close())
  socket.send(JSON.stringify({ id: 7, method: 'Runtime.evaluate', params: { expression: '1+1' } }))
  assert.deepEqual(await nextWebSocketMessage(socket), {
    id: 7,
    result: { result: { type: 'number', value: 2 } },
  })

  const eventPromise = nextWebSocketMessage(socket)
  FakeWebContentsView.instances[0].webContents.debugger.emit('message', {}, 'Runtime.consoleAPICalled', { type: 'log' })
  assert.deepEqual(await eventPromise, {
    method: 'Runtime.consoleAPICalled',
    params: { type: 'log' },
  })
})

test('target websocket captures an approval screenshot through the native webContents surface', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  const target = await runtime.createTarget('https://example.com/')
  const socket = await openWebSocket(target.webSocketDebuggerUrl)
  t.after(() => socket.close())

  socket.send(JSON.stringify({ id: 8, method: 'Page.captureScreenshot', params: { format: 'png', fromSurface: true } }))

  assert.deepEqual(await nextWebSocketMessage(socket), {
    id: 8,
    result: { data: Buffer.from('embedded-png').toString('base64') },
  })
  assert.equal(FakeWebContentsView.instances[0].webContents.captureRect, undefined)
  assert.deepEqual(FakeWebContentsView.instances[0].webContents.captureOptions, { stayHidden: true, stayAwake: true })
  assert.equal(
    FakeWebContentsView.instances[0].webContents.debugger.commands.some(([method]) => method === 'Page.captureScreenshot'),
    false,
  )
})

test('target websocket captures an offscreen target with Electron hidden-capture options', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  const target = await runtime.createTarget('https://example.com/')
  const view = FakeWebContentsView.instances[0]
  const socket = await openWebSocket(target.webSocketDebuggerUrl)
  t.after(() => socket.close())

  socket.send(JSON.stringify({ id: 10, method: 'Page.captureScreenshot', params: { format: 'png' } }))

  assert.equal((await nextWebSocketMessage(socket)).id, 10)
  assert.deepEqual(view.bounds, { x: 0, y: 0, width: 1280, height: 900 })
  assert.deepEqual(view.webContents.captureOptions, { stayHidden: true, stayAwake: true })
})

test('allowed popup opens as a managed child and temporarily owns the visible binding', async t => {
  const runtime = makeRuntime()
  const win = fakeWindow()
  await runtime.start({ window: win })
  t.after(() => runtime.stop())
  const parent = await runtime.createTarget('https://example.com/start')
  const owner = sender()
  runtime.showBinding({
    bindingId: 'bb-popup',
    targetId: parent.id,
    senderFrame: owner,
    bounds: { x: 300, y: 80, width: 700, height: 600 },
  })
  runtime.grantControl({
    bindingId: 'bb-popup',
    leaseId: 'lease-popup',
    senderFrame: owner,
    expiresAt: new Date(Date.now() + 30_000).toISOString(),
  })
  const parentView = FakeWebContentsView.instances[0]

  const result = parentView.webContents.windowOpenHandler({
    url: 'https://login.example.com/merchant',
    referrer: { url: 'https://example.com/start', policy: 'strict-origin-when-cross-origin' },
  })
  assert.equal(result.action, 'allow')
  assert.equal(typeof result.createWindow, 'function')
  const electronProvidedContents = new FakeWebContents()
  const childContents = result.createWindow({
    webContents: electronProvidedContents,
    webPreferences: {
      javascript: true,
      backgroundThrottling: true,
      nodeIntegration: true,
    },
  })

  assert.notEqual(childContents, parentView.webContents)
  assert.equal(childContents, electronProvidedContents)
  assert.equal(FakeWebContentsView.instances.length, 2)
  const childView = FakeWebContentsView.instances[1]
  assert.equal(childView.webContents, childContents)
  assert.equal(childView.options.webContents, electronProvidedContents)
  assert.equal(childView.options.webPreferences, undefined)
  assert.equal(result.overrideBrowserWindowOptions.webPreferences.partition, 'persist:crawshrimp-embedded-browser')
  assert.equal(result.overrideBrowserWindowOptions.webPreferences.backgroundThrottling, false)
  assert.equal(result.overrideBrowserWindowOptions.webPreferences.contextIsolation, true)
  assert.equal(result.overrideBrowserWindowOptions.webPreferences.nodeIntegration, false)
  assert.equal(result.overrideBrowserWindowOptions.webPreferences.sandbox, true)
  assert.equal(parentView.visible, false)
  assert.equal(childView.visible, true)
  assert.deepEqual(childView.bounds, { x: 300, y: 80, width: 700, height: 600 })
  assert.equal(childContents.focused, true)

  const listed = await requestJson(runtime.getConnectionInfo().baseUrl, '/json', runtime.getConnectionInfo().token)
  const child = listed.body.find(item => item.openerId === parent.id)
  assert.equal(child.url, 'https://login.example.com/merchant')

  const parentInput = { prevented: false, preventDefault() { this.prevented = true } }
  parentView.webContents.emit('before-mouse-event', parentInput, { type: 'mouseDown' })
  assert.equal(parentInput.prevented, true)
  const childInput = { prevented: false, preventDefault() { this.prevented = true } }
  childContents.emit('before-mouse-event', childInput, { type: 'mouseDown' })
  assert.equal(childInput.prevented, false)
})

test('Electron-provided popup does not reload after its first request', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  await runtime.createTarget('https://example.com/start')
  const parentView = FakeWebContentsView.instances[0]
  const popup = parentView.webContents.windowOpenHandler({ url: 'https://login.example.com/merchant' })
  const electronProvidedContents = new FakeWebContents()

  const childContents = popup.createWindow({
    webContents: electronProvidedContents,
    webPreferences: {},
  })

  assert.equal(childContents, electronProvidedContents)
  assert.match(childContents.userAgent, /Chrome\/150\.0\.7871\.47/)
  assert.doesNotMatch(childContents.userAgent, /Electron|crawshrimp/i)
  assert.equal(childContents.debugger.attached, true)
  assert.deepEqual(childContents.debugger.commands, [])

  childContents.emit('did-finish-load')
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(childContents.debugger.commands, [])

  childContents.emit('did-finish-load')
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(childContents.debugger.commands, [])
})

test('closing a managed popup restores the opener binding and its live control lease', async t => {
  const runtime = makeRuntime()
  const win = fakeWindow()
  await runtime.start({ window: win })
  t.after(() => runtime.stop())
  const parent = await runtime.createTarget('https://example.com/start')
  const owner = sender()
  runtime.showBinding({
    bindingId: 'bb-popup',
    targetId: parent.id,
    senderFrame: owner,
    bounds: { x: 300, y: 80, width: 700, height: 600 },
  })
  runtime.grantControl({
    bindingId: 'bb-popup',
    leaseId: 'lease-popup',
    senderFrame: owner,
    expiresAt: new Date(Date.now() + 30_000).toISOString(),
  })
  const parentView = FakeWebContentsView.instances[0]
  const popup = parentView.webContents.windowOpenHandler({ url: 'https://login.example.com/merchant' })
  const childContents = popup.createWindow({ webPreferences: {} })
  const childView = FakeWebContentsView.instances[1]

  childContents.close()
  await Promise.resolve()

  assert.equal(win.children.includes(childView), false)
  assert.equal(parentView.visible, true)
  assert.deepEqual(parentView.bounds, { x: 300, y: 80, width: 700, height: 600 })
  assert.equal(parentView.webContents.focused, true)
  const restoredInput = { prevented: false, preventDefault() { this.prevented = true } }
  parentView.webContents.emit('before-input-event', restoredInput, { type: 'keyDown' })
  assert.equal(restoredInput.prevented, false)
  runtime.hideBinding('bb-popup', owner)
})

test('closing an opener cascades to its managed popup instead of leaving an orphan login page', async t => {
  const runtime = makeRuntime()
  const win = fakeWindow()
  await runtime.start({ window: win })
  t.after(() => runtime.stop())
  const parent = await runtime.createTarget('https://example.com/start')
  const owner = sender()
  runtime.showBinding({
    bindingId: 'bb-popup-cascade',
    targetId: parent.id,
    senderFrame: owner,
    bounds: { x: 300, y: 80, width: 700, height: 600 },
  })
  runtime.grantControl({
    bindingId: 'bb-popup-cascade',
    leaseId: 'lease-popup-cascade',
    senderFrame: owner,
    expiresAt: new Date(Date.now() + 30_000).toISOString(),
  })
  const parentView = FakeWebContentsView.instances[0]
  const popup = parentView.webContents.windowOpenHandler({ url: 'https://login.example.com/merchant' })
  const childContents = popup.createWindow({ webPreferences: {} })
  const childView = FakeWebContentsView.instances[1]
  const childId = (await requestJson(
    runtime.getConnectionInfo().baseUrl,
    '/json',
    runtime.getConnectionInfo().token,
  )).body.find(item => item.openerId === parent.id).id

  await runtime.closeTarget(parent.id)

  assert.equal(runtime.hasTarget(parent.id), false)
  assert.equal(runtime.hasTarget(childId), false)
  assert.equal(parentView.webContents.destroyed, true)
  assert.equal(childContents.destroyed, true)
  assert.equal(win.children.includes(parentView), false)
  assert.equal(win.children.includes(childView), false)
  assert.equal(runtime.bindings.has('bb-popup-cascade'), false)
  assert.equal(runtime.visibleBindingId, '')
})

test('non-web popup schemes remain denied and cannot create unmanaged windows', async t => {
  const runtime = makeRuntime()
  await runtime.start({ window: fakeWindow() })
  t.after(() => runtime.stop())
  await runtime.createTarget('https://example.com/start')
  const contents = FakeWebContentsView.instances[0].webContents

  assert.deepEqual(contents.windowOpenHandler({ url: 'file:///private/secret' }), { action: 'deny' })
  assert.deepEqual(contents.windowOpenHandler({ url: 'javascript:alert(1)' }), { action: 'deny' })
  assert.equal(FakeWebContentsView.instances.length, 1)
})

test('native input is denied by default, allowed only for the owning unexpired lease, and automation Input bypasses the native gate', async t => {
  const runtime = makeRuntime()
  const win = fakeWindow()
  await runtime.start({ window: win })
  t.after(() => runtime.stop())
  const target = await runtime.createTarget('https://example.com/')
  const owner = sender('renderer-a')
  runtime.showBinding({
    bindingId: 'bb-one',
    targetId: target.id,
    senderFrame: owner,
    bounds: { x: 300, y: 100, width: 700, height: 600 },
  })
  const contents = FakeWebContentsView.instances[0].webContents

  const denied = { prevented: false, preventDefault() { this.prevented = true } }
  contents.emit('before-mouse-event', denied, { type: 'mouseDown' })
  assert.equal(denied.prevented, true)

  runtime.grantControl({
    bindingId: 'bb-one',
    leaseId: 'lease-one',
    senderFrame: owner,
    expiresAt: new Date(Date.now() + 30_000).toISOString(),
  })
  assert.equal(contents.focused, true)
  const allowed = { prevented: false, preventDefault() { this.prevented = true } }
  contents.emit('before-input-event', allowed, { type: 'keyDown' })
  assert.equal(allowed.prevented, false)

  const wrongOwner = sender('renderer-b')
  assert.throws(() => runtime.revokeControl('lease-one', wrongOwner), /owner/i)
  runtime.revokeControl('lease-one', owner)
  const revoked = { prevented: false, preventDefault() { this.prevented = true } }
  contents.emit('before-input-event', revoked, { type: 'keyDown' })
  assert.equal(revoked.prevented, true)

  const socket = await openWebSocket(target.webSocketDebuggerUrl)
  t.after(() => socket.close())
  socket.send(JSON.stringify({ id: 9, method: 'Input.dispatchMouseEvent', params: { type: 'mousePressed', x: 1, y: 1 } }))
  assert.equal((await nextWebSocketMessage(socket)).id, 9)
  assert.equal(contents.lastAutomationInputPrevented, false)
})

test('showBinding never accepts a renderer target and hides the previous view on binding switch', async t => {
  const runtime = makeRuntime()
  const win = fakeWindow()
  await runtime.start({ window: win })
  t.after(() => runtime.stop())
  const first = await runtime.createTarget('https://example.com/one')
  const second = await runtime.createTarget('https://example.com/two')
  const owner = sender()

  runtime.showBinding({ bindingId: 'bb-one', targetId: first.id, senderFrame: owner, bounds: { x: 400, y: 100, width: 600, height: 600 } })
  assert.equal(FakeWebContentsView.instances[0].visible, true)
  runtime.showBinding({ bindingId: 'bb-two', targetId: second.id, senderFrame: owner, bounds: { x: 450, y: 120, width: 550, height: 580 } })
  assert.equal(FakeWebContentsView.instances[0].visible, false)
  assert.equal(FakeWebContentsView.instances[1].visible, true)
  assert.deepEqual(runtime.getBindingContext('bb-two', owner), {
    viewportRevision: 1,
    metadata: { deviceWidth: 550, deviceHeight: 580, deviceScaleFactor: 1 },
  })
  assert.throws(
    () => runtime.showBinding({ bindingId: 'bb-three', targetId: 'renderer-chosen-target', senderFrame: owner, bounds: { x: 1, y: 1, width: 10, height: 10 } }),
    /target/i,
  )

  runtime.hideBinding('bb-two', owner)
  assert.equal(FakeWebContentsView.instances[1].visible, false)
})
