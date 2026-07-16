'use strict'

const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const http = require('node:http')
const test = require('node:test')
const { WebSocket } = require('ws')

const {
  EmbeddedBrowserRuntime,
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

  async loadURL(url) {
    this.url = url
    this.emit('did-navigate', {}, url)
  }

  getURL() { return this.url }
  getTitle() { return this.title }
  focus() { this.focused = true }
  isDestroyed() { return this.destroyed }
  close() { this.destroyed = true; this.emit('destroyed') }
  setWindowOpenHandler(handler) { this.windowOpenHandler = handler }
}

class FakeWebContentsView {
  static instances = []

  constructor(options = {}) {
    this.options = options
    this.webContents = new FakeWebContents()
    this.bounds = null
    this.visible = false
    FakeWebContentsView.instances.push(this)
  }

  setBounds(bounds) { this.bounds = { ...bounds } }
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
    token: 'test-browser-token-1234567890',
  })
}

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

  const listed = await requestJson(info.baseUrl, '/json', info.token)
  assert.deepEqual(listed.body.map(item => item.id), [created.body.id])

  const activated = await requestJson(info.baseUrl, `/json/activate/${created.body.id}`, info.token)
  assert.equal(activated.status, 200)
  assert.equal(FakeWebContentsView.instances[0].webContents.focused, true)

  const closed = await requestJson(info.baseUrl, `/json/close/${created.body.id}`, info.token)
  assert.equal(closed.status, 200)
  assert.deepEqual((await requestJson(info.baseUrl, '/json', info.token)).body, [])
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
