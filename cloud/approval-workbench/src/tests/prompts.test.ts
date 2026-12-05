import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import worker from '../worker/index'
import type { Env } from '../worker/env'
import { sha256Hex } from '../worker/security/tokens'
import { applyWorkflowMigrations, createD1MigrationTestDatabase, type D1MigrationTestDatabase } from './migration-test-helper'

const now = '2026-01-01T00:00:00.000Z'
const expires = '2099-01-01T00:00:00.000Z'
const libraryPath = '/api/prompt-libraries'
let db: D1MigrationTestDatabase
let env: Env
const fetchWorker = worker.fetch as unknown as (request: Request, env: Env) => Promise<Response>

beforeEach(async () => {
  db = await createD1MigrationTestDatabase()
  await applyWorkflowMigrations(db)
  env = { DB: db.database, ASSETS: db.assets } as Env
  const statements = []
  for (const [index, [role, token]] of [['prompt_manager', 'manager-token'], ['reviewer', 'reviewer-token']].entries()) {
    const userId = index + 1
    statements.push(
      db.prepare('INSERT INTO users (id, email, name, password_hash, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)')
        .bind(userId, `${role}@example.test`, role, 'unused', now, now),
      db.prepare('INSERT OR IGNORE INTO roles (role_key, name, created_at, updated_at) VALUES (?, ?, ?, ?)').bind(role, role, now, now),
      db.prepare('INSERT INTO user_roles (user_id, role_id, assigned_at) SELECT ?, id, ? FROM roles WHERE role_key = ?').bind(userId, now, role),
      db.prepare('INSERT INTO sessions (user_id, session_hash, expires_at, created_at) VALUES (?, ?, ?, ?)').bind(userId, await sha256Hex(token), expires, now),
    )
  }
  await db.batch(statements)
})

afterEach(async () => { await db?.dispose() })

async function addMachine(token: string, capabilities: string[]): Promise<void> {
  await db.batch([
    db.prepare(`INSERT INTO task_machines (machine_id, machine_name, fingerprint_hash, capabilities_json, auth_status,
      health, registered_at, updated_at) VALUES ('machine-1', 'Local task machine', 'fingerprint', ?, 'active', 'online_idle', ?, ?)`)
      .bind(JSON.stringify(capabilities), now, now),
    db.prepare("INSERT INTO machine_tokens (machine_id, token_hash, issued_at) VALUES ('machine-1', ?, ?)")
      .bind(await sha256Hex(token), now),
  ])
}

function managerHeaders(): HeadersInit {
  return { cookie: 'cs_session=manager-token' }
}

function reviewerHeaders(): HeadersInit {
  return { cookie: 'cs_session=reviewer-token' }
}

const libraries = async () => (await db.prepare('SELECT * FROM prompt_libraries ORDER BY id').all<{
  id: number; name: string; status: string; revision: number
}>()).results
const templates = async () => (await db.prepare('SELECT * FROM prompt_templates ORDER BY id').all<{
  id: number; library_id: number; prompt_text: string; deleted_at: string | null
}>()).results
const versions = async () => (await db.prepare('SELECT * FROM prompt_template_versions ORDER BY id').all<{
  id: number; template_id: number; snapshot_json: string
}>()).results
const audits = async () => (await db.prepare('SELECT * FROM audit_logs ORDER BY id').all<{
  action: string; resource_id: string
}>()).results

const request = (path: string, body?: object, method = body === undefined ? 'GET' : 'POST', dbEnv = env) => fetchWorker(
  new Request(`https://example.test${path}`, {
    method, headers: managerHeaders(), body: body === undefined ? undefined : JSON.stringify(body),
  }), dbEnv,
)
const template = (name: string, prompt = `Prompt ${name}`) => ({ group_name: 'main', field_name: name, prompt_text: prompt })
const savedState = () => Promise.all([libraries(), templates(), versions(), audits()])

