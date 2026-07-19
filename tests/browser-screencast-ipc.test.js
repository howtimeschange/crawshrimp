'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const root = path.resolve(__dirname, '..')

function read(relativePath) {
  return fs.readFileSync(path.join(root, relativePath), 'utf8')
}

function secureHandlerSource(source, channel) {
  const marker = `secureHandle('${channel}'`
  const start = source.indexOf(marker)
  assert.notEqual(start, -1, `${channel} handler should exist`)
  const end = source.indexOf('\nsecureHandle(', start + marker.length)
  return source.slice(start, end === -1 ? source.length : end)
}

test('main exposes the native embedded browser only through a binding-scoped secure handler', () => {
  const source = read('app/src/main.js')
  const handler = secureHandlerSource(source, 'browser:set-embedded-view')
  assert.match(source, /WebContentsView/)
  assert.match(source, /EmbeddedBrowserRuntime/)
  assert.match(handler, /media-bootstrap/)
  assert.match(handler, /bootstrap\?\.target_id/)
  assert.match(handler, /embeddedBrowserRuntime\.showBinding/)
  assert.match(handler, /event\.senderFrame/)
  assert.doesNotMatch(handler, /payload\.target|bounds\.target|rendererTarget/)
  assert.match(source, /startBrowserRuntime:\s*startEmbeddedBrowserRuntime/)
  assert.match(source, /registerBrowserRuntime:\s*registerEmbeddedBrowserRuntime/)
  assert.doesNotMatch(source, /startChrome:\s*startChromeOnLaunch/)
})

test('preload exposes native view bounds without arbitrary CDP or Screencast transport', () => {
  const source = read('app/src/preload.js')
  assert.match(source, /setEmbeddedBrowserView:/)
  assert.doesNotMatch(source, /startBrowserWatch:/)
  assert.doesNotMatch(source, /stopBrowserWatch:/)
  assert.doesNotMatch(source, /onBrowserWatchPort:/)
  assert.doesNotMatch(source, /webSocketDebuggerUrl|browser_ws_url|cdp_base_url|target_id|Page\.|Runtime\./)
})

test('renderer IPC contract does not expose private browser bootstrap material', () => {
  const main = read('app/src/main.js')
  const preload = read('app/src/preload.js')
  const publicSources = `${main}\n${preload}`

  assert.doesNotMatch(preload, /MAIN_TOKEN|Crawshrimp-Main-Token|mainToken/)
  assert.doesNotMatch(publicSources, /browser:media-bootstrap/)
  assert.doesNotMatch(publicSources, /ipcRenderer\.invoke\([^)]*webSocketDebuggerUrl/)
  assert.match(main, /mainApiCall\('POST', `\/browser\/bindings\/\$\{encodeURIComponent\(bindingId\)\}\/media-bootstrap`/)
})
