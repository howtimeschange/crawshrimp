import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { applyWorkflowMigrations, createD1MigrationTestDatabase, type D1MigrationTestDatabase } from './migration-test-helper'
import type { Env } from '../worker/env'
import worker from '../worker/index'
import { sha256Hex } from '../worker/security/tokens'

const oldTime = '2026-01-01T00:00:00.000Z'
const future = '2099-01-01T00:00:00.000Z'
const batchPath = '/api/ai-image-batches/batch-1'
const imageResult = { id: 'provider-1', status: 'succeeded', data: [{ b64_json: 'aW1hZ2U=' }] }
const runningResult = { id: 'provider-1', status: 'running' }
const payload = { style_id: 1, source_asset_uid: 'source', prompt_text: 'local test', client_request_id: 'test-client-request-0001' }

let db: D1MigrationTestDatabase
let env: Env
const fetchWorker = worker.fetch as unknown as (request: Request, env: Env) => Promise<Response>
const request = (path: string, body?: object) => fetchWorker(new Request(`https://review.test${path}`, {
  method: body === undefined ? 'GET' : 'POST', headers: { cookie: 'cs_session=test-session' },
  body: body === undefined ? undefined : JSON.stringify(body),
}), env)
const submit = (overrides = {}) => request(`${batchPath}/generate-direct`, { ...payload, ...overrides })
const poll = (uid: string) => request(`${batchPath}/generation-requests/${uid}/poll`, {})
const generation = (uid: string) => db.prepare('SELECT * FROM ai_generation_requests WHERE request_uid = ?').bind(uid).first<{
  status: string; upstream_task_json: string; result_asset_uids_json: string; error_message: string
}>()
const audits = async (uid: string) => (await db.prepare('SELECT action FROM audit_logs WHERE resource_id = ? ORDER BY id')
  .bind(uid).all<{ action: string }>()).results.map(row => row.action.replace('jobs.generate_ai_image.direct_', ''))
const seedOldRequest = (uid: string, status = 'finalizing') => db.prepare(
  `INSERT INTO ai_generation_requests (request_uid, batch_uid, style_id, source_asset_uid, prompt_text,
      status, upstream_task_json, created_by, created_at, updated_at) VALUES (?, 'batch-1', 1, 'source', 'old prompt', ?, ?, 1, ?, ?)`,
).bind(uid, status, JSON.stringify(runningResult), oldTime, oldTime).run()

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}

beforeEach(async () => {
  db = await createD1MigrationTestDatabase()
  await applyWorkflowMigrations(db)
  env = { DB: db.database, ASSETS: db.assets, ONE_XM_API_KEY: 'local-test-key', ONE_XM_IMAGE_MAX_POLLS: '0' } as Env
  await db.batch([
    db.prepare("INSERT INTO users (id, email, name, password_hash, created_at, updated_at) VALUES (1, 'test@example.test', 'Test', 'unused', ?, ?)").bind(oldTime, oldTime),
    db.prepare("INSERT OR IGNORE INTO roles (role_key, name, created_at, updated_at) VALUES ('admin', 'Admin', ?, ?)").bind(oldTime, oldTime),
    db.prepare("INSERT INTO user_roles (user_id, role_id, assigned_at) SELECT 1, id, ? FROM roles WHERE role_key = 'admin'").bind(oldTime),
    db.prepare('INSERT INTO sessions (user_id, session_hash, expires_at, created_at) VALUES (1, ?, ?, ?)').bind(await sha256Hex('test-session'), future, oldTime),
    db.prepare("INSERT INTO ai_image_batches (batch_uid, title, created_at, updated_at) VALUES ('batch-1', 'D1 test', ?, ?)").bind(oldTime, oldTime),
    db.prepare("INSERT INTO ai_image_styles (id, batch_uid, style_code) VALUES (1, 'batch-1', 'test-style')"),
    db.prepare(`INSERT INTO ai_image_assets (asset_uid, batch_uid, style_id, kind, status, object_key, filename, created_at, updated_at)
                VALUES ('source', 'batch-1', 1, 'source', 'uploaded', 'source.png', 'source.png', ?, ?)`).bind(oldTime, oldTime),
  ])
  await env.ASSETS.put('source.png', 'fixture', { httpMetadata: { contentType: 'image/png' } })
})

afterEach(async () => {
  vi.unstubAllGlobals()
  await db?.dispose()
})

