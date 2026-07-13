import test from 'node:test'
import assert from 'node:assert/strict'

import {
  acceptBrowserWatchFrame,
  browserMediaStatusLabel,
  browserPreviewErrorCopy,
  computeContainRect,
  createBrowserFrameRenderer,
  createBrowserWatchPortBuffer,
  isFreshFrame,
  normalizeBrowserWatchFrame,
  resizeCanvasForDpr,
} from './browserViewport.js'

test('computes letterboxed contain rect without stretching', () => {
  assert.deepEqual(computeContainRect(1000, 700, 1280, 720), {
    x: 0,
    y: 68.75,
    width: 1000,
    height: 562.5,
  })
})

test('rejects stale frames by sequence and viewport revision', () => {
  const current = { frameSeq: 8, viewportRevision: 3 }

  assert.equal(isFreshFrame({ frameSeq: 9, viewportRevision: 3 }, current), true)
  assert.equal(isFreshFrame({ frameSeq: 8, viewportRevision: 3 }, current), false)
  assert.equal(isFreshFrame({ frameSeq: 12, viewportRevision: 2 }, current), false)
})

test('normalizes public browser watch frame without private target material', () => {
  const jpeg = new ArrayBuffer(4)
  const frame = normalizeBrowserWatchFrame({
    type: 'frame',
    bindingId: 'bb-a',
    frameSeq: 7,
    viewportRevision: 2,
    jpeg,
    metadata: {
      title: 'Temu 卖家中心',
      url: 'agentseller.temu.com/newon/goods-data',
      latency_ms: 86,
      target_id: 'must-not-leak',
      webSocketDebuggerUrl: 'ws://must-not-leak',
    },
  })

  assert.equal(frame.bindingId, 'bb-a')
  assert.equal(frame.frameSeq, 7)
  assert.equal(frame.viewportRevision, 2)
  assert.equal(frame.jpeg, jpeg)
  assert.deepEqual(frame.metadata, {
    title: 'Temu 卖家中心',
    url: 'agentseller.temu.com/newon/goods-data',
    latency_ms: 86,
  })
})

test('sizes canvas backing store for dpr without changing layout size', () => {
  const canvas = { width: 0, height: 0, clientWidth: 500, clientHeight: 300 }
  const size = resizeCanvasForDpr(canvas, 2)

  assert.deepEqual(size, { width: 1000, height: 600, dpr: 2 })
  assert.equal(canvas.width, 1000)
  assert.equal(canvas.height, 600)
})

test('renderer ignores stale async bitmap decode that completes after a newer frame', async () => {
  const originalCreateImageBitmap = globalThis.createImageBitmap
  try {
    const deferred = []
    globalThis.createImageBitmap = async () => new Promise(resolve => {
      deferred.push(resolve)
    })
    const draws = []
    const canvas = {
      width: 0,
      height: 0,
      clientWidth: 500,
      clientHeight: 300,
      getContext() {
        return {
          clearRect() {},
          save() {},
          scale() {},
          drawImage(bitmap) {
            draws.push(bitmap.id)
          },
          restore() {},
        }
      },
    }
    const renderer = createBrowserFrameRenderer()
    const oldRender = renderer.render(canvas, {
      bindingId: 'bb-a',
      frameSeq: 1,
      viewportRevision: 1,
      jpeg: new ArrayBuffer(1),
      metadata: {},
    })
    const newRender = renderer.render(canvas, {
      bindingId: 'bb-a',
      frameSeq: 2,
      viewportRevision: 1,
      jpeg: new ArrayBuffer(1),
      metadata: {},
    })

    deferred[1]({ id: 'new', width: 1280, height: 720, close() {} })
    await newRender
    deferred[0]({ id: 'old', width: 1280, height: 720, close() {} })
    await oldRender

    assert.deepEqual(draws, ['new'])
  } finally {
    globalThis.createImageBitmap = originalCreateImageBitmap
  }
})

test('drawJpegFrame closes decoded bitmap when canvas context is unavailable', async () => {
  const originalCreateImageBitmap = globalThis.createImageBitmap
  try {
    let closeCount = 0
    globalThis.createImageBitmap = async () => ({
      width: 1280,
      height: 720,
      close() {
        closeCount += 1
      },
    })
    const canvas = {
      width: 0,
      height: 0,
      clientWidth: 500,
      clientHeight: 300,
      getContext() {
        return null
      },
    }

    await assert.rejects(() => createBrowserFrameRenderer().render(canvas, {
      bindingId: 'bb-a',
      frameSeq: 1,
      viewportRevision: 1,
      jpeg: new ArrayBuffer(1),
      metadata: {},
    }), /2d canvas context/)

    assert.equal(closeCount, 1)
  } finally {
    globalThis.createImageBitmap = originalCreateImageBitmap
  }
})

