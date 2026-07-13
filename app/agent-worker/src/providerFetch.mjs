import { ProxyAgent } from 'undici'
import redaction from '../../src/secretRedaction.js'

const { redactSecret } = redaction

function normalizeOrigin(value, name = 'origin') {
  const parsed = new URL(String(value || ''))
  if (!parsed.protocol || !parsed.hostname) throw new Error(`provider ${name} is required`)
  return parsed.origin
}

function isLoopbackOrigin(origin) {
  const host = new URL(origin).hostname.toLowerCase()
  return host === 'localhost' || host === '127.0.0.1' || host === '::1' || host.startsWith('127.')
}

function buildDispatcher(route) {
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

export function installProviderFetch(route, options = {}) {
  const targetOrigin = normalizeOrigin(route?.target_origin, 'target_origin')
  const mode = String(route?.mode || 'direct')
  if (mode !== 'direct' && mode !== 'proxy') throw new Error(`unsupported provider route mode: ${mode}`)
  const dispatcher = buildDispatcher({ ...route, mode })
  const previousGlobalFetch = globalThis.fetch
  const backingFetch = options.fetch || previousGlobalFetch
  if (typeof backingFetch !== 'function') throw new Error('global fetch is unavailable')
  const onRequest = typeof options.onRequest === 'function' ? options.onRequest : undefined

  const controlledFetch = async (input, init = {}) => {
    let url = new URL(input?.url || input)
    if (url.origin !== targetOrigin) {
      if (isLoopbackOrigin(url.origin)) return backingFetch(input, init)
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

  globalThis.fetch = controlledFetch
  return () => {
    if (globalThis.fetch === controlledFetch) globalThis.fetch = previousGlobalFetch
  }
}

export { redactSecret }