describe('approval workflow recovery on D1 and R2', () => {
  it('admits one provider submission per client intent and replays the receipt before and after completion', async () => {
    const began = deferred<void>()
    const accepted = deferred<void>()
    const submitKeys: Array<string | null> = []
    vi.stubGlobal('fetch', vi.fn(async (_url, init: RequestInit) => {
      if (init.method === 'GET') return Response.json(imageResult)
      submitKeys.push(new Headers(init.headers).get('idempotency-key'))
      if (submitKeys.length > 1) return Response.json(imageResult)
      began.resolve()
      await accepted.promise
      return Response.json(runningResult, { status: 202 })
    }))
    const first = submit()
    await began.promise
    const repeated = await submit()
    const { request_uid: uid } = await repeated.json<{ request_uid: string }>()
    expect(repeated.status).toBe(202)
    expect((await submit({ prompt_text: 'different input' })).status).toBe(409)
    accepted.resolve()
    expect((await (await first).json<{ request_uid: string }>()).request_uid).toBe(uid)
    expect((await poll(uid)).status).toBe(201)
    const replay = await submit()
    expect(replay.status).toBe(200)
    expect(await replay.json()).toMatchObject({ request_uid: uid, status: 'completed', assets: [{ asset_uid: `cloud-gen-${uid}-1` }] })
    expect(submitKeys).toEqual([uid])
    expect(await audits(uid)).toEqual(['pending', 'poll_complete'])

    const intentional = await submit({ client_request_id: 'test-client-request-0002' })
    const newUid = (await intentional.json<{ request_uid: string }>()).request_uid
    expect(intentional.status).toBe(201)
    expect(submitKeys).toEqual([uid, newUid])
    expect(newUid).not.toBe(uid)
    expect(await audits(newUid)).toEqual(['complete'])
  })

  it('reuses the failed receipt when the provider accepts a POST before its response is lost', async () => {
    const upstream = vi.fn().mockRejectedValueOnce(new Error('provider POST response disconnected'))
    vi.stubGlobal('fetch', upstream)
    const lost = await submit()
    const { request_uid: uid } = await lost.json<{ request_uid: string }>()
    expect(lost.status).toBe(502)
    expect(await generation(uid)).toMatchObject({ status: 'failed' })
    const replay = await submit()
    expect(replay.status).toBe(409)
    expect(await replay.json()).toMatchObject({ request_uid: uid })
    expect(upstream).toHaveBeenCalledTimes(1)
    expect(await audits(uid)).toEqual(['failed'])
  })

  it('returns the D1 winner when a late running response arrives after completion', async () => {
    const uid = 'race'
    await seedOldRequest(uid, 'running')
    const started = deferred<void>()
    const release = deferred<void>()
    const upstream = vi.fn()
      .mockImplementationOnce(async () => {
        started.resolve()
        await release.promise
        return Response.json(runningResult)
      })
      .mockResolvedValueOnce(Response.json(imageResult))
    vi.stubGlobal('fetch', upstream)
    const slow = poll(uid)
    await started.promise
    expect((await poll(uid)).status).toBe(201)
    release.resolve()
    expect(await (await slow).json()).toMatchObject({ status: 'completed', assets: [{ asset_uid: 'cloud-gen-race-1' }] })
    expect(await generation(uid)).toMatchObject({ status: 'completed', result_asset_uids_json: '["cloud-gen-race-1"]' })
    expect(await audits(uid)).toEqual(['poll_complete'])
  })

  it('retries status-transport errors with the original handle and avoids duplicate failure audit', async () => {
    const uid = 'transport'
    await seedOldRequest(uid, 'running')
    const upstream = vi.fn()
      .mockRejectedValueOnce(new Error('temporary status disconnect'))
      .mockRejectedValueOnce(new Error('temporary status disconnect'))
      .mockResolvedValueOnce(Response.json({ status: 'running', poll_after: 2 }))
      .mockResolvedValueOnce(Response.json(imageResult))
    vi.stubGlobal('fetch', upstream)
    expect((await poll(uid)).status).toBe(502)
    expect((await poll(uid)).status).toBe(502)
    expect(await generation(uid)).toMatchObject({ status: 'running', upstream_task_json: JSON.stringify(runningResult) })
    expect((await poll(uid)).status).toBe(202)
    expect((await poll(uid)).status).toBe(201)
    expect(await audits(uid)).toEqual(['poll_failed', 'poll_pending', 'poll_complete'])
    expect(upstream.mock.calls.every(([url, init]) => url.endsWith('/provider-1') && init.method === 'GET')).toBe(true)
  })

  it.each(['failed', 'succeeded'])('ends an expired legacy finalization when upstream returns %s without an image', async status => {
    const uid = `legacy-${status}`
    await seedOldRequest(uid)
    const upstream = vi.fn().mockRejectedValueOnce(new Error('temporary legacy disconnect'))
      .mockResolvedValueOnce(Response.json({ id: 'provider-1', status }))
    vi.stubGlobal('fetch', upstream)
    expect((await poll(uid)).status).toBe(502)
    expect((await generation(uid))?.status).toBe('finalizing')
    expect((await poll(uid)).status).toBe(502)
    expect((await generation(uid))?.status).toBe('failed')
    expect((await poll(uid)).status).toBe(409)
    expect(await audits(uid)).toEqual(['poll_failed', 'poll_failed'])
    expect(upstream).toHaveBeenCalledTimes(2)
  })

  it('reads back a completed recovery when a competing legacy poll reports terminal failure late', async () => {
    const uid = 'legacy-race'
    await seedOldRequest(uid)
    const started = deferred<void>()
    const release = deferred<void>()
    vi.stubGlobal('fetch', vi.fn()
      .mockImplementationOnce(async () => {
        started.resolve()
        await release.promise
        return Response.json({ id: 'provider-1', status: 'failed' })
      })
      .mockResolvedValueOnce(Response.json(imageResult)))
    const late = poll(uid)
    await started.promise
    expect((await poll(uid)).status).toBe(201)
    release.resolve()
    expect(await (await late).json()).toMatchObject({ status: 'completed' })
    expect(await audits(uid)).toEqual(['poll_complete'])
  })

  it('replays a stored image checkpoint after the lease expires and rolls back audit and terminal status together', async () => {
    const upstream = vi.fn().mockResolvedValue(Response.json({ status: 'succeeded', data: imageResult.data }))
    vi.stubGlobal('fetch', upstream)
    await db.exec("CREATE TRIGGER deny_audit BEFORE INSERT ON audit_logs BEGIN SELECT RAISE(ABORT, 'simulated audit failure'); END")
    const response = await submit()
    const { request_uid: uid } = await response.json<{ request_uid: string }>()
    expect(response.status).toBe(502)
    expect((await generation(uid))?.status).toBe('finalizing')
    expect(await db.prepare('SELECT COUNT(*) AS total FROM approval_events').first('total')).toBe(0)
    await db.exec('DROP TRIGGER deny_audit')
    expect((await poll(uid)).status).toBe(202)
    await db.prepare('UPDATE ai_generation_requests SET updated_at = ? WHERE request_uid = ?').bind(oldTime, uid).run()
    const outcomes = await Promise.all([poll(uid), poll(uid)])
    expect(outcomes.map(outcome => outcome.status)).toContain(201)
    expect(upstream).toHaveBeenCalledTimes(1)
    expect(await audits(uid)).toEqual(['poll_complete'])
    expect(await db.prepare('SELECT COUNT(*) AS total FROM approval_events').first('total')).toBe(1)
    expect(await db.prepare("SELECT COUNT(*) AS total FROM ai_image_assets WHERE kind = 'ai'").first('total')).toBe(1)
  })

  it('keeps receipt fields private in batch detail', async () => {
    const uid = 'test-private-receipt'
    const marker = 'INTERNAL_PLACEHOLDER_MARKER'
    await seedOldRequest(uid, 'running')
    await db.prepare('UPDATE ai_generation_requests SET upstream_task_json = ?, request_meta_json = ? WHERE request_uid = ?')
      .bind(JSON.stringify({ poll_url: `https://internal.example.test/${marker}/status`, nested: { internal: marker } }),
        JSON.stringify({ model: 'gpt-image-2', internal_receipt: marker }), uid).run()

    const response = await request(batchPath)
    expect(response.status).toBe(200)
    const raw = await response.text()
    expect(raw).not.toMatch(/INTERNAL_PLACEHOLDER_MARKER|internal\.example\.test|upstream_task|request_meta_json|internal_receipt/)
    expect(JSON.parse(raw).batch.generation_requests).toEqual([expect.objectContaining({
      request_uid: uid, status: 'running', request_meta: { model: 'gpt-image-2' }, result_asset_uids: [],
    })])
  })

  it('persists Gemini slots before a later failure and retries only the failed slot', async () => {
    env.SEMIR_IMAGE_GEMINI_API_KEY = 'mock-key'
    const allowSecond = deferred<void>()
    const secondBegan = deferred<void>()
    const upstream = vi.fn()
      .mockImplementationOnce(async () => geminiImage('first'))
      .mockImplementationOnce(async () => {
        secondBegan.resolve()
        await allowSecond.promise
        return Response.json({ error: { message: 'invalid parameter' } }, { status: 400 })
      })
      .mockImplementationOnce(async () => geminiImage('second'))
    vi.stubGlobal('fetch', upstream)
    const body = { model: 'semir/gemini-3-pro-image-preview', count: 2 }
    const starting = submit(body)
    await secondBegan.promise
    const replay = await submit(body)
    const { request_uid: uid } = await replay.json<{ request_uid: string }>()
    expect(await (await request(`/api/assets/cloud-gen-${uid}-1/download`)).text()).toBe('first')
    expect(await (await poll(uid)).json()).toMatchObject({ status: 'running', assets: [{ asset_uid: `cloud-gen-${uid}-1` }] })
    allowSecond.resolve()
    expect(await (await starting).json()).toMatchObject({ status: 'partial', retryable_count: 1 })
    const retried = await request(`${batchPath}/generate-direct`, { retry_request_uid: uid })
    expect(await retried.json()).toMatchObject({ status: 'completed', assets: [
      { asset_uid: `cloud-gen-${uid}-1` }, { asset_uid: `cloud-gen-${uid}-2` },
    ] })
    expect(await (await request(`/api/assets/cloud-gen-${uid}-1/download`)).text()).toBe('first')
    expect(await (await request(`/api/assets/cloud-gen-${uid}-2/download`)).text()).toBe('second')
    expect(upstream).toHaveBeenCalledTimes(3)
  })

  it('keeps long synchronous Gemini slots alive across secondary page polling', async () => {
    env.WOKA_IMAGE_API_KEY = 'mock-key'
    const allowSecond = deferred<void>()
    const secondBegan = deferred<void>()
    const upstream = vi.fn().mockImplementationOnce(async () => geminiImage('first'))
      .mockImplementationOnce(async () => {
        secondBegan.resolve()
        await allowSecond.promise
        return geminiImage('second')
      })
    vi.stubGlobal('fetch', upstream)
    const body = { model: 'woka/gemini-3.1-flash-image-preview', count: 2 }
    const starting = submit(body)
    await secondBegan.promise
    const { request_uid: uid } = await (await submit(body)).json<{ request_uid: string }>()
    const sixMinutesAgo = new Date(Date.now() - 6 * 60_000).toISOString()
    await db.prepare('UPDATE ai_generation_requests SET updated_at = ? WHERE request_uid = ?').bind(sixMinutesAgo, uid).run()
    const progress = await poll(uid)
    expect(progress.status).toBe(202)
    expect(await progress.json()).toMatchObject({ status: 'running' })
    allowSecond.resolve()
    expect(await (await starting).json()).toMatchObject({ status: 'completed', assets: [
      { asset_uid: `cloud-gen-${uid}-1` }, { asset_uid: `cloud-gen-${uid}-2` },
    ] })
    expect(upstream).toHaveBeenCalledTimes(2)
  })

  it('recovers paid compatible Gemini output after the immediate D1 write fails', async () => {
    env.SEMIR_IMAGE_GEMINI_API_KEY = 'mock-key'
    const upstream = vi.fn().mockImplementation(async () => geminiImage('paid'))
    vi.stubGlobal('fetch', upstream)
    const body = { model: 'semir/gemini-3-pro-image-preview', count: 1 }
    await db.exec("CREATE TRIGGER deny_slot_assets BEFORE INSERT ON ai_image_assets WHEN NEW.kind = 'ai' BEGIN SELECT RAISE(ABORT, 'simulated D1 failure'); END")
    expect((await submit(body)).status).toBe(502)
    await db.exec('DROP TRIGGER deny_slot_assets')
    const { request_uid: uid } = await (await submit(body)).json<{ request_uid: string }>()
    expect(await (await poll(uid)).json()).toMatchObject({ status: 'completed', assets: [{ asset_uid: `cloud-gen-${uid}-1` }] })
    expect(await (await request(`/api/assets/cloud-gen-${uid}-1/download`)).text()).toBe('paid')
    expect(upstream).toHaveBeenCalledTimes(1)
  })

  it('renews the Gemini coordinator between slow definitive failures and the last queued slot', async () => {
    env.SEMIR_IMAGE_GEMINI_API_KEY = 'mock-key'
    let calls = 0
    vi.stubGlobal('fetch', vi.fn(async () => {
      calls += 1
      if (calls > 4) return geminiImage('fifth')
      // Age the previous lease while this slot is in flight. Its terminal write must renew it.
      await db.prepare('UPDATE ai_generation_requests SET slot_worker_expires_at = ?, updated_at = ?').bind(oldTime, oldTime).run()
      return Response.json({ error: { message: 'invalid parameter' } }, { status: 400 })
    }))
    const fourthFailed = deferred<void>()
    const resume = deferred<void>()
    const original = env.DB
    let paused = false
    env.DB = {
      prepare: original.prepare.bind(original),
      async batch(statements: D1PreparedStatement[]) {
        const result = await original.batch(statements)
        if (!paused && await db.prepare("SELECT COUNT(*) FROM ai_generation_slots WHERE status = 'failed'").first<number>('COUNT(*)') === 4) {
          paused = true
          fourthFailed.resolve()
          await resume.promise
        }
        return result
      },
    } as D1Database
    const body = { model: 'semir/gemini-3-pro-image-preview', count: 5 }
    const started = submit(body)
    await fourthFailed.promise
    const { request_uid: uid } = await (await submit(body)).json<{ request_uid: string }>()
    await db.prepare('UPDATE ai_generation_requests SET updated_at = ? WHERE request_uid = ?').bind(oldTime, uid).run()
    try {
      expect(await (await poll(uid)).json()).toMatchObject({ status: 'running', retryable_count: 5 })
      const deadline = await db.prepare('SELECT slot_worker_expires_at FROM ai_generation_requests WHERE request_uid = ?').bind(uid)
        .first<string>('slot_worker_expires_at')
      expect(Date.parse(deadline!)).toBeGreaterThan(Date.now())
    } finally {
      resume.resolve()
    }
    expect(await (await started).json()).toMatchObject({ status: 'partial', assets: [{ asset_uid: `cloud-gen-${uid}-5` }] })
    expect(calls).toBe(5)
  })

  it('reclaims an expired coordinator without resubmitting an unknown slot and keeps its late result', async () => {
    env.SEMIR_IMAGE_GEMINI_API_KEY = 'mock-key'
    const began = deferred<void>()
    const late = deferred<void>()
    const upstream = vi.fn().mockImplementationOnce(async () => {
      began.resolve()
      await late.promise
      return geminiImage('first')
    }).mockImplementationOnce(async () => geminiImage('second'))
    vi.stubGlobal('fetch', upstream)
    const body = { model: 'semir/gemini-3-pro-image-preview', count: 2 }
    const oldWorker = submit(body)
    await began.promise
    const { request_uid: uid } = await (await submit(body)).json<{ request_uid: string }>()
    await db.batch([
      db.prepare('UPDATE ai_generation_requests SET slot_worker_expires_at = ? WHERE request_uid = ?').bind(oldTime, uid),
      db.prepare("UPDATE ai_generation_slots SET lease_expires_at = ? WHERE request_uid = ? AND status = 'running'").bind(oldTime, uid),
    ])
    try {
      expect(await (await poll(uid)).json()).toMatchObject({ status: 'unknown', unknown_count: 1, retryable_count: 1 })
      expect(await (await request(`${batchPath}/generate-direct`, { retry_request_uid: uid })).json()).toMatchObject({
        status: 'partial', assets: [{ asset_uid: `cloud-gen-${uid}-2` }],
      })
    } finally {
      late.resolve()
    }
    expect(await (await oldWorker).json()).toMatchObject({ status: 'completed' })
    expect(await (await request(`/api/assets/cloud-gen-${uid}-1/download`)).text()).toBe('first')
    expect(await (await request(`/api/assets/cloud-gen-${uid}-2/download`)).text()).toBe('second')
    expect(upstream).toHaveBeenCalledTimes(2)
  })

  it('guards reviews until upload and resumes only missing uploads, preserving prior decisions and old versions', async () => {
    await seedMachine()
    await db.prepare("UPDATE ai_image_batches SET source_machine_id = 'submit-machine' WHERE batch_uid = 'batch-1'").run()
    const first = { asset_uid: 'image-1', kind: 'ai', filename: 'one.png', content_hash: await sha256Hex('one') }
    const second = { asset_uid: 'image-2', kind: 'ai', filename: 'two.png', content_hash: await sha256Hex('two') }
    const sync = (...assets: object[]) => machineRequest('/api/ai-image-batches/sync', {
      batch_uid: 'batch-1', title: 'Sync', styles: [{ style_code: 'test-style', assets }],
    })
    expect(await (await sync(first, second)).json()).toMatchObject({ pending_uploads: [first, second].map(({ asset_uid, content_hash }) => ({ asset_uid, content_hash })) })
    expect((await decision(first.asset_uid, 'approved')).status).toBe(409)
    expect(await (await request(batchPath)).json()).toMatchObject({
      batch: { styles: [expect.objectContaining({ assets: expect.arrayContaining([
        expect.objectContaining({ asset_uid: first.asset_uid, status: 'planned', upload_ready: false }),
      ]) })] },
    })
    bufferTestUploads()
    const firstUpload = await upload(first, 'one')
    expect(firstUpload.status).toBe(200)
    expect((await decision(first.asset_uid, 'rejected')).status).toBe(200)
    expect((await upload(first, 'legacy replay sends a body')).status).toBe(200)
    expect(await (await request('/api/assets/image-1/download')).text()).toBe('one')
    expect(await (await sync(first, second)).json()).toMatchObject({ pending_uploads: [{ asset_uid: second.asset_uid, content_hash: second.content_hash }] })
    expect((await decision(second.asset_uid, 'approved')).status).toBe(409)
    expect((await upload(second, 'invalid bytes')).status).toBe(400)
    expect((await upload(second, 'two')).status).toBe(200)
    expect((await decision(second.asset_uid, 'approved')).status).toBe(200)
    expect(await (await machineRequest(`${batchPath}/sync-complete`, { assets: [] })).json()).toMatchObject({ status: 'ready_to_submit' })
    expect(await db.prepare("SELECT status FROM ai_image_assets WHERE asset_uid = 'image-1'").first('status')).toBe('rejected')

    const changed = { ...first, content_hash: await sha256Hex('changed') }
    expect(await (await sync(changed, second)).json()).toMatchObject({ pending_uploads: [{ asset_uid: changed.asset_uid, content_hash: changed.content_hash }] })
    expect((await decision(changed.asset_uid, 'approved', 1)).status).toBe(409)
    expect((await upload(changed, 'changed')).status).toBe(200)
    expect((await decision(changed.asset_uid, 'approved', 2)).status).toBe(200)
    expect(await (await request('/api/assets/image-1/download')).text()).toBe('changed')
    expect(await (await env.ASSETS.get((await firstUpload.json<{ object_key: string }>()).object_key))?.text()).toBe('one')
    const event = await db.prepare("SELECT payload_json FROM approval_events WHERE event_type = 'asset.content_version_replaced'").first<string>('payload_json')
    expect(JSON.parse(event!)).toMatchObject({ previous_version: 1, previous_decision: 'rejected', version: 2 })
  })

  it('reads migrated and changed R2 objects before approval and lets the source machine restore reviewed bytes', async () => {
    await seedMachine()
    await db.prepare("UPDATE ai_image_batches SET source_machine_id = 'submit-machine', status = 'ready_to_submit' WHERE batch_uid = 'batch-1'").run()
    const key = 'batches/batch-1/ai/missing.png'
    const asset = { asset_uid: 'missing', kind: 'ai', filename: 'missing.png', content_hash: await sha256Hex('reviewed bytes') }
    await db.prepare(`INSERT INTO ai_image_assets (asset_uid, batch_uid, style_id, kind, status, object_key, filename, content_hash, created_at, updated_at)
      VALUES (?, 'batch-1', 1, 'ai', 'approved', ?, ?, ?, ?, ?)`).bind(asset.asset_uid, key, asset.filename, asset.content_hash, oldTime, oldTime).run()
    const ready = async () => {
      const detail = await (await request(batchPath)).json<{batch: {styles: {assets: {asset_uid: string; upload_ready: boolean}[]}[]}}>()
      return detail.batch.styles[0].assets.find(a => a.asset_uid === asset.asset_uid)?.upload_ready
    }
    expect(await ready()).toBe(false)
    expect(await (await request(batchPath)).json()).toMatchObject({batch: {status: 'pending_review'}})
    expect(await (await machineRequest(`${batchPath}/sync-complete`, {})).json()).toMatchObject({status: 'pending_review'})
    expect((await request('/api/assets/missing/download')).status).toBe(404)
    expect((await decision(asset.asset_uid, 'approved')).status).toBe(409)
    bufferTestUploads()
    expect((await upload(asset, 'reviewed bytes')).status).toBe(200)
    expect(await ready()).toBe(true)
    expect(await db.prepare("SELECT status FROM ai_image_assets WHERE asset_uid = 'missing'").first('status')).toBe('approved')
    expect(await (await machineRequest(`${batchPath}/sync-complete`, {})).json()).toMatchObject({status: 'ready_to_submit'})
    await db.assets.put(key, 'unexpected bytes')
    expect(await ready()).toBe(false)
    expect((await request('/api/assets/missing/download')).status).toBe(409)
    expect((await decision(asset.asset_uid, 'approved')).status).toBe(409)
    expect((await upload(asset, 'reviewed bytes')).status).toBe(200)
    expect(await (await request('/api/assets/missing/download')).text()).toBe('reviewed bytes')
    expect(await ready()).toBe(true)
  })

  it('checks a large batch using R2 listings and respects individual legacy ETags', async () => {
    const prefix = 'batches/batch-1/ai/'
    const rows = Array.from({ length: 34 }, (_, i) => (`large-${i}`))
    await db.batch(rows.map(uid => db.prepare(`INSERT INTO ai_image_assets
      (asset_uid, batch_uid, style_id, kind, status, object_key, filename, uploaded_etag, created_at, updated_at)
      VALUES (?, 'batch-1', 1, 'ai', 'approved', ?, ?, ?, ?, ?)`).bind(uid, prefix + uid, uid, uid === 'large-1' ? 'outdated' : null, oldTime, oldTime)))
    await db.assets.put(prefix + 'large-0', 'present')
    await db.assets.put(prefix + 'large-1', 'different bytes')
    const list = vi.fn(db.assets.list.bind(db.assets))
    const head = vi.fn(db.assets.head.bind(db.assets))
    env.ASSETS = { list, head } as unknown as R2Bucket
    const detail = await (await request(batchPath)).json<{batch: {styles: {assets: {asset_uid: string; upload_ready: boolean}[]}[]}}>()
    expect(detail.batch.styles[0].assets.filter(a => a.upload_ready).map(a => a.asset_uid)).toEqual(['source', 'large-0'])
    expect(list).toHaveBeenCalledTimes(1)
    expect(head).toHaveBeenCalledTimes(1)
  })

  it('verifies migrated registered hashes, preserves the previous reviewed file and pins matching versions', async () => {
    await seedMachine()
    await db.prepare("UPDATE ai_image_batches SET source_machine_id = 'submit-machine' WHERE batch_uid = 'batch-1'").run()
    const newBytes = 'latest registered file'
    const oldKey = 'batches/batch-1/ai/legacy.png'
    const hash = await sha256Hex(newBytes)
    const asset = { asset_uid: 'legacy', kind: 'ai', filename: 'legacy.png', content_hash: hash }
    const insert = (uid: string, key: string, hash: string, meta = '{}') => db.prepare(`INSERT INTO ai_image_assets
      (asset_uid, batch_uid, style_id, kind, status, object_key, filename, content_hash, meta_json, created_at, updated_at)
      VALUES (?, 'batch-1', 1, 'ai', 'approved', ?, 'legacy.png', ?, ?, ?, ?)`).bind(uid, key, hash, meta, oldTime, oldTime).run()
    await insert(asset.asset_uid, oldKey, hash)
    await db.assets.put(oldKey, 'previous file')
    const matchingKey = 'batches/batch-1/ai/matching.png'
    await insert('matching', matchingKey, hash)
    const matching = await db.assets.put(matchingKey, newBytes)
    const directKey = 'batches/batch-1/ai/cloud-gen-old-1.png'
    await insert('cloud-gen-old-1', directKey, await sha256Hex('data:image/webp;base64,' + btoa(newBytes)),
      JSON.stringify({ direct_cloud_generation: true, request_uid: 'old' }))
    const generated = await db.assets.put(directKey, newBytes, { httpMetadata: { contentType: 'image/webp' } })
    const revisionBefore = await db.prepare("SELECT review_revision FROM ai_image_batches WHERE batch_uid = 'batch-1'").first('review_revision')

    expect((await request('/api/assets/legacy/download')).status).toBe(409)
    expect((await decision('legacy', 'approved')).status).toBe(409)
    const detail = await (await request(batchPath)).json<{batch: {review_revision: number; styles: {assets: {asset_uid: string; upload_ready: boolean}[]}[]}}>()
    expect(detail.batch.styles[0].assets.filter(a => a.upload_ready).map(a => a.asset_uid)).toEqual(['source', 'matching', 'cloud-gen-old-1'])
    expect(detail.batch.review_revision).toBe(revisionBefore)
    expect(await db.prepare("SELECT review_revision FROM ai_image_batches WHERE batch_uid = 'batch-1'").first('review_revision')).toBe(revisionBefore)
    expect(await db.prepare("SELECT uploaded_etag FROM ai_image_assets WHERE asset_uid = 'matching'").first('uploaded_etag')).toBe(matching!.etag)
    expect(await db.prepare("SELECT uploaded_etag FROM ai_image_assets WHERE asset_uid = 'cloud-gen-old-1'").first('uploaded_etag')).toBe(generated.etag)
    bufferTestUploads()
    const sync = await machineRequest('/api/ai-image-batches/sync', {
      batch_uid: 'batch-1', title: 'Sync', styles: [{ style_code: 'test-style', assets: [asset] }],
    })
    expect(await sync.json()).toMatchObject({ pending_uploads: [{ asset_uid: 'legacy', content_hash: hash }] })
    expect((await upload(asset, newBytes)).status).toBe(200)
    expect(await (await request('/api/assets/legacy/download')).text()).toBe(newBytes)
    expect(await (await db.assets.get(oldKey))?.text()).toBe('previous file')
    expect(await db.prepare("SELECT status, content_version FROM ai_image_assets WHERE asset_uid = 'legacy'").first())
      .toEqual({ status: 'uploaded', content_version: 2 })
    expect((await decision('legacy', 'approved', 1)).status).toBe(409)
    expect((await decision('legacy', 'approved', 2)).status).toBe(200)
    const firstReadKey = 'batches/batch-1/ai/first-read.png'
    await insert('first-read', firstReadKey, hash)
    await db.assets.put(firstReadKey, newBytes)
    const firstRead = await (await request(batchPath)).json<{ batch: { review_revision: number } }>()
    expect((await request(`${batchPath}/submit`, { machine_id: 'submit-machine', review_revision: firstRead.batch.review_revision })).status).toBe(201)
  })

  it('atomically activates uploads with their index and heals migrated index gaps for both sync clients', async () => {
    await seedMachine()
    await db.prepare("UPDATE ai_image_batches SET source_machine_id = 'submit-machine' WHERE batch_uid = 'batch-1'").run()
    const asset = { asset_uid: 'index-missing', kind: 'ai', filename: 'fixture.png', content_hash: await sha256Hex('fixture') }
    const sync = async () => (await machineRequest('/api/ai-image-batches/sync', {
      batch_uid: 'batch-1', title: 'Sync', styles: [{ style_code: 'test-style', assets: [asset] }],
    })).json<{pending_uploads: {asset_uid: string}[]}>()
    const indexCount = () => db.prepare("SELECT COUNT(*) AS n FROM image_resources WHERE asset_uid = 'index-missing'").first<number>('n')
    bufferTestUploads()
    await sync()
    await db.prepare("CREATE TRIGGER deny_index BEFORE INSERT ON image_resources BEGIN SELECT RAISE(ABORT, 'fixture insert failed'); END").run()
    await expect(upload(asset, 'fixture')).rejects.toThrow('fixture insert failed')
    expect(await db.prepare("SELECT status FROM ai_image_assets WHERE asset_uid = 'index-missing'").first('status')).toBe('planned')
    expect(await indexCount()).toBe(0)
    await db.exec('DROP TRIGGER deny_index')
    expect((await sync()).pending_uploads).toEqual([expect.objectContaining({ asset_uid: asset.asset_uid })])
    expect((await upload(asset, 'fixture')).status).toBe(200)
    expect(await indexCount()).toBe(1)
    await db.prepare("DELETE FROM image_resources WHERE asset_uid = 'index-missing'").run()
    expect((await sync()).pending_uploads).toEqual([])
    expect(await indexCount()).toBe(1)
    await db.prepare("DELETE FROM image_resources WHERE asset_uid = 'index-missing'").run()
    expect((await upload(asset, 'unused body on unchanged legacy replay')).status).toBe(200)
    expect(await indexCount()).toBe(1)
    expect(await (await request('/api/assets/index-missing/download')).text()).toBe('fixture')
  })

  it('serializes rejection against enqueue and requeues cancelled work through claim and completion', async () => {
    await seedMachine()
    await db.prepare(`INSERT INTO ai_image_assets (asset_uid, batch_uid, style_id, kind, status, object_key, filename, created_at, updated_at)
      VALUES ('reviewed', 'batch-1', 1, 'ai', 'approved', 'test/reviewed.png', 'reviewed.png', ?, ?)`).bind(oldTime, oldTime).run()
    await env.ASSETS.put('test/reviewed.png', 'approved image')
    const revised = await db.prepare("SELECT review_revision FROM ai_image_batches WHERE batch_uid = 'batch-1'").first<number>('review_revision')
    const beforeInsert = deferred<void>()
    const continueInsert = deferred<void>()
    const original = env.DB
    env.DB = {
      batch: original.batch.bind(original),
      prepare(sql: string) {
        const statement = original.prepare(sql)
        if (!sql.includes("SELECT ?, ?, 'submit_tmall_material_test'")) return statement
        return {
          bind(...values: unknown[]) {
            const bound = statement.bind(...values)
            return { run: async () => { beforeInsert.resolve(); await continueInsert.promise; return bound.run() } }
          },
        }
      },
    } as D1Database
    const enqueue = (review_revision?: number | null) => request(`${batchPath}/submit`, { machine_id: 'submit-machine', review_revision })
    const racing = enqueue(revised)
    await beforeInsert.promise
    expect((await decision('reviewed', 'rejected')).status).toBe(200)
    continueInsert.resolve()
    expect(await (await racing).json()).toMatchObject({ code: 'batch_review_changed' })
    env.DB = original
    expect(await db.prepare('SELECT COUNT(*) AS count FROM dispatch_jobs').first('count')).toBe(0)
    expect((await decision('reviewed', 'approved')).status).toBe(200)
    const queued = await enqueue()
    expect(queued.status).toBe(201)
    const { job } = await queued.json<{ job: { job_uid: string } }>()
    expect((await decision('reviewed', 'rejected')).status).toBe(409)
    expect(await (await request(`/api/jobs/${job.job_uid}/cancel`, {})).json()).toMatchObject({ status: 'cancelled', cancel_requested: true })
    expect((await enqueue()).status).toBe(201)
    expect(await db.prepare('SELECT status, attempt_count, cancel_requested, lease_id FROM dispatch_jobs').first()).toMatchObject({
      status: 'queued', attempt_count: 0, cancel_requested: 0, lease_id: null,
    })
    const claimed = await machineRequest('/api/machines/jobs/claim', { submit_checkpoint_version: 1 })
    const { job: leased } = await claimed.json<{ job: { job_uid: string; lease_id: string } }>()
    expect(leased.job_uid).toBe(job.job_uid)
    expect(await (await request(`/api/jobs/${job.job_uid}/cancel`, {})).json()).toMatchObject({ status: 'cancel_requested' })
    expect((await enqueue()).status).toBe(200)
    expect((await machineRequest(`/api/jobs/${job.job_uid}/fail`, { lease_id: leased.lease_id, status: 'cancelled' })).status).toBe(200)
    expect((await enqueue()).status).toBe(201)
    const { job: renewed } = await (await machineRequest('/api/machines/jobs/claim', { submit_checkpoint_version: 1 })).json<{ job: { job_uid: string; lease_id: string } }>()
    expect(renewed.job_uid).toBe(job.job_uid)
    expect(renewed.lease_id).not.toBe(leased.lease_id)
    expect((await reportCheckpoint(renewed, 1, 'succeeded', 'platform-1')).status).toBe(200)
    expect((await machineRequest(`/api/jobs/${job.job_uid}/complete`, { lease_id: renewed.lease_id, result: { submitted: 1 } })).status).toBe(200)
    expect(await db.prepare("SELECT status FROM ai_image_batches WHERE batch_uid = 'batch-1'").first('status')).toBe('submitted')
  })

  it('resolves the latest version from a published library with 101 enabled templates and limit=1', async () => {
    await db.prepare("INSERT INTO prompt_libraries (id, name, scenario, status, created_at, updated_at) VALUES (1, 'test', 'test', 'published', ?, ?)").bind(oldTime, oldTime).run()
    for (const version of [1, 2]) {
      await db.batch(Array.from({ length: 101 }, (_, index) => {
        const id = index + 1
        return version === 1
          ? db.prepare("INSERT INTO prompt_templates (id, library_id, group_name, field_name, prompt_text, updated_at) VALUES (?, 1, 'test', 'field', 'draft', ?)").bind(id, oldTime)
          : db.prepare("INSERT INTO prompt_template_versions (template_id, version_no, snapshot_json, created_at) VALUES (?, 1, ?, ?)")
            .bind(id, JSON.stringify({ prompt_text: `published-${id}` }), oldTime)
      }))
    }
    await db.prepare("INSERT INTO prompt_template_versions (template_id, version_no, snapshot_json, created_at) VALUES (1, 2, ?, ?)")
      .bind(JSON.stringify({ prompt_text: 'newest' }), oldTime).run()
    await db.batch([
      db.prepare(`INSERT INTO task_machines (machine_id, machine_name, fingerprint_hash, auth_status, capabilities_json, registered_at, updated_at)
                  VALUES ('prompt-machine', 'Test machine', 'fingerprint', 'active', '["generate_ai_image"]', ?, ?)`).bind(oldTime, oldTime),
      db.prepare("INSERT INTO machine_tokens (machine_id, token_hash, issued_at) VALUES ('prompt-machine', ?, ?)")
        .bind(await sha256Hex('test-machine-token'), oldTime),
    ])
    const path = '/api/prompt-libraries/1/resolved?limit=1'
    const replies = await Promise.all([
      request(path),
      fetchWorker(new Request(`https://review.test${path}`, { headers: { authorization: 'Bearer test-machine-token' } }), env),
    ])
    for (const reply of replies) {
      expect(reply.status).toBe(200)
      expect(await reply.json()).toMatchObject({ templates: [{ template_id: 1, prompt_text: 'newest' }] })
    }
  })
})


