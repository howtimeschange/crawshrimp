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
} = require('./after-pack')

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
    fs.mkdirSync(path.join(source, 'dist', 'renderer'), { recursive: true })
    fs.writeFileSync(path.join(source, 'src', 'main.js'), '')
    fs.writeFileSync(path.join(source, 'package.json'), '{}')
    fs.writeFileSync(path.join(source, 'THIRD_PARTY_NOTICES.txt'), '')
    fs.writeFileSync(path.join(source, 'dist', 'renderer', 'index.html'), '')
    await createAsarPackage(source, path.join(tmp, 'app.asar'))

    assert.throws(
      () => requirePackagedAppAsar(tmp),
      /dist\/agent-worker\/index\.cjs/
    )
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('requirePackagedAppAsar rejects ASAR-only agent worker missing runtime resource entry', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-resources-'))

  try {
    await createResourcesWithAgentWorkerAsar(tmp)

    assert.throws(
      () => requirePackagedAppAsar(tmp),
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
