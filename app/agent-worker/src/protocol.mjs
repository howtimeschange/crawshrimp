export const PROTOCOL_VERSION = 'agent-worker.v1'
export const MAX_MESSAGE_BYTES = 1024 * 1024

export const MESSAGE_TYPES = Object.freeze({
  HELLO: 'hello',
  START_TURN: 'start_turn',
  ABORT_TURN: 'abort_turn',
  ABORT_ACK: 'abort_ack',
  TURN_SETTLED: 'turn_settled',
  START_REJECTED: 'start_rejected',
  PROTOCOL_ERROR: 'protocol_error',
})

const INPUT_MESSAGE_TYPES = new Set([MESSAGE_TYPES.START_TURN, MESSAGE_TYPES.ABORT_TURN])
const TURN_ID_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/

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

function hasDangerousKeys(value) {
  if (!value || typeof value !== 'object') return false
  for (const key of Object.keys(value)) {
    if (key === '__proto__' || key === 'prototype' || key === 'constructor') return true
  }
  return false
}

export function validateTurnId(turnId) {
  if (typeof turnId !== 'string' || !TURN_ID_PATTERN.test(turnId)) {
    throw new Error('Invalid turnId')
  }
  return turnId
}

export function parseMessage(line) {
  if (Buffer.byteLength(line, 'utf8') > MAX_MESSAGE_BYTES) {
    throw new Error('Protocol message too large')
  }
  let message
  try {
    message = JSON.parse(line)
  } catch (error) {
    throw new Error(`Invalid JSON: ${error.message}`)
  }
  if (!message || typeof message !== 'object' || Array.isArray(message)) {
    throw new Error('Protocol message must be an object')
  }
  if (hasDangerousKeys(message)) {
    throw new Error('Protocol message contains disallowed keys')
  }
  if (typeof message.type !== 'string') {
    throw new Error('Protocol message requires a type')
  }
  if (!INPUT_MESSAGE_TYPES.has(message.type)) {
    throw new Error(`Unknown message type: ${message.type}`)
  }
  validateTurnId(message.turnId)
  if (message.type === MESSAGE_TYPES.START_TURN && message.messages !== undefined && !Array.isArray(message.messages)) {
    throw new Error('start_turn messages must be an array')
  }
  if (message.type === MESSAGE_TYPES.START_TURN && message.gateway !== undefined) {
    if (!message.gateway || typeof message.gateway !== 'object' || Array.isArray(message.gateway)) {
      throw new Error('start_turn gateway must be an object')
    }
    if (typeof message.gateway.workerToken !== 'string' || !message.gateway.workerToken) {
      throw new Error('start_turn gateway.workerToken is required')
    }
    if (message.gateway.baseUrl !== undefined && typeof message.gateway.baseUrl !== 'string') {
      throw new Error('start_turn gateway.baseUrl must be a string')
    }
  }
  return message
}
