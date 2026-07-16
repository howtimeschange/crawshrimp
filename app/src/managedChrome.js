'use strict'

const fs = require('fs')
const path = require('path')
const crypto = require('crypto')

function normalizePathForIdentity(rawPath = '') {
  const resolved = path.resolve(String(rawPath || ''))
  try {
    return fs.realpathSync.native(resolved).replace(/\\/g, '/').toLowerCase()
  } catch {
    return resolved.replace(/\\/g, '/').toLowerCase()
  }
}

function sameRuntimePath(left = '', right = '') {
  if (!left || !right) return false
  return normalizePathForIdentity(left) === normalizePathForIdentity(right)
}

function parseCommandLineArgs(commandLine = '') {
  const args = []
  let current = ''
  let quote = ''
  for (const char of String(commandLine || '')) {
    if (quote) {
      if (char === quote) quote = ''
      else current += char
      continue
    }
    if (char === '"' || char === "'") {
      quote = char
    } else if (/\s/.test(char)) {
      if (current) args.push(current)
      current = ''
    } else {
      current += char
    }
  }
  if (quote) return []
  if (current) args.push(current)
  return args
}

function readSingleFlagValue(args, flag) {
  const values = []
  const prefix = `${flag}=`
  for (let index = 0; index < args.length; index += 1) {
    const arg = String(args[index] || '')
    if (arg === flag) {
      const value = String(args[index + 1] || '')
      if (!value || value.startsWith('--')) return ''
      values.push(value)
      index += 1
    } else if (arg.startsWith(prefix)) {
      values.push(arg.slice(prefix.length))
    }
  }
  return values.length === 1 ? values[0] : ''
}

function commandLineMatchesManagedChrome(commandLine = '', profileDir = '', cdpPort = 9222) {
  if (!commandLine || !profileDir) return false
  const args = parseCommandLineArgs(commandLine)
  const portValue = readSingleFlagValue(args, '--remote-debugging-port')
  const profileValue = readSingleFlagValue(args, '--user-data-dir')
  const expectedPort = Number(cdpPort || 0)
  if (!/^\d+$/.test(portValue) || Number(portValue) !== expectedPort) return false
  return sameRuntimePath(profileValue, profileDir)
}

function readManagedChromeState(stateFile) {
  try {
    return JSON.parse(fs.readFileSync(stateFile, 'utf8') || '{}')
  } catch {
    return null
  }
}

function buildManagedRuntimeIdentity(options = {}) {
  const pid = Number(options.pid || 0)
  const profileDir = String(options.profileDir || '')
  const cdpPort = Number(options.cdpPort || 0)
  const cdpBaseUrl = String(options.cdpBaseUrl || '')
  const browserWsUrl = String(options.browserWsUrl || '')
  let parsed
  try {
    parsed = new URL(cdpBaseUrl)
  } catch {
    throw new Error('managed Chrome CDP URL must be http://127.0.0.1:9222')
  }
  if (!Number.isInteger(pid) || pid <= 0) {
    throw new Error('managed Chrome PID is required')
  }
  if (!profileDir) {
    throw new Error('managed Chrome profile path is required')
  }
  if (cdpPort !== 9222 || parsed.port !== '9222') {
    throw new Error('managed Chrome CDP port must be 9222')
  }
  if (parsed.protocol !== 'http:' || parsed.hostname !== '127.0.0.1') {
    throw new Error('managed Chrome CDP URL must use 127.0.0.1')
  }
  const normalizedProfile = normalizePathForIdentity(profileDir)
  const generationHash = crypto
    .createHash('sha256')
    .update(`${pid}|${normalizedProfile}|${cdpPort}|${cdpBaseUrl}|${browserWsUrl}`)
    .digest('hex')
    .slice(0, 16)
  return {
    runtime_id: 'managed-chrome-9222',
    profile_id: 'default',
    runtime_generation: `pid-${pid}-${generationHash}`,
    pid,
    profile_path: profileDir,
    port: cdpPort,
    cdp_base_url: cdpBaseUrl,
    browser_ws_url: browserWsUrl,
    managed: true,
  }
}

async function stopManagedChrome(options = {}) {
  const stateFile = options.stateFile
  const expectedProfileDir = options.expectedProfileDir
  const expectedCdpPort = Number(options.expectedCdpPort || 0)
  const isPidAlive = options.isPidAlive || (() => false)
  const isManagedPid = options.isManagedPid || (() => true)
  const killPid = options.killPid || (() => false)
  const waitForPidExit = options.waitForPidExit || (async () => true)
  const log = options.log || (() => {})

  if (!stateFile || !expectedProfileDir || !expectedCdpPort) {
    return { stopped: false, reason: 'missing-options' }
  }

  const state = readManagedChromeState(stateFile)
  if (!state) return { stopped: false, reason: 'missing-state' }

  const pid = Number(state.pid || 0)
  if (!pid || !Number.isInteger(pid) || pid <= 0) {
    return { stopped: false, reason: 'invalid-pid' }
  }
  if (Number(state.cdpPort || 0) !== expectedCdpPort) {
    return { stopped: false, reason: 'port-mismatch' }
  }
  if (!sameRuntimePath(String(state.profileDir || ''), expectedProfileDir)) {
    return { stopped: false, reason: 'profile-mismatch' }
  }
  if (!isPidAlive(pid)) {
    try { fs.unlinkSync(stateFile) } catch (_) {}
    return { stopped: false, reason: 'already-exited' }
  }
  if (!isManagedPid(pid, state)) {
    return { stopped: false, reason: 'pid-identity-mismatch' }
  }

  log(`[chrome] stopping managed Chrome pid=${pid}`)
  const signaled = killPid(pid)
  if (!signaled) return { stopped: false, reason: 'kill-failed' }
  const exited = await waitForPidExit(pid)
  if (!exited) return { stopped: false, reason: 'exit-timeout' }
  try { fs.unlinkSync(stateFile) } catch (_) {}
  return { stopped: true, pid }
}

module.exports = {
  buildManagedRuntimeIdentity,
  commandLineMatchesManagedChrome,
  readManagedChromeState,
  sameRuntimePath,
  stopManagedChrome,
}
