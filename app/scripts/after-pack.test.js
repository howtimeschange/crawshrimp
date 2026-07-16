const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const asar = require('@electron/asar')

const {
  requireAgentWorkerResource,
  requirePackagedAppAsar,
  requirePythonBundle,
  requirePythonScriptsBundle,
  requireProductSkills,
  REQUIRED_VIDEO_INTEGRATION_FILES,
} = require('./after-pack')

const PRODUCT_SKILL_NAMES = [
  'crawshrimp-probe-skill',
  'web-automation-skill',
  'crawshrimp-adapter-skill',
]

function createProductSkillFixtures(resourcesPath) {
  const skillsRoot = path.join(resourcesPath, 'python-scripts', 'skills')
  for (const name of PRODUCT_SKILL_NAMES) {
    fs.mkdirSync(path.join(skillsRoot, name), { recursive: true })
    fs.writeFileSync(path.join(skillsRoot, name, 'SKILL.md'), `# ${name}\n`)
  }
  return skillsRoot
}

function createVideoIntegrationFixtures(resourcesPath) {
  const integrationsRoot = path.join(resourcesPath, 'python-scripts', 'integrations')
  for (const relativePath of REQUIRED_VIDEO_INTEGRATION_FILES) {
    const target = path.join(integrationsRoot, relativePath)
    fs.mkdirSync(path.dirname(target), { recursive: true })
    fs.writeFileSync(target, '')
  }
  return integrationsRoot
}

async function createAsarPackage(sourceDir, asarPath) {
  await asar.createPackage(sourceDir, asarPath)
}

async function createResourcesWithAgentWorkerAsar(resourcesPath) {
  const source = path.join(resourcesPath, 'source')
  fs.mkdirSync(path.join(source, 'src'), { recursive: true })
  fs.mkdirSync(path.join(source, 'dist', 'renderer'), { recursive: true })
  fs.mkdirSync(path.join(source, 'dist', 'agent-worker'), { recursive: true })
  fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
  fs.writeFileSync(path.join(source, 'package.json'), '{}')
  fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
  fs.writeFileSync(path.join(source, 'dist', 'renderer', 'index.html'), '')
  fs.writeFileSync(path.join(source, 'dist', 'agent-worker', 'index.cjs'), '')
  await createAsarPackage(source, path.join(resourcesPath, 'app.asar'))
}

test('requirePythonBundle rejects missing bundled Python source', () => {
  const missing = path.join(__dirname, '..', '.missing-python-dist', 'win-x64')

  assert.throws(
    () => requirePythonBundle(missing),
    /bundled Python not found/
  )
})

