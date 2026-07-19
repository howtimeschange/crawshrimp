'use strict'

const assert = require('node:assert/strict')
const test = require('node:test')

const { BrowserInputRelay, mapCssPointToCdp } = require('./browserInputRelay')

const senderRoutingIds = new Map()

function sender(id) {
  if (!senderRoutingIds.has(id)) senderRoutingIds.set(id, senderRoutingIds.size + 1)
  const routingId = senderRoutingIds.get(id)
  return { id, processId: 1, routingId, frameTreeNodeId: routingId + 1000, isDestroyed: () => false }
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
    lease_seconds: 300,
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

test('relays wheel input through CDP dispatchMouseEvent mouseWheel', async () => {
  const { relay, authorizations } = makeRelay()
  const owner = sender('window-owner')
  const lease = await relay.requestControl({ bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner' }, owner)

  await relay.sendInput(lease.lease_id, {
    type: 'wheel',
    x: 300,
    y: 250,
    canvas: { width: 600, height: 500 },
    deltaX: 4,
    deltaY: 120,
    viewportRevision: 7,
  }, owner)

  assert.equal(authorizations[0][1].method, 'Input.dispatchMouseEvent')
  assert.deepEqual(authorizations[0][1].params, {
    type: 'mouseWheel', x: 300, y: 200, deltaX: 4, deltaY: 120,
  })
  assert.deepEqual(relay.mediaManager.sessions[0].calls[0], [
    'Input.dispatchMouseEvent',
    { type: 'mouseWheel', x: 300, y: 200, deltaX: 4, deltaY: 120 },
  ])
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

test('real-window binding cleanup releases the matching owner lease and closes its CDP session', async () => {
  const { relay, releases } = makeRelay()
  const owner = sender('window-owner')
  const lease = await relay.requestControl({ bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner' }, owner)
  await relay.sendInput(lease.lease_id, {
    type: 'key', typeCode: 'keyDown', key: 'Tab', code: 'Tab', viewportRevision: 7,
  }, owner)

  const result = await relay.releaseForBinding('bb-owned', owner)

  assert.deepEqual(result, { ok: true, released: true })
  assert.deepEqual(releases, [[lease.lease_id, {
    binding_id: 'bb-owned', session_id: 'session-owner', window_id: 'window-owner',
  }]])
  assert.deepEqual(relay.mediaManager.sessions[0].calls.at(-1), ['close'])
  await assert.rejects(() => relay.sendInput(lease.lease_id, { type: 'key' }, owner), /lease/i)
})

test('real-window binding cleanup leaves mismatched bindings and sender frames untouched', async () => {
  const { relay, releases } = makeRelay()
  const owner = sender('window-owner')
  const lease = await relay.requestControl({ bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner' }, owner)

  assert.deepEqual(await relay.releaseForBinding('bb-other', owner), { ok: true, released: false })
  assert.deepEqual(await relay.releaseForBinding('bb-owned', sender('window-other')), { ok: true, released: false })
  assert.equal(relay.leases.has(lease.lease_id), true)
  assert.deepEqual(releases, [])
})

test('native embedded surface can acquire and release a Gateway lease without a Screencast frame or CDP input session', async () => {
  const owner = sender('window-owner')
  const calls = []
  const surfaceRuntime = {
    assertBindingOwner(bindingId, senderFrame) {
      calls.push(['assert-owner', bindingId, senderFrame.id])
    },
    getBindingContext(bindingId, senderFrame) {
      calls.push(['context', bindingId, senderFrame.id])
      return {
        viewportRevision: 3,
        metadata: { deviceWidth: 700, deviceHeight: 600, deviceScaleFactor: 1 },
      }
    },
    grantControl(payload) {
      calls.push(['grant', payload.bindingId, payload.leaseId, payload.expiresAt])
    },
    revokeControl(leaseId, senderFrame) {
      calls.push(['revoke', leaseId, senderFrame.id])
    },
  }
  const relay = new BrowserInputRelay({
    mediaManager: {
      assertBindingOwner() { throw new Error('legacy media manager must not be used') },
      getFrameContext() { throw new Error('legacy media manager must not be used') },
    },
    getSurfaceRuntime: () => surfaceRuntime,
    requestLease: async payload => ({
      lease_id: 'embedded-lease',
      browser_binding_id: payload.binding_id,
      viewport_revision: payload.viewport_revision,
      expires_at: '2099-01-01T00:00:00Z',
      state: 'active',
    }),
    authorizeInput: async () => { throw new Error('native input is not relayed through renderer CDP') },
    releaseLease: async () => ({ state: 'released', resume_required: true }),
  })

  const lease = await relay.requestControl({
    bindingId: 'bb-owned', sessionId: 'session-owner', windowId: 'window-owner',
  }, owner)
  assert.equal(lease.viewport_revision, 3)
  await assert.rejects(
    () => relay.sendInput(lease.lease_id, { type: 'mouse' }, owner),
    /native embedded surface/i,
  )
  await relay.releaseControl(lease.lease_id, owner)

  assert.deepEqual(calls, [
    ['assert-owner', 'bb-owned', 'window-owner'],
    ['context', 'bb-owned', 'window-owner'],
    ['grant', 'bb-owned', 'embedded-lease', '2099-01-01T00:00:00Z'],
    ['revoke', 'embedded-lease', 'window-owner'],
  ])
})