function geminiImage(bytes: string): Response {
  return Response.json({ candidates: [{ content: { parts: [
    { inlineData: { mimeType: 'image/png', data: btoa(bytes) } },
  ] } }] })
}

function bufferTestUploads() {
  const r2 = db.assets
  env.ASSETS = {
    head: r2.head.bind(r2),
    get: r2.get.bind(r2),
    list: r2.list.bind(r2),
    async put(key: string, bytes: ArrayBuffer | ReadableStream, options?: R2PutOptions) {
      return r2.put(key, bytes instanceof ReadableStream ? await new Response(bytes).arrayBuffer() : bytes, options)
    },
  } as R2Bucket
}

function machineRequest(path: string, data: object | string, method = 'POST', machineId = 'submit-machine') {
  return fetchWorker(new Request(`https://review.test${path}`, {
    method, headers: { authorization: `Bearer ${machineId}-token`, 'content-type': method === 'PUT' ? 'image/png' : 'application/json' },
    body: typeof data === 'string' ? data : JSON.stringify(data),
  }), env)
}

function decision(uid: string, value: string, content_version?: number) {
  return fetchWorker(new Request(`https://review.test${batchPath}/assets/${uid}/decision`, {
    method: 'PATCH', headers: { cookie: 'cs_session=test-session' },
    body: JSON.stringify({ decision: value, content_version }),
  }), env)
}

