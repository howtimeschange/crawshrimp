const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const {
  buildManagedRuntimeIdentity,
  commandLineMatchesManagedChrome,
  stopManagedChrome,
} = require('./managedChrome')

test('stopManagedChrome kills only the recorded managed Chrome instance', async () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-chrome-'))
  const profileDir = path.join(tmpdir, 'profile')
  const stateFile = path.join(tmpdir, 'chrome-instance.json')
  fs.mkdirSync(profileDir)
  fs.writeFileSync(stateFile, JSON.stringify({
    pid: 4321,
    profileDir,
    cdpPort: 9222,
  }), 'utf8')
  const killed = []

  const result = await stopManagedChrome({
    stateFile,
    expectedProfileDir: profileDir,
    expectedCdpPort: 9222,
    isPidAlive: pid => pid === 4321,
    killPid: pid => {
      killed.push(pid)
      return true
    },
    waitForPidExit: async () => true,
  })

  assert.equal(result.stopped, true)
  assert.deepEqual(killed, [4321])
  assert.equal(fs.existsSync(stateFile), false)
})

test('stopManagedChrome refuses state from a different profile', async () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-chrome-'))
  const profileDir = path.join(tmpdir, 'profile')
  const otherProfileDir = path.join(tmpdir, 'other-profile')
  const stateFile = path.join(tmpdir, 'chrome-instance.json')
  fs.mkdirSync(profileDir)
  fs.mkdirSync(otherProfileDir)
  fs.writeFileSync(stateFile, JSON.stringify({
    pid: 4321,
    profileDir: otherProfileDir,
    cdpPort: 9222,
  }), 'utf8')
  const killed = []

  const result = await stopManagedChrome({
    stateFile,
    expectedProfileDir: profileDir,
    expectedCdpPort: 9222,
    isPidAlive: () => true,
    killPid: pid => {
      killed.push(pid)
      return true
    },
  })

  assert.equal(result.stopped, false)
  assert.equal(result.reason, 'profile-mismatch')
  assert.deepEqual(killed, [])
  assert.equal(fs.existsSync(stateFile), true)
})

test('stopManagedChrome refuses an alive pid that no longer matches the managed browser process', async () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-chrome-'))
  const profileDir = path.join(tmpdir, 'profile')
  const stateFile = path.join(tmpdir, 'chrome-instance.json')
  fs.mkdirSync(profileDir)
  fs.writeFileSync(stateFile, JSON.stringify({
    pid: 4321,
    profileDir,
    cdpPort: 9222,
  }), 'utf8')
  const killed = []

  const result = await stopManagedChrome({
    stateFile,
    expectedProfileDir: profileDir,
    expectedCdpPort: 9222,
    isPidAlive: () => true,
    isManagedPid: () => false,
    killPid: pid => {
      killed.push(pid)
      return true
    },
  })

  assert.equal(result.stopped, false)
  assert.equal(result.reason, 'pid-identity-mismatch')
  assert.deepEqual(killed, [])
  assert.equal(fs.existsSync(stateFile), true)
})

test('buildManagedRuntimeIdentity includes stable private process and profile material', () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-chrome-'))
  const profileDir = path.join(tmpdir, 'profile')
  fs.mkdirSync(profileDir)

  const identity = buildManagedRuntimeIdentity({
    pid: 4321,
    profileDir,
    cdpPort: 9222,
    cdpBaseUrl: 'http://127.0.0.1:9222',
    browserWsUrl: 'ws://127.0.0.1:9222/devtools/browser/browser-1',
  })

  assert.equal(identity.runtime_id, 'managed-chrome-9222')
  assert.equal(identity.pid, 4321)
  assert.equal(identity.profile_path, profileDir)
  assert.equal(identity.port, 9222)
  assert.equal(identity.cdp_base_url, 'http://127.0.0.1:9222')
  assert.equal(identity.browser_ws_url, 'ws://127.0.0.1:9222/devtools/browser/browser-1')
  assert.match(identity.runtime_generation, /^pid-4321-/)
  assert.equal(identity.managed, true)
})

