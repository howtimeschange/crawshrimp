'use strict'

const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const test = require('node:test')

const { ScreencastPump, createCdpSession } = require('./screencastPump')

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

function makeSession() {
  const session = new EventEmitter()
  session.sent = []
  session.closed = 0
  session.send = async (method, params = {}) => {
    session.sent.push({ method, params })
    return {}
  }
  session.close = async () => {
    session.closed += 1
  }
  return session
}

function frame(session, id, data = `jpeg-${id}`) {
  session.emit('Page.screencastFrame', {
    sessionId: `session-${id}`,
    data: Buffer.from(data).toString('base64'),
    metadata: { deviceWidth: 1200 + id, deviceHeight: 800 },
  })
}

class FakeWebSocket {
  static OPEN = 1
  static CONNECTING = 0
  static instances = []

  constructor(url) {
    this.url = url
    this.readyState = FakeWebSocket.CONNECTING
    this.listeners = new Map()
    this.sent = []
    FakeWebSocket.instances.push(this)
  }

  addEventListener(name, handler, options = {}) {
    const handlers = this.listeners.get(name) || []
    handlers.push({ handler, once: Boolean(options.once) })
    this.listeners.set(name, handlers)
  }

  dispatch(name, event = {}) {
    const handlers = [...(this.listeners.get(name) || [])]
    this.listeners.set(name, (this.listeners.get(name) || []).filter(item => !item.once))
    for (const item of handlers) item.handler(event)
  }

  open() {
    this.readyState = FakeWebSocket.OPEN
    this.dispatch('open')
  }

  send(payload) {
    this.sent.push(JSON.parse(payload))
  }

  close() {
    this.closeCount = (this.closeCount || 0) + 1
    this.readyState = 3
    this.dispatch('close')
  }

  fail(error) {
    this.readyState = 3
    this.dispatch('error', { error })
  }
}

test('acks screencast frames before handing JPEG bytes to the consumer', async () => {
  const session = makeSession()
  const events = []
  const pump = new ScreencastPump({
    bindingId: 'bb-a',
    viewportRevision: 7,
    connect: async () => session,
    onFrameReady: async () => {
      events.push('consumer')
    },
  })

  await pump.start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' })
  frame(session, 1)
  await new Promise(resolve => setImmediate(resolve))

  const ackIndex = session.sent.findIndex(call => call.method === 'Page.screencastFrameAck')
  assert.notEqual(ackIndex, -1)
  assert.equal(session.sent[ackIndex].params.sessionId, 'session-1')
  assert.deepEqual(events, ['consumer'])
})

test('keeps only the newest frame while a slow consumer is in flight', async () => {
  const session = makeSession()
  const firstConsumer = deferred()
  const delivered = []
  const pump = new ScreencastPump({
    bindingId: 'bb-a',
    viewportRevision: 3,
    connect: async () => session,
    onFrameReady: async payload => {
      delivered.push({
        frameSeq: payload.frameSeq,
        jpeg: Buffer.from(payload.jpeg).toString('utf8'),
      })
      if (delivered.length === 1) await firstConsumer.promise
    },
  })

  await pump.start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' })
  frame(session, 1, 'first')
  frame(session, 2, 'second')
  frame(session, 3, 'third')
  await new Promise(resolve => setImmediate(resolve))

  assert.deepEqual(delivered, [{ frameSeq: 1, jpeg: 'first' }])
  firstConsumer.resolve()
  await new Promise(resolve => setImmediate(resolve))

  assert.deepEqual(delivered, [
    { frameSeq: 1, jpeg: 'first' },
    { frameSeq: 3, jpeg: 'third' },
  ])
  assert.equal(session.sent.filter(call => call.method === 'Page.screencastFrameAck').length, 3)
  assert.equal(pump.maxQueuedFrames, 1)
})

test('stop is idempotent and closes the CDP session after stopping screencast', async () => {
  const session = makeSession()
  const delivered = []
  const pump = new ScreencastPump({
    bindingId: 'bb-a',
    connect: async () => session,
    onFrameReady: async payload => delivered.push(payload.frameSeq),
  })

  await pump.start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' })
  await pump.stop()
  await pump.stop()
  frame(session, 1)
  await new Promise(resolve => setImmediate(resolve))

  const methods = session.sent.map(call => call.method)
  assert.equal(methods.filter(method => method === 'Page.stopScreencast').length, 1)
  assert.equal(session.closed, 1)
  assert.deepEqual(delivered, [])
})

test('stop before connect resolves cancels start without enabling or leaking a session', async () => {
  const connectReady = deferred()
  const session = makeSession()
  const delivered = []
  const unhandled = []
  const onUnhandled = reason => unhandled.push(reason)
  process.on('unhandledRejection', onUnhandled)
  try {
    const pump = new ScreencastPump({
      bindingId: 'bb-a',
      connect: async () => connectReady.promise,
      onFrameReady: async payload => delivered.push(payload.frameSeq),
    })

    const starting = pump
      .start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' })
      .then(() => 'resolved', error => error)
    await new Promise(resolve => setImmediate(resolve))

    await pump.stop()
    connectReady.resolve(session)
    const result = await starting
    frame(session, 1)
    await new Promise(resolve => setImmediate(resolve))

    assert.ok(result instanceof Error)
    assert.match(String(result.message), /stopped|cancel/i)
    assert.equal(session.sent.some(call => call.method === 'Page.startScreencast'), false)
    assert.equal(session.closed, 1)
    assert.equal(pump.session, null)
    assert.equal(pump.acceptingFrames, false)
    assert.equal(pump.screencastStarted, false)
    assert.deepEqual(delivered, [])
    assert.deepEqual(unhandled, [])
  } finally {
    process.off('unhandledRejection', onUnhandled)
  }
})

