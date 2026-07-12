const test = require('node:test')
const assert = require('node:assert/strict')

const { buildPublicDesktopStatus } = require('./desktopStatus')

test('buildPublicDesktopStatus includes renderer API token but never Main token', () => {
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

  assert.equal(status.apiToken, 'renderer-api-token')
  assert.equal(status.mainToken, undefined)
  assert.doesNotMatch(serialized, /main-secret-token/)
})
