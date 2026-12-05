'use strict'

const { CancellationToken, CancellationError } = require('builder-util-runtime')
const { installUpdateDownloadTransport } = require('./updateDownloadTransport')

const LATEST_RELEASE_URL = 'https://github.com/howtimeschange/crawshrimp/releases/latest'
const GITHUB_FALLBACK_FEED = Object.freeze({
  provider: 'github',
  owner: 'howtimeschange',
  repo: 'crawshrimp',
})
const GITHUB_RELEASE_API = 'https://api.github.com/repos/howtimeschange/crawshrimp/releases/latest'
const CLOUDFLARE_RELEASE_NOTES_URL = 'https://updates.crawshrimp.com/latest-release.json'
const UPDATE_NOTES_MIRROR = String(process.env.CRAWSHRIMP_UPDATE_NOTES_MIRROR || '').trim()

function createUpdateService({
  app,
  autoUpdater,
  platformSupport,
  updateFeedUrl = '',
  getAvailableBytes,
  log = console,
  emit,
  downloadStallTimeoutMs = 120_000,
}) {
  const support = platformSupport || { supported: false, reason: '当前环境不支持桌面更新。' }
  const subscribers = new Set()
  let disposed = false
  let requiredBytes = 0
  let usingGitHubFallback = false
  let activeDownload = null
  let ignoreCancelledDownloadErrors = false
  const previousLogger = autoUpdater?.logger
  const updaterLogger = Object.fromEntries(['info', 'warn', 'error', 'debug'].map(level => [
    level, (...args) => (log?.[level] || log?.log)?.call(log, ...args),
  ]))

  const state = {
    status: support.supported ? 'idle' : 'disabled',
    currentVersion: String(app?.getVersion?.() || ''),
    latestVersion: '',
    releaseNotes: '',
    progress: null,
    error: support.reason || '',
    blockers: [],
    lastCheckedAt: '',
    downloaded: false,
    manualDownloadUrl: LATEST_RELEASE_URL,
  }

  configureUpdater(autoUpdater, updateFeedUrl, log)
  autoUpdater.logger = updaterLogger
  const restoreTransport = installUpdateDownloadTransport({
    executor: autoUpdater.httpExecutor,
    inactivityTimeoutMs: downloadStallTimeoutMs,
    getCancellationToken: () => activeDownload?.token,
    onTimeout: (error, token) => {
      if (activeDownload && activeDownload.token === token) activeDownload.failureReason = error
      updaterLogger.warn(error.message)
    },
  })

  function snapshot() {
    return {
      ...state,
      progress: state.progress ? { ...state.progress } : null,
      blockers: state.blockers.map(blocker => ({ ...blocker })),
    }
  }

  function publish(patch = {}) {
    if (disposed) return
    Object.assign(state, patch)
    const next = snapshot()
    if (typeof emit === 'function') emit(next)
    for (const listener of subscribers) listener(next)
  }

  function rememberUpdateInfo(info = {}) {
    state.latestVersion = String(info.version || state.latestVersion || '')
    state.releaseNotes = normalizeReleaseNotes(info.releaseNotes || state.releaseNotes || '')
    requiredBytes = largestFileSize(info)
  }

  const handlers = {
    'checking-for-update': () => publish({ status: 'checking', error: '', progress: null }),
    'update-available': info => {
      rememberUpdateInfo(info)
      publish({
        status: 'available',
        latestVersion: state.latestVersion,
        releaseNotes: state.releaseNotes,
        progress: null,
        error: '',
        blockers: [],
        downloaded: false,
      })
    },
    'update-not-available': () => publish({
      status: 'up-to-date',
      error: '',
      progress: null,
      lastCheckedAt: new Date().toISOString(),
    }),
    'download-progress': progress => {
      if (!activeDownload || activeDownload.token.cancelled) return
      const nextProgress = normalizeProgress(progress)
      const bucket = Math.floor(nextProgress.percent / 10)
      if (bucket !== activeDownload.lastLoggedProgress) {
        activeDownload.lastLoggedProgress = bucket
        updaterLogger.info(`Desktop update download ${nextProgress.percent}% (${formatBytes(nextProgress.transferred)} / ${formatBytes(nextProgress.total)})`)
      }
      publish({ status: 'downloading', progress: nextProgress, error: '' })
    },
    'update-downloaded': info => {
      if (!activeDownload || activeDownload.token.cancelled) return
      rememberUpdateInfo(info)
      updaterLogger.info(`Desktop update v${state.latestVersion} downloaded`)
      publish({
        status: 'ready-to-install',
        latestVersion: state.latestVersion,
        releaseNotes: state.releaseNotes,
        progress: null,
        error: '',
        blockers: [],
        downloaded: true,
      })
    },
    error: error => {
      if (activeDownload?.token.cancelled || ignoreCancelledDownloadErrors) return
      publish({ status: 'error', progress: null, error: readableError(error) })
    },
  }

  for (const [eventName, handler] of Object.entries(handlers)) {
    autoUpdater?.on?.(eventName, handler)
  }

  async function checkForUpdates() {
    ensureSupported()
    if (activeDownload || state.downloaded) return snapshot()
    ignoreCancelledDownloadErrors = false
    publish({ status: 'checking', error: '', progress: null, lastCheckedAt: new Date().toISOString() })
    if (usingGitHubFallback) {
      configureUpdater(autoUpdater, updateFeedUrl, log)
      usingGitHubFallback = false
    }
    try {
      return await autoUpdater.checkForUpdates()
    } catch (primaryError) {
      if (!String(updateFeedUrl || '').trim()) {
        publish({ status: 'error', error: readableError(primaryError), progress: null })
        throw primaryError
      }

      try {
        autoUpdater.setFeedURL(GITHUB_FALLBACK_FEED)
        usingGitHubFallback = true
        log?.warn?.('Cloudflare update feed failed; retrying through GitHub', primaryError)
        return await autoUpdater.checkForUpdates()
      } catch (fallbackError) {
        const error = new Error(`Cloudflare 更新源不可用，GitHub 回退也失败：${readableError(fallbackError)}`)
        publish({ status: 'error', error: readableError(error), progress: null })
        throw error
      }
    }
  }

  async function downloadUpdate() {
    ensureSupported()
    if (disposed) throw new Error('桌面更新服务已关闭。')
    if (activeDownload) return activeDownload.promise
    if (state.status !== 'available' && !(state.status === 'error' && state.latestVersion)) {
      throw new Error('当前没有可下载的桌面更新。')
    }
    const attempt = { token: new CancellationToken(), promise: null, failureReason: null, lastLoggedProgress: -1 }
    activeDownload = attempt
    ignoreCancelledDownloadErrors = false
    attempt.promise = Promise.resolve().then(() => runDownload(attempt))
    return attempt.promise
  }

  async function runDownload(attempt) {
    try {
      const freeBytes = typeof getAvailableBytes === 'function' ? await getAvailableBytes() : null
      if (attempt.token.cancelled) throw new CancellationError()
      if (requiredBytes > 0 && freeBytes != null && Number.isFinite(Number(freeBytes)) && Number(freeBytes) < requiredBytes) {
        throw new Error(`磁盘空间不足：更新需要 ${formatBytes(requiredBytes)}，当前可用 ${formatBytes(Number(freeBytes))}。`)
      }
      publish({ status: 'downloading', error: '', progress: null })
      updaterLogger.info(`Downloading desktop update v${state.latestVersion}`)
      return await autoUpdater.downloadUpdate(attempt.token)
    } catch (error) {
      const failure = attempt.failureReason || error
      ignoreCancelledDownloadErrors = true
      attempt.token.cancel()
      updaterLogger.error('Desktop update download failed', failure)
      publish({ status: 'error', error: readableError(failure), progress: null })
      throw failure
    } finally {
      if (activeDownload === attempt) activeDownload = null
      attempt.token.dispose()
    }
  }

  function setInstallReadiness({ ready, blockers = [], error = '' } = {}) {
    const normalizedBlockers = Array.isArray(blockers) ? blockers.map(blocker => ({ ...blocker })) : []
    if (error) {
      publish({ status: 'waiting-for-tasks', blockers: normalizedBlockers, error: String(error) })
      return
    }
    if (!state.downloaded) {
      publish({ blockers: normalizedBlockers, error: ready ? '' : state.error })
      return
    }
    publish({
      status: ready ? 'ready-to-install' : 'waiting-for-tasks',
      blockers: ready ? [] : normalizedBlockers,
      error: '',
    })
  }

  function setInstalling() {
    if (!state.downloaded || state.status !== 'ready-to-install') {
      throw new Error('尚未准备好安装桌面更新。')
    }
    publish({ status: 'installing', error: '', blockers: [] })
  }

  function quitAndInstall() {
    if (!state.downloaded || state.status !== 'installing') {
      throw new Error('尚未准备好安装桌面更新。')
    }
    return autoUpdater.quitAndInstall()
  }

  function subscribe(listener) {
    subscribers.add(listener)
    listener(snapshot())
    return () => subscribers.delete(listener)
  }

  function dispose() {
    disposed = true
    activeDownload?.token.cancel()
    restoreTransport()
    if (autoUpdater.logger === updaterLogger) autoUpdater.logger = previousLogger
    subscribers.clear()
    for (const [eventName, handler] of Object.entries(handlers)) {
      autoUpdater?.removeListener?.(eventName, handler)
    }
  }

  function ensureSupported() {
    if (support.supported) return
    throw new Error(support.reason || '当前环境不支持桌面更新。')
  }

  return {
    getStatus: snapshot,
    subscribe,
    checkForUpdates,
    downloadUpdate,
    setInstallReadiness,
    setInstalling,
    quitAndInstall,
    dispose,
  }
}