async function seedMachine(machineId = 'submit-machine') {
  await db.batch([
    db.prepare(`INSERT INTO task_machines (machine_id, machine_name, fingerprint_hash, auth_status, health, capabilities_json, last_seen_at, registered_at, updated_at)
      VALUES (?, 'Submit', ?, 'active', 'online_idle', '["submit_tmall_material_test"]', ?, ?, ?)`)
      .bind(machineId, `${machineId}-fingerprint`, new Date().toISOString(), oldTime, oldTime),
    db.prepare("INSERT INTO machine_tokens (machine_id, token_hash, issued_at) VALUES (?, ?, ?)")
      .bind(machineId, await sha256Hex(`${machineId}-token`), oldTime),
  ])
}

async function upload(asset: object, contents: string) {
  const planned = await machineRequest('/api/assets/presign', { ...asset, batch_uid: 'batch-1', style_id: 1 })
  expect(planned.status).toBe(200)
  const { upload_url } = await planned.json<{ upload_url: string }>()
  return machineRequest(upload_url, contents, 'PUT')
}

interface SubmitLease {
  job_uid: string
  lease_id: string
  payload: { submit_plan: { assets: Array<{ kind: string; asset_uid: string }>; styles: unknown[]; completed_styles: unknown[] } }
}

const enqueueSubmit = (machineId = 'submit-machine') => request(batchPath + '/submit', { machine_id: machineId })
const claimSubmit = async (machineId = 'submit-machine') =>
  (await (await machineRequest('/api/machines/jobs/claim', { submit_checkpoint_version: 1 }, 'POST', machineId)).json<{ job: SubmitLease }>()).job