async function createLibraryWithTemplates(): Promise<number> {
  const response = await fetchWorker(
    new Request('https://example.test/api/prompt-libraries', {
      method: 'POST',
      headers: managerHeaders(),
      body: JSON.stringify({
        name: 'Bala AI prompts',
        scenario: '裂变图',
        templates: [
          {
            group_name: 'main',
            field_name: 'white_background',
            prompt_text: 'published prompt A',
            size_label: '960x1280',
            output_format: 'jpeg',
            quality: 'high',
            category_rules: ['童装'],
            gender_rules: ['女童'],
            priority: 20,
          },
          {
            group_name: 'main',
            field_name: 'creative_scene',
            prompt_text: 'published prompt B',
            category_rules: ['童装'],
            gender_rules: ['女童'],
            priority: 10,
          },
          {
            group_name: 'main',
            field_name: 'boys_only',
            prompt_text: 'boys only prompt',
            category_rules: ['童装'],
            gender_rules: ['男童'],
            priority: 1,
          },
        ],
      }),
    }),
    env,
  )
  expect(response.status).toBe(201)
  const body = await response.json() as { library: { id: number } }
  return body.library.id
}

describe('prompt routes', () => {
  it.each([libraryPath, `${libraryPath}/import`])('rejects an invalid later row before writing to %s', async (path) => {
    const payload = { name: 'Two rows', scenario: '裂变图', templates: [template('A'), template('B', ' ')] }
    const before = await savedState()
    expect((await request(path, payload)).status).toBe(400)
    expect((await request(path, payload)).status).toBe(400)
    expect(await savedState()).toEqual(before)

    payload.templates[1].prompt_text = 'Corrected Prompt B'
    const response = await request(path, payload)
    expect(response.status).toBe(201)
    expect(await libraries()).toHaveLength(1)
    expect((await templates()).map((row) => [row.library_id, row.prompt_text])).toEqual([
      [1, 'Prompt A'], [1, 'Corrected Prompt B'],
    ])
    expect(await audits()).toHaveLength(1)
  })

  it.each([libraryPath, `${libraryPath}/import`])('rolls back writes when a later insert fails at %s', async (path) => {
    await db.prepare(`CREATE TRIGGER reject_test_prompt BEFORE INSERT ON prompt_templates
      WHEN NEW.field_name = 'Reject' BEGIN SELECT RAISE(ABORT, 'test constraint'); END`).run()
    const before = await savedState()
    const payload = { name: 'Two rows', scenario: '创意拍摄', templates: [template('A'), template('Reject')] }
    await expect(request(path, payload)).rejects.toThrow('test constraint')
    expect(await savedState()).toEqual(before)
    payload.templates[1] = template('B')
    expect((await request(path, payload)).status).toBe(201)
    expect(await libraries()).toHaveLength(1)
    expect(await templates()).toHaveLength(2)
  })

  it('associates concurrent library creations only with their own templates and audits', async () => {
    const names = ['First', 'Second']
    const responses = await Promise.all(names.map((name) => request(libraryPath, {
      name, scenario: '裂变图', templates: [template(`${name} A`), template(`${name} B`)],
    })))
    expect(responses.map((response) => response.status)).toEqual([201, 201])
    for (const [index, response] of responses.entries()) {
      const { library } = await response.json<{ library: { id: number } }>()
      const stored = (await templates()).filter((row) => row.library_id === library.id)
      expect(stored.map((row) => row.prompt_text)).toEqual([`Prompt ${names[index]} A`, `Prompt ${names[index]} B`])
      expect((await audits()).filter((row) => row.resource_id === String(library.id))).toHaveLength(1)
    }
  })

  it('rolls back a whole bulk save for invalid rows, foreign ids and a late D1 error', async () => {
    const libraryId = await createLibraryWithTemplates()
    const otherLibraryId = await createLibraryWithTemplates()
    const otherId = (await templates()).find((row) => row.library_id === otherLibraryId)!.id
    const path = `${libraryPath}/${libraryId}/templates/bulk`
    expect((await request(`${libraryPath}/${libraryId}/publish-version`, {})).status).toBe(200)
    const before = await savedState()
    const first = { id: 1, ...template('A edited') }
    const deletion = { deleted_template_ids: [2], expected_revision: 1 }

    expect((await request(path, { ...deletion, templates: [first, template('B', '')] })).status).toBe(400)
    expect((await request(path, { ...deletion, templates: [first, { id: otherId, ...template('Foreign') }] })).status).toBe(404)
    expect((await request(path, { ...deletion, templates: [first], deleted_template_ids: [otherId] })).status).toBe(404)
    expect((await request(path, { ...deletion, templates: [first], deleted_template_ids: [1] })).status).toBe(400)
    expect(await savedState()).toEqual(before)

    await db.prepare(`CREATE TRIGGER reject_test_audit BEFORE INSERT ON audit_logs
      WHEN NEW.action = 'prompts.templates.bulk_update' BEGIN SELECT RAISE(ABORT, 'test audit failure'); END`).run()
    await expect(request(path, { ...deletion, templates: [first, template('B corrected')] })).rejects.toThrow('test audit failure')
    expect(await savedState()).toEqual(before)
    await db.prepare('DROP TRIGGER reject_test_audit').run()

    const response = await request(path, { ...deletion, templates: [first, template('B corrected')] })
    expect(response.status).toBe(200)
    const { revision, templates: saved } = await response.json<{ revision: number; templates: { id: number }[] }>()
    expect(revision).toBe(2)
    expect(saved).toMatchObject([{ id: 1, prompt_text: 'Prompt A edited' }, { prompt_text: 'Prompt B corrected' }])
    expect((await templates()).find((row) => row.id === 2)?.deleted_at).toBeTruthy()
    expect((await libraries())[0].status).toBe('draft')
    expect(await versions()).toEqual(before[2])
    expect(await audits()).toHaveLength(before[3].length + 1)
    expect((await request(path, { ...deletion, templates: [first, template('B corrected')] })).status).toBe(409)
    expect((await templates()).filter((row) => row.prompt_text === 'Prompt B corrected')).toHaveLength(1)
  })

  it('deletes a middle row and the final row while preserving their published snapshots', async () => {
    const libraryId = await createLibraryWithTemplates()
    const path = `${libraryPath}/${libraryId}`
    expect((await request(`${path}/publish-version`, {})).status).toBe(200)
    const firstPublication = await versions()
    const removedVersion = firstPublication.find((version) => version.template_id === 2)!
    await db.batch([
      db.prepare("INSERT INTO ai_image_batches (batch_uid, title, created_at, updated_at) VALUES ('prompt-history', 'Prompt history', ?, ?)").bind(now, now),
      db.prepare("INSERT INTO ai_image_styles (id, batch_uid, style_code) VALUES (1, 'prompt-history', 'test-style')"),
      ...['pending', 'approved', 'rejected', 'submitted'].map((status) => db.prepare(
        `INSERT INTO ai_image_assets (asset_uid, batch_uid, style_id, kind, status, object_key, filename,
          prompt_template_version_id, created_at, updated_at) VALUES (?, 'prompt-history', 1, 'ai', ?, ?, ?, ?, ?, ?)`,
      ).bind(status, status, `${status}.jpg`, `${status}.jpg`, removedVersion.id, now, now)),
    ])
    const expectCurrentIds = async (ids: number[]) => {
      const list = await (await request(libraryPath)).json<{ libraries: { id: number; templates: { id: number }[] }[] }>()
      const exported = await (await request(`${path}/export`)).json<{ templates: { id: number }[] }>()
      expect(list.libraries.find((row) => row.id === libraryId)?.templates.map((row) => row.id)).toEqual(ids)
      expect(exported.templates.map((row) => row.id)).toEqual(ids)
    }

    expect((await request(`${path}/templates/bulk`, {
      expected_revision: 1, deleted_template_ids: [2], templates: [{ id: 1, ...template('A edited') }],
    })).status).toBe(200)
    await expectCurrentIds([1, 3])
    expect((await request('/api/prompt-templates/2', { prompt_text: 'Do not restore' }, 'PATCH')).status).toBe(404)
    expect(await versions()).toEqual(firstPublication)
    const published = await request(`${path}/publish-version`, { expected_revision: 2 })
    expect(await published.json()).toMatchObject({ version_set: [{ template_id: 1, version_no: 2 }, { template_id: 3, version_no: 2 }] })
    expect(await (await request(`${path}/resolved`)).json()).toMatchObject({
      templates: [{ template_id: 3 }, { template_id: 1, prompt_text: 'Prompt A edited' }],
    })

    expect((await request(`${path}/templates/bulk`, { expected_revision: 3, deleted_template_ids: [3] })).status).toBe(200)
    await expectCurrentIds([1])
    expect((await request(`${path}/templates/bulk`, { expected_revision: 4, templates: [], deleted_template_ids: [1] })).status).toBe(200)
    await expectCurrentIds([])
    expect(await (await request(`${path}/publish-version`, { expected_revision: 5 })).json()).toMatchObject({ version_set: [] })
    expect(await (await request(`${path}/resolved`)).json()).toMatchObject({ templates: [] })
    expect((await versions()).slice(0, firstPublication.length)).toEqual(firstPublication)
    expect(await versions()).toHaveLength(5)
    const dashboard = () => request('/api/dashboard/prompt-performance')
    const expectedPerformance = {
      prompt_templates: [{ template_id: 2, version_id: removedVersion.id, generated: 4, approved: 2, rejected: 1, approval_rate: 0.5 }],
    }
    expect(await (await dashboard()).json()).toEqual(expectedPerformance)
    await db.prepare("UPDATE ai_image_assets SET status = 'submitted' WHERE asset_uid = 'approved'").run()
    expect(await (await dashboard()).json()).toEqual(expectedPerformance)
  })

  it('rejects a save that races after prevalidation and allows a corrected retry', async () => {
    const libraryId = await createLibraryWithTemplates()
    const path = `${libraryPath}/${libraryId}/templates/bulk`
    let arrivals = 0
    let release!: () => void
    const bothWritesReady = new Promise<void>((resolve) => { release = resolve })
    const synchronizedDB = {
      prepare: db.prepare,
      batch: async (statements: D1PreparedStatement[]) => {
        if (statements.length === 4) {
          arrivals += 1
          if (arrivals === 2) release()
          await bothWritesReady
        }
        return db.batch(statements)
      },
    } as D1Database
    const concurrentEnv = { ...env, DB: synchronizedDB }
    const names = ['Concurrent A', 'Concurrent B']
    const result = await Promise.all(names.map((name) => request(path, {
      expected_revision: 0,
      templates: [{ id: 1, ...template(name) }, template(`${name} new`)],
    }, 'POST', concurrentEnv)))
    const winner = result.findIndex((item) => item.status === 200)
    const loser = result.findIndex((item) => item.status === 409)
    expect(winner).toBeGreaterThanOrEqual(0)
    expect(loser).toBeGreaterThanOrEqual(0)
    expect(await result[loser].json()).toMatchObject({ code: 'prompt_library_revision_conflict' })
    expect((await libraries())[0].revision).toBe(1)
    expect((await templates()).map((row) => row.prompt_text)).toEqual([
      `Prompt ${names[winner]}`, 'published prompt B', 'boys only prompt', `Prompt ${names[winner]} new`,
    ])
    expect((await audits()).filter((row) => row.action === 'prompts.templates.bulk_update')).toHaveLength(1)
    expect((await request(path, { expected_revision: 1, templates: [{ id: 1, ...template('Reconciled') }] })).status).toBe(200)
    expect((await templates())[0].prompt_text).toBe('Prompt Reconciled')
  })

  it('lets prompt_manager create a library with templates', async () => {
    const libraryId = await createLibraryWithTemplates()
    const creativeResponse = await fetchWorker(
      new Request('https://example.test/api/prompt-libraries', {
        method: 'POST',
        headers: managerHeaders(),
        body: JSON.stringify({ name: 'Creative shoot prompts', scenario: '创意拍摄', templates: [] }),
      }),
      env,
    )

    expect(libraryId).toBe(1)
    expect(creativeResponse.status).toBe(201)
    expect((await libraries())[0]).toMatchObject({ name: 'Bala AI prompts', scenario: '裂变图', status: 'draft' })
    expect((await libraries())[1]).toMatchObject({ name: 'Creative shoot prompts', scenario: '创意拍摄', status: 'draft' })
    expect((await templates())).toHaveLength(3)
    expect((await templates())[0]).toMatchObject({
      library_id: 1,
      group_name: 'main',
      field_name: 'white_background',
      prompt_text: 'published prompt A',
      size_label: '960x1280',
      output_format: 'jpeg',
      quality: 'high',
      enabled: 1,
    })
  })

  it('lets prompt_manager update library metadata as a new draft', async () => {
    const libraryId = await createLibraryWithTemplates()
    const publishResponse = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )
    expect(publishResponse.status).toBe(200)
    expect((await libraries())[0].status).toBe('published')

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}`, {
        method: 'PATCH',
        headers: managerHeaders(),
        body: JSON.stringify({ name: 'AI 测图提示词库 运营版', scenario: '创意拍摄' }),
      }),
      env,
    )

    expect(response.status).toBe(200)
    const body = await response.json() as { library: { id: number, name: string, scenario: string, status: string } }
    expect(body.library).toMatchObject({
      id: libraryId,
      name: 'AI 测图提示词库 运营版',
      scenario: '创意拍摄',
      status: 'draft',
    })
    expect((await libraries())[0]).toMatchObject({
      name: 'AI 测图提示词库 运营版',
      scenario: '创意拍摄',
      status: 'draft',
    })
    expect((await audits()).some((audit) => audit.action === 'prompts.library.update' && audit.resource_id === String(libraryId))).toBe(true)
  })

  it('imports, edits, and exports workbook-mapped prompt templates', async () => {
    const importResponse = await fetchWorker(
      new Request('https://example.test/api/prompt-libraries/import', {
        method: 'POST',
        headers: managerHeaders(),
        body: JSON.stringify({
          templates: [{
            group_name: '上装',
            field_name: '正面标准站姿',
            custom_fields: { 自定义1: '合拍', 自定义10: '春节' },
            source_field_id: 'rX2NWyE',
            field_order: 4,
            visible: true,
            size_label: '2K',
            output_format: 'jpeg',
            reference_fields: '图片 (ghzXVED)',
            prompt_text: '引用图片，8K 超清',
            word_count: 159,
            field_type: 'file',
            female_priority: 1,
            male_neutral_priority: 2,
          }],
        }),
      }),
      env,
    )

    expect(importResponse.status).toBe(201)
    const importBody = await importResponse.json() as { library: { id: number, templates: Array<{ id: number }> } }
    const templateId = importBody.library.templates[0].id

    const bulkResponse = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${importBody.library.id}/templates/bulk`, {
        method: 'POST',
        headers: managerHeaders(),
        body: JSON.stringify({
          templates: [{
            id: templateId,
            group_name: '上装',
            field_name: '正面标准站姿',
            custom_fields: { 自定义1: '合拍', 自定义10: '春节' },
            source_field_id: 'rX2NWyE',
            field_order: 4,
            visible: false,
            size_label: '4K',
            output_format: 'png',
            reference_fields: ['图片 (ghzXVED)'],
            prompt_text: '在线表格更新后的提示词',
            word_count: 88,
            field_type: 'file',
            female_priority: 3,
            male_neutral_priority: 4,
            enabled: true,
          }],
        }),
      }),
      env,
    )
    expect(bulkResponse.status).toBe(200)

    const exportResponse = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${importBody.library.id}/export`, {
        headers: managerHeaders(),
      }),
      env,
    )

    expect(exportResponse.status).toBe(200)
    const exportBody = await exportResponse.json() as { templates: Array<Record<string, unknown>> }
    expect(exportBody.templates[0]).toMatchObject({
      group_name: '上装',
      field_name: '正面标准站姿',
      custom_fields: { 自定义1: '合拍', 自定义10: '春节' },
      source_field_id: 'rX2NWyE',
      field_order: 4,
      visible: false,
      prompt_text: '在线表格更新后的提示词',
      size_label: '4K',
      output_format: 'png',
      word_count: 88,
      field_type: 'file',
      female_priority: 3,
      male_neutral_priority: 4,
    })
  })

  it('rejects bulk updates for templates outside the URL-scoped library', async () => {
    const libraryAId = await createLibraryWithTemplates()
    const libraryBId = await createLibraryWithTemplates()
    const libraryBTemplate = (await templates()).find((template) => template.library_id === libraryBId)
    expect(libraryBTemplate).toBeDefined()
    const originalPromptText = libraryBTemplate?.prompt_text

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryAId}/templates/bulk`, {
        method: 'POST',
        headers: managerHeaders(),
        body: JSON.stringify({
          templates: [{
            id: libraryBTemplate?.id,
            group_name: 'cross-library',
            field_name: 'should_not_update',
            prompt_text: 'mutated through wrong library',
          }],
        }),
      }),
      env,
    )

    expect(response.status).toBe(404)
    expect((await templates()).find((template) => template.id === libraryBTemplate?.id)?.prompt_text).toBe(originalPromptText)
  })

  it('lets reviewer read resolved prompts but not publish versions', async () => {
    const libraryId = await createLibraryWithTemplates()
    await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )

    const readResponse = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved?category=童装&gender=女童`, {
        headers: reviewerHeaders(),
      }),
      env,
    )
    expect(readResponse.status).toBe(200)
    const readBody = await readResponse.json() as { templates: unknown[] }
    expect(readBody.templates).toHaveLength(2)

    const publishResponse = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: reviewerHeaders(),
      }),
      env,
    )
    expect(publishResponse.status).toBe(403)
    expect((await versions())).toHaveLength(3)
  })

  it('rejects resolving a draft prompt library', async () => {
    const libraryId = await createLibraryWithTemplates()

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved`, { headers: reviewerHeaders() }),
      env,
    )
    const body = await response.json() as { code?: string }

    expect(response.status).toBe(409)
    expect(body.code).toBe('prompt_library_not_published')
  })

  it('rejects a published library whose enabled templates have no immutable version', async () => {
    const libraryId = await createLibraryWithTemplates()
    await db.prepare("UPDATE prompt_libraries SET status = 'published' WHERE id = ?").bind(libraryId).run()

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved`, { headers: reviewerHeaders() }),
      env,
    )
    const body = await response.json() as { code?: string }

    expect(response.status).toBe(409)
    expect(body.code).toBe('prompt_library_version_incomplete')
  })

  it('lets active task machines read prompt libraries with a machine bearer token', async () => {
    const libraryId = await createLibraryWithTemplates()
    await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )
    await addMachine('machine-token', ['generate_ai_image'])

    const listResponse = await fetchWorker(
      new Request('https://example.test/api/prompt-libraries', {
        headers: { authorization: 'Bearer machine-token' },
      }),
      env,
    )
    expect(listResponse.status).toBe(200)
    const listBody = await listResponse.json() as { libraries: Array<Record<string, unknown>> }
    expect(listBody.libraries[0]).toMatchObject({ id: libraryId, name: 'Bala AI prompts' })

    const resolveResponse = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved?category=童装&gender=女童`, {
        headers: { authorization: 'Bearer machine-token' },
      }),
      env,
    )
    expect(resolveResponse.status).toBe(200)
    const resolveBody = await resolveResponse.json() as { templates: Array<Record<string, unknown>> }
    expect(resolveBody.templates.map((template) => template.prompt_text)).toEqual([
      'published prompt B',
      'published prompt A',
    ])
  })

  it('publishes immutable prompt_template_versions', async () => {
    const libraryId = await createLibraryWithTemplates()

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )

    expect(response.status).toBe(200)
    const body = await response.json() as { version_set: Array<{ template_id: number, version_id: number, version_no: number }> }
    expect(body.version_set).toHaveLength(3)
    expect((await versions())).toHaveLength(3)
    expect(JSON.parse((await versions())[0].snapshot_json)).toMatchObject({
      template_id: 1,
      group_name: 'main',
      field_name: 'white_background',
      prompt_text: 'published prompt A',
      scenario: '裂变图',
    })
  })

  it('resolves prompts by category and gender ordered by priority', async () => {
    const libraryId = await createLibraryWithTemplates()
    await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved?category=童装&gender=女童&limit=1`, {
        headers: reviewerHeaders(),
      }),
      env,
    )

    expect(response.status).toBe(200)
    const body = await response.json() as { templates: Array<Record<string, unknown>> }
    expect(body.templates).toEqual([
      {
        custom_fields: {},
        template_id: 2,
        version_id: 2,
        group_name: 'main',
        field_name: 'creative_scene',
        prompt_text: 'published prompt B',
        size_label: '960x1280',
        output_format: 'jpeg',
        quality: 'auto',
      },
    ])
  })

  it('does not mutate published snapshot when a template draft is updated', async () => {
    const libraryId = await createLibraryWithTemplates()
    await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )

    const updateResponse = await fetchWorker(
      new Request('https://example.test/api/prompt-templates/2', {
        method: 'PATCH',
        headers: managerHeaders(),
        body: JSON.stringify({ prompt_text: 'draft prompt B changed after publish', priority: 1, custom_fields: { 自定义1: '草稿修改' } }),
      }),
      env,
    )
    expect(updateResponse.status).toBe(200)

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved?category=童装&gender=女童`, {
        headers: reviewerHeaders(),
      }),
      env,
    )

    const body = await response.json() as { templates: Array<Record<string, unknown>> }
    expect(body.templates.map((template) => template.prompt_text)).toContain('published prompt B')
    expect(body.templates.map((template) => template.prompt_text)).not.toContain('draft prompt B changed after publish')
    expect(body.templates.find((template) => template.prompt_text === 'published prompt B')?.custom_fields).toEqual({})
    expect(JSON.parse((await versions()).find((version) => version.template_id === 2)?.snapshot_json || '{}').prompt_text).toBe('published prompt B')
  })

  it('excludes a disabled template even when it has a published version', async () => {
    const libraryId = await createLibraryWithTemplates()
    await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/publish-version`, {
        method: 'POST',
        headers: managerHeaders(),
      }),
      env,
    )

    const updateResponse = await fetchWorker(
      new Request('https://example.test/api/prompt-templates/2', {
        method: 'PATCH',
        headers: managerHeaders(),
        body: JSON.stringify({ enabled: false }),
      }),
      env,
    )
    expect(updateResponse.status).toBe(200)

    const response = await fetchWorker(
      new Request(`https://example.test/api/prompt-libraries/${libraryId}/resolved?category=童装&gender=女童`, {
        headers: reviewerHeaders(),
      }),
      env,
    )

    const body = await response.json() as { templates: Array<Record<string, unknown>> }
    expect(body.templates.map((template) => template.template_id)).toEqual([1])
    expect(body.templates.map((template) => template.prompt_text)).not.toContain('published prompt B')
    expect((await versions()).some((version) => version.template_id === 2)).toBe(true)
  })
})
