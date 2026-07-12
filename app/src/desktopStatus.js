'use strict'

function buildPublicDesktopStatus(input = {}) {
  return {
    api: Boolean(input.backendAvailability?.compatible),
    apiReachable: Boolean(input.backendAvailability?.reachable),
    apiState: input.backendState,
    apiDiagnostic: input.backendDiagnostic,
    chrome: Boolean(input.chromeAvailable),
    chromeDiagnostic: { ...(input.chromeDiagnostic || {}) },
    apiPort: input.apiPort,
    apiBase: `http://127.0.0.1:${input.apiPort}`,
    apiToken: input.apiToken,
    cdpPort: input.cdpPort,
    pythonBin: input.pythonBin,
    dataDir: input.dataDir,
    dataDirRecovery: { ...(input.dataDirRecovery || {}) },
    dev: Boolean(input.dev),
  }
}

module.exports = { buildPublicDesktopStatus }