function reportCheckpoint(lease: Pick<SubmitLease, 'job_uid' | 'lease_id'>, style_id: number, status: string, task_id = '', evidence = {}, machineId = 'submit-machine') {
  return machineRequest(`/api/jobs/${lease.job_uid}/progress`, {
    lease_id: lease.lease_id, result: { tmall_submit_checkpoint: { style_id, status, task_id, evidence } },
  }, 'POST', machineId)
}

async function seedApprovedStyle(styleId: number) {
  if (styleId === 1) {
    await db.prepare("UPDATE ai_image_styles SET item_id = '1001' WHERE id = 1").run()
  } else {
    await db.prepare("INSERT INTO ai_image_styles (id,batch_uid,style_code,item_id) VALUES (?, 'batch-1', ?, ?)")
      .bind(styleId, `style-${styleId}`, String(1000 + styleId)).run()
    await db.prepare(`INSERT INTO ai_image_assets (asset_uid,batch_uid,style_id,kind,status,object_key,filename,created_at,updated_at)
      VALUES (?, 'batch-1', ?, 'source', 'uploaded', ?, 'source.png', ?, ?)`)
      .bind(`source-${styleId}`, styleId, `source-${styleId}`, oldTime, oldTime).run()
    await env.ASSETS.put(`source-${styleId}`, 'source')
  }
  const uid = `approved-${styleId}`
  await db.prepare(`INSERT INTO ai_image_assets (asset_uid,batch_uid,style_id,kind,status,object_key,filename,created_at,updated_at)
    VALUES (?, 'batch-1', ?, 'ai', 'approved', ?, 'approved.png', ?, ?)`)
    .bind(uid, styleId, uid, oldTime, oldTime).run()
  await env.ASSETS.put(uid, 'approved')
}

