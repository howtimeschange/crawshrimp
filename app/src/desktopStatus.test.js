const test = require('node:test')
const assert = require('node:assert/strict')

const { buildPublicDesktopStatus, buildPublicLaunchChromeResult } = require('./desktopStatus')

test('buildPublicDesktopStatus excludes all tokens from renderer status', () => {
  const status = buildPublicDesktopStatus({
    backendAvailability: { compatible: true, reachable: true },
    backendState: 'ready',
    backendDiagnostic: { ok: true },
    chromeAvailable: true,
    chromeDiagnostic: { ok: true },
    apiPort: 18765,
    apiToken: 'renderer-api-token',
    mainToken: 'main-secret-token',
    cdpPort: 9222,
    pythonBin: '/usr/bin/python3',
    dataDir: '/tmp/crawshrimp',
    dataDirRecovery: { recovered: false },
    dev: true,
  })
  const serialized = JSON.stringify(status)

  assert.equal(status.apiToken, undefined)
  assert.equal(status.mainToken, undefined)
  assert.doesNotMatch(serialized, /renderer-api-token/)
  assert.doesNotMatch(serialized, /main-secret-token/)
})

test('buildPublicDesktopStatus returns only renderer-safe status fields', () => {
  const status = buildPublicDesktopStatus({
    backendAvailability: { compatible: true, reachable: true },
    backendState: 'ready',
    backendDiagnostic: {
      ok: true,
      kind: 'ready',
      message: '核心服务已就绪',
      lastError: '启动失败：/Users/private/crawshrimp/backend.log',
      path: '/Users/private/crawshrimp/backend.log',
    },
    chromeAvailable: true,
    chromeDiagnostic: {
      ok: false,
      kind: 'stale',
      message: 'Chrome 需要重新连接',
      details: {
        version: {
          webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/browser/private',
          userDataDir: '/Users/private/chrome-profile',
        },
        tabs: [
          {
            id: 'target-a',
            target_id: 'target-a',
            webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/target-a',
          },
        ],
      },
    },
    diagnostic: {
      webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/browser/top-level',
      dataDir: '/Users/private/runtime',
    },
    apiPort: 18765,
    apiToken: 'renderer-api-token',
    cdpPort: 9222,
    pythonBin: '/Users/private/.pyenv/shims/python3',
    dataDir: '/Users/private/crawshrimp',
    dataDirRecovery: {
      recovered: true,
      from: '/Users/private/broken',
      to: '/Users/private/recovered',
      errors: [{ path: '/Users/private/failure', message: 'target-a failed' }],
    },
    dev: true,
  })
  const serialized = JSON.stringify(status)

  assert.equal(status.api, true)
  assert.equal(status.chrome, true)
  assert.equal(status.browserSurface, 'embedded')
  assert.deepEqual(status.chromeDiagnostic, {
    ok: false,
    kind: 'stale',
    message: 'Chrome 需要重新连接',
  })
  assert.equal(status.apiDiagnostic.lastError, '启动失败：[redacted-path]')
  assert.equal(status.dataDirRecovery.recovered, true)
  assert.equal(status.dataDir, undefined)

  for (const forbidden of [
    'webSocketDebuggerUrl',
    'ws://',
    '/Users/private',
    'target-a',
    'pythonBin',
    '"dataDir"',
    'cdpPort',
    'renderer-api-token',
  ]) {
    assert.doesNotMatch(serialized, new RegExp(forbidden.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
  }
})

test('buildPublicDesktopStatus reports embedded availability without exposing its port or identity', () => {
  const status = buildPublicDesktopStatus({
    backendAvailability: { compatible: true, reachable: true },
    backendState: 'ready',
    browserAvailable: true,
    browserSurface: 'embedded',
    browserDiagnostic: { ok: true, kind: 'ready', message: '内嵌浏览器已就绪' },
    embeddedBrowserPort: 43127,
    embeddedBrowserToken: 'private-token',
    embeddedBrowserProfile: '/private/profile',
    apiPort: 18765,
  })

  assert.equal(status.chrome, true)
  assert.equal(status.browserSurface, 'embedded')
  assert.equal(status.chromeDiagnostic.message, '内嵌浏览器已就绪')
  assert.doesNotMatch(JSON.stringify(status), /43127|private-token|private\/profile/)
})

test('buildPublicLaunchChromeResult sanitizes renderer-facing launch messages', () => {
  const result = buildPublicLaunchChromeResult({
    ok: false,
    code: 'CDP_START_TIMEOUT',
    msg: 'Chrome 已启动但 CDP 未就绪：profile /Users/private/profile ws://127.0.0.1:9222 token=secret-token target-a',
    diagnostic: {
      ok: false,
      kind: 'timeout',
      message: 'Chrome 未就绪',
      webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/browser/private',
      target_id: 'target-a',
      profile_path: '/Users/private/profile',
    },
  })
  const serialized = JSON.stringify(result)

  assert.deepEqual(result, {
    ok: false,
    code: 'CDP_START_TIMEOUT',
    msg: 'Chrome 已启动但 CDP 未就绪，请检查专用浏览器窗口是否正常打开。',
    diagnostic: { ok: false, kind: 'timeout', message: 'Chrome 未就绪' },
  })
  for (const forbidden of ['/Users/private', 'ws://', 'secret-token', 'target-a', 'webSocketDebuggerUrl', 'profile_path']) {
    assert.doesNotMatch(serialized, new RegExp(forbidden.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
  }
})
