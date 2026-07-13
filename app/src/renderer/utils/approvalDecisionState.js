export function createApprovalDecisionState(options = {}) {
  const timeoutMs = Math.max(1, Number(options.timeoutMs || 8000) || 8000)
  const setTimer = options.setTimeout || globalThis.setTimeout
  const clearTimer = options.clearTimeout || globalThis.clearTimeout
  const onPendingChange = typeof options.onPendingChange === 'function' ? options.onPendingChange : () => {}
  let pending = false
  let timer = null

  function setPending(next) {
    const value = Boolean(next)
    if (pending === value) return
    pending = value
    onPendingChange(pending)
  }

  function clearDecisionTimer() {
    if (timer === null) return
    clearTimer(timer)
    timer = null
  }

  function reset() {
    clearDecisionTimer()
    setPending(false)
  }

  function armTimeout() {
    clearDecisionTimer()
    timer = setTimer(reset, timeoutMs)
  }

  return {
    get pending() {
      return pending
    },
    run(decision, handler, context = {}) {
      if (pending) return false
      setPending(true)
      try {
        handler(decision)
      } catch (error) {
        reset()
        throw error
      }
      if (context.approvalId) {
        armTimeout()
      } else {
        reset()
      }
      return true
    },
    resetForApprovalChange: reset,
    dispose: reset,
  }
}
