'use strict'

function redactString(value, knownSecrets = []) {
  let result = String(value || '')
  for (const secret of knownSecrets) {
    const text = String(secret || '')
    if (text) result = result.split(text).join('[redacted]')
  }
  return result
    .replace(/Bearer\s+[^\s,;}"']+/gi, 'Bearer [redacted]')
    .replace(/(["']?(?:api[_-]?key|token|authorization)["']?\s*[:=]\s*["']?)([^"',;}\s]+)/gi, '$1[redacted]')
    .replace(/\bsk-[A-Za-z0-9_-]+\b/g, '[redacted]')
}

function redactSecret(value, knownSecrets = []) {
  const secrets = Array.isArray(knownSecrets) ? knownSecrets : [knownSecrets]
  if (typeof value === 'string') return redactString(value, secrets)
  if (Array.isArray(value)) return value.map(item => redactSecret(item, secrets))
  if (!value || typeof value !== 'object') return value
  const redacted = {}
  for (const [key, item] of Object.entries(value)) {
    if (/(api[_-]?key|token|authorization)/i.test(key)) {
      redacted[key] = typeof item === 'string' && item ? '[redacted]' : redactSecret(item, secrets)
    } else {
      redacted[key] = redactSecret(item, secrets)
    }
  }
  return redacted
}

module.exports = { redactSecret }
