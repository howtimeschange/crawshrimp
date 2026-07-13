const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { spawnSync } = require('node:child_process')

const scriptPath = path.join(__dirname, 'run-electron-builder.js')

function writeExecutable(filePath, body) {
  fs.writeFileSync(filePath, body, { mode: 0o755 })
}

function runWithFakeBuilder(fakeBuilder, attempts = '2') {
  return spawnSync(process.execPath, [scriptPath, '--mac'], {
    cwd: path.join(__dirname, '..'),
    env: {
      ...process.env,
      ELECTRON_BUILDER_BIN: fakeBuilder,
      ELECTRON_BUILDER_ATTEMPTS: attempts,
      ELECTRON_BUILDER_RETRY_DELAY_MS: '1',
    },
    encoding: 'utf8',
  })
}

test('run-electron-builder retries transient GitHub download failures', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-builder-retry-'))

  try {
    const fakeBuilder = path.join(tmp, 'electron-builder')
    const stateFile = path.join(tmp, 'attempts')
    writeExecutable(
      fakeBuilder,
      `#!/usr/bin/env bash
count=0
if [ -f "${stateFile}" ]; then
  count="$(cat "${stateFile}")"
fi
count=$((count + 1))
echo "$count" > "${stateFile}"
if [ "$count" -eq 1 ]; then
  echo "cannot resolve https://github.com/electron/electron/releases/download/v29.4.6/electron-v29.4.6-darwin-arm64.zip: status code 504" >&2
  exit 1
fi
echo "builder success"
exit 0
`
    )

    const result = runWithFakeBuilder(fakeBuilder)

    assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`)
    assert.equal(fs.readFileSync(stateFile, 'utf8').trim(), '2')
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('run-electron-builder retries transient macOS signing timestamp failures', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-builder-signing-retry-'))

  try {
    const fakeBuilder = path.join(tmp, 'electron-builder')
    const stateFile = path.join(tmp, 'attempts')
    writeExecutable(
      fakeBuilder,
      `#!/usr/bin/env bash
count=0
if [ -f "${stateFile}" ]; then
  count="$(cat "${stateFile}")"
fi
count=$((count + 1))
echo "$count" > "${stateFile}"
if [ "$count" -eq 1 ]; then
  echo "/usr/bin/codesign --force --sign ABC --timestamp /tmp/抓虾.app/Contents/Resources/python/lib/python3.12/site-packages/tzdata/zoneinfo/Asia/Shanghai" >&2
  echo "The timestamp service is not available." >&2
  exit 1
fi
echo "builder success"
exit 0
`
    )

    const result = runWithFakeBuilder(fakeBuilder)

    assert.equal(result.status, 0, `${result.stdout}\n${result.stderr}`)
    assert.equal(fs.readFileSync(stateFile, 'utf8').trim(), '2')
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})

test('run-electron-builder does not retry non-transient macOS signing failures', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-builder-signing-failfast-'))

  try {
    const fakeBuilder = path.join(tmp, 'electron-builder')
    const stateFile = path.join(tmp, 'attempts')
    writeExecutable(
      fakeBuilder,
      `#!/usr/bin/env bash
count=0
if [ -f "${stateFile}" ]; then
  count="$(cat "${stateFile}")"
fi
count=$((count + 1))
echo "$count" > "${stateFile}"
echo "/usr/bin/codesign --force --sign ABC --timestamp /tmp/抓虾.app/Contents/MacOS/抓虾" >&2
echo "resource fork, Finder information, or similar detritus not allowed" >&2
exit 1
`
    )

    const result = runWithFakeBuilder(fakeBuilder, '3')

    assert.equal(result.status, 1)
    assert.equal(fs.readFileSync(stateFile, 'utf8').trim(), '1')
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true })
  }
})
