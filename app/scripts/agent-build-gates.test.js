const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const asar = require('@electron/asar')

const {
  BUDGETS,
  assertAsarConfig,
  assertBudgets,
  assertForbiddenToolSurface,
  assertLicenseNotices,
  assertPackagedAsarArtifacts,
  assertPiDependencies,
  scanRendererBundle,
  scanSecrets,
} = require('./agent-build-gates')

function withFixture(callback) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-build-gates-'))
  try {
    fs.mkdirSync(path.join(root, 'dist', 'renderer', 'assets'), { recursive: true })
    fs.mkdirSync(path.join(root, 'dist', 'agent-worker'), { recursive: true })
    fs.mkdirSync(path.join(root, 'agent-worker', 'src'), { recursive: true })
    fs.mkdirSync(path.join(root, 'core'), { recursive: true })
    fs.mkdirSync(path.join(root, 'src', 'renderer', 'components'), { recursive: true })
    fs.copyFileSync(path.join(__dirname, '..', 'src', 'browserMediaManager.js'), path.join(root, 'src', 'browserMediaManager.js'))
    fs.copyFileSync(path.join(__dirname, '..', 'src', 'screencastPump.js'), path.join(root, 'src', 'screencastPump.js'))
    fs.writeFileSync(path.join(root, 'dist', 'renderer', 'assets', 'index.js'), 'console.log("safe renderer")')
    fs.writeFileSync(path.join(root, 'dist', 'agent-worker', 'index.cjs'), 'console.log("safe worker")')
    fs.writeFileSync(path.join(root, 'agent-worker', 'src', 'runtimeAdapter.mjs'), 'const FORBIDDEN_TOOL_NAMES = new Set(["bash", "read_file", "write_file", "edit_file", "pi-coding-agent"])')
    fs.writeFileSync(path.join(root, 'core', 'api_server.py'), 'run_concurrency = RunConcurrency(global_limit=2)\n')
    fs.writeFileSync(path.join(root, 'src', 'renderer', 'components', 'AgentTaskStrip.vue'), 'const visibleSessions = computed(() => props.sessions.slice(0, 2))')
    fs.writeFileSync(path.join(root, 'THIRD_PARTY_NOTICES.txt'), [
      'THIRD PARTY NOTICES',
      'Deterministic smoke inventory for release-critical bundled runtime packages.',
      'This file is not a substitute for legal review.',
      '@earendil-works/pi-agent-core 0.80.6',
      '@earendil-works/pi-ai 0.80.6',
      'Electron 43.1.0',
      'Vue 3',
    ].join('\n'))
    fs.writeFileSync(path.join(root, 'package.json'), JSON.stringify({
      dependencies: {
        '@earendil-works/pi-agent-core': '0.80.6',
        '@earendil-works/pi-ai': '0.80.6',
      },
    }))
    fs.writeFileSync(path.join(root, 'build.yml'), [
      'asar: true',
      'extraResources:',
      '  - from: "dist/agent-worker"',
      '    to: agent-worker',
      '    filter:',
      '      - "index.cjs"',
      '  - from: "../core"',
      '    to: python-scripts/core',
      'asarUnpack:',
      '  - "**/*.node"',
    ].join('\n'))
    return callback(root)
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
}

test('production dependencies pin Pi and exclude coding-agent', () => withFixture(root => {
  assert.doesNotThrow(() => assertPiDependencies(root))

  const pkgPath = path.join(root, 'package.json')
  const pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'))
  pkg.dependencies['@earendil-works/pi-ai'] = '^0.80.6'
  pkg.dependencies['@earendil-works/pi-coding-agent'] = '0.80.6'
  fs.writeFileSync(pkgPath, JSON.stringify(pkg))

  assert.throws(() => assertPiDependencies(root), /Pi dependency gate failed/)
}))

test('renderer bundle contains no CDP websocket or provider secret fields', () => withFixture(root => {
  assert.equal(scanRendererBundle(root, 'webSocketDebuggerUrl'), false)
  fs.writeFileSync(path.join(root, 'dist', 'renderer', 'assets', 'leak.js'), 'const x = "webSocketDebuggerUrl"')
  assert.equal(scanRendererBundle(root, 'webSocketDebuggerUrl'), true)
  assert.throws(() => scanSecrets(root), /renderer bundle leaks forbidden private material/)
}))

