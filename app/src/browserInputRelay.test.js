'use strict'

const assert = require('node:assert/strict')
const test = require('node:test')

const { BrowserInputRelay, mapCssPointToCdp } = require('./browserInputRelay')

function sender(id) {
  return { id, isDestroyed: () => false }
}

function makeMediaManager() {
  const sessions = []
  return {
    sessions,
    assertBindingOwner(bindingId, owner) {
      assert.equal(bindingId, 'bb-owned')
      assert.equal(owner.id, 'window-owner')
    },
    getFrameContext(bindingId, owner) {
      assert.equal(bindingId, 'bb-owned')
      assert.equal(owner.id, 'window-owner')
      return {
        viewportRevision: 7,
        metadata: { deviceWidth: 1200, deviceHeight: 800, deviceScaleFactor: 2 },
      }
    },
    async openInputSession(bindingId, owner) {
      assert.equal(bindingId, 'bb-owned')
      assert.equal(owner.id, 'window-owner')
      const calls = []
      const session = {
        calls,
        async send(method, params) { calls.push([method, params]) },
        async close() { calls.push(['close']) },
      }
      sessions.push(session)
      return session
    },
  }
}

function makeRelay() {
  const requests = []
  const authorizations = []
  const releases = []
  const relay = new BrowserInputRelay({
    mediaManager: makeMediaManager(),
    requestLease: async payload => {
      requests.push(payload)
      return {
        lease_id: 'bcl-one',
        browser_binding_id: 'bb-owned',
        viewport_revision: 7,
        expires_at: '2026-07-14T00:01:00+00:00',
        state: 'active',
      }
    },
    authorizeInput: async (leaseId, payload) => {
      authorizations.push([leaseId, payload])
      return { lease_id: leaseId, state: 'active' }
    },
    releaseLease: async (leaseId, payload) => {
      releases.push([leaseId, payload])
      return { lease_id: leaseId, state: 'released', resume_required: true }
    },
  })
  return { relay, requests, authorizations, releases }
}

test('maps CSS coordinates through letterboxing and device pixel ratio to CDP CSS pixels', () => {
  assert.deepEqual(
    mapCssPointToCdp({ x: 300, y: 250 }, { width: 600, height: 500 }, {
      deviceWidth: 1200,
      deviceHeight: 800,
      deviceScaleFactor: 2,
    }),
    { x: 300, y: 200, width: 600, height: 400 },
  )
  assert.throws(
    () => mapCssPointToCdp({ x: 300, y: 20 }, { width: 600, height: 500 }, {
      deviceWidth: 1200,
      deviceHeight: 800,
      deviceScaleFactor: 2,
    }),
    /letterbox/i,
  )
})

test('relays only authorized leased mouse input without exposing target connection data', async () => {
  const { relay, requests, authorizations } = makeRelay()
  const owner = sender('window-owner')
  const lease = await relay.requestControl({ bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner' }, owner)

  await relay.sendInput(lease.lease_id, {
    type: 'mouse',
    phase: 'down',
    x: 300,
    y: 250,
    canvas: { width: 600, height: 500 },
    viewportRevision: 7,
  }, owner)

  assert.deepEqual(requests, [{
    binding_id: 'bb-owned', session_id: 'session-owner', window_id: 'window-owner', viewport_revision: 7,
  }])
  assert.deepEqual(authorizations, [[lease.lease_id, {
    binding_id: 'bb-owned',
    session_id: 'session-owner',
    window_id: 'window-owner',
    viewport_revision: 7,
    method: 'Input.dispatchMouseEvent',
    params: { type: 'mousePressed', x: 300, y: 200, button: 'left', buttons: 1, clickCount: 1 },
    viewport: { width: 600, height: 400 },
  }]])
  const serialized = JSON.stringify(lease)
  assert.doesNotMatch(serialized, /target|ws:|websocket|profile|pid|path/i)
  assert.deepEqual(relay.mediaManager.sessions[0].calls, [[
    'Input.dispatchMouseEvent',
    { type: 'mousePressed', x: 300, y: 200, button: 'left', buttons: 1, clickCount: 1 },
  ]])
})

test('rejects arbitrary CDP method payloads, stale frames, and another window before Gateway or CDP use', async () => {
  const { relay, authorizations } = makeRelay()
  const owner = sender('window-owner')
  const lease = await relay.requestControl({ bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner' }, owner)

  await assert.rejects(
    () => relay.sendInput(lease.lease_id, { method: 'Runtime.evaluate' }, owner),
    /input/i,
  )
  await assert.rejects(
    () => relay.sendInput(lease.lease_id, {
      type: 'mouse', phase: 'down', x: 20, y: 20, canvas: { width: 600, height: 500 }, viewportRevision: 8,
    }, owner),
    /viewport/i,
  )
  await assert.rejects(
    () => relay.sendInput(lease.lease_id, {
      type: 'mouse', phase: 'down', x: 20, y: 80, canvas: { width: 600, height: 500 }, viewportRevision: 7,
    }, sender('window-other')),
    /owner/i,
  )
  assert.deepEqual(authorizations, [])
  assert.equal(relay.mediaManager.sessions.length, 0)
})

test('release and sender teardown revoke the authoritative lease and close private CDP sessions', async () => {
  const { relay, releases } = makeRelay()
  const owner = sender('window-owner')
  const lease = await relay.requestControl({ bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner' }, owner)
  await relay.sendInput(lease.lease_id, {
    type: 'key', typeCode: 'keyDown', key: 'Tab', code: 'Tab', viewportRevision: 7,
  }, owner)
  const released = await relay.releaseControl(lease.lease_id, owner)

  assert.equal(released.resume_required, true)
  assert.deepEqual(releases, [[lease.lease_id, {
    binding_id: 'bb-owned', session_id: 'session-owner', window_id: 'window-owner',
  }]])
  assert.deepEqual(relay.mediaManager.sessions[0].calls.at(-1), ['close'])
  await assert.rejects(() => relay.sendInput(lease.lease_id, { type: 'key' }, owner), /lease/i)
})
