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
  return {
    api: Boolean(input.backendAvailability?.compatible),
    apiReachable: Boolean(input.backendAvailability?.reachable),
    apiState,
    apiDiagnostic: buildPublicDiagnostic(apiDiagnostic),
    chrome: Boolean(input.chromeAvailable),
    chromeDiagnostic: buildPublicDiagnostic(input.chromeDiagnostic || {}),
    apiPort: input.apiPort,
    apiBase,
    apiToken: input.apiToken,
    dataDirRecovery: buildPublicRecovery(input.dataDirRecovery || {}),
    dev: Boolean(input.dev),
  }
}

module.exports = { buildPublicDesktopStatus }