it.each([
  { nextMachine: 'submit-machine', secondStatus: 'failed' },
  { nextMachine: 'submit-machine', secondStatus: 'unknown' },
  { nextMachine: 'replacement-machine', secondStatus: 'unknown' },
])('resumes a partial Tmall batch on $nextMachine with $secondStatus work without replaying successes', async ({ nextMachine, secondStatus }) => {
  await seedMachine()
  if (nextMachine !== 'submit-machine') await seedMachine(nextMachine)
  await seedApprovedStyle(1)
  await seedApprovedStyle(2)
  expect((await enqueueSubmit()).status).toBe(201)
  expect(await (await machineRequest('/api/machines/jobs/claim', {})).json()).toMatchObject({ job: null })
  const first = await claimSubmit()
  expect(first.payload.submit_plan.assets.filter(asset => asset.kind === 'ai').map(asset => asset.asset_uid)).toEqual(['approved-1', 'approved-2'])
  expect((await reportCheckpoint(first, 1, 'unknown')).status).toBe(200)
  expect((await reportCheckpoint(first, 1, 'succeeded', 'platform-a')).status).toBe(200)
  const evidence = secondStatus === 'unknown'
    ? { material_urls: ['https://img.example.com/second.png'], previous_task_ids: ['unrelated'] } : {}
  const taskId = secondStatus === 'unknown' ? 'platform-b' : ''
  expect((await reportCheckpoint(first, 2, 'unknown', '', evidence)).status).toBe(200)
  expect((await reportCheckpoint(first, 2, secondStatus, taskId)).status).toBe(200)
  expect((await machineRequest(`/api/jobs/${first.job_uid}/fail`, { lease_id: first.lease_id, terminal: true })).status).toBe(200)
  expect((await enqueueSubmit(nextMachine)).status).toBe(201)
  const next = await claimSubmit(nextMachine)
  expect(next.job_uid).toBe(first.job_uid)
  expect(next.lease_id).not.toBe(first.lease_id)
  const plan = next.payload.submit_plan
  expect(plan.assets.map(asset => asset.asset_uid)).toEqual(['source-2', 'approved-2'])
  expect(plan.completed_styles).toMatchObject([{ id: 1, submit_checkpoint: { status: 'succeeded', task_id: 'platform-a' } }])
  expect(plan.styles).toMatchObject([{ id: 2, submit_checkpoint: { status: secondStatus, task_id: taskId, evidence } }])
  expect((await reportCheckpoint(first, 2, 'failed')).status).toBe(403)
  const complete = () => machineRequest(`/api/jobs/${next.job_uid}/complete`, { lease_id: next.lease_id, result: { submitted: 2 } }, 'POST', nextMachine)
  expect((await complete()).status).toBe(409)
  expect((await reportCheckpoint(next, 2, 'succeeded', 'platform-b', {}, nextMachine)).status).toBe(200)
  expect((await complete()).status).toBe(200)
  expect(await db.prepare("SELECT COUNT(*) AS n FROM ai_image_assets WHERE status = 'submitted'").first('n')).toBe(2)
  expect(await db.prepare("SELECT status FROM ai_image_batches WHERE batch_uid = 'batch-1'").first('status')).toBe('submitted')
  expect(await db.prepare("SELECT json_extract(submit_summary_json, '$.platform_task_id') AS task_id FROM ai_image_styles WHERE id = 1").first('task_id'))
    .toBe('platform-a')
  expect(await (await request(batchPath + '/submit-result')).json()).toMatchObject({
    checkpoints: [
      { style_id: 1, item_id: '1001', status: 'succeeded', task_id: 'platform-a' },
      { style_id: 2, item_id: '1002', status: 'succeeded', task_id: 'platform-b' },
    ],
  })
})

