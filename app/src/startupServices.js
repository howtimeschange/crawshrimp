'use strict'

function messageFromError(error) {
  return error?.message || String(error)
}

async function startDesktopServices({
  startBrowserRuntime,
  registerBrowserRuntime,
  startBackend,
  startChrome,
  log = () => {},
}) {
  if (typeof startBackend !== 'function') throw new TypeError('startBackend is required')
  const startBrowser = typeof startBrowserRuntime === 'function' ? startBrowserRuntime : startChrome
  if (typeof startBrowser !== 'function') throw new TypeError('startBrowserRuntime is required')

  let browser
  try {
    const result = await startBrowser()
    browser = { ok: result?.ok !== false, ...(result || {}) }
  } catch (error) {
    log(`[warn] Embedded browser startup failed: ${messageFromError(error)}`)
    browser = { ok: false, error }
  }

  let api
  try {
    await startBackend()
    api = { ok: true }
  } catch (error) {
    log(`[warn] API backend failed to start: ${messageFromError(error)}`)
    api = { ok: false, error }
  }

  if (browser.ok && api.ok && typeof registerBrowserRuntime === 'function') {
    try {
      const registration = await registerBrowserRuntime()
      browser = { ...browser, registered: registration?.ok !== false, registration }
    } catch (error) {
      log(`[warn] Embedded browser registration failed: ${messageFromError(error)}`)
      browser = { ...browser, ok: false, registered: false, error }
    }
  }

  return { api, browser, chrome: browser }
}

module.exports = { startDesktopServices }
