import { prepareAudit, recordAudit } from './audit'
import { fromJsonObject, nowIso, toJson } from './db'
import type { Env } from './env'
import { badRequest, forbidden, json, readJsonObject } from './http'
import { requirePermission } from './auth-routes'
import { requireActiveMachine } from './machine-routes'

const ALLOWED_SCENARIOS = new Set(['裂变图', '创意拍摄'])
const LIBRARY_COLUMNS = 'id, name, scenario, status, created_at, updated_at, revision'
const NEW_LIBRARY_ID_SQL = '(SELECT MAX(id) FROM prompt_libraries)'
const TEMPLATE_COLUMNS = `id, library_id, group_name, field_name, source_field_id, field_order, visible,
  prompt_text, size_label, output_format, quality, reference_fields_json, word_count, field_type,
  excel_meta_json, category_rules_json, gender_rules_json, priority_json, enabled, updated_at`

interface PromptLibraryRow {
  id: number
  name: string
  scenario: string
  status: string
  created_at: string
  updated_at: string
  revision: number
}

interface PromptTemplateRow {
  id: number
  library_id: number
  group_name: string
  field_name: string
  source_field_id: string
  field_order: number | null
  visible: number
  prompt_text: string
  size_label: string
  output_format: string
  quality: string
  reference_fields_json: string
  word_count: number | null
  field_type: string
  excel_meta_json: string
  category_rules_json: string
  gender_rules_json: string
  priority_json: string
  enabled: number
  updated_at: string
}

interface PromptTemplateVersionRow {
  id: number
  template_id: number
  version_no: number
  snapshot_json: string
  created_at: string
  created_by: number | null
}

interface TemplateInput {
  group_name: string
  field_name: string
  source_field_id: string
  field_order: number | null
  visible: boolean
  prompt_text: string
  size_label: string
  output_format: string
  quality: string
  reference_fields: string[]
  word_count: number | null
  field_type: string
  custom_fields: Record<string, string>
  female_priority: number | null
  male_neutral_priority: number | null
  category_rules: string[]
  gender_rules: string[]
  priority: number
  enabled: number
}

interface ResolvedTemplate {
  template_id: number
  version_id: number | null
  group_name: string
  field_name: string
  source_field_id: string
  field_order: number | null
  visible: boolean
  prompt_text: string
  size_label: string
  output_format: string
  quality: string
  reference_fields: string[]
  word_count: number | null
  field_type: string
  custom_fields: Record<string, string>
  female_priority: number | null
  male_neutral_priority: number | null
  category_rules: string[]
  gender_rules: string[]
  priority: number
}

function hasBearerToken(request: Request): boolean {
  return /^Bearer\s+.+$/i.test(request.headers.get('authorization') || '')
}

function canMachineReadPromptLibrary(capabilitiesJson: string): boolean {
  const capabilities = new Set(parseStringArray(capabilitiesJson))
  return (
    capabilities.has('read_prompt_library') ||
    capabilities.has('generate_ai_image') ||
    capabilities.has('regenerate_ai_image') ||
    capabilities.has('submit_tmall_material_test')
  )
}

async function requirePromptReadAccess(request: Request, env: Env): Promise<unknown | Response> {
  if (hasBearerToken(request)) {
    const machine = await requireActiveMachine(request, env)
    if (machine instanceof Response) return machine
    if (!canMachineReadPromptLibrary(machine.capabilities_json)) {
      return forbidden('Machine cannot read prompt libraries')
    }
    return machine
  }
  return requirePermission(request, env, 'prompts:read')
}

export async function listPromptLibraries(request: Request, env: Env): Promise<Response> {
  const actor = await requirePromptReadAccess(request, env)
  if (actor instanceof Response) return actor

  const [libraryRows, templateRows] = await env.DB.batch<PromptLibraryRow | PromptTemplateRow>([
    env.DB.prepare(`SELECT ${LIBRARY_COLUMNS} FROM prompt_libraries ORDER BY id DESC`),
    env.DB.prepare(`SELECT ${TEMPLATE_COLUMNS} FROM prompt_templates
      WHERE deleted_at IS NULL ORDER BY COALESCE(field_order, 999999), id`),
  ])
  const libraries = libraryRows.results as PromptLibraryRow[]
  const templatesByLibrary = new Map<number, PromptTemplateRow[]>()
  for (const template of templateRows.results as PromptTemplateRow[]) {
    const templates = templatesByLibrary.get(template.library_id) ?? []
    templates.push(template)
    templatesByLibrary.set(template.library_id, templates)
  }

  return json({
    libraries: libraries.map((library) => ({
      ...library,
      templates: (templatesByLibrary.get(library.id) || []).map(publicTemplate),
    })),
  })
}