test('requirePythonBundle rejects Windows bundle without python.exe', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-python-'))

  try {
    assert.throws(
      () => requirePythonBundle(tmp, 'win-x64'),
      /python\.exe/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePythonBundle rejects bundle missing required backend dependencies', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-python-'))

  try {
    fs.writeFileSync(path.join(tmp, 'python.exe'), '')
    fs.mkdirSync(path.join(tmp, 'Lib', 'site-packages'), { recursive: true })

    assert.throws(
      () => requirePythonBundle(tmp, 'win-x64'),
      /missing bundled Python dependencies/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePythonBundle rejects a legacy-complete bundle missing cryptography', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-python-crypto-'))

  try {
    const sitePackages = path.join(tmp, 'Lib', 'site-packages')
    fs.writeFileSync(path.join(tmp, 'python.exe'), '')
    for (const name of [
      'fastapi',
      'uvicorn',
      'websockets',
      'yaml',
      'apscheduler',
      'openpyxl',
      'xlrd',
      'pydantic',
      'aiofiles',
      'jsonschema',
      'tzdata',
      'PIL',
      'fitz',
    ]) {
      fs.mkdirSync(path.join(sitePackages, name), { recursive: true })
    }

    assert.throws(
      () => requirePythonBundle(tmp, 'win-x64'),
      /cryptography/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePythonScriptsBundle rejects resources without backend entrypoint', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    assert.throws(
      () => requirePythonScriptsBundle(tmp),
      /api_server\.py/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePythonScriptsBundle rejects resources without adapter manifests', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    fs.mkdirSync(path.join(tmp, 'python-scripts', 'core'), { recursive: true })
    fs.writeFileSync(path.join(tmp, 'python-scripts', 'core', 'api_server.py'), '')

    assert.throws(
      () => requirePythonScriptsBundle(tmp),
      /adapter manifest/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePythonScriptsBundle rejects adapter directories without manifest', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    fs.mkdirSync(path.join(tmp, 'python-scripts', 'core'), { recursive: true })
    fs.writeFileSync(path.join(tmp, 'python-scripts', 'core', 'api_server.py'), '')
    fs.mkdirSync(path.join(tmp, 'python-scripts', 'adapters', 'good-adapter'), { recursive: true })
    fs.writeFileSync(path.join(tmp, 'python-scripts', 'adapters', 'good-adapter', 'manifest.yaml'), '')
    fs.mkdirSync(path.join(tmp, 'python-scripts', 'adapters', 'broken-adapter'), { recursive: true })

    assert.throws(
      () => requirePythonScriptsBundle(tmp),
      /missing manifest\.yaml/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requireProductSkills fails closed when a packaged product skill is missing', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    const skillsRoot = createProductSkillFixtures(tmp)

    assert.doesNotThrow(() => requireProductSkills(tmp))
    fs.rmSync(path.join(skillsRoot, 'web-automation-skill', 'SKILL.md'))
    assert.throws(
      () => requireProductSkills(tmp),
      /product skill missing SKILL\.md: web-automation-skill/i,
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePackagedAppAsar rejects resources without app.asar', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    assert.throws(
      () => requirePackagedAppAsar(tmp),
      /app\.asar/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePackagedAppAsar rejects Python scripts packed inside app.asar', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    fs.writeFileSync(path.join(tmp, 'app.asar'), 'asar')
    fs.mkdirSync(path.join(tmp, 'app.asar.unpacked', 'python-scripts'), { recursive: true })
    assert.throws(
      () => requirePackagedAppAsar(tmp),
      /python-scripts must remain in Resources/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePackagedAppAsar rejects ASAR missing release-critical entries', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    const source = path.join(tmp, 'source')
    fs.mkdirSync(path.join(source, 'src'), { recursive: true })
    fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
    fs.writeFileSync(path.join(source, 'package.json'), '{}')
    fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
    await createAsarPackage(source, path.join(tmp, 'app.asar'))

    assert.throws(
      () => requirePackagedAppAsar(tmp),
      /dist\/renderer/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requireAgentWorkerResource rejects ASAR-only agent worker missing runtime resource entry', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    await createResourcesWithAgentWorkerAsar(tmp)

    assert.throws(
      () => requireAgentWorkerResource(tmp),
      /\[after-pack\] packaged Agent Worker runtime resource missing: .*agent-worker[/\\]index\.cjs/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requireAgentWorkerResource runs packaged runtime entry self-test', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    await createResourcesWithAgentWorkerAsar(tmp)
    const workerEntry = path.join(tmp, 'agent-worker', 'index.cjs')
    fs.mkdirSync(path.dirname(workerEntry), { recursive: true })
    fs.writeFileSync(
      workerEntry,
      [
        '#!/usr/bin/env node',
        'if (!process.argv.includes("--self-test")) process.exit(2)',
        'console.log("agent worker fixture self-test ok")',
      ].join('\n')
    )

    assert.equal(requireAgentWorkerResource(tmp, { selfTest: true }), workerEntry)
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePackagedAppAsar rejects Python scripts packed in real ASAR contents', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    const source = path.join(tmp, 'source')
    fs.mkdirSync(path.join(source, 'src'), { recursive: true })
    fs.mkdirSync(path.join(source, 'dist', 'renderer'), { recursive: true })
    fs.mkdirSync(path.join(source, 'dist', 'agent-worker'), { recursive: true })
    fs.mkdirSync(path.join(source, 'python-scripts', 'core'), { recursive: true })
    fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
    fs.writeFileSync(path.join(source, 'package.json'), '{}')
    fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
    fs.writeFileSync(path.join(source, 'dist', 'renderer', 'index.html'), '')
    fs.writeFileSync(path.join(source, 'dist', 'agent-worker', 'index.cjs'), '')
    fs.writeFileSync(path.join(source, 'python-scripts', 'core', 'api_server.py'), '')
    await createAsarPackage(source, path.join(tmp, 'app.asar'))

    assert.throws(
      () => requirePackagedAppAsar(tmp),
      /must not be packaged inside app\.asar/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePythonScriptsBundle rejects resources without shared video integrations', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    fs.mkdirSync(path.join(tmp, 'python-scripts', 'core'), { recursive: true })
    fs.writeFileSync(path.join(tmp, 'python-scripts', 'core', 'api_server.py'), '')
    fs.mkdirSync(path.join(tmp, 'python-scripts', 'adapters', 'good-adapter'), { recursive: true })
    fs.writeFileSync(path.join(tmp, 'python-scripts', 'adapters', 'good-adapter', 'manifest.yaml'), '')
    createProductSkillFixtures(tmp)

    assert.throws(
      () => requirePythonScriptsBundle(tmp),
      /shared video integration/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})