test('drawJpegFrame closes decoded bitmap when drawing throws', async () => {
  const originalCreateImageBitmap = globalThis.createImageBitmap
  try {
    let closeCount = 0
    globalThis.createImageBitmap = async () => ({
      width: 1280,
      height: 720,
      close() {
        closeCount += 1
      },
    })
    const canvas = {
      width: 0,
      height: 0,
      clientWidth: 500,
      clientHeight: 300,
      getContext() {
        return {
          clearRect() {},
          save() {},
          scale() {},
          drawImage() {
            throw new Error('draw failed')
          },
          restore() {},
        }
      },
    }

    await assert.rejects(() => createBrowserFrameRenderer().render(canvas, {
      bindingId: 'bb-a',
      frameSeq: 1,
      viewportRevision: 1,
      jpeg: new ArrayBuffer(1),
      metadata: {},
    }), /draw failed/)

    assert.equal(closeCount, 1)
  } finally {
    globalThis.createImageBitmap = originalCreateImageBitmap
  }
})

test('browser watch frame guard rejects stale subscriptions and isolates fresh sequence per subscription', () => {
  const latestBySubscription = new Map()
  const activePlan = {
    subscriptionId: 'sub-b',
    activeSubscriptionId: 'sub-b',
    expectedBindingId: 'bb-a',
    browserPanelExpanded: true,
    shouldWatch: true,
  }

  assert.equal(acceptBrowserWatchFrame(
    { bindingId: 'bb-a', frameSeq: 100, viewportRevision: 1 },
    { ...activePlan, subscriptionId: 'sub-a' },
    latestBySubscription
  ).accept, false)

  assert.equal(acceptBrowserWatchFrame(
    { bindingId: 'bb-a', frameSeq: 1, viewportRevision: 1 },
    { ...activePlan, browserPanelExpanded: false },
    latestBySubscription
  ).accept, false)

  assert.equal(acceptBrowserWatchFrame(
    { bindingId: 'bb-z', frameSeq: 1, viewportRevision: 1 },
    activePlan,
    latestBySubscription
  ).accept, false)

  const firstFresh = acceptBrowserWatchFrame(
    { bindingId: 'bb-a', frameSeq: 1, viewportRevision: 1 },
    activePlan,
    latestBySubscription
  )
  assert.equal(firstFresh.accept, true)

  const staleSameSubscription = acceptBrowserWatchFrame(
    { bindingId: 'bb-a', frameSeq: 1, viewportRevision: 1 },
    activePlan,
    latestBySubscription
  )
  assert.equal(staleSameSubscription.accept, false)
  assert.equal(staleSameSubscription.reason, 'stale')

  const newSubscriptionEarlyFrame = acceptBrowserWatchFrame(
    { bindingId: 'bb-a', frameSeq: 1, viewportRevision: 1 },
    { ...activePlan, subscriptionId: 'sub-c', activeSubscriptionId: 'sub-c' },
    latestBySubscription
  )
  assert.equal(newSubscriptionEarlyFrame.accept, true)
})

test('browser watch port buffer keeps early ports until claimed and closes expired or replayed ports', () => {
  const closed = []
  let now = 1000
  const buffer = createBrowserWatchPortBuffer({ ttlMs: 20, now: () => now })
  const early = { id: 'early', close: () => closed.push('early') }
  const replay = { id: 'replay', close: () => closed.push('replay') }
  const expired = { id: 'expired', close: () => closed.push('expired') }

  assert.equal(buffer.receive('sub-a', early), true)
  assert.equal(buffer.claim('sub-a'), early)
  assert.equal(buffer.claim('sub-a'), null)

  assert.equal(buffer.receive('sub-a', replay), true)
  assert.equal(buffer.receive('sub-a', { id: 'replacement', close: () => closed.push('replacement') }), true)
  assert.equal(buffer.claim('sub-a').id, 'replacement')
  assert.deepEqual(closed, ['replay'])

  assert.equal(buffer.receive('sub-expired', expired), true)
  now += 21
  assert.equal(buffer.claim('sub-expired'), null)
  assert.deepEqual(closed, ['replay', 'expired'])
})

test('browser preview status and error copy never exposes transport internals', () => {
  assert.equal(browserMediaStatusLabel('live'), '直播中 · 浏览器画面')

  for (const raw of [
    'CDP target t-1 disconnected from ws://127.0.0.1:9222/devtools/page/private',
    'Screencast frame failed for target_ws_url=wss://localhost/devtools/page/abc',
    'private debugger targetId leaked in raw details',
  ]) {
    const copy = browserPreviewErrorCopy(raw)
    assert.equal(copy, '浏览器预览暂时不可用，请重试或在真实 Chrome 中打开。')
    assert.doesNotMatch(copy, /CDP|Screencast|webSocket|ws:|wss:|target|debugger|private|127\.0\.0\.1|localhost/i)
    assert.match(copy, /重试/)
    assert.match(copy, /真实 Chrome/)
  }

  assert.equal(browserPreviewErrorCopy('登录已过期，请刷新页面。'), '登录已过期，请刷新页面。')
})