export async function createPromptLibrary(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'prompts:write')
  if (actor instanceof Response) return actor

  const body = await readJsonObject(request)
  const name = typeof body.name === 'string' ? body.name.trim() : ''
  const scenario = typeof body.scenario === 'string' ? body.scenario.trim() : ''
  if (!name) return badRequest('name is required')
  if (!ALLOWED_SCENARIOS.has(scenario)) return badRequest('scenario must be 裂变图 or 创意拍摄')

  return writeNewPromptLibrary(env, request, actor.user.id, name, scenario, body.templates ?? [])
}

export async function importPromptLibrary(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'prompts:write')
  if (actor instanceof Response) return actor

  const body = await readJsonObject(request)
  const name = typeof body.name === 'string' && body.name.trim() ? body.name.trim() : 'AI 测图提示词库 默认版'
  const scenario = typeof body.scenario === 'string' && body.scenario.trim() ? body.scenario.trim() : '裂变图'
  if (!ALLOWED_SCENARIOS.has(scenario)) return badRequest('scenario must be 裂变图 or 创意拍摄')
  if (!Array.isArray(body.templates) || body.templates.length === 0) return badRequest('templates are required')
  return writeNewPromptLibrary(env, request, actor.user.id, name, scenario, body.templates, true)
}

async function writeNewPromptLibrary(
  env: Env, request: Request, userId: number, name: string, scenario: string, rawTemplates: unknown, importing = false,
): Promise<Response> {
  const rows = templateBatchInput(rawTemplates)
  if (rows instanceof Response) return rows

  const now = nowIso()
  // The first statement allocates the newest AUTOINCREMENT id under the batch's write lock.
  const [libraryResult, ...templateResults] = await env.DB.batch([
    env.DB.prepare(
      'INSERT INTO prompt_libraries (name, scenario, status, created_at, updated_at) VALUES (?, ?, ?, ?, ?)',
    ).bind(name, scenario, 'draft', now, now),
    ...rows.map(({ template }) => insertTemplate(env, null, template, now)),
    prepareAudit(env, { userId }, importing ? 'prompts.library.import' : 'prompts.library.create',
      'prompt_library', { sql: NEW_LIBRARY_ID_SQL }, importing ? { name, scenario, rows: rows.length } : { name, scenario }, request),
  ])
  const libraryId = Number(libraryResult.meta.last_row_id)
  const templates = rows.map(({ template }, index) => ({ id: Number(templateResults[index].meta.last_row_id), ...template }))
  return json({ library: { id: libraryId, name, scenario, status: 'draft', revision: 0, templates } }, { status: 201 })
}

export async function updatePromptLibrary(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'prompts:write')
  if (actor instanceof Response) return actor
  const libraryId = Number(new URL(request.url).pathname.match(/^\/api\/prompt-libraries\/(\d+)$/)?.[1])
  if (!Number.isInteger(libraryId) || libraryId <= 0) return badRequest('valid library id is required')

  const existing = await libraryById(env, libraryId).first<PromptLibraryRow>()
  if (!existing) return json({ error: 'Not found' }, { status: 404 })

  const body = await readJsonObject(request)
  const name = typeof body.name === 'string' ? body.name.trim() : existing.name
  const scenario = typeof body.scenario === 'string' ? body.scenario.trim() : existing.scenario
  if (!name) return badRequest('name is required')
  if (!ALLOWED_SCENARIOS.has(scenario)) return badRequest('scenario must be 裂变图 or 创意拍摄')
  const revisionError = checkExpectedRevision(body, existing.revision)
  if (revisionError) return revisionError

  const now = nowIso()
  const results = await savePromptRevision(env, libraryId, existing.revision, now, 'draft', [
    env.DB.prepare('UPDATE prompt_libraries SET name = ?, scenario = ? WHERE id = ?').bind(name, scenario, libraryId),
    prepareAudit(env, { userId: actor.user.id }, 'prompts.library.update', 'prompt_library', String(libraryId), { name, scenario }, request),
  ])
  if (results instanceof Response) return results
  return json({
    library: { ...existing, name, scenario, status: 'draft', updated_at: now, revision: existing.revision + 1 },
  })
}