async function fetchLatestReleaseNotes({
  version = '',
  fetchImpl = fetch,
  mirrorUrl = UPDATE_NOTES_MIRROR,
  cloudflareUrl = CLOUDFLARE_RELEASE_NOTES_URL,
  githubUrl = GITHUB_RELEASE_API,
  timeoutMs = 15000,
} = {}) {
  const targetVersion = normalizeReleaseVersion(version)
  const githubTagUrl = targetVersion && githubUrl === GITHUB_RELEASE_API
    ? githubUrl.replace(/\/latest$/, `/tags/${encodeURIComponent(`v${targetVersion}`)}`)
    : ''
  const attempts = uniqueUrls([
    githubTagUrl,
    githubUrl,
    mirrorUrl,
    cloudflareUrl,
  ])
  let lastError = ''
  for (const url of attempts) {
    try {
      const result = await fetchReleaseNotesUrl(url, { fetchImpl, timeoutMs, targetVersion })
      if (targetVersion && result.version !== targetVersion) {
        throw new Error(`此来源尚未提供 v${targetVersion} 的更新日志`)
      }
      return result
    } catch (error) {
      lastError = String(error?.message || error)
    }
  }
  const releaseUrl = targetVersion
    ? LATEST_RELEASE_URL.replace(/\/latest$/, `/tag/${encodeURIComponent(`v${targetVersion}`)}`)
    : LATEST_RELEASE_URL
  return { ok: false, error: lastError, url: releaseUrl }
}

