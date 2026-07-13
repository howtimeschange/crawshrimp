import { AsyncLocalStorage } from 'node:async_hooks'
import { Agent, ProxyAgent } from 'undici'
import redaction from '../../src/secretRedaction.js'

const { redactSecret } = redaction
const providerFetchStorage = new AsyncLocalStorage()
let installedContextFetch
let installedOriginalFetch
let activeProviderContexts = 0

function normalizeOrigin(value, name = 'origin') {
  const parsed = new URL(String(value || ''))
  if (!parsed.protocol || !parsed.hostname) throw new Error(`provider ${name} is required`)
  return parsed.origin
}

function isLoopbackOrigin(origin) {
  const host = new URL(origin).hostname.toLowerCase()
  return host === 'localhost' || host === '127.0.0.1' || host === '::1' || host.startsWith('127.')
}

function addressFamily(address) {
  return String(address || '').includes(':') ? 6 : 4
}

function buildDirectDispatcher(route, targetOrigin) {
  const addresses = Array.isArray(route.addresses) ? route.addresses.map(item => String(item || '').trim()).filter(Boolean) : []
  if (addresses.length === 0) throw new Error('validated provider addresses are required for direct route')
  const targetHost = new URL(targetOrigin).hostname.toLowerCase()
  return new Agent({
    connect: {
      lookup(host, options, callback) {
        if (String(host || '').toLowerCase() !== targetHost) {
          callback(new Error(`provider lookup rejected for unexpected host: ${host}`))
          return
        }
        const family = Number(options?.family || 0)
        const selected = addresses.find(address => family === 0 || addressFamily(address) === family)
        if (!selected) {
          callback(new Error('provider pinned address family unavailable'))
          return
        }
        const familyForSelected = addressFamily(selected)
        if (options?.all) callback(null, [{ address: selected, family: familyForSelected }])
        else callback(null, selected, familyForSelected)
      },
    },
  })
}

function buildDispatcher(route) {
  const targetOrigin = normalizeOrigin(route.target_origin, 'target_origin')
  if (route.mode === 'direct') return buildDirectDispatcher(route, targetOrigin)
  if (route.mode !== 'proxy') return undefined
  const proxyUrl = String(route.proxy_url || '')
  const proxyOrigin = normalizeOrigin(route.proxy_origin || proxyUrl, 'proxy_origin')
  if (!proxyUrl || normalizeOrigin(proxyUrl, 'proxy_url') !== proxyOrigin) {
    throw new Error('provider proxy route is invalid')
  }
  if (!isLoopbackOrigin(proxyOrigin)) throw new Error('provider proxy must be loopback')
  return new ProxyAgent(proxyUrl)
}

function mergeInit(init = {}, dispatcher) {
  return {
    ...init,
    redirect: 'manual',
    ...(dispatcher ? { dispatcher } : {}),
  }
}

function locationFor(response) {
  if (![301, 302, 303, 307, 308].includes(response.status)) return ''
  return response.headers.get('location') || ''
}

function makeProviderFetch(route, options = {}) {
  const targetOrigin = normalizeOrigin(route?.target_origin, 'target_origin')
  const mode = String(route?.mode || 'direct')
  if (mode !== 'direct' && mode !== 'proxy') throw new Error(`unsupported provider route mode: ${mode}`)
  const dispatcher = buildDispatcher({ ...route, mode, target_origin: targetOrigin })
  const backingFetch = options.fetch
  if (typeof backingFetch !== 'function') throw new Error('global fetch is unavailable')
  const onRequest = typeof options.onRequest === 'function' ? options.onRequest : undefined

  return async (input, init = {}) => {
    let url = new URL(input?.url || input)
    if (url.origin !== targetOrigin) {
      throw new Error(`provider egress target origin mismatch: ${url.origin}`)
    }

    let requestInput = input
    let requestInit = mergeInit(init, dispatcher)
    for (let redirectCount = 0; redirectCount <= 5; redirectCount += 1) {
      onRequest?.({ url, init: requestInit })
      const response = await backingFetch(requestInput, requestInit)
      const location = locationFor(response)
      if (!location) return response
      const nextUrl = new URL(location, url)
      if (nextUrl.origin !== targetOrigin) {
        throw new Error(`cross-origin provider redirect blocked: ${nextUrl.origin}`)
      }
      url = nextUrl
      requestInput = nextUrl.href
      requestInit = mergeInit(init, dispatcher)
    }
    throw new Error('provider redirect limit exceeded')
  }
}

export function installProviderFetch(route, options = {}) {
  const previousGlobalFetch = globalThis.fetch
  const backingFetch = options.fetch || previousGlobalFetch
  const controlledFetch = makeProviderFetch(route, { ...options, fetch: backingFetch })

  globalThis.fetch = controlledFetch
  return () => {
    if (globalThis.fetch === controlledFetch) globalThis.fetch = previousGlobalFetch
  }
}

export function getUnroutedFetch() {
  return installedContextFetch && globalThis.fetch === installedContextFetch
    ? installedOriginalFetch
    : globalThis.fetch
}

function ensureContextFetchInstalled(backingFetch) {
  if (installedContextFetch) return
  installedOriginalFetch = backingFetch
  installedContextFetch = async (input, init = {}) => {
    const context = providerFetchStorage.getStore()
    if (!context) return installedOriginalFetch(input, init)
    return context.fetch(input, init)
  }
  globalThis.fetch = installedContextFetch
}

function restoreContextFetchIfIdle() {
  if (activeProviderContexts > 0 || !installedContextFetch) return
  if (globalThis.fetch === installedContextFetch) globalThis.fetch = installedOriginalFetch
  installedContextFetch = undefined
  installedOriginalFetch = undefined
}

export async function withProviderFetch(route, callback, options = {}) {
  if (typeof callback !== 'function') throw new Error('provider fetch callback is required')
  const backingFetch = options.fetch || installedOriginalFetch || globalThis.fetch
  const fetch = makeProviderFetch(route, { ...options, fetch: backingFetch })
  ensureContextFetchInstalled(backingFetch)
  activeProviderContexts += 1
  try {
    return await providerFetchStorage.run({ fetch }, callback)
  } finally {
    activeProviderContexts -= 1
    restoreContextFetchIfIdle()
  }
}

export { redactSecret }