test('renderer secret scan fails hard when renderer output is missing', () => withFixture(root => {
  fs.rmSync(path.join(root, 'dist', 'renderer'), { recursive: true, force: true })

  assert.throws(() => scanSecrets(root), /renderer bundle missing/)
}))

test('license notices must cover release-critical runtime packages', () => withFixture(root => {
  assert.doesNotThrow(() => assertLicenseNotices(root))
  fs.writeFileSync(path.join(root, 'THIRD_PARTY_NOTICES.txt'), '@earendil-works/pi-agent-core 0.80.6\n')
  assert.throws(() => assertLicenseNotices(root), /missing third-party notices/)
}))

test('license notices describe a deterministic smoke inventory, not legal completeness', () => withFixture(root => {
  const notices = fs.readFileSync(path.join(root, 'THIRD_PARTY_NOTICES.txt'), 'utf8')

  assert.match(notices, /deterministic smoke inventory/i)
  assert.doesNotMatch(notices, /complete legal|legal completeness|complete license/i)
}))

test('ASAR config is explicit and keeps Python resources unpacked outside app.asar', () => withFixture(root => {
  assert.doesNotThrow(() => assertAsarConfig(root))
  fs.writeFileSync(path.join(root, 'build.yml'), 'asarUnpack:\n  - "**/*"\n')
  assert.throws(() => assertAsarConfig(root), /asar must be explicitly enabled/)
}))

test('ASAR config rejects glob-in-from for agent worker extraResource', () => withFixture(root => {
  fs.writeFileSync(path.join(root, 'build.yml'), [
    'asar: true',
    'extraResources:',
    '  - from: "dist/agent-worker/**/*"',
    '    to: agent-worker',
    '  - from: "../core"',
    '    to: python-scripts/core',
    'asarUnpack:',
    '  - "**/*.node"',
  ].join('\n'))

  assert.throws(
    () => assertAsarConfig(root),
    /agent worker extraResource must use from: dist\/agent-worker/
  )
}))

