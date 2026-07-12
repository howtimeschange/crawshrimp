export const PROTOCOL_VERSION = 'agent-worker.v1'

export function makeHello({ tools = [] } = {}) {
  return {
    type: 'hello',
    protocolVersion: PROTOCOL_VERSION,
    tools: tools.map((tool) => tool.name),
  }
}

export function encodeMessage(message) {
  return `${JSON.stringify(message)}\n`
}

export function parseMessage(line) {
  const message = JSON.parse(line)
  if (!message || typeof message.type !== 'string') {
    throw new Error('Protocol message requires a type')
  }
  return message
}
