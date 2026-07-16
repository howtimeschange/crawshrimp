#!/usr/bin/env node
'use strict'

const fs = require('node:fs')
const path = require('node:path')
const { spawnSync } = require('node:child_process')
const { requireAgentWorkerResource, requirePackagedAppAsar } = require('./after-pack')

const PI_VERSION = '0.80.6'
const REQUIRED_NOTICE_TERMS = [
  '@earendil-works/pi-agent-core',
  '@earendil-works/pi-ai',
  'Electron',
  'Vue',
]
const FORBIDDEN_RENDERER_TERMS = [
  'webSocketDebuggerUrl',
  'agent-master.key',
  'encrypted_blob',
]
const FORBIDDEN_CODING_AGENT_RE = /@earendil-works\/pi-coding-agent|from\s+['"]pi-coding-agent['"]|require\(['"]pi-coding-agent['"]\)/i
const REQUIRED_FORBIDDEN_TOOL_TERMS = [
  'bash',
  'read_file',
  'write_file',
  'edit_file',
  'pi-coding-agent',
]

const BUDGETS = Object.freeze({
  agentWorkerBundleBytes: 3 * 1024 * 1024,
  maxActiveScreencasts: 1,
  maxQueuedFramesPerPump: 1,
  maxParallelRuns: 2,
})

function readText(filePath) {
  return fs.readFileSync(filePath, 'utf8')
}

function walkFiles(root, predicate = () => true) {
  if (!fs.existsSync(root)) return []
  const files = []
  for (const entry of fs.readdirSync(root, { withFileTypes: true })) {
    const fullPath = path.join(root, entry.name)
    if (entry.isDirectory()) files.push(...walkFiles(fullPath, predicate))
    else if (entry.isFile() && predicate(fullPath)) files.push(fullPath)
  }
  return files
}

function assertPiDependencies(appRoot = process.cwd()) {
  const pkg = JSON.parse(readText(path.join(appRoot, 'package.json')))
  const dependencies = pkg.dependencies || {}
  const failures = []
  if (dependencies['@earendil-works/pi-agent-core'] !== PI_VERSION) {
    failures.push(`@earendil-works/pi-agent-core must be ${PI_VERSION}`)
  }
  if (dependencies['@earendil-works/pi-ai'] !== PI_VERSION) {
    failures.push(`@earendil-works/pi-ai must be ${PI_VERSION}`)
  }
  if (dependencies['@earendil-works/pi-coding-agent'] !== undefined) {
    failures.push('@earendil-works/pi-coding-agent must not be a production dependency')
  }
  if (failures.length) throw new Error(`Pi dependency gate failed: ${failures.join('; ')}`)
  return true
}

function scanRendererBundle(appRoot = process.cwd(), forbidden) {
  const rendererRoot = path.join(appRoot, 'dist', 'renderer')
  assertRendererBundlePresent(appRoot)
  return walkFiles(rendererRoot, isTextLikeBundleFile).some(file => readText(file).includes(forbidden))
}

function scanSecrets(appRoot = process.cwd()) {
  assertRendererBundlePresent(appRoot)
  const leaked = FORBIDDEN_RENDERER_TERMS.filter(term => scanRendererBundle(appRoot, term))
  if (leaked.length) {
    throw new Error(`renderer bundle leaks forbidden private material: ${leaked.join(', ')}`)
  }
  return true
}

function assertRendererBundlePresent(appRoot = process.cwd()) {
  const rendererRoot = path.join(appRoot, 'dist', 'renderer')
  const files = walkFiles(rendererRoot, isTextLikeBundleFile)
  if (!files.length) {
    throw new Error(`renderer bundle missing or empty: ${rendererRoot}`)
  }
  return true
}

function isTextLikeBundleFile(file) {
  return /\.(?:js|css|html|json|map|txt)$/i.test(file)
}

function assertLicenseNotices(appRoot = process.cwd()) {
  const noticesPath = path.join(appRoot, 'THIRD_PARTY_NOTICES.txt')
  if (!fs.existsSync(noticesPath)) throw new Error('missing THIRD_PARTY_NOTICES.txt')
  const notices = readText(noticesPath)
  const missing = REQUIRED_NOTICE_TERMS.filter(term => !notices.includes(term))
  if (missing.length) throw new Error(`missing third-party notices: ${missing.join(', ')}`)
  return true
}

function assertAsarConfig(appRoot = process.cwd()) {
  const buildYml = readText(path.join(appRoot, 'build.yml'))
  if (!/^asar:\s*true\s*$/m.test(buildYml)) {
    throw new Error('asar must be explicitly enabled for desktop packaging')
  }
  if (/asarUnpack:\s*\n\s*-\s*["']?\*\*\/\*["']?\s*$/m.test(buildYml)) {
    throw new Error('asarUnpack must not unpack the entire app')
  }
  if (!/extraResources:[\s\S]*to:\s*python-scripts/m.test(buildYml)) {
    throw new Error('python scripts must remain extraResources outside app.asar')
  }
  const agentWorkerResource = findAgentWorkerExtraResource(buildYml)
  if (!agentWorkerResource) {
    throw new Error('agent worker must be packaged as Resources/agent-worker for packaged Main spawn')
  }
  if (agentWorkerResource.from !== 'dist/agent-worker') {
    throw new Error('agent worker extraResource must use from: dist/agent-worker')
  }
  if (agentWorkerResource.to !== 'agent-worker') {
    throw new Error('agent worker extraResource must use to: agent-worker')
  }
  if (!agentWorkerResource.filter.includes('index.cjs')) {
    throw new Error('agent worker extraResource filter must include index.cjs')
  }
  return true
}

function findAgentWorkerExtraResource(buildYml) {
  const body = getTopLevelYamlBlock(buildYml, 'extraResources')
  if (!body) return null
  const itemMatches = body.matchAll(/^\s*-\s+from:\s*(?<from>.+?)\s*\n(?<rest>(?:^\s{4,}.+\n?)*)/gm)
  for (const match of itemMatches) {
    const rest = match.groups.rest || ''
    const toMatch = /^\s{4}to:\s*(?<to>.+?)\s*$/m.exec(rest)
    const filterMatch = /^\s{4}filter:\s*\n(?<items>(?:^\s{6}-\s*.+\n?)*)/m.exec(rest)
    const resource = {
      from: cleanYamlScalar(match.groups.from),
      to: cleanYamlScalar(toMatch && toMatch.groups.to),
      filter: [],
    }
    if (filterMatch) {
      resource.filter = Array.from(filterMatch.groups.items.matchAll(/^\s{6}-\s*(?<item>.+?)\s*$/gm), item => cleanYamlScalar(item.groups.item))
    }
    if (resource.to === 'agent-worker' || resource.from.startsWith('dist/agent-worker')) {
      return resource
    }
  }
  return null
}

function getTopLevelYamlBlock(buildYml, key) {
  const lines = String(buildYml).split(/\r?\n/)
  const start = lines.findIndex(line => line === `${key}:`)
  if (start === -1) return ''
  const body = []
  for (let index = start + 1; index < lines.length; index += 1) {
    const line = lines[index]
    if (/^[A-Za-z][\w-]*:\s*$/.test(line)) break
    body.push(line)
  }
  return `${body.join('\n')}\n`
}

function cleanYamlScalar(value = '') {
  return String(value).trim().replace(/^['"]|['"]$/g, '')
}

function findPackagedResourceDirs(appRoot = process.cwd()) {
  const distRoot = path.join(appRoot, 'dist')
  if (!fs.existsSync(distRoot)) return []
  const resources = []
  for (const entry of fs.readdirSync(distRoot, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue
    const packageRoot = path.join(distRoot, entry.name)
    const windowsResources = path.join(packageRoot, 'resources')
    if (fs.existsSync(path.join(windowsResources, 'app.asar'))) {
      resources.push(windowsResources)
    }
    for (const child of fs.readdirSync(packageRoot, { withFileTypes: true })) {
      if (!child.isDirectory() || !child.name.endsWith('.app')) continue
      const macResources = path.join(packageRoot, child.name, 'Contents', 'Resources')
      if (fs.existsSync(path.join(macResources, 'app.asar'))) {
        resources.push(macResources)
      }
    }
  }
  return resources
}

function assertPackagedAsarArtifacts(appRoot = process.cwd()) {
  for (const resourcesPath of findPackagedResourceDirs(appRoot)) {
    requirePackagedAppAsar(resourcesPath)
    requireAgentWorkerResource(resourcesPath, { selfTest: true })
  }
  return true
}

function assertForbiddenToolSurface(appRoot = process.cwd()) {
  const files = [
    path.join(appRoot, 'agent-worker', 'src', 'runtimeAdapter.mjs'),
    path.join(appRoot, 'dist', 'agent-worker', 'index.cjs'),
  ].filter(file => fs.existsSync(file))
  const combined = files.map(file => readText(file)).join('\n')
  if (FORBIDDEN_CODING_AGENT_RE.test(combined)) {
    throw new Error('forbidden coding-agent package reference in agent worker surface')
  }
  const missingTerms = REQUIRED_FORBIDDEN_TOOL_TERMS.filter(term => !combined.includes(term))
  if (missingTerms.length) {
    throw new Error(`agent worker denylist is missing forbidden tool coverage: ${missingTerms.join(', ')}`)
  }
  return true
}

function assertBudgets(appRoot = process.cwd()) {
  const workerBundle = path.join(appRoot, 'dist', 'agent-worker', 'index.cjs')
  if (!fs.existsSync(workerBundle)) throw new Error(`agent worker bundle missing: ${workerBundle}`)
  const workerBytes = fs.statSync(workerBundle).size
  if (workerBytes > BUDGETS.agentWorkerBundleBytes) {
    throw new Error(`agent worker bundle exceeds budget: ${workerBytes} > ${BUDGETS.agentWorkerBundleBytes}`)
  }

  assertBrowserWorkspaceRuntimeBudgets(appRoot)
  assertGatewayRunConcurrencyBudget(appRoot)
  return true
}

function assertGatewayRunConcurrencyBudget(appRoot = process.cwd()) {
  const candidates = [
    path.join(appRoot, 'core', 'api_server.py'),
    path.join(appRoot, '..', 'core', 'api_server.py'),
  ]
  const sourcePath = candidates.find(candidate => fs.existsSync(candidate))
  if (!sourcePath) throw new Error('Gateway RunConcurrency source is missing')
  const source = readText(sourcePath)
  const match = /^\s*run_concurrency\s*=\s*RunConcurrency\s*\(\s*global_limit\s*=\s*(\d+)\s*\)\s*$/m.exec(source)
  if (!match || Number(match[1]) !== BUDGETS.maxParallelRuns) {
    throw new Error(`Gateway RunConcurrency maxParallelRuns budget drifted from ${BUDGETS.maxParallelRuns}`)
  }
  return true
}

function assertBrowserWorkspaceRuntimeBudgets(appRoot = process.cwd()) {
  const script = `
    const assert = require('node:assert/strict')
    const { BrowserMediaManager } = require(${JSON.stringify(path.join(appRoot, 'src', 'browserMediaManager.js'))})
    const { ScreencastPump } = require(${JSON.stringify(path.join(appRoot, 'src', 'screencastPump.js'))})
    ;(async () => {
      const stops = []
      class FakePump {
        async start() {}
        async stop() { stops.push('stop') }
      }
      const makePort = () => ({ postMessage() {}, close() {} })
      const manager = new BrowserMediaManager({
        fetchMediaBootstrap: async bindingId => ({ webSocketDebuggerUrl: 'ws://example.test/' + bindingId }),
        createPump: () => new FakePump(),
      })
      await manager.startWatch('binding-a', makePort(), { id: 'sender' })
      await manager.startWatch('binding-b', makePort(), { id: 'sender' })
      assert.equal(stops.length, ${BUDGETS.maxActiveScreencasts}, 'new watch must stop the previous active screencast')

      let releaseFrame
      const firstDelivered = new Promise(resolve => { releaseFrame = resolve })
      const pump = new ScreencastPump({
        bindingId: 'binding-a',
        onFrameReady: () => firstDelivered,
      })
      pump.acceptingFrames = true
      pump.onFrame({ data: Buffer.from('one').toString('base64') })
      pump.onFrame({ data: Buffer.from('two').toString('base64') })
      assert.equal(pump.maxQueuedFrames, ${BUDGETS.maxQueuedFramesPerPump}, 'slow consumers must keep only one queued frame')
      releaseFrame()
      await new Promise(resolve => setImmediate(resolve))
      await pump.stop()
    })().catch(error => {
      console.error(error && error.stack ? error.stack : error)
      process.exit(1)
    })
  `
  const result = spawnSync(process.execPath, ['-e', script], {
    cwd: appRoot,
    encoding: 'utf8',
    timeout: 30_000,
  })
  if (result.status !== 0) {
    throw new Error(`executable browser workspace budget check failed: ${(result.stderr || result.stdout || '').trim()}`)
  }
  return true
}

function assertCjsSelfTest(appRoot = process.cwd()) {
  const workerBundle = path.join(appRoot, 'dist', 'agent-worker', 'index.cjs')
  if (!fs.existsSync(workerBundle)) throw new Error(`agent worker bundle missing: ${workerBundle}`)
  const result = spawnSync(process.execPath, [workerBundle, '--self-test'], {
    cwd: appRoot,
    encoding: 'utf8',
    timeout: 30_000,
  })
  if (result.status !== 0) {
    throw new Error(`agent worker CJS self-test failed: ${(result.stderr || result.stdout || '').trim()}`)
  }
  return true
}

function runAll(appRoot = process.cwd(), options = {}) {
  const checks = [
    ['pi-dependencies', () => assertPiDependencies(appRoot)],
    ['license-notices', () => assertLicenseNotices(appRoot)],
    ['secret-scan', () => scanSecrets(appRoot)],
    ['forbidden-tool-scan', () => assertForbiddenToolSurface(appRoot)],
    ['asar-config', () => assertAsarConfig(appRoot)],
    ['packaged-asar-artifacts', () => assertPackagedAsarArtifacts(appRoot)],
    ['size-budgets', () => assertBudgets(appRoot)],
  ]
  if (options.selfTest !== false) checks.push(['cjs-self-test', () => assertCjsSelfTest(appRoot)])
  const passed = []
  for (const [name, check] of checks) {
    check()
    passed.push(name)
  }
  return passed
}

if (require.main === module) {
  try {
    const appRoot = path.resolve(__dirname, '..')
    const skipSelfTest = process.argv.includes('--skip-self-test')
    const passed = runAll(appRoot, { selfTest: !skipSelfTest })
    for (const name of passed) console.log(`[agent-build-gates] PASS ${name}`)
  } catch (error) {
    console.error(`[agent-build-gates] FAIL ${error.message}`)
    process.exit(1)
  }
}

module.exports = {
  BUDGETS,
  assertAsarConfig,
  assertBudgets,
  assertGatewayRunConcurrencyBudget,
  assertCjsSelfTest,
  assertForbiddenToolSurface,
  assertLicenseNotices,
  assertPackagedAsarArtifacts,
  assertPiDependencies,
  assertRendererBundlePresent,
  findPackagedResourceDirs,
  runAll,
  scanRendererBundle,
  scanSecrets,
}
