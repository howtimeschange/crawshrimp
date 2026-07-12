import test from 'node:test'
import assert from 'node:assert/strict'

import {
  computeContainRect,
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
