import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createDevCsBridge } from './devCsBridge.js'

const appRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..')
const source = fs.readFileSync(path.join(appRoot, 'src/renderer/utils/devCsBridge.js'), 'utf8')
const rendererEntry = fs.readFileSync(path.join(appRoot, 'src/renderer/main.js'), 'utf8')
const taskRunnerSource = fs.readFileSync(path.join(appRoot, 'src/renderer/views/TaskRunner.vue'), 'utf8')
const unsupportedCurrentTabMessage = '浏览器开发模式不支持当前 Chrome 标签页模式；请使用 Electron 应用壳，或切换为新标签页模式。'

test('dev browser bridge installs only when preload bridge is missing', () => {
  assert.match(source, /window\.cs \|\| !isLocalRenderer\(\)/)
  assert.match(source, /window\.cs = createDevCsBridge\(\)/)
  assert.match(rendererEntry, /installDevCsBridge\(\)/)
})

test('dev browser bridge supports task instances with memory-only local API token', () => {
  assert.match(source, /X-Crawshrimp-Token/)
  assert.match(source, /listTaskInstances/)
  assert.match(source, /createTaskInstance/)
  assert.match(source, /runTaskInstance/)
  assert.doesNotMatch(source, /TOKEN_STORAGE_KEY/)
  assert.doesNotMatch(source, /crawshrimp\.apiToken/)
  assert.doesNotMatch(source, /localStorage\?\.setItem\(TOKEN_STORAGE_KEY/)
  assert.match(source, /let apiTokenCache = ''/)
  assert.match(source, /apiTokenCache = queryToken/)
  assert.match(source, /API_BASE_STORAGE_KEY = 'crawshrimp\.apiBase'/)
  assert.match(source, /crawshrimp_api_base/)
})

test('dev browser bridge discovers a shifted local API port', () => {
  assert.match(source, /API_PORT_PROBE_RANGE/)
  assert.match(source, /function rememberApiBase/)
  assert.match(source, /function isCrawshrimpHealthPayload/)
  assert.match(source, /async function discoverApiBase/)
  assert.match(source, /\/health\?probe=1/)
  assert.match(source, /isCrawshrimpHealthPayload\(payload\)/)
  assert.match(source, /await discoverApiBase\(initialBase\)/)
  assert.match(source, /return \{ api: false, chrome: false, apiPort: Number\(new URL\(fallbackBase \|\| DEFAULT_API_BASE\)\.port \|\| 18765\)/)
})

test('dev browser bridge exposes disabled no-op desktop updater methods', () => {
  assert.match(source, /function disabledUpdateStatus/)
  assert.match(source, /status: 'disabled'/)
  assert.match(source, /currentVersion: 'dev'/)
  assert.match(source, /error: '浏览器开发模式不会检查桌面更新。'/)
  assert.match(source, /getUpdateStatus: async \(\) => disabledUpdateStatus\(\)/)
  assert.match(source, /checkForUpdates: async \(\) => disabledUpdateStatus\(\)/)
  assert.match(source, /downloadUpdate: async \(\) => disabledUpdateStatus\(\)/)
  assert.match(source, /installUpdate: async \(\) => \(\{ ok: false, error: '浏览器开发模式不能安装桌面更新。' \}\)/)
  assert.match(source, /onUpdateStatus: \(\) => \(\) => \{\}/)
})

test('dev browser bridge fails current-tab probe and run explicitly', async () => {
  const bridge = createDevCsBridge()

  await assert.rejects(
    () => bridge.getCurrentChromeTab(),
    error => error?.devBridge === true && error.message === unsupportedCurrentTabMessage,
  )
  await assert.rejects(
    () => bridge.probeTaskParams('temu', 'goods', { mode: 'current' }, { current_tab_ref: 'tabref_public' }),
    error => error?.devBridge === true && error.message === unsupportedCurrentTabMessage,
  )
  await assert.rejects(
    () => bridge.runTask('temu', 'goods', { mode: 'current' }, { current_tab_ref: 'tabref_public' }),
    error => error?.devBridge === true && error.message === unsupportedCurrentTabMessage,
  )
})

test('TaskRunner propagates browser-dev current-tab errors for probe and run paths', () => {
  assert.match(taskRunnerSource, /function isBrowserDevCurrentTabUnsupportedError/)
  assert.match(taskRunnerSource, /if \(isBrowserDevCurrentTabUnsupportedError\(error\)\) throw error/)
  assert.match(taskRunnerSource, /const currentTabRef = await resolveCurrentTabRef\(probeParams\)/)
  assert.match(taskRunnerSource, /const currentTabRef = await resolveCurrentTabRef\(params\)/)
})
