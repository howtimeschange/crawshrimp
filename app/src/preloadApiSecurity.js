'use strict'

const SAFE_HOSTNAMES = new Set(['127.0.0.1', 'localhost', '[::1]', '::1'])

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
  if (!parsed.port) return ''
  const port = Number(parsed.port)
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
  if (/^https?:\/\//i.test(path) || path.startsWith('//') || path.includes('\\')) {
    throw new Error('Invalid local API request path')
  }

  return `${normalizedBase}${path.startsWith('/') ? '' : '/'}${path}`
}

module.exports = {
  normalizeLocalApiBase,
  buildLocalApiUrl,
}
