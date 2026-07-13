'use strict'

const SAFE_HOSTNAMES = new Set(['127.0.0.1', 'localhost', '[::1]', '::1'])

function explicitPortFromRawHttpUrl(raw) {
  const match = raw.match(/^http:\/\/([^/?#]*)/i)
  if (!match) return ''
  const authority = match[1]
  if (authority.includes('@')) return ''
  if (authority.startsWith('[')) {
    const closeIndex = authority.indexOf(']')
    if (closeIndex < 0) return ''
    const portMatch = authority.slice(closeIndex + 1).match(/^:(\d+)$/)
    return portMatch ? portMatch[1] : ''
  }
  const colonIndex = authority.lastIndexOf(':')
  if (colonIndex < 0 || authority.indexOf(':') !== colonIndex) return ''
  const port = authority.slice(colonIndex + 1)
  return /^\d+$/.test(port) ? port : ''
}

function normalizeCandidate(value) {
  const raw = String(value || '').trim()
  if (!raw) return ''

  let parsed
  try {
    parsed = new URL(raw)
  } catch {
    return ''
  }

  if (parsed.protocol !== 'http:') return ''
  if (!SAFE_HOSTNAMES.has(parsed.hostname)) return ''
  const explicitPort = explicitPortFromRawHttpUrl(raw)
  if (!explicitPort) return ''
  const port = Number(explicitPort)
  if (!Number.isInteger(port) || port < 1 || port > 65535) return ''
  if (parsed.username || parsed.password) return ''
  if (parsed.pathname !== '/') return ''
  if (parsed.search || parsed.hash) return ''

  return parsed.origin
}

function normalizeLocalApiBase(value, fallback = '') {
  return normalizeCandidate(value) || normalizeCandidate(fallback)
}

function buildLocalApiUrl(base, requestPath) {
  const normalizedBase = normalizeLocalApiBase(base)
  if (!normalizedBase) throw new Error('Invalid local API base')

  const path = String(requestPath || '')
  if (/^[a-z][a-z0-9+.-]*:/i.test(path) || path.startsWith('//') || path.includes('\\')) {
    throw new Error('Invalid local API request path')
  }

  return `${normalizedBase}${path.startsWith('/') ? '' : '/'}${path}`
}

module.exports = {
  normalizeLocalApiBase,
  buildLocalApiUrl,
}
