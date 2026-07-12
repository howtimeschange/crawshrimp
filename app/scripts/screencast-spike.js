const { EventEmitter } = require('node:events')

function delay(ms) {
  return new Promise(resolve => setTimeout(resolve, ms))
}

function onceEvent(emitter, eventName, timeoutMs) {
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      cleanup()
      reject(new Error(`timed out waiting for ${eventName}`))
    }, timeoutMs)

    function cleanup() {
      clearTimeout(timeout)
      emitter.off(eventName, onEvent)
    }

    function onEvent(payload) {
      cleanup()
      resolve(payload)
    }

    emitter.on(eventName, onEvent)
  })
}

function parseJsonPayload(message) {
  if (typeof message === 'string') return JSON.parse(message)
  if (Buffer.isBuffer(message)) return JSON.parse(message.toString('utf8'))
  if (message instanceof ArrayBuffer) return JSON.parse(Buffer.from(message).toString('utf8'))
  return JSON.parse(Buffer.from(message).toString('utf8'))
}

async function openCdpSocket(webSocketDebuggerUrl) {
  const ws = new WebSocket(webSocketDebuggerUrl)

  await new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      reject(new Error(`timed out connecting to ${webSocketDebuggerUrl}`))
    }, 10_000)

    ws.addEventListener('open', () => {
      clearTimeout(timeout)
      resolve()
    }, { once: true })
    ws.addEventListener('error', event => {
      clearTimeout(timeout)
      reject(event.error || new Error(`failed to connect to ${webSocketDebuggerUrl}`))
    }, { once: true })
  })

  return ws
}

function createCdpSession(webSocketDebuggerUrl) {
  return openCdpSocket(webSocketDebuggerUrl).then(ws => {
    const emitter = new EventEmitter()
    let nextId = 1
    const pending = new Map()

    ws.addEventListener('message', event => {
      const payload = parseJsonPayload(event.data)
      if (payload.id && pending.has(payload.id)) {
        const { resolve, reject } = pending.get(payload.id)
        pending.delete(payload.id)
        if (payload.error) reject(new Error(`${payload.error.message || 'CDP error'}: ${JSON.stringify(payload.error)}`))
        else resolve(payload.result || {})
        return
      }

      if (payload.method) {
        emitter.emit(payload.method, payload.params || {})
      }
    })

    ws.addEventListener('close', () => {
      const error = new Error('CDP socket closed')
      for (const { reject } of pending.values()) reject(error)
      pending.clear()
    })

    emitter.send = (method, params = {}) => {
      if (ws.readyState !== WebSocket.OPEN) {
        return Promise.reject(new Error(`CDP socket is not open for ${method}`))
      }

      const id = nextId
      nextId += 1
      ws.send(JSON.stringify({ id, method, params }))
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject })
      })
    }

    emitter.reload = () => emitter.send('Page.reload', { ignoreCache: true })
    emitter.createSecondClient = () => createCdpSession(webSocketDebuggerUrl)
    emitter.close = async () => {
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        ws.close()
      }
    }

    return emitter
  })
}

async function connectToCdpPage(cdpBaseUrl) {
  if (!cdpBaseUrl) {
    throw new Error('cdpBaseUrl is required when connect is not provided')
  }

  const listUrl = new URL('/json/list', cdpBaseUrl).toString()
  const response = await fetch(listUrl)
  if (!response.ok) {
    throw new Error(`failed to list CDP targets: ${response.status} ${response.statusText}`)
  }

  const targets = await response.json()
  const page = targets.find(target => target.type === 'page' && target.webSocketDebuggerUrl)
  if (!page) {
    throw new Error(`no page target with webSocketDebuggerUrl found at ${listUrl}`)
  }

  return createCdpSession(page.webSocketDebuggerUrl)
}