test('stop while a start command is in flight prevents later screencast commands', async () => {
  const pageEnableReady = deferred()
  const session = makeSession()
  session.send = async (method, params = {}) => {
    session.sent.push({ method, params })
    if (method === 'Page.enable') await pageEnableReady.promise
    return {}
  }
  const pump = new ScreencastPump({
    bindingId: 'bb-a',
    connect: async () => session,
    onFrameReady: async () => {},
  })

  const starting = pump
    .start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' })
    .then(() => 'resolved', error => error)
  await new Promise(resolve => setImmediate(resolve))

  await pump.stop()
  pageEnableReady.resolve()
  const result = await starting

  assert.ok(result instanceof Error)
  assert.match(String(result.message), /stopped|cancel/i)
  assert.deepEqual(session.sent.map(call => call.method), ['Page.enable'])
  assert.equal(session.closed, 1)
  assert.equal(pump.session, null)
  assert.equal(pump.acceptingFrames, false)
  assert.equal(pump.screencastStarted, false)
})

test('stop while startScreencast is in flight leaves the pump fully stopped', async () => {
  const startScreencastReady = deferred()
  const session = makeSession()
  session.send = async (method, params = {}) => {
    session.sent.push({ method, params })
    if (method === 'Page.startScreencast') await startScreencastReady.promise
    return {}
  }
  const pump = new ScreencastPump({
    bindingId: 'bb-a',
    connect: async () => session,
    onFrameReady: async () => {},
  })

  const starting = pump
    .start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' })
    .then(() => 'resolved', error => error)
  await new Promise(resolve => setImmediate(resolve))

  await pump.stop()
  startScreencastReady.resolve()
  const result = await starting

  assert.ok(result instanceof Error)
  assert.match(String(result.message), /stopped|cancel/i)
  assert.deepEqual(session.sent.map(call => call.method), [
    'Page.enable',
    'Runtime.enable',
    'Page.startScreencast',
  ])
  assert.equal(session.closed, 1)
  assert.equal(pump.session, null)
  assert.equal(pump.acceptingFrames, false)
  assert.equal(pump.screencastStarted, false)
})

test('start failure cleans up the CDP session and redacts private bootstrap from errors', async () => {
  const session = makeSession()
  session.send = async method => {
    session.sent.push({ method, params: {} })
    if (method === 'Page.startScreencast') throw new Error('failed for ws://private.test/devtools/page/1')
    return {}
  }
  const pump = new ScreencastPump({
    bindingId: 'bb-a',
    connect: async () => session,
    onFrameReady: async () => {},
  })

  await assert.rejects(
    () => pump.start({ webSocketDebuggerUrl: 'ws://private.test/devtools/page/1' }),
    error => {
      assert.doesNotMatch(String(error.message), /ws:\/\/private\.test/)
      return true
    },
  )
  assert.equal(session.closed, 1)
})

test('CDP session rejects pending commands and emits one redacted fatal event on socket close', async () => {
  const originalWebSocket = global.WebSocket
  global.WebSocket = FakeWebSocket
  FakeWebSocket.instances = []
  try {
    const creating = createCdpSession('ws://private.test/devtools/page/1')
    await new Promise(resolve => setImmediate(resolve))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    const session = await creating
    const fatalEvents = []
    session.on('fatal', error => fatalEvents.push(error))

    const pending = session.send('Runtime.evaluate', { expression: '1 + 1' })
    socket.close()
    socket.close()

    await assert.rejects(pending, /CDP socket closed/)
    assert.equal(fatalEvents.length, 1)
    assert.match(String(fatalEvents[0].message), /CDP socket closed/)
    assert.doesNotMatch(String(fatalEvents[0].message), /private\.test|ws:\/\//)
  } finally {
    global.WebSocket = originalWebSocket
  }
})

test('CDP session emits one redacted fatal event on socket error', async () => {
  const originalWebSocket = global.WebSocket
  global.WebSocket = FakeWebSocket
  FakeWebSocket.instances = []
  try {
    const creating = createCdpSession('ws://private.test/devtools/page/1')
    await new Promise(resolve => setImmediate(resolve))
    const socket = FakeWebSocket.instances[0]
    socket.open()
    const session = await creating
    const fatalEvents = []
    session.on('fatal', error => fatalEvents.push(error))

    socket.fail(new Error('socket error at ws://private.test/devtools/page/1'))
    socket.fail(new Error('second error at ws://private.test/devtools/page/1'))

    assert.equal(fatalEvents.length, 1)
    assert.match(String(fatalEvents[0].message), /socket error/)
    assert.doesNotMatch(String(fatalEvents[0].message), /private\.test|ws:\/\//)
  } finally {
    global.WebSocket = originalWebSocket
  }
})

test('CDP session closes a CONNECTING socket when connect times out', async () => {
  const originalWebSocket = global.WebSocket
  const originalSetTimeout = global.setTimeout
  global.WebSocket = FakeWebSocket
  FakeWebSocket.instances = []
  global.setTimeout = (handler, _ms, ...args) => originalSetTimeout(handler, 0, ...args)
  try {
    const creating = createCdpSession('ws://private.test/devtools/page/timeout')
    await assert.rejects(creating, /timed out connecting/)

    const socket = FakeWebSocket.instances[0]
    assert.equal(socket.closeCount, 1)
    assert.equal(socket.readyState, 3)
  } finally {
    global.WebSocket = originalWebSocket
    global.setTimeout = originalSetTimeout
  }
})