export async function bulkUpdatePromptTemplates(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'prompts:write')
  if (actor instanceof Response) return actor
  const libraryId = libraryIdFromPath(request, 'templates/bulk')
  if (!Number.isInteger(libraryId) || libraryId <= 0) return badRequest('valid library id is required')

  const body = await readJsonObject(request)
  const rows = templateBatchInput(body.templates ?? [], true)
  if (rows instanceof Response) return rows
  const rawDeletedIds = body.deleted_template_ids ?? []
  if (!Array.isArray(rawDeletedIds)) return badRequest('deleted_template_ids must be an array')
  const deletedIds = rawDeletedIds.map(templateIdInput)
  if (deletedIds.some((id) => id === null)) return badRequest('deleted_template_ids must contain valid template ids')
  if (rows.length === 0 && deletedIds.length === 0) return badRequest('templates or deleted_template_ids are required')
  const touchedIds = [...rows.flatMap(({ id }) => id === null ? [] : [id]), ...deletedIds]
  if (new Set(touchedIds).size !== touchedIds.length) return badRequest('template ids must appear only once in the batch')

  const [libraryRows, activeTemplates] = await env.DB.batch<PromptLibraryRow | { id: number }>([
    libraryById(env, libraryId),
    env.DB.prepare('SELECT id FROM prompt_templates WHERE library_id = ? AND deleted_at IS NULL').bind(libraryId),
  ])
  const library = libraryRows.results[0] as PromptLibraryRow | undefined
  if (!library) return json({ error: 'Not found' }, { status: 404 })
  const revisionError = checkExpectedRevision(body, library.revision)
  if (revisionError) return revisionError
  const activeIds = new Set(activeTemplates.results.map(({ id }) => id))
  if (touchedIds.some((id) => id === null || !activeIds.has(id))) return json({ error: 'Not found' }, { status: 404 })

  const now = nowIso()
  const results = await savePromptRevision(env, libraryId, library.revision, now, 'draft', [
    ...rows.map(({ id, template }) => id === null
      ? insertTemplate(env, libraryId, template, now)
      : updateTemplateRecord(env, id, libraryId, template, now)),
    ...deletedIds.map((id) => env.DB.prepare(
      'UPDATE prompt_templates SET deleted_at = ?, updated_at = ? WHERE id = ? AND library_id = ? AND deleted_at IS NULL',
    ).bind(now, now, id, libraryId)),
    prepareAudit(env, { userId: actor.user.id }, 'prompts.templates.bulk_update', 'prompt_library', String(libraryId),
      { rows: rows.length, deleted_template_ids: deletedIds }, request),
  ])
  if (results instanceof Response) return results
  const savedTemplates = rows.map(({ id, template }, index) => ({
    id: id ?? Number(results[index + 1].meta.last_row_id),
    ...template,
    library_id: libraryId,
    updated_at: now,
  }))
  return json({ library_id: libraryId, revision: library.revision + 1, updated_at: now, templates: savedTemplates })
}

export async function exportPromptLibrary(request: Request, env: Env): Promise<Response> {
  const actor = await requirePromptReadAccess(request, env)
  if (actor instanceof Response) return actor
  const libraryId = libraryIdFromPath(request, 'export')
  if (!Number.isInteger(libraryId) || libraryId <= 0) return badRequest('valid library id is required')
  const [libraryRows, templateRows] = await env.DB.batch<PromptLibraryRow | PromptTemplateRow>([
    libraryById(env, libraryId),
    env.DB.prepare(`SELECT ${TEMPLATE_COLUMNS} FROM prompt_templates
      WHERE library_id = ? AND deleted_at IS NULL ORDER BY COALESCE(field_order, 999999), id`).bind(libraryId),
  ])
  const library = libraryRows.results[0] as PromptLibraryRow | undefined
  if (!library) return json({ error: 'Not found' }, { status: 404 })
  const templates = templateRows.results as PromptTemplateRow[]
  return json({
    library,
    templates: templates.map((template) => publicTemplate(template)),
  })
}

