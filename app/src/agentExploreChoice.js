'use strict'

function shortText(value, label, max = 200) {
  const text = String(value || '').trim()
  if (!text || text.length > max) throw new Error(`${label} is invalid`)
  return text
}

async function continueExploreChoice(deps, input = {}) {
  const { apiCall, agentWorkerSupervisor, apiPort, randomUUID } = deps || {}
  if (typeof apiCall !== 'function') throw new TypeError('apiCall is required')
  if (!agentWorkerSupervisor?.startTurn) throw new TypeError('agentWorkerSupervisor is required')
  const turnId = shortText(input.turnId, 'turnId', 160)
  const sessionId = shortText(input.sessionId, 'sessionId', 160)
  const reviewId = shortText(input.reviewId, 'reviewId', 160)
  const choice = shortText(input.choice, 'choice', 24)
  if (!['one_off', 'solidify'].includes(choice)) throw new Error('explore choice must be one_off or solidify')

  const review = await apiCall('POST', `/agent/turns/${encodeURIComponent(turnId)}/explore-choice`, {
    session_id: sessionId,
    review_id: reviewId,
    choice,
  })
  const issued = await apiCall('POST', `/agent/turns/${encodeURIComponent(turnId)}/worker-token`, {
    process_id: typeof randomUUID === 'function' ? randomUUID() : '',
    expires_in: 300,
  })
  const resumed = await agentWorkerSupervisor.startTurn(turnId, {
    messages: [{ role: 'user', content: choice === 'solidify' ? '固化为抓虾脚本' : '本次任务结束' }],
    gatewayUrl: `http://127.0.0.1:${apiPort}`,
    workerToken: issued.token,
  })
  return {
    ...(review && typeof review === 'object' ? review : {}),
    worker_status: String(resumed?.status || ''),
  }
}

module.exports = { continueExploreChoice }