it('refuses to replay historical partial submissions without individual receipts', async () => {
  await seedMachine()
  await seedApprovedStyle(1)
  await db.prepare(`INSERT INTO dispatch_jobs (job_uid, batch_uid, job_type, status, attempt_count, idempotency_key, created_at, updated_at)
    VALUES ('legacy', 'batch-1', 'submit_tmall_material_test', 'terminal_failed', 1, 'submit_tmall_material_test:batch-1:old-machine', ?, ?)`)
    .bind(oldTime, oldTime).run()
  const retry = await enqueueSubmit()
  expect(retry.status).toBe(409)
  expect(await retry.json()).toMatchObject({ code: 'legacy_submit_receipts_missing' })
  expect(await db.prepare('SELECT job_uid FROM dispatch_jobs').first('job_uid')).toBe('legacy')
})

it('binds Tmall receipts to the reviewed asset version and blocks changing an unresolved version', async () => {
  await seedMachine()
  await seedApprovedStyle(1)
  await seedApprovedStyle(2)
  expect((await enqueueSubmit()).status).toBe(201)
  const first = await claimSubmit()
  expect((await reportCheckpoint(first, 1, 'succeeded', 'platform-a')).status).toBe(200)
  expect((await reportCheckpoint(first, 2, 'unknown', 'platform-b')).status).toBe(200)
  expect((await machineRequest(`/api/jobs/${first.job_uid}/fail`, { lease_id: first.lease_id, terminal: true })).status).toBe(200)
  const setVersion = (id: number, version: number) => db.prepare('UPDATE ai_image_assets SET content_version = ? WHERE asset_uid = ?')
    .bind(version, `approved-${id}`).run()
  await setVersion(2, 2)
  const refused = await enqueueSubmit()
  expect(refused.status).toBe(409)
  expect(await refused.json()).toMatchObject({ code: 'submit_previous_asset_version_unknown' })
  await setVersion(2, 1)
  await setVersion(1, 2)
  expect((await enqueueSubmit()).status).toBe(201)
  const next = await claimSubmit()
  expect(next.payload.submit_plan.completed_styles).toHaveLength(0)
  expect(next.payload.submit_plan.styles).toMatchObject([
    { id: 1 },
    { id: 2, submit_checkpoint: { status: 'unknown', task_id: 'platform-b' } },
  ])
})

it('starts a fresh crawl after completion and dedupes concurrent deliveries of one operation', async () => {
  const crawl = (idempotency_key?: string) => request('/api/material-test/crawl-jobs', {
    machine_id: '', run_params: { statistic_type: 'ACCUMULATE_30_DAYS' }, idempotency_key,
  })
  const pair = await Promise.all([crawl('operation-1'), crawl('operation-1')])
  expect(pair.map(response => response.status).sort()).toEqual([200, 201])
  const [first, duplicate] = await Promise.all(pair.map(response => response.json<{ job: { job_uid: string } }>()))
  expect(first.job.job_uid).toBe(duplicate.job.job_uid)
  expect((await request('/api/material-test/crawl-jobs', {
    idempotency_key: 'operation-1', run_params: { statistic_type: 'TODAY' },
  })).status).toBe(409)
  await db.prepare("UPDATE dispatch_jobs SET status = 'succeeded' WHERE job_uid = ?").bind(first.job.job_uid).run()
  const second = await crawl('operation-2')
  expect(second.status).toBe(201)
  expect(await second.json()).toMatchObject({ job: { status: 'queued', job_uid: expect.not.stringMatching(first.job.job_uid) } })
  expect((await crawl()).status).toBe(201)
  expect((await crawl()).status).toBe(201)
  expect(await db.prepare('SELECT COUNT(*) AS n FROM dispatch_jobs').first('n')).toBe(4)

  const scheduleKey = 'crawl_tmall_material_test_data:schedule:schedule-1:2026-07-08:09:30'
  await db.prepare(`INSERT INTO dispatch_jobs (job_uid, job_type, status, idempotency_key, created_at, updated_at)
    VALUES ('scheduled', 'crawl_tmall_material_test_data', 'queued', ?, ?, ?)`).bind(scheduleKey, oldTime, oldTime).run()
  const manual = await crawl(scheduleKey)
  expect(manual.status).toBe(201)
  expect((await manual.json<{ job: { job_uid: string } }>()).job.job_uid).not.toBe('scheduled')
})

it('does not release a new lease when an older recovery resumes', async () => {
  await seedMachine()
  await seedApprovedStyle(1)
  expect((await enqueueSubmit()).status).toBe(201)
  const first = await claimSubmit()
  await db.prepare('UPDATE dispatch_jobs SET lease_expires_at = ? WHERE job_uid = ?').bind(oldTime, first.job_uid).run()
  const real = env.DB
  const started = deferred<void>()
  const release = deferred<void>()
  let pause = true
  env.DB = {
    prepare: real.prepare.bind(real),
    async batch(statements: D1PreparedStatement[]) {
      if (pause) {
        pause = false
        started.resolve()
        await release.promise
      }
      return real.batch(statements)
    },
  } as D1Database
  const recovery = request('/api/admin/machines')
  await started.promise
  try {
    expect((await request('/api/admin/machines')).status).toBe(200)
    expect((await enqueueSubmit()).status).toBe(201)
    const next = await claimSubmit()
    expect(next.job_uid).toBe(first.job_uid)
    expect(next.lease_id).not.toBe(first.lease_id)
    release.resolve()
    expect((await recovery).status).toBe(200)
    expect(await db.prepare("SELECT health, current_job_id FROM task_machines WHERE machine_id = 'submit-machine'").first())
      .toMatchObject({ health: 'online_busy', current_job_id: next.job_uid })
    expect(await db.prepare('SELECT lease_id FROM dispatch_jobs').first('lease_id')).toBe(next.lease_id)
    expect(await claimSubmit()).toBeNull()
    expect(await db.prepare("SELECT COUNT(*) AS n FROM dispatch_job_events WHERE event_type = 'lease_expired_terminal'").first('n')).toBe(1)
  } finally {
    release.resolve()
    await recovery
  }
})

it.each([99, 100, 101])('atomically recovers %i exhausted leases within the parameter limit', async (count) => {
  const statements = Array.from({ length: count }, (_, index) => {
    const suffix = String(index)
    return [
      db.prepare(`INSERT INTO task_machines (machine_id, machine_name, fingerprint_hash, auth_status, health, current_job_id, registered_at, updated_at)
        VALUES (?, 'Expired', ?, 'active', 'online_busy', ?, ?, ?)`).bind(suffix, suffix, suffix, oldTime, oldTime),
      db.prepare(`INSERT INTO dispatch_jobs (job_uid, job_type, status, assigned_machine_id, lease_id, lease_expires_at, attempt_count, max_attempts, idempotency_key, created_at, updated_at)
        VALUES (?, 'generate_ai_image', 'running', ?, ?, ?, 1, 1, ?, ?, ?)`).bind(suffix, suffix, suffix, oldTime, suffix, oldTime, oldTime),
      db.prepare(`INSERT INTO ai_generation_requests (request_uid, batch_uid, style_id, prompt_text, status, dispatch_job_uid, created_at, updated_at)
        VALUES (?, 'batch-1', 1, 'prompt', 'queued', ?, ?, ?)`).bind(suffix, suffix, oldTime, oldTime),
    ]
  }).flat()
  await db.batch(statements)
  const real = env.DB
  env.DB = { batch: real.batch.bind(real), prepare(sql: string) {
    const statement = real.prepare(sql)
    return {
      ...statement,
      all: statement.all.bind(statement),
      run: statement.run.bind(statement),
      bind(...values: unknown[]) {
        expect(values.length).toBeLessThanOrEqual(100)
        return statement.bind(...values)
      },
    }
  } } as D1Database
  expect((await request('/api/admin/machines')).status).toBe(200)
  expect((await request('/api/admin/machines')).status).toBe(200)
  for (const sql of [
    "SELECT COUNT(*) AS n FROM dispatch_jobs WHERE status = 'terminal_failed' AND lease_id IS NULL AND assigned_machine_id IS NULL",
    "SELECT COUNT(*) AS n FROM task_machines WHERE health = 'online_idle' AND current_job_id IS NULL",
    "SELECT COUNT(*) AS n FROM dispatch_job_events WHERE event_type = 'lease_expired_terminal' AND job_uid = lease_id AND job_uid = machine_id",
    "SELECT COUNT(*) AS n FROM ai_generation_requests WHERE status = 'failed'",
  ]) expect(await db.prepare(sql).first('n')).toBe(count)
})