export async function updatePromptTemplate(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'prompts:write')
  if (actor instanceof Response) return actor
  const templateId = Number(new URL(request.url).pathname.match(/^\/api\/prompt-templates\/(\d+)$/)?.[1])
  if (!Number.isInteger(templateId) || templateId <= 0) return badRequest('valid template id is required')

  const [templateRows, libraryRows] = await env.DB.batch<PromptTemplateRow | { revision: number }>([
    env.DB.prepare(`SELECT ${TEMPLATE_COLUMNS} FROM prompt_templates WHERE id = ? AND deleted_at IS NULL`).bind(templateId),
    env.DB.prepare(`SELECT l.revision FROM prompt_libraries l
      JOIN prompt_templates t ON t.library_id = l.id WHERE t.id = ? AND t.deleted_at IS NULL`).bind(templateId),
  ])
  const existing = templateRows.results[0] as PromptTemplateRow | undefined
  const library = libraryRows.results[0] as { revision: number } | undefined
  if (!existing || !library) return json({ error: 'Not found' }, { status: 404 })

  const body = await readJsonObject(request)
  const merged = templateInput({
    group_name: body.group_name ?? existing.group_name,
    field_name: body.field_name ?? existing.field_name,
    source_field_id: body.source_field_id ?? existing.source_field_id,
    field_order: body.field_order ?? existing.field_order,
    visible: body.visible ?? Boolean(existing.visible),
    prompt_text: body.prompt_text ?? existing.prompt_text,
    size_label: body.size_label ?? existing.size_label,
    output_format: body.output_format ?? existing.output_format,
    quality: body.quality ?? existing.quality,
    reference_fields: body.reference_fields ?? parseStringArray(existing.reference_fields_json),
    word_count: body.word_count ?? existing.word_count,
    field_type: body.field_type ?? existing.field_type,
    custom_fields: body.custom_fields ?? fromJsonObject(existing.excel_meta_json).custom_fields,
    female_priority: body.female_priority ?? priorityValue(existing.excel_meta_json, 'female_priority'),
    male_neutral_priority: body.male_neutral_priority ?? priorityValue(existing.excel_meta_json, 'male_neutral_priority'),
    category_rules: body.category_rules ?? parseStringArray(existing.category_rules_json),
    gender_rules: body.gender_rules ?? parseStringArray(existing.gender_rules_json),
    priority: body.priority ?? priorityFor(existing.priority_json),
    enabled: body.enabled ?? Boolean(existing.enabled),
  })
  if (merged instanceof Response) return merged

  const now = nowIso()
  const results = await savePromptRevision(env, existing.library_id, library.revision, now, null, [
    updateTemplateRecord(env, templateId, existing.library_id, merged, now),
    prepareAudit(env, { userId: actor.user.id }, 'prompts.template.update', 'prompt_template', String(templateId), { templateId }, request),
  ])
  if (results instanceof Response) return results
  return json({ ok: true, template: { id: templateId, ...merged } })
}

export async function publishPromptLibrary(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'prompts:write')
  if (actor instanceof Response) return actor
  const libraryId = libraryIdFromPath(request, 'publish-version')
  if (!Number.isInteger(libraryId) || libraryId <= 0) return badRequest('valid library id is required')
  const [libraryRows, templateRows, versionRows] = await env.DB.batch<PromptLibraryRow | PromptTemplateRow | { template_id: number; version_no: number }>([
    libraryById(env, libraryId),
    env.DB.prepare(`SELECT ${TEMPLATE_COLUMNS} FROM prompt_templates
      WHERE library_id = ? AND deleted_at IS NULL AND enabled != 0 ORDER BY id`).bind(libraryId),
    env.DB.prepare(`SELECT t.id AS template_id, MAX(v.version_no) AS version_no
      FROM prompt_templates t JOIN prompt_template_versions v ON v.template_id = t.id
      WHERE t.library_id = ? AND t.deleted_at IS NULL AND t.enabled != 0 GROUP BY t.id`).bind(libraryId),
  ])
  const library = libraryRows.results[0] as PromptLibraryRow | undefined
  if (!library) return json({ error: 'Not found' }, { status: 404 })
  const revisionError = checkExpectedRevision(await readJsonObject(request), library.revision)
  if (revisionError) return revisionError

  const latest = new Map((versionRows.results as { template_id: number; version_no: number }[])
    .map(({ template_id, version_no }) => [template_id, version_no]))
  const now = nowIso()
  const versions = (templateRows.results as PromptTemplateRow[]).map((template) => ({
    template_id: template.id,
    version_no: (latest.get(template.id) ?? 0) + 1,
    template,
  }))
  const results = await savePromptRevision(env, libraryId, library.revision, now, 'published', versions.map((version) => env.DB.prepare(
    'INSERT INTO prompt_template_versions (template_id, version_no, snapshot_json, created_at, created_by) VALUES (?, ?, ?, ?, ?)',
  ).bind(version.template_id, version.version_no, toJson(snapshotFor(version.template, version.version_no, library.scenario)), now, actor.user.id)))
  if (results instanceof Response) return results
  const versionSet = versions.map(({ template_id, version_no }, index) => ({
    template_id, version_no, version_id: Number(results[index + 1].meta.last_row_id),
  }))
  await recordAudit(env, { userId: actor.user.id }, 'prompts.library.publish', 'prompt_library', String(libraryId), { version_set: versionSet }, request)
  return json({ library_id: libraryId, revision: library.revision + 1, updated_at: now, version_set: versionSet })
}

