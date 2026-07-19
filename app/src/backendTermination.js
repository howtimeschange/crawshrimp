'use strict'

async function terminateStaleBackend(options = {}) {
  const pid = Number(options.pid || 0)
  const terminate = options.terminate
  const waitForExit = options.waitForExit
  const log = typeof options.log === 'function' ? options.log : () => {}
  const gracefulTimeoutMs = Math.max(0, Number(options.gracefulTimeoutMs || 3000))
  const forceTimeoutMs = Math.max(0, Number(options.forceTimeoutMs || 3000))

  if (!Number.isInteger(pid) || pid <= 0) return false
  if (typeof terminate !== 'function' || typeof waitForExit !== 'function') return false
  if (!terminate(pid, 'SIGTERM')) return false
  if (await waitForExit(pid, gracefulTimeoutMs)) return true

  log(`[api] stale crawshrimp backend pid=${pid} ignored SIGTERM; escalating to SIGKILL`)
  if (!terminate(pid, 'SIGKILL')) return false
  return await waitForExit(pid, forceTimeoutMs)
}

module.exports = { terminateStaleBackend }
