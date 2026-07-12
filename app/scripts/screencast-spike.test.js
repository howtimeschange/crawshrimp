const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')

const { runScreencastSpike } = require('./screencast-spike')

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