export async function resolvePrompts(request: Request, env: Env): Promise<Response> {
  const actor = await requirePromptReadAccess(request, env)
  if (actor instanceof Response) return actor
  const url = new URL(request.url)
  const libraryId = libraryIdFromPath(request, 'resolved')
  if (!Number.isInteger(libraryId) || libraryId <= 0) return badRequest('valid library id is required')
  const category = url.searchParams.get('category') || ''
  const gender = url.searchParams.get('gender') || ''
  const limit = limitFromSearch(url)
  const [libraryRows, templateRows, versionRows] = await env.DB.batch<PromptLibraryRow | PromptTemplateRow | PromptTemplateVersionRow>([
    libraryById(env, libraryId),
    env.DB.prepare(`SELECT ${TEMPLATE_COLUMNS} FROM prompt_templates
      WHERE library_id = ? AND deleted_at IS NULL AND enabled != 0 ORDER BY id`).bind(libraryId),
    latestVersionsByTemplate(env, libraryId),
  ])
  const library = libraryRows.results[0] as PromptLibraryRow | undefined
  if (!library) return json({ error: 'Not found' }, { status: 404 })
  if (library.status !== 'published') {
    return json({ error: 'prompt library must be published before it can be resolved', code: 'prompt_library_not_published' }, { status: 409 })
  }

  const enabledTemplates = templateRows.results as PromptTemplateRow[]
  const latestVersions = new Map((versionRows.results as PromptTemplateVersionRow[]).map((version) => [version.template_id, version]))
  if (enabledTemplates.some((template) => !latestVersions.has(template.id))) {
    return json({ error: 'published prompt library has enabled templates without a version', code: 'prompt_library_version_incomplete' }, { status: 409 })
  }
  const resolved = enabledTemplates
    .flatMap((template) => resolvedTemplateFor(template, latestVersions.get(template.id)))
    .filter((template) => matchesRules(template.category_rules, category) && matchesRules(template.gender_rules, gender))
    .sort((a, b) => a.priority - b.priority || a.template_id - b.template_id)
    .slice(0, limit)
    .map(({
      category_rules: _categoryRules,
      gender_rules: _genderRules,
      priority: _priority,
      source_field_id: _sourceFieldId,
      field_order: _fieldOrder,
      visible: _visible,
      reference_fields: _referenceFields,
      word_count: _wordCount,
      field_type: _fieldType,
      female_priority: _femalePriority,
      male_neutral_priority: _maleNeutralPriority,
      ...template
    }) => template)

  return json({ library_id: libraryId, templates: resolved })
}

function libraryById(env: Env, id: number): D1PreparedStatement {
  return env.DB.prepare(`SELECT ${LIBRARY_COLUMNS} FROM prompt_libraries WHERE id = ?`).bind(id)
}

function revisionConflict(): Response {
  return json({ error: 'Prompt 库已更新，请刷新后重试', code: 'prompt_library_revision_conflict' }, { status: 409 })
}

function checkExpectedRevision(body: Record<string, unknown>, currentRevision: number): Response | undefined {
  if (body.expected_revision === undefined) return
  if (!Number.isSafeInteger(body.expected_revision) || Number(body.expected_revision) < 0) return badRequest('expected_revision must be a nonnegative integer')
  if (body.expected_revision !== currentRevision) return revisionConflict()
}

