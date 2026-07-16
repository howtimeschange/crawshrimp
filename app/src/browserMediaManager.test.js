'use strict'

const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const test = require('node:test')

const { BrowserMediaManager, resolveTargetWebSocket } = require('./browserMediaManager')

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

const senderRoutingIds = new Map()

function sender(id, url = 'http://127.0.0.1:5173/') {
  if (!senderRoutingIds.has(id)) senderRoutingIds.set(id, senderRoutingIds.size + 1)
  const routingId = senderRoutingIds.get(id)
  return {
    id,
    processId: 1,
    routingId,
    frameTreeNodeId: routingId + 1000,
    url,
    isDestroyed: () => false,
    top: { processId: 1, routingId, frameTreeNodeId: routingId + 1000 },
  }
}

function electronFrame(processId, routingId, legacyId = '') {
  return {
    ...(legacyId ? { id: legacyId } : {}),
    processId,
    routingId,
    frameTreeNodeId: routingId + 1000,
    url: 'http://127.0.0.1:5173/',
    isDestroyed: () => false,
  }
}

function deferred() {
  let resolve
  let reject
  const promise = new Promise((resolvePromise, rejectPromise) => {
    resolve = resolvePromise
    reject = rejectPromise
  })
  return { promise, resolve, reject }
}

