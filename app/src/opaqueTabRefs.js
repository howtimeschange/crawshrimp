'use strict'

const crypto = require('crypto')

const DEFAULT_TTL_MS = 30_000
const DEFAULT_MAX_REFS = 64
const DEFAULT_MAX_REFS_PER_OWNER = 8
const INVALID_REF_MESSAGE = 'tab reference is invalid or expired'

function createOpaqueTabRefStore(options = {}) {
  const ttlMs = Math.max(1, Number(options.ttlMs || DEFAULT_TTL_MS) || DEFAULT_TTL_MS)
  const maxRefs = Math.max(1, Number(options.maxRefs || DEFAULT_MAX_REFS) || DEFAULT_MAX_REFS)
  const maxRefsPerOwner = Math.max(1, Number(options.maxRefsPerOwner || DEFAULT_MAX_REFS_PER_OWNER) || DEFAULT_MAX_REFS_PER_OWNER)
  const oneShot = Boolean(options.oneShot)
  const now = typeof options.now === 'function' ? options.now : () => Date.now()
  const randomBytes = typeof options.randomBytes === 'function' ? options.randomBytes : size => crypto.randomBytes(size)
  const setTimer = typeof options.setTimer === 'function' ? options.setTimer : setTimeout
  const clearTimer = typeof options.clearTimer === 'function' ? options.clearTimer : clearTimeout
  const refs = new Map()
  const refsByOwner = new Map()

  function purge(ref) {
    const entry = refs.get(ref)
    if (entry?.timer) clearTimer(entry.timer)
    refs.delete(ref)
    const ownerRefs = entry ? refsByOwner.get(entry.owner) : null
    if (ownerRefs) {
      ownerRefs.delete(ref)
      if (ownerRefs.size === 0) refsByOwner.delete(entry.owner)
    }
  }

  function invalid() {
    throw new Error(INVALID_REF_MESSAGE)
  }

  function assertOwner(owner) {
    if (!owner || (typeof owner !== 'object' && typeof owner !== 'function')) {
      throw new Error('tab reference owner is required')
    }
    return owner
  }

  function evictOldestFromSet(refSet, keepBelow) {
    while (refSet && refSet.size >= keepBelow) {
      const oldest = refSet.values().next().value
      if (!oldest) break
      purge(oldest)
    }
  }

  function evictOldestGlobal(keepBelow) {
    while (refs.size >= keepBelow) {
      const oldest = refs.keys().next().value
      if (!oldest) break
      purge(oldest)
    }
  }

  function issue(owner, tab = {}) {
    const safeOwner = assertOwner(owner)
    const targetId = String(tab?.target_id || tab?.id || '').trim()
    if (!targetId) throw new Error('tab target is required')
    purgeExpired()
    evictOldestFromSet(refsByOwner.get(safeOwner), maxRefsPerOwner)
    evictOldestGlobal(maxRefs)
    const ref = `tabref_${randomBytes(16).toString('hex')}`
    const expiresAt = now() + ttlMs
    const timer = setTimer(() => purge(ref), ttlMs)
    timer?.unref?.()
    refs.set(ref, {
      owner: safeOwner,
      targetId,
      expiresAt,
      timer,
    })
    if (!refsByOwner.has(safeOwner)) refsByOwner.set(safeOwner, new Set())
    refsByOwner.get(safeOwner).add(ref)
    return {
      tab_ref: ref,
      title: String(tab?.title || ''),
      url: String(tab?.url || ''),
    }
  }

  function resolve(owner, ref) {
    const safeOwner = assertOwner(owner)
    const safeRef = String(ref || '').trim()
    if (!safeRef.startsWith('tabref_')) invalid()
    const entry = refs.get(safeRef)
    if (!entry || entry.owner !== safeOwner || entry.expiresAt < now()) {
      if (entry && entry.expiresAt < now()) purge(safeRef)
      invalid()
    }
    if (oneShot) purge(safeRef)
    return entry.targetId
  }

  function resolveOption(owner, options = {}) {
    const ref = String(options?.current_tab_ref || options?.currentTabRef || options?.tab_ref || '').trim()
    if (!ref) return ''
    return resolve(owner, ref)
  }

  function purgeOwner(owner) {
    for (const [ref, entry] of refs.entries()) {
      if (entry.owner === owner) purge(ref)
    }
  }

  function purgeExpired() {
    const current = now()
    for (const [ref, entry] of refs.entries()) {
      if (entry.expiresAt < current) purge(ref)
    }
  }

  return {
    issue,
    resolve,
    resolveOption,
    purgeOwner,
    purgeExpired,
    size: () => refs.size,
  }
}

module.exports = {
  createOpaqueTabRefStore,
  DEFAULT_MAX_REFS,
  DEFAULT_MAX_REFS_PER_OWNER,
  INVALID_REF_MESSAGE,
}