async function savePromptRevision(
  env: Env, libraryId: number, revision: number, now: string, status: string | null, statements: D1PreparedStatement[],
): Promise<D1Result[] | Response> {
  try {
    // A stale revision violates NOT NULL and rolls back every statement in the batch.
    return await env.DB.batch([env.DB.prepare(
      `UPDATE prompt_libraries
       SET revision = CASE WHEN revision = ? THEN revision + 1 END, updated_at = ?, status = COALESCE(?, status)
       WHERE id = ?`,
    ).bind(revision, now, status, libraryId), ...statements])
  } catch (error) {
    if (error instanceof Error && error.message.includes('NOT NULL constraint failed: prompt_libraries.revision')) {
      return revisionConflict()
    }
    throw error
  }
}

function insertTemplate(env: Env, libraryId: number | null, template: TemplateInput, now: string): D1PreparedStatement {
  return env.DB.prepare(
    `INSERT INTO prompt_templates
       (library_id, group_name, field_name, source_field_id, field_order, visible, prompt_text,
        size_label, output_format, quality, reference_fields_json, word_count, field_type, excel_meta_json,
        category_rules_json, gender_rules_json, priority_json, enabled, updated_at)
     VALUES (${libraryId === null ? NEW_LIBRARY_ID_SQL : '?'}, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).bind(...(libraryId === null ? [] : [libraryId]), ...templateBindings(template, now))
}

function updateTemplateRecord(env: Env, templateId: number, libraryId: number, template: TemplateInput, now: string): D1PreparedStatement {
  return env.DB.prepare(
    `UPDATE prompt_templates
     SET group_name = ?,
         field_name = ?,
         source_field_id = ?,
         field_order = ?,
         visible = ?,
         prompt_text = ?,
         size_label = ?,
         output_format = ?,
         quality = ?,
         reference_fields_json = ?,
         word_count = ?,
         field_type = ?,
         excel_meta_json = ?,
         category_rules_json = ?,
         gender_rules_json = ?,
         priority_json = ?,
         enabled = ?,
         updated_at = ?
     WHERE id = ? AND library_id = ? AND deleted_at IS NULL`,
  ).bind(...templateBindings(template, now), templateId, libraryId)
}

function templateBindings(template: TemplateInput, now: string) {
  return [
    template.group_name,
    template.field_name,
    template.source_field_id,
    template.field_order,
    template.visible ? 1 : 0,
    template.prompt_text,
    template.size_label,
    template.output_format,
    template.quality,
    toJson(template.reference_fields),
    template.word_count,
    template.field_type,
    toJson(excelMetaFor(template)),
    toJson(template.category_rules),
    toJson(template.gender_rules),
    toJson({ default: template.priority }),
    template.enabled,
    now,
  ]
}

function templateBatchInput(raw: unknown, allowIds = false): Array<{ id: number | null; template: TemplateInput }> | Response {
  if (!Array.isArray(raw)) return badRequest('templates must be an array')
  const rows = []
  for (const [index, input] of raw.entries()) {
    const template = templateInput(input)
    if (template instanceof Response) return badRequest(`Prompt 第 ${index + 1} 行需要填写分组、字段名和 Prompt`)
    const rawId = allowIds ? input.id : null
    const id = rawId == null ? null : templateIdInput(rawId)
    if (rawId != null && id === null) return badRequest(`Prompt 第 ${index + 1} 行的模板 ID 无效`)
    rows.push({ id, template })
  }
  return rows
}

function templateIdInput(raw: unknown): number | null {
  const id = typeof raw === 'number' || typeof raw === 'string' ? Number(raw) : NaN
  return Number.isSafeInteger(id) && id > 0 ? id : null
}

function templateInput(raw: unknown): TemplateInput | Response {
  const input = raw && typeof raw === 'object' && !Array.isArray(raw) ? raw as Record<string, unknown> : {}
  const groupName = typeof input.group_name === 'string' ? input.group_name.trim() : ''
  const fieldName = typeof input.field_name === 'string' ? input.field_name.trim() : ''
  const promptText = typeof input.prompt_text === 'string' ? input.prompt_text.trim() : ''
  if (!groupName || !fieldName || !promptText) return badRequest('group_name, field_name, and prompt_text are required')
  return {
    group_name: groupName,
    field_name: fieldName,
    source_field_id: stringInput(input.source_field_id),
    field_order: integerOrNull(input.field_order),
    visible: input.visible === false || input.visible === 0 ? false : true,
    prompt_text: promptText,
    size_label: typeof input.size_label === 'string' && input.size_label.trim() ? input.size_label.trim() : '960x1280',
    output_format: typeof input.output_format === 'string' && input.output_format.trim() ? input.output_format.trim() : 'jpeg',
    quality: typeof input.quality === 'string' && input.quality.trim() ? input.quality.trim() : 'auto',
    reference_fields: Array.isArray(input.reference_fields) ? arrayOfStrings(input.reference_fields) : splitReferenceFields(input.reference_fields),
    word_count: integerOrNull(input.word_count),
    field_type: stringInput(input.field_type),
    custom_fields: customFields(input.custom_fields),
    female_priority: integerOrNull(input.female_priority),
    male_neutral_priority: integerOrNull(input.male_neutral_priority),
    category_rules: arrayOfStrings(input.category_rules),
    gender_rules: arrayOfStrings(input.gender_rules),
    priority: integerOrDefault(input.priority ?? input.female_priority ?? input.male_neutral_priority, 100),
    enabled: input.enabled === false || input.enabled === 0 ? 0 : 1,
  }
}

function publicTemplate(template: PromptTemplateRow): Record<string, unknown> {
  return {
    id: template.id,
    library_id: template.library_id,
    group_name: template.group_name,
    field_name: template.field_name,
    source_field_id: stringFrom(template.source_field_id, ''),
    field_order: numberOrNull(template.field_order),
    visible: template.visible !== 0,
    prompt_text: template.prompt_text,
    size_label: template.size_label,
    output_format: template.output_format,
    quality: template.quality,
    reference_fields: parseStringArray(template.reference_fields_json),
    word_count: numberOrNull(template.word_count),
    field_type: stringFrom(template.field_type, ''),
    custom_fields: customFields(fromJsonObject(template.excel_meta_json).custom_fields),
    female_priority: priorityValue(template.excel_meta_json, 'female_priority'),
    male_neutral_priority: priorityValue(template.excel_meta_json, 'male_neutral_priority'),
    category_rules: parseStringArray(template.category_rules_json),
    gender_rules: parseStringArray(template.gender_rules_json),
    priority: priorityFor(template.priority_json),
    enabled: Boolean(template.enabled),
    updated_at: template.updated_at,
  }
}

function snapshotFor(template: PromptTemplateRow, versionNo: number, scenario: string): Record<string, unknown> {
  return {
    template_id: template.id,
    library_id: template.library_id,
    version_no: versionNo,
    group_name: template.group_name,
    field_name: template.field_name,
    source_field_id: stringFrom(template.source_field_id, ''),
    field_order: numberOrNull(template.field_order),
    visible: template.visible !== 0,
    prompt_text: template.prompt_text,
    size_label: template.size_label,
    output_format: template.output_format,
    quality: template.quality,
    reference_fields: parseStringArray(template.reference_fields_json),
    word_count: numberOrNull(template.word_count),
    field_type: stringFrom(template.field_type, ''),
    custom_fields: customFields(fromJsonObject(template.excel_meta_json).custom_fields),
    female_priority: priorityValue(template.excel_meta_json, 'female_priority'),
    male_neutral_priority: priorityValue(template.excel_meta_json, 'male_neutral_priority'),
    category_rules: parseStringArray(template.category_rules_json),
    gender_rules: parseStringArray(template.gender_rules_json),
    priority: priorityFor(template.priority_json),
    enabled: Boolean(template.enabled),
    scenario,
  }
}

function latestVersionsByTemplate(env: Env, libraryId: number): D1PreparedStatement {
  return env.DB.prepare(
    `SELECT v.id, v.template_id, v.version_no, v.snapshot_json, v.created_at, v.created_by
     FROM prompt_template_versions v
     JOIN prompt_templates t ON t.id = v.template_id
     WHERE t.library_id = ? AND t.deleted_at IS NULL AND t.enabled != 0
       AND v.id = (SELECT id FROM prompt_template_versions
                   WHERE template_id = t.id ORDER BY version_no DESC, id DESC LIMIT 1)`,
  ).bind(libraryId)
}

function resolvedTemplateFor(template: PromptTemplateRow, version?: PromptTemplateVersionRow): ResolvedTemplate[] {
  if (version) {
    const snapshot = fromJsonObject(version.snapshot_json)
    return [{
      template_id: numberFrom(snapshot.template_id, version.template_id),
      version_id: version.id,
      group_name: stringFrom(snapshot.group_name, template.group_name),
      field_name: stringFrom(snapshot.field_name, template.field_name),
      source_field_id: stringFrom(snapshot.source_field_id, stringFrom(template.source_field_id, '')),
      field_order: numberOrNull(snapshot.field_order ?? template.field_order),
      visible: snapshot.visible === false ? false : template.visible !== 0,
      prompt_text: stringFrom(snapshot.prompt_text, template.prompt_text),
      size_label: stringFrom(snapshot.size_label, template.size_label),
      output_format: stringFrom(snapshot.output_format, template.output_format),
      quality: stringFrom(snapshot.quality, template.quality),
      reference_fields: arrayOfStrings(snapshot.reference_fields),
      word_count: numberOrNull(snapshot.word_count ?? template.word_count),
      field_type: stringFrom(snapshot.field_type, stringFrom(template.field_type, '')),
      custom_fields: customFields(snapshot.custom_fields),
      female_priority: numberOrNull(snapshot.female_priority ?? priorityValue(template.excel_meta_json, 'female_priority')),
      male_neutral_priority: numberOrNull(snapshot.male_neutral_priority ?? priorityValue(template.excel_meta_json, 'male_neutral_priority')),
      category_rules: arrayOfStrings(snapshot.category_rules),
      gender_rules: arrayOfStrings(snapshot.gender_rules),
      priority: integerOrDefault(snapshot.priority, priorityFor(template.priority_json)),
    }]
  }
  return []
}

function matchesRules(rules: string[], value: string): boolean {
  return rules.length === 0 || !value || rules.includes(value)
}

function libraryIdFromPath(request: Request, suffix: string): number {
  return Number(new URL(request.url).pathname.match(new RegExp(`^/api/prompt-libraries/(\\d+)/${suffix}$`))?.[1])
}

function limitFromSearch(url: URL): number {
  const limit = Number(url.searchParams.get('limit') || 50)
  return Number.isInteger(limit) && limit > 0 ? Math.min(limit, 100) : 50
}

function parseStringArray(value: string): string[] {
  try {
    return arrayOfStrings(JSON.parse(value))
  } catch {
    return []
  }
}

function arrayOfStrings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0).map((item) => item.trim()) : []
}

function splitReferenceFields(value: unknown): string[] {
  if (typeof value !== 'string') return []
  return value.split(/[,\n，、]/).map((item) => item.trim()).filter(Boolean)
}

function priorityFor(value: string): number {
  const priority = fromJsonObject(value).default
  return integerOrDefault(priority, 100)
}

function priorityValue(value: string, key: string): number | null {
  return integerOrNull(fromJsonObject(value)[key])
}

function excelMetaFor(template: TemplateInput): Record<string, unknown> {
  return {
    custom_fields: template.custom_fields,
    female_priority: template.female_priority,
    male_neutral_priority: template.male_neutral_priority,
  }
}

function integerOrDefault(value: unknown, fallback: number): number {
  const numberValue = Number(value)
  return Number.isInteger(numberValue) ? numberValue : fallback
}

function integerOrNull(value: unknown): number | null {
  const numberValue = Number(value)
  return Number.isInteger(numberValue) ? numberValue : null
}

function numberOrNull(value: unknown): number | null {
  const numberValue = Number(value)
  return Number.isFinite(numberValue) ? numberValue : null
}

function stringInput(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function stringFrom(value: unknown, fallback: string): string {
  return typeof value === 'string' ? value : fallback
}

function numberFrom(value: unknown, fallback: number): number {
  const numberValue = Number(value)
  return Number.isFinite(numberValue) ? numberValue : fallback
}

function customFields(value: unknown): Record<string, string> {
  const fields = value && typeof value === 'object' ? value as Record<string, unknown> : {}
  return Object.fromEntries(Array.from({ length: 10 }, (_, i) => `自定义${i + 1}`).map(name => [name, String(fields[name] ?? '').replace(/\s+/g, ' ').trim()]).filter(([, value]) => value))
}