function createActiveFramePageUrl() {
  const html = `<!doctype html>
<html>
<head>
  <meta charset="utf-8">
  <title>Crawshrimp Screencast Spike</title>
  <style>
    html, body { margin: 0; width: 100%; height: 100%; overflow: hidden; background: #111; }
    canvas { display: block; width: 100vw; height: 100vh; }
  </style>
</head>
<body>
  <canvas id="stage" width="1280" height="720"></canvas>
  <script>
    const canvas = document.getElementById('stage')
    const ctx = canvas.getContext('2d')
    let frame = 0
    function draw(time) {
      frame += 1
      const hue = Math.floor((time / 20) % 360)
      ctx.fillStyle = 'hsl(' + hue + ', 80%, 48%)'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.fillStyle = 'rgba(0, 0, 0, 0.35)'
      ctx.fillRect(80 + (frame % 900), 160, 260, 260)
      ctx.fillStyle = '#fff'
      ctx.font = '48px sans-serif'
      ctx.fillText('screencast ' + frame, 80, 90)
      ctx.fillText(String(Math.round(time)), 80, 150)
      requestAnimationFrame(draw)
    }
    requestAnimationFrame(draw)
  </script>
</body>
</html>`

  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`
}

async function createOwnedFrameTarget(cdpBaseUrl, fetchImpl = fetch) {
  const targetUrl = createActiveFramePageUrl()
  const response = await fetchImpl(new URL(`/json/new?${encodeURIComponent(targetUrl)}`, cdpBaseUrl), {
    method: 'PUT',
  })
  if (!response.ok) {
    throw new Error(`failed to create owned CDP target: ${response.status} ${response.statusText}`)
  }

  const target = await response.json()
  if (!target.id || !target.webSocketDebuggerUrl) {
    throw new Error('created CDP target did not include id and webSocketDebuggerUrl')
  }

  return target
}

async function closeOwnedFrameTarget(cdpBaseUrl, targetId, fetchImpl = fetch) {
  if (!targetId) return
  const response = await fetchImpl(new URL(`/json/close/${encodeURIComponent(targetId)}`, cdpBaseUrl))
  if (!response.ok) {
    throw new Error(`failed to close owned CDP target: ${response.status} ${response.statusText}`)
  }
}

async function connectToTarget(target) {
  if (!target?.webSocketDebuggerUrl) {
    throw new Error('target webSocketDebuggerUrl is required')
  }
  return createCdpSession(target.webSocketDebuggerUrl)
}

function startRssSampler(durationMs) {
  const rssSamples = [process.memoryUsage().rss]
  const sampleEveryMs = Math.max(1_000, Math.min(5_000, Math.floor(durationMs / 12)))
  const timer = setInterval(() => {
    rssSamples.push(process.memoryUsage().rss)
  }, sampleEveryMs)

  return {
    rssSamples,
    stop() {
      clearInterval(timer)
      rssSamples.push(process.memoryUsage().rss)
      const rssMonotonicGrowth = rssSamples.length > 2 && rssSamples.every((sample, index) => {
        return index === 0 || sample > rssSamples[index - 1]
      })
      return { rssSamples, rssMonotonicGrowth }
    },
  }
}

async function exerciseReloadAndSecondClient(session, durationMs) {
  const initialRss = process.memoryUsage().rss

  let reloadRecovered = false
  let secondClientEvaluate = null
  let secondClient = null

  try {
    const frameAfterReload = onceEvent(session, 'Page.screencastFrame', Math.min(10_000, Math.max(1_000, durationMs)))
    if (typeof session.reload === 'function') {
      await session.reload()
    } else {
      await session.send('Page.reload', { ignoreCache: true })
    }
    await frameAfterReload
    reloadRecovered = true

    secondClient = await session.createSecondClient()
    const evalResult = await secondClient.send('Runtime.evaluate', {
      expression: '1 + 1',
      returnByValue: true,
    })
    secondClientEvaluate = evalResult?.result?.value

    await delay(durationMs)
  } finally {
    if (secondClient) await secondClient.close()
  }

  const rssGrowthBytes = process.memoryUsage().rss - initialRss

  return {
    reloadRecovered,
    secondClientEvaluate,
    rssGrowthBytes,
  }
}

async function cleanupCdpSession(session, { stopScreencast }) {
  const errors = []

  if (stopScreencast) {
    try {
      await session.send('Page.stopScreencast')
    } catch (error) {
      errors.push(error)
    }
  }

  try {
    await session.close()
  } catch (error) {
    errors.push(error)
  }

  if (errors.length === 1) return errors[0]
  if (errors.length > 1) return new AggregateError(errors, 'CDP session cleanup failed')
  return null
}

async function runScreencastSpike({ connect = connectToCdpPage, cdpBaseUrl, durationMs = 30_000, slowConsumerMs = 0, diagnostics = null }) {
  const session = await connect(cdpBaseUrl)
  let queued = null
  let drawing = false
  let frames = 0
  let acks = 0
  let maxQueuedFrames = 0
  let acceptingFrames = true
  let frameError = null
  let screencastStarted = false
  let result = null
  let primaryError = null

  session.on('Page.screencastFrame', async ({ data, sessionId }) => {
    if (!acceptingFrames) return
    frames += 1
    try {
      await session.send('Page.screencastFrameAck', { sessionId })
    } catch (error) {
      if (acceptingFrames) frameError = error
      return
    }
    acks += 1
    queued = Buffer.from(data, 'base64')
    maxQueuedFrames = Math.max(maxQueuedFrames, queued ? 1 : 0)
    if (drawing) {
      if (diagnostics) diagnostics.framesWhileDrawing = (diagnostics.framesWhileDrawing || 0) + 1
      return
    }
    drawing = true
    while (queued) {
      queued = null
      if (slowConsumerMs) await delay(slowConsumerMs)
    }
    drawing = false
  })

  try {
    await session.send('Page.enable')
    await session.send('Runtime.enable')
    await session.send('Page.startScreencast', {
      format: 'jpeg',
      quality: 55,
      maxWidth: 1280,
      maxHeight: 720,
      everyNthFrame: 1,
    })
    screencastStarted = true

    const exerciseResult = await exerciseReloadAndSecondClient(session, durationMs)
    if (frameError) throw frameError
    result = { frames, acks, maxQueuedFrames, ...exerciseResult }
  } catch (error) {
    primaryError = error
  }

  acceptingFrames = false
  const cleanupError = await cleanupCdpSession(session, { stopScreencast: screencastStarted })
  if (primaryError) {
    if (cleanupError) primaryError.cleanupError = cleanupError
    throw primaryError
  }
  if (cleanupError) throw cleanupError
  return result
}

function defaultMinLiveFrames(durationMs, slowConsumerMs) {
  if (!slowConsumerMs) return Math.max(30, Math.floor(durationMs / 1_000))
  return Math.max(30, Math.floor(durationMs / slowConsumerMs) + 1)
}

async function runLiveScreencastGate({
  cdpBaseUrl = 'http://127.0.0.1:9222',
  durationMs = 30_000,
  slowConsumerMs = 0,
  minLiveFrames = defaultMinLiveFrames(durationMs, slowConsumerMs),
  createOwnedTarget = createOwnedFrameTarget,
  closeOwnedTarget = closeOwnedFrameTarget,
  connectToTarget: connectTarget = connectToTarget,
} = {}) {
  const target = await createOwnedTarget(cdpBaseUrl)
  const diagnostics = {
    targetId: target.id,
    minLiveFrames,
    framesWhileDrawing: 0,
  }
  const rssSampler = startRssSampler(durationMs)
  let result

  try {
    result = await runScreencastSpike({
      connect: () => connectTarget(target),
      cdpBaseUrl,
      durationMs,
      slowConsumerMs,
      diagnostics,
    })
  } finally {
    const rss = rssSampler.stop()
    diagnostics.rssSamples = rss.rssSamples
    diagnostics.rssMonotonicGrowth = rss.rssMonotonicGrowth
    await closeOwnedTarget(cdpBaseUrl, target.id)
  }

  diagnostics.frames = result.frames
  diagnostics.acks = result.acks
  diagnostics.slowConsumerExercised = !slowConsumerMs || diagnostics.framesWhileDrawing > 0

  if (result.frames < minLiveFrames) {
    throw new Error(`insufficient live screencast frames: received ${result.frames}, required at least ${minLiveFrames}`)
  }
  if (!diagnostics.slowConsumerExercised) {
    throw new Error('slow consumer overwrite path was not exercised by live screencast frames')
  }

  return {
    ...result,
    liveGate: diagnostics,
  }
}

function readCliArgs(argv) {
  const args = {
    cdpBaseUrl: 'http://127.0.0.1:9222',
    durationMs: 30_000,
    slowConsumerMs: 0,
  }

  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index]
    if (arg === '--cdp') args.cdpBaseUrl = argv[++index]
    else if (arg === '--duration') args.durationMs = Number(argv[++index])
    else if (arg === '--slow-consumer') args.slowConsumerMs = Number(argv[++index])
  }

  return args
}

async function main() {
  const result = await runLiveScreencastGate(readCliArgs(process.argv.slice(2)))
  console.log(JSON.stringify(result, null, 2))

  const failures = []
  if (result.frames !== result.acks) failures.push(`frames (${result.frames}) did not match acks (${result.acks})`)
  if (result.maxQueuedFrames !== 1) failures.push(`maxQueuedFrames was ${result.maxQueuedFrames}`)
  if (!result.reloadRecovered) failures.push('reload did not recover screencast frames')
  if (result.secondClientEvaluate !== 2) failures.push(`second-client Runtime.evaluate returned ${result.secondClientEvaluate}`)
  if (result.liveGate.rssMonotonicGrowth) failures.push('RSS grew monotonically during the run')

  if (failures.length > 0) {
    console.error(failures.join('\n'))
    process.exitCode = 1
  }
}

if (require.main === module) {
  main().catch(error => {
    console.error(error)
    process.exitCode = 1
  })
}

module.exports = {
  runScreencastSpike,
  runLiveScreencastGate,
  closeOwnedFrameTarget,
  connectToCdpPage,
}
