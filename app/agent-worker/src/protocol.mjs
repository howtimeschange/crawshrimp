export const PROTOCOL_VERSION = 'agent-worker.v1'

export const MESSAGE_TYPES = Object.freeze({
  HELLO: 'hello',
  START_TURN: 'start_turn',
  ABORT_TURN: 'abort_turn',
  ABORT_ACK: 'abort_ack',
  TURN_SETTLED: 'turn_settled',
  START_REJECTED: 'start_rejected',
  PROTOCOL_ERROR: 'protocol_error',
})

export function makeHello({ tools = [] } = {}) {
  return {
    type: MESSAGE_TYPES.HELLO,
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