async function fetchReleaseNotesUrl(url, { fetchImpl, timeoutMs, targetVersion }) {
  const response = await fetchImpl(url, {
    headers: {
      Accept: 'application/json, text/markdown, text/plain;q=0.9, application/vnd.github+json;q=0.8',
      'User-Agent': 'crawshrimp-updater',
    },
    signal: AbortSignal.timeout(timeoutMs),
  })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)

  const contentType = String(response.headers?.get?.('content-type') || '')
  if (contentType.includes('json')) {
    return normalizeReleaseNotePayload(await response.json(), url, targetVersion)
  }

  const text = await response.text()
  const trimmed = text.trim()
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      return normalizeReleaseNotePayload(JSON.parse(trimmed), url, targetVersion)
    } catch {}
  }
  return {
    ok: true,
    version: targetVersion
      ? normalizeReleaseVersion(trimmed.match(/^#{1,6}\s+(v?\d+\.\d+\.\d+(?:[-+][\w.-]+)?)\s*(?:\n|$)/i)?.[1])
      : '',
    body: text,
    publishedAt: '',
    url,
  }
}

function normalizeReleaseVersion(value) {
  return String(value || '').trim().replace(/^v(?=\d)/i, '')
}

function readReleaseVersion(release) {
  return normalizeReleaseVersion(release?.tag_name || release?.tagName || release?.version || release?.name)
}

function normalizeReleaseNotePayload(payload, sourceUrl, targetVersion) {
  const release = Array.isArray(payload)
    ? (targetVersion ? payload.find(item => readReleaseVersion(item) === targetVersion) : payload[0])
    : payload
  return {
    ok: true,
    version: readReleaseVersion(release),
    body: String(release?.body || release?.notes || release?.releaseNotes || release?.changelog || ''),
    publishedAt: String(release?.published_at || release?.publishedAt || release?.date || ''),
    url: String(release?.html_url || release?.url || release?.releaseUrl || sourceUrl || LATEST_RELEASE_URL),
  }
}

function uniqueUrls(urls) {
  const seen = new Set()
  const unique = []
  for (const value of urls) {
    const url = String(value || '').trim()
    if (!url || seen.has(url)) continue
    seen.add(url)
    unique.push(url)
  }
  return unique
}

function configureUpdater(autoUpdater, updateFeedUrl, log) {
  if (!autoUpdater) throw new Error('autoUpdater is required')
  autoUpdater.autoDownload = false
  autoUpdater.autoInstallOnAppQuit = false
  autoUpdater.allowPrerelease = false
  autoUpdater.allowDowngrade = false
  const feedUrl = String(updateFeedUrl || '').trim()
  if (feedUrl) {
    try {
      autoUpdater.setFeedURL({ provider: 'generic', url: feedUrl, useMultipleRangeRequest: false })
    } catch (error) {
      log?.warn?.('Failed to configure desktop update feed', error)
      throw error
    }
  }
}

function normalizeReleaseNotes(value) {
  if (Array.isArray(value)) {
    return value.map(item => String(item?.note || item || '')).filter(Boolean).join('\n')
  }
  return String(value || '')
}

function normalizeProgress(progress = {}) {
  return {
    percent: roundPercent(progress.percent),
    transferred: normalizeNumber(progress.transferred),
    total: normalizeNumber(progress.total),
    bytesPerSecond: normalizeNumber(progress.bytesPerSecond),
  }
}

function roundPercent(value) {
  const numeric = normalizeNumber(value)
  return Math.max(0, Math.min(100, Math.round(numeric * 100) / 100))
}

function normalizeNumber(value) {
  const numeric = Number(value)
  return Number.isFinite(numeric) && numeric > 0 ? numeric : 0
}

function largestFileSize(info = {}) {
  const files = Array.isArray(info.files) ? info.files : []
  return files.reduce((largest, file) => {
    const size = Number(file?.size)
    return Number.isFinite(size) && size > largest ? size : largest
  }, 0)
}

function readableError(error) {
  return String(error?.message || error || '桌面更新失败。')
}

function formatBytes(value) {
  const bytes = Math.max(0, Number(value) || 0)
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let amount = bytes / 1024
  let index = 0
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024
    index += 1
  }
  return `${Math.round(amount * 10) / 10} ${units[index]}`
}

module.exports = { createUpdateService, fetchLatestReleaseNotes }