it('returns the winning device generation receipt to both concurrent callers', async () => {
  let waiting = 0
  const ready = deferred<void>()
  const original = env.DB
  env.DB = {
    prepare: original.prepare.bind(original),
    async batch(statements: D1PreparedStatement[]) {
      waiting += 1
      if (waiting === 2) ready.resolve()
      await ready.promise
      return original.batch(statements)
    },
  } as D1Database
  const generate = () => request(batchPath + '/generate', {
    style_id: 1, source_asset_uid: 'source', prompt_text: 'hello', request_nonce: 'same-intent',
  })
  const pair = await Promise.all([generate(), generate()])
  expect(pair.map(response => response.status).sort()).toEqual([200, 201])
  const results = await Promise.all(pair.map(response => response.json<{ job: { job_uid: string; payload_json: string }; request_uid: string }>()))
  expect(results[0]).toEqual(results[1])
  expect(JSON.parse(results[0].job.payload_json).request_uid).toBe(results[0].request_uid)
  expect(await db.prepare('SELECT COUNT(*) AS n FROM dispatch_jobs').first('n')).toBe(1)
  expect(await db.prepare('SELECT request_uid, dispatch_job_uid FROM ai_generation_requests').first()).toEqual({
    request_uid: results[0].request_uid, dispatch_job_uid: results[0].job.job_uid,
  })
  env.DB = original
  await db.prepare(`INSERT INTO ai_generation_requests (request_uid, batch_uid, style_id, prompt_text,
    dispatch_job_uid, created_at, updated_at) VALUES ('legacy-duplicate', 'batch-1', 1, 'hello', ?, ?, ?)`)
    .bind(results[0].job.job_uid, oldTime, oldTime).run()
  const detail = await (await request(batchPath)).json<{ batch: { generation_requests: Array<{ request_uid: string }> } }>()
  expect(detail.batch.generation_requests.map(receipt => receipt.request_uid)).toEqual([results[0].request_uid])
})

it('keeps generation intents distinct when machine IDs and request nonces contain colons', async () => {
  await seedMachine('a')
  await seedMachine('a:b')
  await db.prepare('UPDATE task_machines SET capabilities_json = ?').bind('["generate_ai_image"]').run()
  const generate = (machine_id: string, request_nonce: string) => request(batchPath + '/generate', {
    style_id: 1, source_asset_uid: 'source', prompt_text: 'hello', machine_id, request_nonce,
  })
  const first = await generate('a', 'b:c')
  const second = await generate('a:b', 'c')
  expect([first.status, second.status]).toEqual([201, 201])
  const firstJob = await first.json<{ job: { job_uid: string }; request_uid: string }>()
  const secondJob = await second.json<{ job: { job_uid: string }; request_uid: string }>()
  expect(firstJob.request_uid).not.toBe(secondJob.request_uid)
  expect(firstJob.job.job_uid).not.toBe(secondJob.job.job_uid)
})

it('keeps machine and generation receipt changes with the lease that triggered them', async () => {
  await seedMachine()
  await db.prepare('UPDATE task_machines SET capabilities_json = ?').bind('["generate_ai_image"]').run()
  const generate = (request_nonce: string) => request(batchPath + '/generate', {
    style_id: 1, source_asset_uid: 'source', prompt_text: 'hello', request_nonce,
  })
  const first = await (await generate('old-fail')).json<{ job: { job_uid: string }; request_uid: string }>()
  const oldLease = await claimSubmit()
  const real = env.DB
  const started = deferred<void>()
  const release = deferred<void>()
  let pause = true
  env.DB = {
    prepare: real.prepare.bind(real),
    async batch(statements: D1PreparedStatement[]) {
      if (pause) {
        pause = false
        started.resolve()
        await release.promise
      }
      return real.batch(statements)
    },
  } as D1Database
  const oldFailure = machineRequest(`/api/jobs/${first.job.job_uid}/fail`, { lease_id: oldLease.lease_id })
  await started.promise
  try {
    await db.prepare('UPDATE dispatch_jobs SET lease_expires_at = ?, max_attempts = 2 WHERE job_uid = ?')
      .bind(oldTime, first.job.job_uid).run()
    expect((await request('/api/admin/machines')).status).toBe(200)
    const next = await claimSubmit()
    expect(next.job_uid).toBe(oldLease.job_uid)
    expect(next.lease_id).not.toBe(oldLease.lease_id)
    release.resolve()
    expect((await oldFailure).status).toBe(403)
    expect(await generation(first.request_uid)).toMatchObject({ status: 'queued' })
    expect(await db.prepare("SELECT health, current_job_id FROM task_machines WHERE machine_id = 'submit-machine'").first())
      .toMatchObject({ health: 'online_busy', current_job_id: next.job_uid })
    expect(await db.prepare("SELECT COUNT(*) AS n FROM dispatch_job_events WHERE event_type = 'failed'").first('n')).toBe(0)

    expect((await request(`/api/jobs/${next.job_uid}/cancel`, {})).status).toBe(200)
    await db.prepare('UPDATE dispatch_jobs SET lease_expires_at = ? WHERE job_uid = ?').bind(oldTime, next.job_uid).run()
    expect((await request('/api/admin/machines')).status).toBe(200)
    expect(await generation(first.request_uid)).toMatchObject({ status: 'cancelled' })
    const queued = await (await generate('queued-cancel')).json<{ job: { job_uid: string }; request_uid: string }>()
    expect((await request(`/api/jobs/${queued.job.job_uid}/cancel`, {})).status).toBe(200)
    expect(await generation(queued.request_uid)).toMatchObject({ status: 'cancelled' })
  } finally {
    release.resolve()
    await oldFailure
  }
})

it.each([
  { pauseBeforeCommit: true, renewStatus: 403, renewEvents: 0 },
  { pauseBeforeCommit: false, renewStatus: 200, renewEvents: 1 },
])('does not overwrite a machine’s newer claim when an old renewal pauses before commit=$pauseBeforeCommit', async ({
  pauseBeforeCommit, renewStatus, renewEvents,
}) => {
  await seedMachine()
  await db.prepare('UPDATE task_machines SET capabilities_json = ?').bind('["generate_ai_image"]').run()
  const generate = (request_nonce: string) => request(batchPath + '/generate', {
    style_id: 1, source_asset_uid: 'source', prompt_text: 'hello', request_nonce,
  })
  expect((await generate('first')).status).toBe(201)
  const oldLease = await claimSubmit()
  const nextQueued = await (await generate('next')).json<{ job: { job_uid: string } }>()
  const real = env.DB
  const started = deferred<void>()
  const release = deferred<void>()
  let pause = true
  env.DB = {
    prepare: real.prepare.bind(real),
    async batch(statements: D1PreparedStatement[]) {
      if (!pause) return real.batch(statements)
      pause = false
      const committed = pauseBeforeCommit ? undefined : await real.batch(statements)
      started.resolve()
      await release.promise
      return committed ?? real.batch(statements)
    },
  } as D1Database
  const renewing = machineRequest(`/api/jobs/${oldLease.job_uid}/renew`, { lease_id: oldLease.lease_id })
  await started.promise
  try {
    const completed = await machineRequest(`/api/jobs/${oldLease.job_uid}/complete`, { lease_id: oldLease.lease_id })
    expect(completed.status).toBe(200)
    const nextLease = await claimSubmit()
    expect(nextLease.job_uid).toBe(nextQueued.job.job_uid)
    release.resolve()
    expect((await renewing).status).toBe(renewStatus)
    expect(await db.prepare("SELECT health, current_job_id FROM task_machines WHERE machine_id = 'submit-machine'").first())
      .toMatchObject({ health: 'online_busy', current_job_id: nextLease.job_uid })
    expect(await db.prepare("SELECT COUNT(*) AS n FROM dispatch_job_events WHERE job_uid = ? AND lease_id = ? AND event_type = 'lease_renewed'")
      .bind(oldLease.job_uid, oldLease.lease_id).first('n')).toBe(renewEvents)
  } finally {
    release.resolve()
    await renewing
  }
})
