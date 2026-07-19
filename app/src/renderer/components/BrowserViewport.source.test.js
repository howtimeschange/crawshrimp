const assert = require('node:assert/strict')
const { readFileSync } = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const componentPath = path.join(__dirname, 'BrowserViewport.vue')

test('browser control failures are visible next to the control action instead of failing silently', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /v-if="controlError"/)
  assert.match(source, /role="alert"/)
  assert.match(source, /\{\{ controlError \}\}/)
  assert.match(source, /\.control-error\s*\{/)
})

test('browser control expires in the renderer instead of leaving a false controlling state', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /let controlExpiryTimer = null/)
  assert.match(source, /scheduleControlExpiry\(controlLease\.value\)/)
  assert.match(source, /Date\.parse\(String\(lease\?\.expires_at/)
  assert.match(source, /controlLease\.value = null/)
  assert.match(source, /控制已到期，请重新点击“在抓虾内登录”/)
  assert.match(source, /clearTimeout\(controlExpiryTimer\)/)
})

test('a safely paused approval page acquires control after the native surface is live', () => {
  const source = readFileSync(componentPath, 'utf8')

  assert.match(source, /const shouldAutoRequestControl = computed\(\(\) => Boolean\(/)
  assert.match(source, /props\.binding\?\.status === 'awaiting_approval'/)
  assert.match(source, /!controlBusy\.value/)
  assert.match(
    source,
    /watch\(shouldAutoRequestControl, shouldRequest => \{[\s\S]*if \(shouldRequest\) void requestControl\(\)/,
  )
  assert.match(
    source,
    /surfaceStatus\.value = 'live'[\s\S]*if \(shouldAutoRequestControl\.value\) await requestControl\(\)/,
  )
})
