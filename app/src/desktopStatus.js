'use strict'

function compactObject(value = {}, allowedKeys = []) {
  const output = {}
  for (const key of allowedKeys) {
    if (value[key] !== undefined && value[key] !== null) output[key] = value[key]
  }
  return output
}

function redactPrivateText(value) {
  if (typeof value !== 'string') return value
  return value
    .replace(/wss?:\/\/[^\s"'<>]+/gi, '[redacted-url]')
    .replace(/\b(?:token|api[_-]?token|crawshrimp[_-]?token)=?[^\s"'<>]*/gi, '[redacted-token]')
    .replace(/\btarget-[A-Za-z0-9_-]+/g, '[redacted-target]')
    .replace(/[A-Za-z]:\\[^\s"'<>]+/g, '[redacted-path]')
    .replace(/\/(?:Users|private|tmp|var|opt|home)\/[^\s"'<>]+/g, '[redacted-path]')
}

function buildPublicDiagnostic(value = {}) {
  const output = compactObject(value, ['ok', 'state', 'kind', 'message', 'lastError', 'launchAttempt'])
  for (const key of ['state', 'kind', 'message', 'lastError']) {
    if (output[key] !== undefined) output[key] = redactPrivateText(output[key])
  }
  return output
}

function buildPublicRecovery(value = {}) {
  return {
    recovered: Boolean(value.recovered),
    hasErrors: Array.isArray(value.errors) ? value.errors.length > 0 : Boolean(value.hasErrors),
  }
}

function buildPublicDesktopStatus(input = {}) {
  const apiState = input.backendState ?? input.apiState
  const apiDiagnostic = input.backendDiagnostic || input.apiDiagnostic || {}
  const apiBase = input.apiBase || `http://127.0.0.1:${input.apiPort}`
  const browserAvailable = input.browserAvailable !== undefined
    ? Boolean(input.browserAvailable)
    : Boolean(input.chromeAvailable)
  const browserSurface = String(input.browserSurface || 'embedded') === 'legacy_screencast'
    ? 'legacy_screencast'
    : 'embedded'
  const browserDiagnostic = input.browserDiagnostic || input.chromeDiagnostic || {}
  return {
    api: Boolean(input.backendAvailability?.compatible),
    apiReachable: Boolean(input.backendAvailability?.reachable),
    apiState,
    apiDiagnostic: buildPublicDiagnostic(apiDiagnostic),
    browser: browserAvailable,
    browserSurface,
    browserDiagnostic: buildPublicDiagnostic(browserDiagnostic),
    // Keep the public aliases while existing settings/status UI migrates its copy.
    chrome: browserAvailable,
    chromeDiagnostic: buildPublicDiagnostic(browserDiagnostic),
    apiPort: input.apiPort,
    apiBase,
    dataDirRecovery: buildPublicRecovery(input.dataDirRecovery || {}),
    dev: Boolean(input.dev),
  }
}

function publicLaunchMessage(result = {}) {
  if (result?.ok) return 'Chrome 已启动并已连接。'
  if (result?.code === 'CDP_START_TIMEOUT') return 'Chrome 已启动但 CDP 未就绪，请检查专用浏览器窗口是否正常打开。'
  if (result?.code === 'CDP_READY_NOT_REGISTERED') return 'Chrome 已启动，但浏览器运行时注册失败。'
  return 'Chrome 启动失败，请检查专用浏览器配置。'
}

function buildPublicLaunchChromeResult(result = {}) {
  const publicResult = {
    ok: Boolean(result?.ok),
    code: result?.code ? String(result.code) : '',
    msg: publicLaunchMessage(result),
  }
  const diagnostic = result?.diagnostic || null
  if (diagnostic && typeof diagnostic === 'object') {
    publicResult.diagnostic = buildPublicDiagnostic(diagnostic)
  }
  return publicResult
}

module.exports = { buildPublicDesktopStatus, buildPublicLaunchChromeResult }