test('packaged ASAR artifact gate inspects real app.asar contents when present', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-build-gates-asar-'))

  try {
    const resources = path.join(root, 'dist', 'mac-arm64', '抓虾.app', 'Contents', 'Resources')
    const source = path.join(root, 'asar-source')
    fs.mkdirSync(path.join(resources), { recursive: true })
    fs.mkdirSync(path.join(source, 'src'), { recursive: true })
    fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
    fs.writeFileSync(path.join(source, 'package.json'), '{}')
    fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
    await asar.createPackage(source, path.join(resources, 'app.asar'))

    assert.throws(
      () => assertPackagedAsarArtifacts(root),
      /dist\/renderer/
    )
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('packaged ASAR artifact gate rejects ASAR-only worker missing runtime resource entry', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-build-gates-asar-'))

  try {
    const resources = path.join(root, 'dist', 'mac-arm64', '抓虾.app', 'Contents', 'Resources')
    const source = path.join(root, 'asar-source')
    fs.mkdirSync(path.join(resources), { recursive: true })
    fs.mkdirSync(path.join(source, 'src'), { recursive: true })
    fs.mkdirSync(path.join(source, 'dist', 'renderer'), { recursive: true })
    fs.mkdirSync(path.join(source, 'dist', 'agent-worker'), { recursive: true })
    fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
    fs.writeFileSync(path.join(source, 'package.json'), '{}')
    fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
    fs.writeFileSync(path.join(source, 'dist', 'renderer', 'index.html'), '')
    fs.writeFileSync(path.join(source, 'dist', 'agent-worker', 'index.cjs'), '')
    await asar.createPackage(source, path.join(resources, 'app.asar'))

    assert.throws(
      () => assertPackagedAsarArtifacts(root),
      /\[after-pack\] packaged Agent Worker runtime resource missing: .*agent-worker[/\\]index\.cjs/
    )
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('packaged ASAR artifact gate runs runtime resource self-test', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'agent-build-gates-asar-'))

  try {
    const resources = path.join(root, 'dist', 'mac-arm64', '抓虾.app', 'Contents', 'Resources')
    const source = path.join(root, 'asar-source')
    fs.mkdirSync(path.join(resources), { recursive: true })
    fs.mkdirSync(path.join(source, 'src'), { recursive: true })
    fs.mkdirSync(path.join(source, 'dist', 'renderer'), { recursive: true })
    fs.mkdirSync(path.join(source, 'dist', 'agent-worker'), { recursive: true })
    fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
    fs.writeFileSync(path.join(source, 'package.json'), '{}')
    fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
    fs.writeFileSync(path.join(source, 'dist', 'renderer', 'index.html'), '')
    fs.writeFileSync(path.join(source, 'dist', 'agent-worker', 'index.cjs'), '')
    await asar.createPackage(source, path.join(resources, 'app.asar'))

    const workerEntry = path.join(resources, 'agent-worker', 'index.cjs')
    fs.mkdirSync(path.dirname(workerEntry), { recursive: true })
    fs.writeFileSync(
      workerEntry,
      [
        '#!/usr/bin/env node',
        'if (!process.argv.includes("--self-test")) process.exit(2)',
        'console.log("agent worker fixture self-test ok")',
      ].join('\n')
    )

    assert.equal(assertPackagedAsarArtifacts(root), true)
  } finally {
    fs.rmSync(root, { recursive: true, force: true })
  }
})

test('forbidden tool scan requires denylist coverage without importing pi-coding-agent', () => withFixture(root => {
  assert.doesNotThrow(() => assertForbiddenToolSurface(root))
  fs.writeFileSync(path.join(root, 'agent-worker', 'src', 'runtimeAdapter.mjs'), 'import "@earendil-works/pi-coding-agent"\n')
  assert.throws(() => assertForbiddenToolSurface(root), /forbidden coding-agent package reference/)
}))

test('build budgets enforce worker bundle size and browser workspace limits', () => withFixture(root => {
  assert.equal(BUDGETS.agentWorkerBundleBytes, 3 * 1024 * 1024)
  assert.doesNotThrow(() => assertBudgets(root))

  fs.writeFileSync(path.join(root, 'dist', 'agent-worker', 'index.cjs'), Buffer.alloc(BUDGETS.agentWorkerBundleBytes + 1))
  assert.throws(() => assertBudgets(root), /agent worker bundle exceeds budget/)
}))

test('parallel run budget follows Gateway RunConcurrency instead of the task-strip display limit', () => withFixture(root => {
  fs.writeFileSync(
    path.join(root, 'src', 'renderer', 'components', 'AgentTaskStrip.vue'),
    'const AGENT_SESSION_STRIP_LIMIT = 24\nconst visibleSessions = computed(() => props.sessions.slice(0, AGENT_SESSION_STRIP_LIMIT))',
  )
  assert.doesNotThrow(() => assertBudgets(root))

  fs.writeFileSync(path.join(root, 'core', 'api_server.py'), 'run_concurrency = RunConcurrency(global_limit=3)\n')
  assert.throws(() => assertBudgets(root), /maxParallelRuns|RunConcurrency/)
}))

test('default app test command discovers Renderer component and Worker source tests', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'))
  const command = String(pkg.scripts?.test || '')

  assert.match(command, /src\/renderer\/components\/\*\.test\.js/)
  assert.match(command, /agent-worker\/src\/\*\.test\.mjs/)
})

test('browser workspace budgets are executable behavior checks, not source regex', () => withFixture(root => {
  fs.writeFileSync(
    path.join(root, 'src', 'browserMediaManager.js'),
    'if (this.active) await this.stopSubscription(this.active, { allowAnySender: true })\nmodule.exports = {}',
  )
  fs.writeFileSync(
    path.join(root, 'src', 'screencastPump.js'),
    'this.maxQueuedFrames = Math.max(this.maxQueuedFrames, this.latestFrame ? 1 : 0)\nmodule.exports = {}',
  )

  assert.throws(() => assertBudgets(root), /executable browser workspace budget/)
}))
