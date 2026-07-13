'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const root = path.resolve(__dirname, '..')

function read(relativePath) {
  return fs.readFileSync(path.join(root, relativePath), 'utf8')
}

test('main exposes watch IPC only through secure trusted handlers', () => {
  const source = read('app/src/main.js')
  assert.match(source, /secureHandle\('browser:start-watch'/)
  assert.match(source, /secureHandle\('browser:stop-watch'/)
  assert.match(source, /secureHandle\('browser:open-real-window'/)
  assert.match(source, /MessageChannelMain/)
  assert.match(source, /senderFrame\.postMessage\('browser:watch-port'/)
  assert.match(source, /render-process-gone/)
  assert.match(source, /did-navigate/)
  assert.match(source, /browserMediaManager\.stopAll\(\)[\s\S]*stopManagedChromeFromState/)
  assert.match(source, /secureHandle\('browser:open-real-window', async \(event, bindingId\) => \{[\s\S]{0,120}browserMediaManager\.assertTrusted\(event\.senderFrame\)/)
  assert.doesNotMatch(source, /browserMediaManager\.beginHandoff\(/)
  assert.doesNotMatch(source, /browserMediaManager\.consumeHandoffLease\(/)
  assert.doesNotMatch(source, /browserMediaManager\.clearHandoffLease\(/)
  assert.match(source, /real-window-handoff/)
  assert.match(source, /Target\.activateTarget/)
  assert.match(source, /Page\.bringToFront/)
  assert.match(source, /activateExactBrowserBindingTarget\(bootstrap\)[\s\S]{0,240}browserMediaManager\.stopMatchingActiveWatch\(safeBindingId, event\.senderFrame\)/)
  assert.doesNotMatch(source, /browser:open-real-window'[\s\S]{0,900}launchChrome\(''\)/)
})

test('preload exposes safe watch controls and port subscription without arbitrary CDP', () => {
  const source = read('app/src/preload.js')
  assert.match(source, /startBrowserWatch:/)
  assert.match(source, /stopBrowserWatch:/)
  assert.match(source, /onBrowserWatchPort:/)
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
