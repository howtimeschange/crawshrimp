const test = require('node:test')
const assert = require('node:assert/strict')

const { createOpaqueTabRefStore } = require('./opaqueTabRefs')

test('issued tab refs expose only opaque public fields and preserve raw target internally', () => {
  const store = createOpaqueTabRefStore({ ttlMs: 1000, now: () => 100, randomBytes: () => Buffer.from('0123456789abcdef') })
  const sender = { id: 'sender-a' }

  const dto = store.issue(sender, {
    id: 'raw-target-123',
    target_id: 'raw-target-123',
    title: 'Seller Center',
    url: 'https://seller.example.test/orders',
    webSocketDebuggerUrl: 'ws://127.0.0.1:9222/devtools/page/raw-target-123',
  })

  assert.deepEqual(Object.keys(dto).sort(), ['tab_ref', 'title', 'url'])
  assert.match(dto.tab_ref, /^tabref_/)
  assert.equal(dto.title, 'Seller Center')
  assert.equal(dto.url, 'https://seller.example.test/orders')
  assert.equal(JSON.stringify(dto).includes('raw-target-123'), false)
  assert.equal(JSON.stringify(dto).includes('9222'), false)

  assert.equal(store.resolve(sender, dto.tab_ref), 'raw-target-123')
})

test('tab refs are sender scoped and expire without leaking target ids in errors', () => {
  let now = 100
  const store = createOpaqueTabRefStore({ ttlMs: 10, now: () => now, randomBytes: () => Buffer.from('fedcba9876543210') })
  const sender = { id: 'sender-a' }
  const otherSender = { id: 'sender-b' }

  const dto = store.issue(sender, { id: 'raw-target-secret', title: 'A', url: 'https://a.test' })

  assert.throws(() => store.resolve(otherSender, dto.tab_ref), /tab reference is invalid or expired/)
  try {
    store.resolve(otherSender, dto.tab_ref)
  } catch (error) {
    assert.equal(String(error.message).includes('raw-target-secret'), false)
    assert.equal(String(error.message).includes(dto.tab_ref), false)
  }

  now = 111
  assert.throws(() => store.resolve(sender, dto.tab_ref), /tab reference is invalid or expired/)
})

test('configured one-shot refs translate only once and owner purge invalidates outstanding refs', () => {
  const store = createOpaqueTabRefStore({ ttlMs: 1000, oneShot: true, now: () => 100, randomBytes: () => Buffer.from('aaaaaaaaaaaaaaaa') })
  const sender = { id: 'sender-a' }

  const dto = store.issue(sender, { target_id: 'target-once', title: 'A', url: 'https://a.test' })

  assert.equal(store.resolve(sender, dto.tab_ref), 'target-once')
  assert.throws(() => store.resolve(sender, dto.tab_ref), /tab reference is invalid or expired/)

  const second = store.issue(sender, { id: 'target-purged', title: 'B', url: 'https://b.test' })
  store.purgeOwner(sender)
  assert.throws(() => store.resolve(sender, second.tab_ref), /tab reference is invalid or expired/)
})

test('refs are bounded per owner and evict the oldest outstanding entries', () => {
  let seed = 0
  const store = createOpaqueTabRefStore({
    ttlMs: 1000,
    maxRefsPerOwner: 2,
    now: () => 100,
    randomBytes: () => Buffer.alloc(16, seed += 1),
  })
  const sender = { id: 'sender-a' }

  const first = store.issue(sender, { id: 'target-1' })
  const second = store.issue(sender, { id: 'target-2' })
  const third = store.issue(sender, { id: 'target-3' })

  assert.equal(store.size(), 2)
  assert.throws(() => store.resolve(sender, first.tab_ref), /tab reference is invalid or expired/)
  assert.equal(store.resolve(sender, second.tab_ref), 'target-2')
  assert.equal(store.resolve(sender, third.tab_ref), 'target-3')

  store.purgeOwner(sender)
  assert.equal(store.size(), 0)
})

test('refs are bounded globally and evict the oldest entry across owners', () => {
  let seed = 10
  const store = createOpaqueTabRefStore({
    ttlMs: 1000,
    maxRefs: 2,
    now: () => 100,
    randomBytes: () => Buffer.alloc(16, seed += 1),
  })
  const ownerA = { id: 'owner-a' }
  const ownerB = { id: 'owner-b' }

  const first = store.issue(ownerA, { id: 'target-a1' })
  const second = store.issue(ownerB, { id: 'target-b1' })
  const third = store.issue(ownerA, { id: 'target-a2' })

  assert.equal(store.size(), 2)
  assert.throws(() => store.resolve(ownerA, first.tab_ref), /tab reference is invalid or expired/)
  assert.equal(store.resolve(ownerB, second.tab_ref), 'target-b1')
  assert.equal(store.resolve(ownerA, third.tab_ref), 'target-a2')
})
