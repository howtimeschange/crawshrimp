export class GatewayClient {
  constructor({ baseUrl, workerToken, fetchImpl = globalThis.fetch }) {
    if (!baseUrl) throw new Error('Gateway baseUrl is required')
    if (!workerToken) throw new Error('Worker token is required')
    this.baseUrl = baseUrl.replace(/\/$/, '')
    this.workerToken = workerToken
    this.fetchImpl = fetchImpl
  }

  async bootstrap(turnId) {
    return this.#request(`/agent-worker/turns/${encodeURIComponent(turnId)}/bootstrap`, { method: 'POST' })
  }

  async callTool(toolCall, { signal } = {}) {
    return this.#request('/agent-worker/tools/call', {
      method: 'POST',
      body: JSON.stringify({ toolCall }),
      signal,
    })
  }

  async emit(event) {
    return this.#request('/agent-worker/events', {
      method: 'POST',
      body: JSON.stringify({ event }),
    })
  }

  async #request(path, init = {}) {
    const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
      ...init,
      headers: {
        'content-type': 'application/json',
        authorization: `Bearer ${this.workerToken}`,
        ...init.headers,
      },
    })
    if (!response.ok) {
      throw new Error(`Gateway request failed: ${response.status}`)
    }
    if (response.status === 204) return undefined
    return response.json()
  }
}