test('buildManagedRuntimeIdentity fails closed for non-localhost CDP material', () => {
  assert.throws(() => buildManagedRuntimeIdentity({
    pid: 4321,
    profileDir: '/tmp/profile',
    cdpPort: 9222,
    cdpBaseUrl: 'http://localhost:9222',
  }), /127\.0\.0\.1/)

  assert.throws(() => buildManagedRuntimeIdentity({
    pid: 4321,
    profileDir: '/tmp/profile',
    cdpPort: 9333,
    cdpBaseUrl: 'http://127.0.0.1:9333',
  }), /9222/)
})

test('commandLineMatchesManagedChrome accepts only the expected 9222 profile', () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-chrome-'))
  const profileDir = path.join(tmpdir, 'crawshrimp-cdp-9222')
  const otherProfile = path.join(tmpdir, 'other-profile')
  fs.mkdirSync(profileDir)
  fs.mkdirSync(otherProfile)
  const commandLine = [
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '--remote-debugging-port=9222',
    `--user-data-dir=${fs.realpathSync.native(profileDir)}`,
    '--no-first-run',
  ].join(' ')

  assert.equal(commandLineMatchesManagedChrome(commandLine, profileDir, 9222), true)
  assert.equal(commandLineMatchesManagedChrome(commandLine, otherProfile, 9222), false)
  assert.equal(commandLineMatchesManagedChrome(commandLine.replace('9222', '9223'), profileDir, 9222), false)
})

test('commandLineMatchesManagedChrome parses exact equals and split argv flags', () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp chrome '))
  const profileDir = path.join(tmpdir, 'profile with spaces')
  fs.mkdirSync(profileDir)
  const quotedProfile = `"${fs.realpathSync.native(profileDir)}"`

  assert.equal(commandLineMatchesManagedChrome([
    '"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"',
    '--remote-debugging-port=9222',
    `--user-data-dir=${quotedProfile}`,
  ].join(' '), profileDir, 9222), true)

  assert.equal(commandLineMatchesManagedChrome([
    '"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"',
    '--remote-debugging-port',
    '9222',
    '--user-data-dir',
    quotedProfile,
  ].join(' '), profileDir, 9222), true)
})

test('commandLineMatchesManagedChrome rejects substring collisions and missing flags', () => {
  const tmpdir = fs.mkdtempSync(path.join(os.tmpdir(), 'crawshrimp-chrome-'))
  const profileDir = path.join(tmpdir, 'profile')
  fs.mkdirSync(profileDir)

  const command = (...args) => ['chrome', ...args].join(' ')
  assert.equal(commandLineMatchesManagedChrome(command(
    '--remote-debugging-port=92220',
    `--user-data-dir=${profileDir}`,
  ), profileDir, 9222), false)
  assert.equal(commandLineMatchesManagedChrome(command(
    '--remote-debugging-port=9222',
    `--user-data-dir=${profileDir}-other`,
  ), profileDir, 9222), false)
  assert.equal(commandLineMatchesManagedChrome(command(
    '--remote-debugging-port=9222',
    '--user-data-dir=/tmp/unrelated-profile',
    `--log-file=contains-${profileDir}`,
  ), profileDir, 9222), false)
  assert.equal(commandLineMatchesManagedChrome(command(`--user-data-dir=${profileDir}`), profileDir, 9222), false)
  assert.equal(commandLineMatchesManagedChrome(command('--remote-debugging-port=9222'), profileDir, 9222), false)
})

test('main token is backend-env only and not exposed through renderer surfaces', () => {
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8')
  const preload = fs.readFileSync(path.join(__dirname, 'preload.js'), 'utf8')
  const devBridge = fs.readFileSync(path.join(__dirname, 'renderer', 'utils', 'devCsBridge.js'), 'utf8')

  assert.match(main, /const MAIN_TOKEN_HEADER = 'X-Crawshrimp-Main-Token'/)
  assert.match(main, /const mainToken = getMainToken\(\)[\s\S]*CRAWSHRIMP_MAIN_TOKEN: mainToken/)
  assert.match(main, /function mainApiCall\(/)
  assert.match(main, /mainApiCall\('POST', '\/browser\/runtime\/ensure'/)
  assert.doesNotMatch(main, /mainToken:\s*getMainToken\(\)/)
  assert.doesNotMatch(preload, /Crawshrimp-Main-Token|MAIN_TOKEN|mainToken/)
  assert.doesNotMatch(devBridge, /Crawshrimp-Main-Token|MAIN_TOKEN|mainToken/)
})
