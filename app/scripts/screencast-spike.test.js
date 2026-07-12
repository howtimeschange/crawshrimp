const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')

const { closeOwnedFrameTarget, runLiveScreencastGate, runScreencastSpike } = require('./screencast-spike')

function fakeCdpWithReloadAndSecondClient() {
  const sent = []
  const connect = async () => {
    const session = new EventEmitter()
    let frameTimer = null
    let frameId = 0

    session.send = async (method, params = {}) => {
      sent.push({ method, params })

      if (method === 'Page.startScreencast') {
        frameTimer = setInterval(() => {
          frameId += 1
          session.emit('Page.screencastFrame', {
            data: Buffer.from(`frame-${frameId}`).toString('base64'),
            sessionId: frameId,
          })
        }, 5)
      }

      if (method === 'Runtime.evaluate') {
        return { result: { type: 'number', value: 2 } }
      }

      return {}
    }

    session.reload = async () => {
      session.emit('Page.screencastFrame', {
        data: Buffer.from('after-reload').toString('base64'),
        sessionId: 10_000,
      })
    }

    session.createSecondClient = async () => ({
      send: async (method, params = {}) => {
        sent.push({ method, params, secondClient: true })
        return { result: { type: 'number', value: 2 } }
      },
      close: async () => {},
    })

    session.close = async () => {
      clearInterval(frameTimer)
    }

    session.sent = sent
    return session
  }
  connect.sent = sent
  return connect
}

test('acks every frame, keeps one queued frame, and permits a second CDP client', async () => {
  const connect = fakeCdpWithReloadAndSecondClient()
  const result = await runScreencastSpike({
    connect,
    durationMs: 100,
    slowConsumerMs: 20,
  })

  assert.equal(result.frames, result.acks)
  assert.equal(result.maxQueuedFrames, 1)
  assert.equal(result.reloadRecovered, true)
  assert.equal(result.secondClientEvaluate, 2)

  assert.deepEqual(
    connect.sent.filter(call => call.method !== 'Page.screencastFrameAck'),
    [
      { method: 'Page.enable', params: {} },
      { method: 'Runtime.enable', params: {} },
      {
        method: 'Page.startScreencast',
        params: { format: 'jpeg', quality: 55, maxWidth: 1280, maxHeight: 720, everyNthFrame: 1 },
      },
      {
        method: 'Runtime.evaluate',
        params: { expression: '1 + 1', returnByValue: true },
        secondClient: true,
      },
      { method: 'Page.stopScreencast', params: {} },
    ],
  )
  assert.equal(connect.sent.filter(call => call.method === 'Page.screencastFrameAck').length, result.frames)
})

test('returns exactly the public spike result fields from the brief', async () => {
  const result = await runScreencastSpike({
    connect: fakeCdpWithReloadAndSecondClient(),
    durationMs: 100,
    slowConsumerMs: 20,
  })

  assert.deepEqual(Object.keys(result).sort(), [
    'acks',
    'frames',
    'maxQueuedFrames',
    'reloadRecovered',
    'rssGrowthBytes',
    'secondClientEvaluate',
  ])
})

test('live gate creates and closes an owned target when frame volume is insufficient', async () => {
  const calls = []
  const target = { id: 'owned-target', webSocketDebuggerUrl: 'ws://owned-target' }

  await assert.rejects(
    () => runLiveScreencastGate({
      cdpBaseUrl: 'http://127.0.0.1:9222',
      durationMs: 20,
      slowConsumerMs: 1,
      minLiveFrames: 50,
      createOwnedTarget: async (cdpBaseUrl) => {
        calls.push(['create', cdpBaseUrl])
        return target
      },
      closeOwnedTarget: async (cdpBaseUrl, targetId) => {
        calls.push(['close', cdpBaseUrl, targetId])
      },
      connectToTarget: async (ownedTarget) => {
        calls.push(['connect', ownedTarget.id])
        const session = await fakeCdpWithReloadAndSecondClient()()
        const originalSend = session.send
        let emittedFrame = false
        session.send = async (method, params = {}) => {
          const result = await originalSend(method, params)
          if (method === 'Page.startScreencast' && !emittedFrame) {
            emittedFrame = true
            await session.send('Page.stopScreencast')
          }
          return result
        }
        return session
      },
    }),
    /insufficient live screencast frames/,
  )

  assert.deepEqual(calls, [
    ['create', 'http://127.0.0.1:9222'],
    ['connect', 'owned-target'],
    ['close', 'http://127.0.0.1:9222', 'owned-target'],
  ])
})

test('closes the CDP session when setup fails after connect', async () => {
  const sent = []
  let closed = false
  const session = new EventEmitter()
  session.send = async (method, params = {}) => {
    sent.push({ method, params })
    if (method === 'Page.startScreencast') throw new Error('start failed')
    return {}
  }
  session.close = async () => {
    closed = true
  }

  await assert.rejects(
    () => runScreencastSpike({ connect: async () => session, durationMs: 1 }),
    /start failed/,
  )

  assert.equal(closed, true)
  assert.deepEqual(sent.map(call => call.method), ['Page.enable', 'Runtime.enable', 'Page.startScreencast'])
})

test('closes the CDP session when stopping screencast fails', async () => {
  let closed = false
  const session = await fakeCdpWithReloadAndSecondClient()()
  const originalSend = session.send
  const originalClose = session.close
  session.send = async (method, params = {}) => {
    if (method === 'Page.stopScreencast') throw new Error('stop failed')
    return originalSend(method, params)
  }
  session.close = async () => {
    closed = true
    await originalClose()
  }

  await assert.rejects(
    () => runScreencastSpike({ connect: async () => session, durationMs: 10 }),
    /stop failed/,
  )

  assert.equal(closed, true)
})

test('owned target close rejects non-OK CDP close responses', async () => {
  await assert.rejects(
    () => closeOwnedFrameTarget('http://127.0.0.1:9222', 'target-id', async () => ({
      ok: false,
      status: 500,
      statusText: 'close failed',
    })),
    /failed to close owned CDP target: 500 close failed/,
  )
})