function makePumpFactory(events) {
  return ({ bindingId, onFrameReady, onError }) => {
    const pump = {
      bindingId,
      onError,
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
      fail(error = new Error('fatal')) {
        return this.onError?.(error)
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

test('stale bootstrap completion after focus switch does not start an orphan pump', async () => {
  const events = []
  const aBootstrap = deferred()
  const manager = makeManager({
    fetchMediaBootstrap: async bindingId => {
      if (bindingId === 'bb-a') return aBootstrap.promise
      return manager.bootstraps.get(bindingId)
    },
    createPump: makePumpFactory(events),
  })
  const owner = sender('renderer-a')
  const portA = new FakePort('a')
  const portB = new FakePort('b')

  const startA = manager.startWatch('bb-a', portA, owner).catch(error => error)
  await new Promise(resolve => setImmediate(resolve))

  const subB = await manager.startWatch('bb-b', portB, owner)
  aBootstrap.resolve(manager.bootstraps.get('bb-a'))
  await startA

  assert.deepEqual(events, [
    ['start', 'bb-b', 'ws://private.test/devtools/page/b'],
  ])
  assert.equal(portA.closed, true)
  assert.equal(manager.active, subB)
  assert.equal(manager.subscriptions.size, 1)
  assert.equal(manager.subscriptions.has(subB.subscriptionId), true)
})

test('frame payloads expose only public metadata and clone JPEG bytes without transfer', async () => {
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
  // Structured clone (no transfer list) keeps first frames reliable on Electron MessagePort.
  assert.deepEqual(transferList, [])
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

test('sender ownership follows Electron process and routing identity, not object or legacy id', async () => {
  const manager = makeManager()
  const port = new FakePort('identity')
  const owner = electronFrame(41, 7, 'legacy-shared')
  const sameFrame = electronFrame(41, 7)
  const legacyCollision = electronFrame(41, 8, 'legacy-shared')
  const sub = await manager.startWatch('bb-a', port, owner)

  await assert.rejects(() => manager.stopWatch(sub.subscriptionId, legacyCollision), /owner/)
  await manager.stopWatch(sub.subscriptionId, sameFrame)
  assert.equal(port.closed, true)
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

test('pump fatal errors force-stop only the owning active subscription and close its port', async () => {
  const manager = makeManager()
  const port = new FakePort('a')
  const sub = await manager.startWatch('bb-a', port, sender('renderer-a'))

  sub.pump.fail(new Error('socket died at ws://private.test/devtools/page/a'))
  await new Promise(resolve => setImmediate(resolve))

  assert.equal(manager.active, null)
  assert.equal(manager.subscriptions.size, 0)
  assert.equal(sub.pump.stopped, true)
  assert.equal(port.closed, true)
})

test('late fatal errors from an old focused pump do not stop the new subscription', async () => {
  const manager = makeManager()
  const portA = new FakePort('a')
  const portB = new FakePort('b')
  const subA = await manager.startWatch('bb-a', portA, sender('renderer-a'))
  const subB = await manager.startWatch('bb-b', portB, sender('renderer-a'))

  subA.pump.fail(new Error('old socket close'))
  await new Promise(resolve => setImmediate(resolve))

  assert.equal(manager.active, subB)
  assert.equal(manager.subscriptions.has(subB.subscriptionId), true)
  assert.equal(portB.closed, false)
})

test('port close cleanup catches pump stop failures without unhandled rejection', async () => {
  const events = []
  const manager = makeManager({
    createPump: ({ bindingId }) => ({
      async start() {
        events.push(['start', bindingId])
      },
      async stop() {
        events.push(['stop', bindingId])
        throw new Error('Page.stopScreencast failed at ws://private.test/devtools/page/a')
      },
    }),
  })
  const unhandled = []
  const onUnhandled = reason => unhandled.push(reason)
  process.on('unhandledRejection', onUnhandled)
  try {
    const port = new FakePort('a')
    await manager.startWatch('bb-a', port, sender('renderer-a'))
    port.close()
    await new Promise(resolve => setImmediate(resolve))
    await new Promise(resolve => setImmediate(resolve))

    assert.deepEqual(unhandled, [])
    assert.equal(manager.active, null)
    assert.equal(manager.subscriptions.size, 0)
  } finally {
    process.off('unhandledRejection', onUnhandled)
  }
})

test('open-real-window cleanup does not require an active watch subscription', async () => {
  const manager = makeManager()
  const owner = sender('renderer-a')

  assert.deepEqual(await manager.stopMatchingActiveWatch('bb-a', owner), {
    ok: true,
    stopped: false,
  })

  const sub = await manager.startWatch('bb-a', new FakePort('a'), owner)
  await manager.stopWatch(sub.subscriptionId, owner)

  assert.deepEqual(await manager.stopMatchingActiveWatch('bb-a', owner), {
    ok: true,
    stopped: false,
  })
})

test('open-real-window cleanup ignores a mismatched active watch', async () => {
  const manager = makeManager()
  const owner = sender('renderer-a')
  const port = new FakePort('b')
  const sub = await manager.startWatch('bb-b', port, owner)

  assert.deepEqual(await manager.stopMatchingActiveWatch('bb-a', owner), {
    ok: true,
    stopped: false,
  })
  assert.equal(manager.active, sub)
  assert.equal(manager.subscriptions.has(sub.subscriptionId), true)
  assert.deepEqual(manager.events, [
    ['start', 'bb-b', 'ws://private.test/devtools/page/b'],
  ])
})

test('open-real-window cleanup stops only a matching active watch', async () => {
  const manager = makeManager()
  const owner = sender('renderer-a')
  const sub = await manager.startWatch('bb-a', new FakePort('a'), owner)

  assert.deepEqual(await manager.stopMatchingActiveWatch('bb-a', owner), {
    ok: true,
    stopped: true,
    subscriptionId: sub.subscriptionId,
  })
  assert.equal(manager.active, null)
  assert.equal(manager.subscriptions.size, 0)
  assert.deepEqual(manager.events, [
    ['start', 'bb-a', 'ws://private.test/devtools/page/a'],
    ['stop', 'bb-a'],
  ])
})

test('open-real-window cleanup rejects destroyed and untrusted senders before cleanup', async () => {
  const manager = makeManager()
  const destroyed = {
    ...sender('renderer-a'),
    isDestroyed: () => true,
  }

  await assert.rejects(() => manager.stopMatchingActiveWatch('bb-a', destroyed), /destroyed/i)
  await assert.rejects(
    () => manager.stopMatchingActiveWatch('bb-a', sender('evil', 'https://evil.test/')),
    /untrusted/i,
  )
})

test('normal stop paths do not mint open-real-window handoff leases', async () => {
  const manager = makeManager()
  const owner = sender('renderer-a')
  const sub = await manager.startWatch('bb-a', new FakePort('a'), owner)

  await manager.stopWatch(sub.subscriptionId, owner)
  assert.throws(() => manager.consumeHandoffLease('bb-a', owner, 'missing-token'), /handoff/i)

  await manager.startWatch('bb-a', new FakePort('a2'), owner)
  await manager.startWatch('bb-b', new FakePort('b'), owner)
  assert.throws(() => manager.consumeHandoffLease('bb-a', owner, 'missing-token'), /handoff/i)

  await manager.stopForSenderFrame(owner)
  assert.throws(() => manager.consumeHandoffLease('bb-b', owner, 'missing-token'), /handoff/i)
})

test('explicit open-real-window handoff is sender-bound, expires, and is one-shot', async () => {
  const now = { value: 1000 }
  const manager = makeManager({ now: () => now.value, handoffLeaseTtlMs: 50 })
  const owner = sender('renderer-a')
  const foreign = sender('renderer-b')
  await manager.startWatch('bb-a', new FakePort('a'), owner)

  const handoff = manager.beginHandoff('bb-a', owner)
  assert.throws(() => manager.consumeHandoffLease('bb-a', foreign, handoff.token), /owner|handoff/i)
  assert.equal(manager.consumeHandoffLease('bb-a', owner, handoff.token).bindingId, 'bb-a')
  assert.throws(() => manager.consumeHandoffLease('bb-a', owner, handoff.token), /handoff/i)

  const handoff2 = manager.beginHandoff('bb-a', owner)
  now.value += 51

  assert.throws(() => manager.consumeHandoffLease('bb-a', owner, handoff2.token), /expired|handoff/i)
})

test('explicit handoff survives a normal stop race and failure cleanup removes the token', async () => {
  const manager = makeManager()
  const owner = sender('renderer-a')
  const sub = await manager.startWatch('bb-a', new FakePort('a'), owner)
  const handoff = manager.beginHandoff('bb-a', owner)

  await manager.stopWatch(sub.subscriptionId, owner)

  assert.equal(manager.consumeHandoffLease('bb-a', owner, handoff.token).subscriptionId, sub.subscriptionId)

  await manager.startWatch('bb-a', new FakePort('b'), owner)
  const failed = manager.beginHandoff('bb-a', owner)
  manager.clearHandoffLease(failed)

  assert.throws(() => manager.consumeHandoffLease('bb-a', owner, failed.token), /handoff/i)
})

test('resolves the exact target page WebSocket from private bootstrap metadata', async () => {
  const requested = []
  const wsUrl = await resolveTargetWebSocket({
    browser_binding_id: 'bb-a',
    target_id: 'target-a',
    cdp_base_url: 'http://127.0.0.1:9222',
    browser_ws_url: 'ws://127.0.0.1:9222/devtools/browser/private',
  }, async url => {
    requested.push(String(url))
    return {
      ok: true,
      json: async () => [
        { id: 'target-b', webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/b' },
        { id: 'target-a', webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/a' },
      ],
    }
  })

  assert.deepEqual(requested, ['http://127.0.0.1:9222/json/list'])
  assert.equal(wsUrl, 'ws://127.0.0.1:9222/devtools/page/a')
})

test('missing target resolution rejects without leaking private bootstrap metadata', async () => {
  await assert.rejects(
    () => resolveTargetWebSocket({
      browser_binding_id: 'bb-a',
      target_id: 'target-a',
      cdp_base_url: 'http://127.0.0.1:9222',
      browser_ws_url: 'ws://127.0.0.1:9222/devtools/browser/private',
      profile_path: '/tmp/private-profile',
    }, async () => ({
      ok: true,
      json: async () => [{ id: 'target-b', webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/b' }],
    })),
    error => {
      assert.match(String(error.message), /target/)
      assert.doesNotMatch(String(error.message), /target-a|9222|private-profile|ws:\/\//)
      return true
    },
  )
})
