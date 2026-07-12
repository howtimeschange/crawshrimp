'use strict'

const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const test = require('node:test')

const { BrowserMediaManager } = require('./browserMediaManager')

class FakePort extends EventEmitter {
  constructor(label) {
    super()
    this.label = label
    this.messages = []
    this.closed = false
  }

  postMessage(payload, transferList = []) {
    this.messages.push({ payload, transferList })
  }

  close() {
    this.closed = true
    this.emit('close')
  }
}

function sender(id, url = 'http://127.0.0.1:5173/') {
  return {
    id,
    url,
    isDestroyed: () => false,
    top: { id: `top-${id}` },
  }
}

function makePumpFactory(events) {
  return ({ bindingId, onFrameReady }) => {
    const pump = {
      bindingId,
      started: false,
      stopped: false,
      async start(bootstrap) {
        events.push(['start', bindingId, bootstrap.webSocketDebuggerUrl])
        this.started = true
        this.bootstrap = bootstrap
      },
      async stop() {
        events.push(['stop', bindingId])
        this.stopped = true
      },
      emitFrame(payload = {}) {
        return onFrameReady({
          bindingId,
          frameSeq: payload.frameSeq || 1,
          viewportRevision: payload.viewportRevision || 1,
          metadata: payload.metadata || { deviceWidth: 1280 },
          jpeg: payload.jpeg || new Uint8Array([1, 2, 3]).buffer,
        })
      },
    }
    return pump
  }
}

function makeManager(overrides = {}) {
  const events = []
  const bootstraps = new Map([
    ['bb-a', {
      browser_binding_id: 'bb-a',
      target_id: 'target-a',
      webSocketDebuggerUrl: 'ws://private.test/devtools/page/a',
      cdp_base_url: 'http://127.0.0.1:9222',
      browser_ws_url: 'ws://127.0.0.1:9222/devtools/browser/private',
      pid: 1234,
      profile_path: '/tmp/private-profile',
    }],
    ['bb-b', {
      browser_binding_id: 'bb-b',
      target_id: 'target-b',
      webSocketDebuggerUrl: 'ws://private.test/devtools/page/b',
      cdp_base_url: 'http://127.0.0.1:9222',
      browser_ws_url: 'ws://127.0.0.1:9222/devtools/browser/private',
      pid: 1234,
      profile_path: '/tmp/private-profile',
    }],
  ])
  const manager = new BrowserMediaManager({
    fetchMediaBootstrap: async bindingId => bootstraps.get(bindingId),
    createPump: makePumpFactory(events),
    isTrustedSender: frame => String(frame?.url || '').startsWith('http://127.0.0.1:5173/'),
    ...overrides,
  })
  manager.events = events
  manager.bootstraps = bootstraps
  return manager
}

test('switching focus stops the old pump before starting the new binding without mutating bindings', async () => {
  const manager = makeManager()
  const portA = new FakePort('a')
  const portB = new FakePort('b')
  const renderer = sender('renderer-a')

  await manager.startWatch('bb-a', portA, renderer)
  await manager.startWatch('bb-b', portB, renderer)

  assert.deepEqual(manager.events, [
    ['start', 'bb-a', 'ws://private.test/devtools/page/a'],
    ['stop', 'bb-a'],
    ['start', 'bb-b', 'ws://private.test/devtools/page/b'],
  ])
})

test('frame payloads expose only public metadata and transferable JPEG bytes', async () => {
  const manager = makeManager()
  const port = new FakePort('a')
  const sub = await manager.startWatch('bb-a', port, sender('renderer-a'))

  await sub.pump.emitFrame({
    frameSeq: 11,
    viewportRevision: 4,
    metadata: { deviceWidth: 1440, scrollOffsetX: 12 },
    jpeg: Buffer.from('jpeg-bytes').buffer.slice(0),
  })

  assert.equal(port.messages.length, 1)
  const { payload, transferList } = port.messages[0]
  assert.equal(payload.type, 'frame')
  assert.equal(payload.bindingId, 'bb-a')
  assert.equal(payload.frameSeq, 11)
  assert.equal(payload.viewportRevision, 4)
  assert.deepEqual(payload.metadata, { deviceWidth: 1440, scrollOffsetX: 12 })
  assert.ok(payload.jpeg instanceof ArrayBuffer)
  assert.deepEqual(transferList, [payload.jpeg])
  const serialized = JSON.stringify(payload)
  assert.doesNotMatch(serialized, /target-a|private\.test|9222|private-profile|pid|token|webSocketDebuggerUrl|browser_ws_url|cdp_base_url/)
})

test('late frames from an old subscription are isolated after focus switches', async () => {
  const manager = makeManager()
  const portA = new FakePort('a')
  const portB = new FakePort('b')
  const subA = await manager.startWatch('bb-a', portA, sender('renderer-a'))
  await manager.startWatch('bb-b', portB, sender('renderer-a'))

  await subA.pump.emitFrame({ frameSeq: 99 })

  assert.equal(portA.messages.length, 0)
  assert.equal(portB.messages.length, 0)
})

test('stop validates subscription owner sender and remains idempotent', async () => {
  const manager = makeManager()
  const owner = sender('renderer-a')
  const other = sender('renderer-b')
  const port = new FakePort('a')
  const sub = await manager.startWatch('bb-a', port, owner)

  await assert.rejects(() => manager.stopWatch(sub.subscriptionId, other), /owner/)
  await manager.stopWatch(sub.subscriptionId, owner)
  await manager.stopWatch(sub.subscriptionId, owner)

  assert.deepEqual(manager.events, [
    ['start', 'bb-a', 'ws://private.test/devtools/page/a'],
    ['stop', 'bb-a'],
  ])
})

test('untrusted senders and port destruction stop the active subscription', async () => {
  const manager = makeManager()
  const port = new FakePort('a')

  await assert.rejects(
    () => manager.startWatch('bb-a', port, sender('evil', 'https://evil.test/')),
    /untrusted/i,
  )

  await manager.startWatch('bb-a', port, sender('renderer-a'))
  port.close()
  await new Promise(resolve => setImmediate(resolve))

  assert.deepEqual(manager.events, [
    ['start', 'bb-a', 'ws://private.test/devtools/page/a'],
    ['stop', 'bb-a'],
  ])
})

test('force stop lets main-process lifecycle cleanup stop a subscription without sender access', async () => {
  const manager = makeManager()
  const port = new FakePort('a')
  const sub = await manager.startWatch('bb-a', port, sender('renderer-a'))

  await manager.forceStopWatch(sub.subscriptionId)
  await manager.forceStopWatch(sub.subscriptionId)

  assert.deepEqual(manager.events, [
    ['start', 'bb-a', 'ws://private.test/devtools/page/a'],
    ['stop', 'bb-a'],
  ])
})
