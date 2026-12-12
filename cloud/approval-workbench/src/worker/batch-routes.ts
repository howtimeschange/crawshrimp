import { prepareAudit, recordAudit } from './audit'
import { fromJsonObject, nowIso, toJson } from './db'
import type { Env } from './env'
import { badRequest, forbidden, json, readJsonObject } from './http'
import { requirePermission, type CurrentUser } from './auth-routes'
import { requireActiveMachine, type MachineRow } from './machine-routes'
import { assetUidConflictResponse, assetObjectReady, batchObjectKey, readyBatchAssetUids, sanitizedMeta, syncedVersionObjectKey, uploadedImageResourceStatement, upsertAsset, verifyAssetObject } from './asset-routes'
import {
  arrayBufferToDataUrl,
  canonicalOneXmModel,
  createAndPollOneXmImageTask,
  dataUrlToBytes,
  extensionForMime,
  mimeFromDataUrl,
  OneXmTaskFailed,
  oneXmTaskReceipt,
  type OneXmImageTaskResult,
  settleOneXmImageTask,
} from './one-xm-image'
import { redactSensitiveJson, redactSensitiveText } from './security/redact'
import { randomToken, sha256Hex } from './security/tokens'
import { submitPlanForClaim, TMALL_SUBMIT_CHECKPOINT_VERSION } from './tmall-submit-checkpoints'

interface BatchRow {
  id: number
  batch_uid: string
  local_instance_uid: string
  local_run_id: string
  title: string
  status: string
  review_revision: number
  prompt_library_id: number | null
  prompt_version_set_json: string
  source_machine_id: string | null
  created_by: number | null
  created_at: string
  updated_at: string
}

interface StyleRow {
  id: number
  batch_uid: string
  style_code: string
  item_id: string
  skc_code: string
  category: string
  gender: string
  status: string
  missing_prompt_reason: string
  source_summary_json: string
  review_summary_json: string
  submit_summary_json: string
}

interface AssetRow {
  id: number
  asset_uid: string
  batch_uid: string
  style_id: number
  kind: string
  status: string
  object_key: string
  filename: string
  content_hash: string
  uploaded_etag?: string | null
  content_version?: number
  prompt_template_version_id: number | null
  prompt_text: string
  parent_asset_uid: string | null
  generation_job_id: string | null
  meta_json: string
  created_at: string
  updated_at: string
}

interface AssetPreviewRow {
  id: number
  asset_uid: string
  batch_uid: string
  style_id: number
  kind: string
  status: string
  object_key: string
  filename: string
  content_hash: string
  parent_asset_uid: string | null
  created_at: string
  updated_at: string
}

interface DispatchJobRow {
  id: number
  job_uid: string
  batch_uid: string
  job_type: string
  status: string
  requested_by: number | null
  assigned_machine_id: string | null
  required_capabilities_json: string
  priority: number
  attempt_count: number
  max_attempts: number
  idempotency_key: string
  lease_id: string | null
  lease_expires_at: string | null
  payload_json: string
  result_json: string
  created_at: string
  updated_at: string
}

interface BatchSubmitSignal {
  latestSubmitStatus?: string
  hasSubmittedAsset: boolean
}

interface GenerationRequestRow {
  id: number
  request_uid: string
  batch_uid: string
  style_id: number
  source_asset_uid: string
  reference_asset_uids_json: string
  prompt_template_version_id: number | null
  prompt_text: string
  status: string
  dispatch_job_uid: string
  request_meta_json?: string
  upstream_task_json?: string
  slot_worker_expires_at?: string | null
  retryable_count?: number
  unknown_count?: number
  result_asset_uids_json?: string
  error_message?: string
  created_by: number | null
  created_at: string
  updated_at: string
}

interface ImageResourceRow {
  id: number
  resource_uid: string
  batch_uid: string
  style_code: string
  item_id: string
  kind: string
  asset_uid: string
  object_key: string
  filename: string
  content_hash: string
  source_label: string
  created_by_machine_id: string | null
  created_by_user_id: number | null
  created_at: string
  updated_at: string
}

const ALLOWED_KINDS = new Set(['source', 'reference', 'ai', 'table', 'log', 'result'])
const SUBMIT_MACHINE_MAX_AGE_MS = 2 * 60 * 1000
const GENERATION_MODELS = new Set(['gpt-image-2', 'gemini-3.1-flash-image-preview', 'gemini-3-pro-image-preview'])
for (const provider of ['woka', 'semir']) {
  for (const model of ['gpt-image-2', 'gpt-image-2.5', 'gemini-3.1-flash-image-preview', 'gemini-3-pro-image-preview']) GENERATION_MODELS.add(`${provider}/${model}`)
}
const GENERATION_SIZES = new Set(['1:1', '3:4', '4:3', '16:9', '9:16', '1024x1024', '1536x1024', '1024x1536', '2048x2048', '4096x4096'])
const GENERATION_QUALITIES = new Set(['auto', 'low', 'medium', 'high', 'standard', '1K', '2K', '4K'])
const GENERATION_FORMATS = new Set(['png', 'jpeg', 'jpg', 'webp'])
const SECRET_FIELD_PATTERN = /(^|[_-])(api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|secret|authorization)$/i
const DIRECT_GENERATION_LEASE_MS = 5 * 60_000
const SLOT_WORKER_LEASE_MS = 15 * 60_000
const MAX_DIRECT_GENERATION_INPUT_IMAGES = 8
const MAX_DIRECT_GENERATION_INPUT_BYTES = 10 * 1024 * 1024
const MAX_DIRECT_GENERATION_TOTAL_INPUT_BYTES = 32 * 1024 * 1024
const SUBMITTED_BATCH_STATUSES = new Set(['submitted'])

export async function syncBatch(request: Request, env: Env): Promise<Response> {
  const body = await readJsonObject(request)
  const actor = await syncActor(request, env, body)
  if (actor instanceof Response) return actor

  const batchUid = stringValue(body.batch_uid)
  const title = stringValue(body.title)
  if (!batchUid || !title) return badRequest('batch_uid and title are required')
  if (!isSafeIdentifier(batchUid)) return badRequest('batch_uid must be a safe identifier')
  const styles = Array.isArray(body.styles) ? body.styles.filter((style): style is Record<string, unknown> => style && typeof style === 'object' && !Array.isArray(style)) : []
  const existing = await env.DB.prepare('SELECT * FROM ai_image_batches WHERE batch_uid = ? LIMIT 1').bind(batchUid).first<BatchRow>()
  if (actor.machine && existing && existing.source_machine_id !== actor.machine.machine_id) {
    return forbidden('Only the source machine can sync this batch')
  }
  if (existing) {
    const submittedGuard = submittedBatchGuard(existing)
    if (submittedGuard) return submittedGuard
  }
  if (existing && await hasActiveSubmitJob(env, batchUid)) return json({ error: 'batch is locked while submission is active' }, { status: 409 })
  const now = nowIso()
  await env.DB.prepare(
    `INSERT INTO ai_image_batches
       (batch_uid, local_instance_uid, local_run_id, title, status, prompt_library_id, prompt_version_set_json, source_machine_id, created_by, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(batch_uid) DO UPDATE SET
       local_instance_uid = excluded.local_instance_uid,
       local_run_id = excluded.local_run_id,
       title = excluded.title,
       prompt_library_id = excluded.prompt_library_id,
       prompt_version_set_json = excluded.prompt_version_set_json,
       source_machine_id = excluded.source_machine_id,
       created_by = excluded.created_by,
       updated_at = excluded.updated_at`,
  )
    .bind(
      batchUid,
      stringValue(body.local_instance_uid),
      stringValue(body.local_run_id),
      title,
      existing?.status || 'syncing',
      numberOrNull(body.prompt_library_id),
      toJson(body.prompt_version_set ?? []),
      actor.sourceMachineId,
      actor.createdBy,
      now,
      now,
    )
    .run()

  const syncedStyles: Array<Record<string, string | number>> = []
  const incomingAssetUids = new Set<string>()
  const pendingUploads: Array<{ asset_uid: string; content_hash: string }> = []
  const indexedResources = existing
    ? (await env.DB.prepare('SELECT asset_uid, object_key FROM image_resources WHERE batch_uid = ?')
      .bind(batchUid).all<Pick<ImageResourceRow, 'asset_uid' | 'object_key'>>()).results : []
  const indexedKeys = new Map(indexedResources.map(row => [row.asset_uid, row.object_key]))
  try {
    for (const style of styles) {
      const styleId = await upsertStyle(env, batchUid, style)
      syncedStyles.push(syncedStyleResponse(style, styleId))
      const assets = Array.isArray(style.assets) ? style.assets.filter((asset): asset is Record<string, unknown> => asset && typeof asset === 'object' && !Array.isArray(asset)) : []
      for (const asset of assets) {
        const assetUid = stringValue(asset.asset_uid)
        if (assetUid) incomingAssetUids.add(assetUid)
        const planned = await upsertSyncedAsset(env, batchUid, styleId, asset, now)
        if (!await assetObjectReady(env, planned)) {
          pendingUploads.push({ asset_uid: planned.asset_uid, content_hash: planned.content_hash })
        } else if (indexedKeys.get(planned.asset_uid) !== planned.object_key) {
          const index = await uploadedImageResourceStatement(env, planned, actor.machine ?? actor.user, now)
          if (index) await index.run()
        }
      }
    }
    await deleteStalePlannedSyncedAssets(env, batchUid, incomingAssetUids)
  } catch (error) {
    const response = assetUidConflictResponse(error)
    if (response) return response
    if (error instanceof BatchSyncConflict) return json({ error: error.message }, { status: 409 })
    throw error
  }

  await recordAudit(env, auditActor(actor), 'batches.sync', 'ai_image_batch', batchUid, { style_count: styles.length }, request)
  if (existing) await recomputeReviewState(env, batchUid)
  const batch = await env.DB.prepare('SELECT * FROM ai_image_batches WHERE batch_uid = ? LIMIT 1').bind(batchUid).first<BatchRow>()
  return json({ batch, styles: syncedStyles, pending_uploads: pendingUploads }, { status: existing ? 200 : 201 })
}

export async function syncBatchComplete(request: Request, env: Env): Promise<Response> {
  const actor = await requireActiveMachine(request, env)
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromCompletePath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await env.DB.prepare('SELECT * FROM ai_image_batches WHERE batch_uid = ? LIMIT 1').bind(batchUid).first<BatchRow>()
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  if (batch.source_machine_id !== actor.machine_id) return forbidden('Only the source machine can complete sync for this batch')
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const styleCount = await env.DB.prepare('SELECT COUNT(*) as count FROM ai_image_styles WHERE batch_uid = ?').bind(batchUid).first<{ count: number }>()
  const aiAssetCount = await env.DB.prepare("SELECT COUNT(*) as count FROM ai_image_assets WHERE batch_uid = ? AND kind = 'ai' AND status IN ('uploaded','pending','approved','rejected','submitted')").bind(batchUid).first<{ count: number }>()
  if (!styleCount?.count || !aiAssetCount?.count) return badRequest('sync-complete requires at least one style and one AI asset')
  if (batch.status === 'syncing') {
    await env.DB.prepare("UPDATE ai_image_batches SET status = 'pending_review', updated_at = ? WHERE batch_uid = ? AND status = 'syncing'")
      .bind(nowIso(), batchUid).run()
  }
  const state = await recomputeReviewState(env, batchUid)
  await recordAudit(env, { machineId: actor.machine_id }, 'batches.sync_complete', 'ai_image_batch', batchUid, {}, request)
  return json({ ok: true, status: state.batchStatus })
}

export async function getBatch(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:read')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromDetailPath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await env.DB.prepare('SELECT * FROM ai_image_batches WHERE batch_uid = ? LIMIT 1').bind(batchUid).first<BatchRow>()
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const { results: styles } = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<StyleRow>()
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const { results: jobs } = await env.DB.prepare('SELECT * FROM dispatch_jobs WHERE batch_uid = ? ORDER BY id DESC').bind(batchUid).all<DispatchJobRow>()
  const { results: imageResources } = await env.DB.prepare('SELECT * FROM image_resources WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<ImageResourceRow>()
  const { results: generationRequests } = await env.DB.prepare(
    `SELECT r.*,
        (SELECT COUNT(*) FROM ai_generation_slots s WHERE s.request_uid = r.request_uid AND s.status IN ('failed','queued')) AS retryable_count,
        (SELECT COUNT(*) FROM ai_generation_slots s WHERE s.request_uid = r.request_uid AND s.status = 'unknown') AS unknown_count
     FROM ai_generation_requests r
     LEFT JOIN dispatch_jobs j ON j.job_uid = r.dispatch_job_uid AND j.job_type = 'generate_ai_image'
     WHERE r.batch_uid = ? AND (j.job_uid IS NULL OR r.id = COALESCE(
       (SELECT candidate.id FROM ai_generation_requests candidate WHERE candidate.dispatch_job_uid = j.job_uid
         AND candidate.request_uid = json_extract(j.payload_json, '$.request_uid')),
       (SELECT candidate.id FROM ai_generation_requests candidate WHERE candidate.dispatch_job_uid = j.job_uid
         ORDER BY candidate.id LIMIT 1)
     )) ORDER BY r.id DESC`).bind(batchUid).all<GenerationRequestRow>()
  const uploadReady = await readyBatchAssetUids(env, batchUid, assets)
  const reviewableStyles = new Set(styles.filter(style => style.status !== 'skipped').map(style => style.id))
  const missingApproved = assets.some(asset => reviewableStyles.has(asset.style_id) && asset.kind === 'ai'
    && asset.status === 'approved' && !uploadReady.has(asset.asset_uid))
  return json({
    batch: {
      ...batch,
      status: batch.status === 'ready_to_submit' && missingApproved ? 'pending_review' : batch.status,
      prompt_version_set: parseArray(batch.prompt_version_set_json),
      jobs: jobs.map(safeJobResponse),
      image_resources: imageResources,
      generation_requests: generationRequests.map(safeGenerationRequestResponse),
      styles: styles.map((style) => ({
        ...style,
        source_summary: fromJsonObject(style.source_summary_json),
        review_summary: fromJsonObject(style.review_summary_json),
        submit_summary: fromJsonObject(style.submit_summary_json),
        image_resources: imageResources.filter((resource) => resource.style_code === style.style_code && resource.item_id === style.item_id),
        assets: assets
          .filter((asset) => asset.style_id === style.id)
          .map(({ uploaded_etag, ...asset }) => ({
            ...asset,
            upload_ready: uploadReady.has(asset.asset_uid),
            meta: fromJsonObject(asset.meta_json),
          })),
      })),
    },
  })
}

export async function listBatches(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:read')
  if (actor instanceof Response) return actor
  const { results } = await env.DB.prepare('SELECT * FROM ai_image_batches ORDER BY created_at DESC LIMIT 100').all<BatchRow>()
  const batchUids = results.map((batch) => batch.batch_uid)
  const submitSignals = await loadBatchSubmitSignals(env, batchUids)
  const previews = await loadBatchPreviews(env, batchUids)
  return json({
    batches: results.map((batch) => ({
      ...batch,
      status: derivedBatchListStatus(batch, submitSignals.get(batch.batch_uid)),
      prompt_version_set: parseArray(batch.prompt_version_set_json),
      previews: previewsForBatch(previews, batch.batch_uid),
    })),
  })
}

export async function saveAssetDecision(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:review')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromAssetDecisionPath(request)
  const assetUid = assetUidFromDecisionPath(request)
  if (!batchUid || !assetUid) return badRequest('batch_uid and asset_uid are required')
  const body = await readJsonObject(request)
  const decision = stringValue(body.decision)
  if (!['approved', 'rejected', 'pending'].includes(decision)) return badRequest('decision must be approved, rejected, or pending')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const asset = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE asset_uid = ? LIMIT 1').bind(assetUid).first<AssetRow>()
  if (!asset || asset.batch_uid !== batchUid || asset.kind !== 'ai') return json({ error: 'Not found' }, { status: 404 })
  if (body.content_version !== undefined && Number(body.content_version) !== (asset.content_version ?? 1)) {
    return json({ error: 'asset version changed; refresh before reviewing' }, { status: 409 })
  }
  if (asset.status === 'submitted') return json({ error: 'submitted AI assets cannot be reviewed again' }, { status: 409 })
  if (await hasActiveSubmitJob(env, batchUid)) return json({ error: 'review decisions are locked while a submit job is active' }, { status: 409 })
  if (!await assetObjectReady(env, asset)) return json({ error: 'asset is waiting for upload', code: 'asset_upload_pending' }, { status: 409 })
  const now = nowIso()
  const updated = await env.DB.prepare(
    `UPDATE ai_image_assets SET status = ?, updated_at = ?
     WHERE asset_uid = ? AND batch_uid = ? AND kind = 'ai' AND status NOT IN ('planned','submitted') AND object_key = ?
       AND uploaded_etag IS ? AND content_version = ?
       AND NOT EXISTS (SELECT 1 FROM ai_image_batches WHERE batch_uid = ? AND status = 'submitted')
       AND NOT EXISTS (SELECT 1 FROM dispatch_jobs WHERE batch_uid = ? AND job_type = 'submit_tmall_material_test'
                       AND status IN ('queued', 'leased', 'running', 'uploading_results', 'cancel_requested'))`,
  ).bind(decision, now, assetUid, batchUid, asset.object_key, asset.uploaded_etag ?? null, asset.content_version ?? 1, batchUid, batchUid).run()
  if (Number(updated.meta.changes ?? 0) === 0) return json({ error: 'review decision is locked' }, { status: 409 })
  await appendApprovalEvent(env, batchUid, asset.style_id, assetUid, `asset.${decision}`, actor.user.id, { decision, note: stringValue(body.note), prompt_template_version_id: asset.prompt_template_version_id, prompt_text: asset.prompt_text }, now)
  const state = await recomputeReviewState(env, batchUid)
  await recordAudit(env, { userId: actor.user.id }, 'batches.asset_decision.save', 'ai_image_asset', assetUid, { batch_uid: batchUid, decision }, request)
  return json({ ok: true, decision, batch_status: state.batchStatus })
}

export async function createManualStyleAsset(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:review')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromManualAssetPath(request)
  const body = await readJsonObject(request)
  const styleId = Number(body.style_id)
  const assetUid = stringValue(body.asset_uid)
  const filename = stringValue(body.filename)
  const kind = stringValue(body.kind) || 'ai'
  if (!batchUid || !Number.isInteger(styleId) || styleId <= 0 || !assetUid || !filename) return badRequest('batch_uid, style_id, asset_uid, and filename are required')
  if (!isSafeIdentifier(assetUid)) return badRequest('asset_uid must be a safe identifier')
  if (!ALLOWED_KINDS.has(kind) || !['source', 'reference', 'ai'].includes(kind)) return badRequest('kind must be source, reference, or ai')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const style = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE id = ? AND batch_uid = ? LIMIT 1').bind(styleId, batchUid).first<StyleRow>()
  if (!style) return badRequest('style_id is not in batch')
  const safeAssetFilename = safeFilename(filename)
  const now = nowIso()
  try {
    await upsertAsset(env, {
      assetUid,
      batchUid,
      styleId,
      kind,
      status: 'planned',
      objectKey: batchObjectKey(batchUid, kind, `${assetUid}-${safeAssetFilename}`),
      filename: safeAssetFilename,
      contentHash: stringValue(body.content_hash),
      promptTemplateVersionId: numberOrNull(body.prompt_template_version_id),
      promptText: stringValue(body.prompt_text),
      parentAssetUid: nullableString(body.parent_asset_uid),
      generationJobId: nullableString(body.generation_job_id),
      meta: sanitizedMeta(body),
      now,
    })
  } catch (error) {
    const response = assetUidConflictResponse(error)
    if (response) return response
    throw error
  }
  await appendApprovalEvent(env, batchUid, styleId, assetUid, 'asset.manual_create', actor.user.id, { kind, prompt_template_version_id: numberOrNull(body.prompt_template_version_id), prompt_text: stringValue(body.prompt_text) }, now)
  await recomputeReviewState(env, batchUid)
  await recordAudit(env, { userId: actor.user.id }, 'batches.asset.manual_create', 'ai_image_asset', assetUid, { batch_uid: batchUid }, request)
  const objectKey = batchObjectKey(batchUid, kind, `${assetUid}-${safeAssetFilename}`)
  return json({
    ok: true,
    asset_uid: assetUid,
    object_key: objectKey,
    upload_url: `/api/assets/upload/${encodeURIComponent(objectKey)}`,
    method: 'PUT',
    headers: {},
  }, { status: 201 })
}

export async function createRegenerationJobs(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'jobs:regenerate')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromRegeneratePath(request)
  const body = await readJsonObject(request)
  const selected = stringArray(body.asset_uids ?? body.assetUids)
  const promptOverrides = promptOverrideMap(body.prompt_overrides ?? body.promptOverrides)
  const requestNonce = stringValue(body.request_nonce ?? body.requestNonce)
  if (!batchUid || selected.length === 0) return badRequest('batch_uid and asset_uids are required')
  return createRegenerationJobsForAssets(request, env, actor, batchUid, selected, promptOverrides, requestNonce)
}

export async function createRejectedRegenerationJobs(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'jobs:regenerate')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromRegenerateRejectedPath(request)
  const body = await readJsonObject(request)
  const promptOverrides = promptOverrideMap(body.prompt_overrides ?? body.promptOverrides)
  const requestNonce = stringValue(body.request_nonce ?? body.requestNonce)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const rejectedAssetUids = assets.filter((asset) => asset.kind === 'ai' && asset.status === 'rejected').map((asset) => asset.asset_uid)
  if (rejectedAssetUids.length === 0) return json({ jobs: [] })
  return createRegenerationJobsForAssets(request, env, actor, batchUid, rejectedAssetUids, promptOverrides, requestNonce)
}

async function createRegenerationJobsForAssets(
  request: Request,
  env: Env,
  actor: CurrentUser,
  batchUid: string,
  selected: string[],
  promptOverrides: Map<string, string>,
  requestNonce: string,
): Promise<Response> {
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const jobs: DispatchJobRow[] = []
  let created = false
  for (const assetUid of selected) {
    const asset = assets.find((row) => row.asset_uid === assetUid && row.kind === 'ai')
    if (!asset) return badRequest(`asset is not in batch: ${assetUid}`)
    if (asset.status !== 'rejected') return json({ error: 'regeneration requires selected rejected assets' }, { status: 409 })
    const promptText = promptOverrides.get(asset.asset_uid) || asset.prompt_text
    const promptHash = await sha256Hex(promptText)
    const referenceAssetUids = assets
      .filter((row) => row.style_id === asset.style_id && ['source', 'reference'].includes(row.kind) && row.status === 'uploaded')
      .map((row) => row.asset_uid)
    const resultAssetUid = `regen-${randomToken('job').replace(/^job-/, '')}`
    const payload = {
      batch_uid: batchUid,
      style_id: asset.style_id,
      asset_uid: resultAssetUid,
      rejected_asset_uid: asset.asset_uid,
      prompt_text: promptText,
      original_prompt_text: asset.prompt_text,
      reference_asset_uids: referenceAssetUids,
      parent_asset_uid: asset.asset_uid,
      request_nonce: requestNonce,
    }
    const baseIdempotencyKey = `regenerate_ai_image:${batchUid}:${assetUid}:${promptHash}`
    const idempotencyKey = requestNonce ? `${baseIdempotencyKey}:${requestNonce}` : baseIdempotencyKey
    const existing = await findDispatchJob(env, 'regenerate_ai_image', idempotencyKey)
    const requeueExisting = shouldRequeueExistingJob(existing)
    const jobSpec = {
      batchUid,
      jobType: 'regenerate_ai_image',
      requestedBy: actor.user.id,
      assignedMachineId: null,
      requiredCapabilities: ['regenerate_ai_image'],
      priority: 50,
      maxAttempts: 1,
      idempotencyKey,
      payload,
    }
    const job = existing
      ? requeueExisting
        ? await requeueDispatchJob(env, existing, jobSpec)
        : existing
      : await insertDispatchJob(env, jobSpec)
    jobs.push(job)
    if (!existing || requeueExisting) created = true
  }
  await recordAudit(env, { userId: actor.user.id }, 'jobs.regenerate_ai_image.create', 'ai_image_batch', batchUid, { asset_uids: selected }, request)
  return json({ jobs }, { status: created ? 201 : 200 })
}

export async function createGenerationJob(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'jobs:generate')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromGeneratePath(request)
  const body = await readJsonObject(request)
  if (containsSecretishInput(body)) return badRequest('generation request must not include secrets or data URLs')
  const styleId = Number(body.style_id ?? body.styleId)
  const sourceAssetUid = stringValue(body.source_asset_uid ?? body.sourceAssetUid)
  const referenceAssetUids = stringArray(body.reference_asset_uids ?? body.referenceAssetUids)
  const promptText = stringValue(body.prompt_text ?? body.promptText)
  const promptTemplateVersionId = numberOrNull(body.prompt_template_version_id ?? body.promptTemplateVersionId)
  const machineId = stringValue(body.machine_id ?? body.machineId)
  const requestNonce = stringValue(body.request_nonce ?? body.requestNonce)
  const model = stringValue(body.model) || 'gpt-image-2'
  const size = stringValue(body.size) || '1:1'
  const quality = stringValue(body.quality) || 'auto'
  const outputFormat = normalizeOutputFormat(stringValue(body.output_format ?? body.outputFormat) || 'png')
  const count = Number(body.count ?? 1)
  if (!batchUid || !Number.isInteger(styleId) || styleId <= 0 || !sourceAssetUid || !promptText) {
    return badRequest('batch_uid, style_id, source_asset_uid, and prompt_text are required')
  }
  if (!GENERATION_MODELS.has(model)) return badRequest('unsupported generation model')
  if (!GENERATION_SIZES.has(size)) return badRequest('unsupported generation size')
  if (!GENERATION_QUALITIES.has(quality)) return badRequest('unsupported generation quality')
  if (!GENERATION_FORMATS.has(outputFormat)) return badRequest('unsupported output_format')
  if (!Number.isInteger(count) || count < 1 || count > 8) return badRequest('count must be an integer from 1 to 8')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const style = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE id = ? AND batch_uid = ? LIMIT 1').bind(styleId, batchUid).first<StyleRow>()
  if (!style) return badRequest('style_id is not in batch')
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const sourceAsset = assets.find((asset) => asset.asset_uid === sourceAssetUid && asset.style_id === styleId && ['source', 'reference'].includes(asset.kind) && asset.status === 'uploaded')
  if (!sourceAsset) return badRequest('source_asset_uid must be an uploaded source/reference asset in the selected style')
  const missingReference = referenceAssetUids.find((assetUid) => !assets.some((asset) => asset.asset_uid === assetUid && asset.style_id === styleId && ['source', 'reference'].includes(asset.kind) && asset.status === 'uploaded'))
  if (missingReference) return badRequest(`reference asset is not uploaded in style: ${missingReference}`)
  if (machineId) {
    const machine = await env.DB.prepare('SELECT * FROM task_machines WHERE machine_id = ? LIMIT 1').bind(machineId).first<MachineRow>()
    if (!machine || machine.auth_status !== 'active') return badRequest('selected machine must be active')
    if (!parseArray(machine.capabilities_json).includes('generate_ai_image')) return badRequest('selected machine lacks generate_ai_image capability')
  }
  const promptHash = await sha256Hex(promptText)
  const refsHash = await sha256Hex(JSON.stringify(referenceAssetUids))
  const promptTemplateVersionKey = promptTemplateVersionId ?? ''
  const settingsHash = await sha256Hex(JSON.stringify({ model, size, quality, output_format: outputFormat, count }))
  const intent = [batchUid, styleId, sourceAssetUid, promptHash, refsHash, promptTemplateVersionKey, settingsHash, machineId, requestNonce]
  const legacyKey = `generate_ai_image:${intent.join(':')}`
  const legacyJob = await findDispatchJob(env, 'generate_ai_image', legacyKey)
  const legacyPayload = fromJsonObject(legacyJob?.payload_json)
  const matchesLegacy = legacyJob && legacyJob.batch_uid === batchUid && Number(legacyPayload.style_id) === styleId
    && legacyPayload.source_asset_uid === sourceAssetUid && stringValue(legacyPayload.machine_id) === machineId
    && stringValue(legacyPayload.request_nonce) === requestNonce
  const idempotencyKey = matchesLegacy ? legacyKey : `generate_ai_image:v2:${await sha256Hex(toJson(intent))}`
  const resultAssetUids = Array.from({ length: count }, (_, index) => `gen-result-${randomToken('job').replace(/^job-/, '')}-${index + 1}`)
  const payload = {
    request_uid: randomToken('gen'),
    batch_uid: batchUid,
    style_id: styleId,
    style_code: style.style_code,
    item_id: style.item_id,
    skc_code: style.skc_code,
    category: style.category,
    gender: style.gender,
    source_asset_uid: sourceAssetUid,
    reference_asset_uids: referenceAssetUids,
    prompt_template_version_id: promptTemplateVersionId,
    prompt_text: promptText,
    model,
    size,
    quality,
    output_format: outputFormat,
    count,
    machine_id: machineId || null,
    result_asset_uids: resultAssetUids,
    request_nonce: requestNonce,
  }
  const now = nowIso()
  const [dispatchWrite] = await env.DB.batch([
    env.DB.prepare(
      `INSERT INTO dispatch_jobs
         (job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id, required_capabilities_json,
          priority, max_attempts, idempotency_key, payload_json, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
       ON CONFLICT(job_type, idempotency_key) DO UPDATE SET
         status = 'queued', assigned_machine_id = excluded.assigned_machine_id,
         required_capabilities_json = excluded.required_capabilities_json,
         priority = excluded.priority, attempt_count = 0, max_attempts = excluded.max_attempts,
         cancel_requested = 0, lease_id = NULL, lease_expires_at = NULL, result_json = '{}',
         payload_json = json_set(excluded.payload_json, '$.request_uid', COALESCE(
           NULLIF(json_extract(dispatch_jobs.payload_json, '$.request_uid'), ''),
           (SELECT request_uid FROM ai_generation_requests WHERE dispatch_job_uid = dispatch_jobs.job_uid ORDER BY id LIMIT 1),
           json_extract(excluded.payload_json, '$.request_uid'))),
         updated_at = excluded.updated_at
       WHERE dispatch_jobs.status IN ('cancelled','retryable_failed','terminal_failed','lease_expired',
         'blocked_needs_login','blocked_config_missing','created')`,
    ).bind(randomToken('job'), batchUid, 'generate_ai_image', 'queued', actor.user.id, machineId || null,
      toJson(['generate_ai_image']), 50, 1, idempotencyKey, toJson(payload), now, now),
    env.DB.prepare(
      `INSERT INTO ai_generation_requests
         (request_uid, batch_uid, style_id, source_asset_uid, reference_asset_uids_json,
          prompt_template_version_id, prompt_text, status, dispatch_job_uid, created_by, created_at, updated_at)
       SELECT json_extract(j.payload_json, '$.request_uid'), j.batch_uid, ?, ?, ?, ?, ?,
         CASE j.status WHEN 'succeeded' THEN 'completed' WHEN 'cancelled' THEN 'cancelled'
           WHEN 'terminal_failed' THEN 'failed' WHEN 'blocked_needs_login' THEN 'failed' ELSE 'queued' END,
         j.job_uid, j.requested_by, j.created_at, ?
       FROM dispatch_jobs j
       WHERE j.job_type = 'generate_ai_image' AND j.idempotency_key = ?
         AND NULLIF(json_extract(j.payload_json, '$.request_uid'), '') IS NOT NULL
         AND NOT EXISTS (SELECT 1 FROM ai_generation_requests WHERE dispatch_job_uid = j.job_uid)`,
    ).bind(styleId, sourceAssetUid, toJson(referenceAssetUids), promptTemplateVersionId, promptText, now, idempotencyKey),
    env.DB.prepare(
      `UPDATE ai_generation_requests SET status = 'queued', updated_at = ?
       WHERE status != 'queued' AND dispatch_job_uid IN (
         SELECT job_uid FROM dispatch_jobs WHERE job_type = 'generate_ai_image' AND idempotency_key = ? AND status = 'queued')`,
    ).bind(now, idempotencyKey),
  ])
  const job = await findDispatchJob(env, 'generate_ai_image', idempotencyKey)
  if (!job) throw new Error('generate_ai_image dispatch job was not created')
  const requestUid = await generationRequestUidForJob(env, job)
  const created = Number(dispatchWrite.meta.changes ?? 0) > 0
  if (created) {
    await recordAudit(env, { userId: actor.user.id }, 'jobs.generate_ai_image.create', 'ai_image_batch', batchUid, { style_id: styleId, source_asset_uid: sourceAssetUid, machine_id: machineId }, request)
  }
  return json({ job, request_uid: requestUid }, { status: created ? 201 : 200 })
}

export async function createDirectGeneration(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'jobs:generate')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromGenerateDirectPath(request)
  const body = await readJsonObject(request)
  if (containsSecretishInput(body)) return badRequest('generation request must not include secrets or data URLs')
  if (body.retry_request_uid) return retryDirectGenerationSlots(env, batchUid, stringValue(body.retry_request_uid), actor.user.id)
  const styleId = Number(body.style_id ?? body.styleId)
  const sourceAssetUid = stringValue(body.source_asset_uid ?? body.sourceAssetUid)
  const referenceAssetUids = uniqueStrings(stringArray(body.reference_asset_uids ?? body.referenceAssetUids))
  const promptText = stringValue(body.prompt_text ?? body.promptText)
  const promptTemplateVersionId = numberOrNull(body.prompt_template_version_id ?? body.promptTemplateVersionId)
  const model = canonicalOneXmModel(stringValue(body.model) || 'gpt-image-2')
  const size = stringValue(body.size) || '1:1'
  const quality = stringValue(body.quality) || 'auto'
  const outputFormat = normalizeOutputFormat(stringValue(body.output_format ?? body.outputFormat) || 'png')
  const count = Number(body.count ?? 1)
  if (!batchUid || !Number.isInteger(styleId) || styleId <= 0 || !sourceAssetUid || !promptText) {
    return badRequest('batch_uid, style_id, source_asset_uid, and prompt_text are required')
  }
  if (!GENERATION_MODELS.has(model)) return badRequest('unsupported generation model')
  if (!GENERATION_SIZES.has(size)) return badRequest('unsupported generation size')
  if (!GENERATION_QUALITIES.has(quality)) return badRequest('unsupported generation quality')
  if (!GENERATION_FORMATS.has(outputFormat)) return badRequest('unsupported output_format')
  if (!Number.isInteger(count) || count < 1 || count > 8) return badRequest('count must be an integer from 1 to 8')
  const clientRequestId = body.client_request_id
  if (clientRequestId !== undefined && (typeof clientRequestId !== 'string' || !/^[a-zA-Z0-9_-]{16,80}$/.test(clientRequestId))) {
    return badRequest('invalid client_request_id')
  }
  const requestUid = clientRequestId
    ? `gen_${await sha256Hex(toJson([actor.user.id, batchUid, clientRequestId]))}`
    : randomToken('gen')
  const useSlots = /^(woka|semir)\/gemini-/.test(model)
  const requestMeta = { mode: 'direct_cloud', model, size, quality, output_format: outputFormat, count }
  const requestHash = await sha256Hex(toJson([styleId, sourceAssetUid, referenceAssetUids, promptTemplateVersionId, promptText, requestMeta]))
  const readExistingRequest = async (row?: GenerationRequestRow) => {
    const existing = row ?? await loadDirectGenerationRequest(env, requestUid)
    if (!existing || existing.created_by !== actor.user.id || existing.batch_uid !== batchUid
      || fromJsonObject(existing.request_meta_json).request_hash !== requestHash) {
      return json({ error: 'client_request_id was already used for a different generation' }, { status: 409 })
    }
    return directGenerationResponse(env, requestUid, existing)
  }
  if (clientRequestId) {
    const existing = await loadDirectGenerationRequest(env, requestUid)
    if (existing) return readExistingRequest(existing)
  }
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const style = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE id = ? AND batch_uid = ? LIMIT 1').bind(styleId, batchUid).first<StyleRow>()
  if (!style) return badRequest('style_id is not in batch')
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const sourceAsset = assets.find((asset) => asset.asset_uid === sourceAssetUid && asset.style_id === styleId && ['source', 'reference'].includes(asset.kind) && asset.status === 'uploaded')
  if (!sourceAsset) return badRequest('source_asset_uid must be an uploaded source/reference asset in the selected style')
  const missingReference = referenceAssetUids.find((assetUid) => !assets.some((asset) => asset.asset_uid === assetUid && asset.style_id === styleId && ['source', 'reference'].includes(asset.kind) && asset.status === 'uploaded'))
  if (missingReference) return badRequest(`reference asset is not uploaded in style: ${missingReference}`)
  const generationAssetUids = uniqueStrings([sourceAssetUid, ...referenceAssetUids])
  if (generationAssetUids.length > MAX_DIRECT_GENERATION_INPUT_IMAGES) {
    return badRequest(`direct cloud generation supports at most ${MAX_DIRECT_GENERATION_INPUT_IMAGES} source/reference images`)
  }

  const now = nowIso()
  const slotWorkerToken = useSlots ? randomToken('worker') : null
  const inserted = await insertDirectGenerationRequest(env, {
    requestUid,
    batchUid,
    styleId,
    sourceAssetUid,
    referenceAssetUids,
    promptTemplateVersionId,
    promptText,
    status: 'running',
    requestMeta: { ...requestMeta, request_hash: requestHash, ...(useSlots ? {
      slot_count: count,
      input_keys: generationAssetUids.map(uid => assets.find(asset => asset.asset_uid === uid)?.object_key),
    } : {}) },
    actorUserId: actor.user.id,
    now,
    slotCount: useSlots ? count : 0,
    slotWorkerToken,
  })
  if (!inserted) return readExistingRequest()

  const details = { requestUid, batchUid, style, sourceAssetUid, promptTemplateVersionId,
    promptText, model, size, quality, outputFormat, userId: actor.user.id }
  const audit = directGenerationAudit(env, request, actor.user.id, details, false)
  let receivedHandle = false
  let startedSubmission = false
  let result: OneXmImageTaskResult
  try {
    const generationAssets = generationAssetUids.map((assetUid) => assets.find((asset) => asset.asset_uid === assetUid)).filter((asset): asset is AssetRow => Boolean(asset))
    const imageDataUrls = await assetsToDataUrls(env, generationAssets)
    if (slotWorkerToken) {
      return runDirectGenerationSlots(env, details, slotWorkerToken, buildDirectGenerationPrompt(promptText, generationAssets, size, quality), imageDataUrls)
        .catch(error => json({ error: directGenerationErrorMessage(error), request_uid: requestUid }, { status: directGenerationErrorStatus(error) }))
    }
    startedSubmission = true
    result = await createAndPollOneXmImageTask(env, {
      model,
      prompt: buildDirectGenerationPrompt(promptText, generationAssets, size, quality),
      imageDataUrls,
      size,
      quality,
      outputFormat,
      count,
      idempotencyKey: requestUid,
      onTaskCreated: async (task) => {
        if (task.id || task.poll_url) {
          await updateRunningDirectGeneration(env, requestUid, { ...task, status: 'queued' }, '')
          receivedHandle = true
        }
      },
    })
  } catch (error) {
    const status = directGenerationErrorStatus(error)
    const reason = directGenerationErrorMessage(error)
    const uncertain = startedSubmission && !receivedHandle && !(error instanceof OneXmTaskFailed) && status >= 500
    const message = uncertain ? `生成提交回执未知，请先核对上游任务。 ${reason}` : reason
    const updated = await saveDirectGenerationError(env, requestUid, message, audit, !receivedHandle || error instanceof OneXmTaskFailed)
    if (!updated) return directGenerationResponse(env, requestUid)
    return json({ error: message, request_uid: requestUid }, { status })
  }

  if (result.status === 'running') {
    const updated = await updateRunningDirectGeneration(env, requestUid, oneXmTaskReceipt(result.task), result.error || '', audit)
    if (!updated) return directGenerationResponse(env, requestUid)
    return json({ status: 'running', request_uid: requestUid, next_poll_after_ms: result.nextPollAfterMs }, { status: 202 })
  }
  return finalizeDirectGeneration(env, details, audit, oneXmTaskReceipt(result.task), result.dataUrls.slice(0, count))
}

export async function pollDirectGeneration(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'jobs:generate')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromGenerationRequestPollPath(request)
  const requestUid = generationRequestUidFromPollPath(request)
  if (!batchUid || !requestUid) return badRequest('batch_uid and request_uid are required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const generationRequest = await loadDirectGenerationRequest(env, requestUid)
  if (!generationRequest || generationRequest.batch_uid !== batchUid) return json({ error: 'Not found' }, { status: 404 })
  if (generationRequest.dispatch_job_uid) return json({ error: 'generation request is not a direct cloud generation request' }, { status: 409 })
  if (!['queued', 'running', 'finalizing', 'partial', 'unknown'].includes(generationRequest.status)) {
    return directGenerationResponse(env, requestUid, generationRequest)
  }
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard

  const leaseCutoff = new Date(Date.now() - DIRECT_GENERATION_LEASE_MS).toISOString()
  const isFinalizing = generationRequest.status === 'finalizing'
  if (isFinalizing && generationRequest.updated_at > leaseCutoff) {
    return directGenerationResponse(env, requestUid, generationRequest)
  }
  const style = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE id = ? AND batch_uid = ? LIMIT 1')
    .bind(generationRequest.style_id, batchUid)
    .first<StyleRow>()
  if (!style) return json({ error: 'generation request style was not found' }, { status: 409 })
  const requestMeta = fromJsonObject(generationRequest.request_meta_json)
  const details = {
    requestUid,
    batchUid,
    style,
    sourceAssetUid: generationRequest.source_asset_uid,
    promptTemplateVersionId: generationRequest.prompt_template_version_id,
    promptText: generationRequest.prompt_text,
    model: canonicalOneXmModel(stringValue(requestMeta.model) || 'gpt-image-2'),
    size: stringValue(requestMeta.size) || '1:1',
    quality: stringValue(requestMeta.quality) || 'auto',
    outputFormat: normalizeOutputFormat(stringValue(requestMeta.output_format) || 'png'),
    userId: generationRequest.created_by ?? actor.user.id,
  }
  const audit = directGenerationAudit(env, request, actor.user.id, details, true)
  const upstreamTask = fromJsonObject(generationRequest.upstream_task_json)
  if (requestMeta.slot_count) {
    await recoverDirectGenerationSlots(env, details)
    return directGenerationResponse(env, requestUid)
  }

  try {
    if (isFinalizing) {
      const checkpoint = await env.ASSETS.get(directGenerationCheckpointKey(details))
      if (checkpoint) {
        return await finalizeDirectGeneration(env, details, audit, upstreamTask, [], await checkpoint.json<StagedDirectAsset[]>())
      }
    }
    const receipt = oneXmTaskReceipt(upstreamTask)
    if (!receipt.id && !receipt.poll_url && !isFinalizing) {
      // Compatible gateways return image bytes on the original request without a polling receipt.
      if (/^(woka|semir)\//.test(details.model)) return directGenerationResponse(env, requestUid, generationRequest)
      if (generationRequest.updated_at <= leaseCutoff) {
        await saveDirectGenerationError(env, requestUid, '生成提交回执未知，请核对上游任务后再发起新的生成。', audit, true, generationRequest)
        return directGenerationResponse(env, requestUid)
      }
      return directGenerationResponse(env, requestUid, generationRequest)
    }
    if (isFinalizing && !receipt.id && !receipt.poll_url) {
      await saveDirectGenerationError(env, requestUid, '生成结果未能保存，请核对上游后再发起新的生成。', audit, true, generationRequest)
      return directGenerationResponse(env, requestUid)
    }
    const result = await settleOneXmImageTask(env, upstreamTask, details.model)
    if (result.status === 'running') {
      if (!isFinalizing) {
        const updated = await updateRunningDirectGeneration(env, requestUid, oneXmTaskReceipt(result.task), result.error || '', audit, generationRequest)
        if (updated) return json({ status: 'running', request_uid: requestUid, next_poll_after_ms: result.nextPollAfterMs }, { status: 202 })
      }
      return directGenerationResponse(env, requestUid)
    }

    return await finalizeDirectGeneration(env, details, audit, oneXmTaskReceipt(result.task), result.dataUrls.slice(0, normalizeGenerationCount(requestMeta.count)))
  } catch (error) {
    const message = directGenerationErrorMessage(error)
    const updated = await saveDirectGenerationError(env, requestUid, message, audit, error instanceof OneXmTaskFailed, generationRequest)
    if (!updated) {
      const current = await loadDirectGenerationRequest(env, requestUid)
      if (current?.status !== generationRequest.status || current.updated_at !== generationRequest.updated_at) {
        return directGenerationResponse(env, requestUid, current ?? undefined)
      }
    }
    return json({ error: message, request_uid: requestUid }, { status: directGenerationErrorStatus(error) })
  }
}

export async function exportReviewDetail(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:read')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromReviewDetailPath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const { results: styles } = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<StyleRow>()
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const { results: events } = await env.DB.prepare('SELECT * FROM approval_events WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all()
  return json({ batch, styles, assets, approval_events: events })
}

export async function listImageResources(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:read')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromImageResourcesPath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const searchParams = new URL(request.url).searchParams
  const styleCode = stringValue(searchParams.get('style_code'))
  const itemId = stringValue(searchParams.get('item_id'))
  const filters = ['batch_uid = ?']
  const values: string[] = [batchUid]
  if (styleCode) {
    filters.push('style_code = ?')
    values.push(styleCode)
  }
  if (itemId) {
    filters.push('item_id = ?')
    values.push(itemId)
  }
  const statement = env.DB.prepare(`SELECT * FROM image_resources WHERE ${filters.join(' AND ')} ORDER BY id ASC`).bind(...values)
  const { results } = await statement.all<ImageResourceRow>()
  return json({ image_resources: results })
}

export async function markBatchReady(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:review')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromMarkReadyPath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const submittedGuard = submittedBatchGuard(batch)
  if (submittedGuard) return submittedGuard
  const state = await recomputeReviewState(env, batchUid)
  if (!state.ready) return json({ error: 'every non-skipped style must have at least one approved AI asset' }, { status: 409 })
  await recordAudit(env, { userId: actor.user.id }, 'batches.ready_to_submit.mark', 'ai_image_batch', batchUid, {}, request)
  return json({ ok: true, status: state.batchStatus })
}

export async function getSubmitPlan(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:read')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromSubmitPlanPath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  return json({ submit_plan: await buildSubmitPlan(env, batchUid, batch.review_revision ?? 0) })
}

export async function createSubmitJob(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'jobs:submit')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromSubmitPath(request)
  const body = await readJsonObject(request)
  const machineId = stringValue(body.machine_id ?? body.machineId)
  if (!batchUid || !machineId) return badRequest('batch_uid and machine_id are required')
  const batch = await loadBatch(env, batchUid)
  if (!batch) return json({ error: 'Not found' }, { status: 404 })
  const idempotencyKey = `submit_tmall_material_test:${batchUid}`
  const existing = await findDispatchJob(env, 'submit_tmall_material_test', idempotencyKey)
  if (batch.status === 'submitted' || existing?.status === 'succeeded' || await hasSucceededSubmitJob(env, batchUid)) {
    return json({ error: 'batch has already been submitted' }, { status: 409 })
  }
  if (await hasAmbiguousLegacySubmit(env, batchUid)) {
    return json({
      error: '历史任务缺少逐款回执。请先在天猫测图后台核对商品和平台任务编号，再仅对确认未提交的款建立新批次。',
      code: 'legacy_submit_receipts_missing',
    }, { status: 409 })
  }
  if (!existing && await hasActiveSubmitJob(env, batchUid)) {
    return json({ error: 'batch already has an active submit job', code: 'batch_submit_active' }, { status: 409 })
  }
  if (existing && activeDispatchStatuses.has(existing.status)) {
    return json({ job: existing, submit_plan: fromJsonObject(existing.payload_json).submit_plan }, { status: 200 })
  }
  const revision = batch.review_revision ?? 0
  if (body.review_revision !== undefined && Number(body.review_revision) !== revision) return reviewVersionConflict()
  await recomputeReviewState(env, batchUid)
  const machine = await env.DB.prepare('SELECT * FROM task_machines WHERE machine_id = ? LIMIT 1').bind(machineId).first<MachineRow>()
  if (!machine || machine.auth_status !== 'active') return badRequest('selected machine must be active')
  if (!isFreshOnlineSubmitMachine(machine)) return json({ error: 'selected machine must be online and recently seen before submit' }, { status: 409 })
  if (!parseArray(machine.capabilities_json).includes('submit_tmall_material_test')) return badRequest('selected machine lacks submit_tmall_material_test capability')
  const submitPlan = await buildSubmitPlan(env, batchUid, revision)
  if (!submitPlan.ready) return json({ error: 'every non-skipped style must have at least one approved AI asset before submit' }, { status: 409 })
  const versionedPlan = { ...submitPlan, checkpoint_version: TMALL_SUBMIT_CHECKPOINT_VERSION }
  if ((await submitPlanForClaim(env, versionedPlan)).has_unknown_previous_version) {
    return json({
      error: '这批商品的早前素材版本仍有待核对的天猫任务。请先核对原任务，或按原审核素材续跑。',
      code: 'submit_previous_asset_version_unknown',
    }, { status: 409 })
  }
  const now = nowIso()
  const jobUid = randomToken('job')
  const queued = await env.DB.prepare(
    `INSERT INTO dispatch_jobs
       (job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id, required_capabilities_json,
        priority, max_attempts, idempotency_key, payload_json, created_at, updated_at)
     SELECT ?, ?, 'submit_tmall_material_test', 'queued', ?, ?, ?, 40, 1, ?, ?, ?, ?
     WHERE EXISTS (SELECT 1 FROM ai_image_batches WHERE batch_uid = ? AND review_revision = ? AND status != 'submitted')
       AND NOT EXISTS (SELECT 1 FROM dispatch_jobs WHERE batch_uid = ? AND job_type = 'submit_tmall_material_test'
                       AND status IN ('queued','leased','running','uploading_results','cancel_requested','succeeded'))
     ON CONFLICT(job_type, idempotency_key) DO UPDATE SET
       status = 'queued', requested_by = excluded.requested_by, assigned_machine_id = excluded.assigned_machine_id,
       required_capabilities_json = excluded.required_capabilities_json, priority = excluded.priority,
       attempt_count = 0, max_attempts = excluded.max_attempts, cancel_requested = 0,
       lease_id = NULL, lease_expires_at = NULL, payload_json = excluded.payload_json, result_json = '{}',
       updated_at = excluded.updated_at
     WHERE dispatch_jobs.status IN ('cancelled','retryable_failed','terminal_failed','lease_expired','blocked_needs_login','blocked_config_missing')`,
  ).bind(jobUid, batchUid, actor.user.id, machineId, toJson(['submit_tmall_material_test']), idempotencyKey,
    toJson({ submit_plan: versionedPlan }), now, now, batchUid, revision, batchUid).run()
  const job = await findDispatchJob(env, 'submit_tmall_material_test', idempotencyKey)
  if (!Number(queued.meta.changes ?? 0)) {
    if (job && activeDispatchStatuses.has(job.status)) {
      return json({ job, submit_plan: fromJsonObject(job.payload_json).submit_plan }, { status: 200 })
    }
    return reviewVersionConflict()
  }
  await recordAudit(env, { userId: actor.user.id }, 'jobs.submit_tmall_material_test.create', 'ai_image_batch', batchUid, { machine_id: machineId }, request)
  return json({ job, submit_plan: submitPlan }, { status: 201 })
}

export async function getSubmitResult(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'batches:read')
  if (actor instanceof Response) return actor
  const batchUid = batchUidFromSubmitResultPath(request)
  if (!batchUid) return badRequest('batch_uid is required')
  const { results: jobs } = await env.DB.prepare("SELECT * FROM dispatch_jobs WHERE batch_uid = ? AND job_type = 'submit_tmall_material_test' ORDER BY id DESC").bind(batchUid).all<DispatchJobRow>()
  const { results: checkpoints } = await env.DB.prepare(
    `SELECT style_id, item_id, asset_version, status, task_id, job_uid, updated_at
     FROM tmall_submit_checkpoints WHERE batch_uid = ? ORDER BY style_id, updated_at DESC`,
  ).bind(batchUid).all()
  return json({ jobs: jobs.map(safeJobResponse), checkpoints })
}

async function syncActor(request: Request, env: Env, body: Record<string, unknown>): Promise<{ machine?: MachineRow; user?: CurrentUser; sourceMachineId: string | null; createdBy: number | null } | Response> {
  if (request.headers.get('authorization')) {
    const machine = await requireActiveMachine(request, env)
    if (machine instanceof Response) return machine
    return { machine, sourceMachineId: machine.machine_id, createdBy: null }
  }
  const actor = await requirePermission(request, env, 'machines:write')
  if (actor instanceof Response) return actor.status === 401 ? actor : forbidden('Only admin users may create machine-origin batches')
  return { user: actor, sourceMachineId: stringValue(body.source_machine_id) || null, createdBy: actor.user.id }
}

async function upsertStyle(env: Env, batchUid: string, style: Record<string, unknown>): Promise<number> {
  const styleCode = stringValue(style.style_code)
  if (!styleCode) throw new Error('style_code is required')
  const itemId = stringValue(style.item_id)
  const changed = await env.DB.prepare(
    `INSERT INTO ai_image_styles
       (batch_uid, style_code, item_id, skc_code, category, gender, status, missing_prompt_reason, source_summary_json)
     SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?
     WHERE NOT EXISTS (SELECT 1 FROM ai_image_batches WHERE batch_uid = ? AND status = 'submitted')
       AND NOT EXISTS (SELECT 1 FROM dispatch_jobs WHERE batch_uid = ? AND job_type = 'submit_tmall_material_test'
                       AND status IN ('queued','leased','running','uploading_results','cancel_requested'))
     ON CONFLICT(batch_uid, style_code, item_id) DO UPDATE SET
       skc_code = excluded.skc_code,
       category = excluded.category,
       gender = excluded.gender,
       missing_prompt_reason = excluded.missing_prompt_reason,
       source_summary_json = excluded.source_summary_json`,
  )
    .bind(
      batchUid,
      styleCode,
      itemId,
      stringValue(style.skc_code),
      stringValue(style.category),
      stringValue(style.gender),
      stringValue(style.status) || 'pending_review',
      stringValue(style.missing_prompt_reason),
      toJson(style.source_summary ?? {}),
      batchUid,
      batchUid,
    )
    .run()
  if (!Number(changed.meta.changes ?? 0)) throw new BatchSyncConflict('submission became active; retry batch sync')
  const row = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE batch_uid = ? AND style_code = ? AND item_id = ? LIMIT 1')
    .bind(batchUid, styleCode, itemId)
    .first<StyleRow>()
  if (!row) throw new Error(`style was not created: ${styleCode}`)
  return row.id
}

function syncedStyleResponse(style: Record<string, unknown>, styleId: number): Record<string, string | number> {
  const response: Record<string, string | number> = {
    id: styleId,
    style_id: styleId,
    style_code: stringValue(style.style_code),
    item_id: stringValue(style.item_id),
  }
  const styleUid = safeResponseString(style.style_uid)
  if (styleUid) response.style_uid = styleUid
  return response
}

function safeResponseString(value: unknown): string {
  const text = stringValue(value)
  if (!text || text.includes('/') || text.includes('\\')) return ''
  return text
}

class BatchSyncConflict extends Error {}

async function upsertSyncedAsset(env: Env, batchUid: string, styleId: number, asset: Record<string, unknown>, now: string): Promise<AssetRow> {
  const assetUid = stringValue(asset.asset_uid)
  const kind = stringValue(asset.kind)
  const filename = stringValue(asset.filename)
  if (!assetUid || !kind || !filename) throw new Error('asset_uid, kind, and filename are required')
  if (!isSafeIdentifier(assetUid)) throw new Error('asset_uid must be a safe identifier')
  if (!ALLOWED_KINDS.has(kind)) throw new Error(`invalid asset kind: ${kind}`)
  const safeAssetFilename = safeFilename(filename)
  const contentHash = stringValue(asset.content_hash)
  const existing = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE asset_uid = ? LIMIT 1').bind(assetUid).first<AssetRow>()
  if (existing && (existing.batch_uid !== batchUid || existing.style_id !== styleId || existing.kind !== kind)) {
    throw new BatchSyncConflict('asset_uid already belongs to a different asset scope')
  }
  if (existing && (!contentHash || contentHash === existing.content_hash)) return existing
  // Initial registration keeps the legacy key. Every changed version has a new immutable key.
  const version = (existing?.content_version ?? 1) + 1
  if (existing) {
    const objectKey = await syncedVersionObjectKey(batchUid, assetUid, version, safeAssetFilename)
    const change = env.DB.prepare(
      `UPDATE ai_image_assets SET status = 'planned', object_key = ?, filename = ?, content_hash = ?,
         content_version = ?, uploaded_etag = '', updated_at = ?, prompt_text = ?, prompt_template_version_id = ?, meta_json = ?
       WHERE asset_uid = ? AND object_key = ? AND status != 'submitted'
         AND NOT EXISTS (SELECT 1 FROM ai_image_batches WHERE batch_uid = ? AND status = 'submitted')
         AND NOT EXISTS (SELECT 1 FROM dispatch_jobs WHERE batch_uid = ? AND job_type = 'submit_tmall_material_test'
                         AND status IN ('queued','leased','running','uploading_results','cancel_requested'))`,
    ).bind(objectKey, safeAssetFilename, contentHash, version, now, stringValue(asset.prompt_text),
      numberOrNull(asset.prompt_template_version_id), toJson(sanitizedMeta(asset)), assetUid, existing.object_key, batchUid, batchUid)
    const [updated] = await env.DB.batch([
      change,
      env.DB.prepare('DELETE FROM image_resources WHERE changes() = 1 AND asset_uid = ? AND object_key = ?').bind(assetUid, existing.object_key),
    ])
    if (!Number(updated.meta.changes ?? 0)) throw new BatchSyncConflict('asset changed or submission became active; retry batch sync')
    return { ...existing, status: 'planned', object_key: objectKey, filename: safeAssetFilename, content_hash: contentHash, content_version: version, uploaded_etag: '' }
  }
  await upsertAsset(env, {
    assetUid, batchUid, styleId, kind, status: 'planned',
    objectKey: batchObjectKey(batchUid, kind, `${assetUid}-${safeAssetFilename}`),
    filename: safeAssetFilename, contentHash,
    promptTemplateVersionId: numberOrNull(asset.prompt_template_version_id),
    promptText: stringValue(asset.prompt_text),
    parentAssetUid: nullableString(asset.parent_asset_uid),
    generationJobId: nullableString(asset.generation_job_id),
    meta: sanitizedMeta(asset),
    statusPolicy: 'sync-insert',
    now,
  })
  const current = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE asset_uid = ? LIMIT 1').bind(assetUid).first<AssetRow>()
  if (!current || current.batch_uid !== batchUid || current.style_id !== styleId || current.kind !== kind || current.content_hash !== contentHash) {
    throw new BatchSyncConflict('asset changed during batch sync; retry batch sync')
  }
  return current
}

async function deleteStalePlannedSyncedAssets(env: Env, batchUid: string, incomingAssetUids: Set<string>): Promise<void> {
  const { results } = await env.DB.prepare(
    `SELECT asset_uid, batch_uid, style_id, kind, status, object_key, filename, content_hash, meta_json
     FROM ai_image_assets
     WHERE batch_uid = ? AND status = 'planned'`,
  )
    .bind(batchUid)
    .all<AssetRow>()
  const stale = (results || []).filter((asset) => !incomingAssetUids.has(asset.asset_uid))
  for (const asset of stale) {
    await env.DB.prepare("DELETE FROM ai_image_assets WHERE batch_uid = ? AND asset_uid = ? AND status = 'planned'")
      .bind(batchUid, asset.asset_uid)
      .run()
  }
}

function auditActor(actor: { machine?: MachineRow; user?: CurrentUser }): { machineId?: string; userId?: number } {
  return actor.machine ? { machineId: actor.machine.machine_id } : { userId: actor.user?.user.id }
}

function batchUidFromDetailPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)$/)?.[1] || '')
}

function batchUidFromCompletePath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/sync-complete$/)?.[1] || '')
}

function batchUidFromAssetDecisionPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/assets\/[^/]+\/decision$/)?.[1] || '')
}

function assetUidFromDecisionPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/[^/]+\/assets\/([^/]+)\/decision$/)?.[1] || '')
}

function batchUidFromManualAssetPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/manual-assets$/)?.[1] || '')
}

function batchUidFromRegeneratePath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/regenerate$/)?.[1] || '')
}

function batchUidFromRegenerateRejectedPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/regenerate-rejected$/)?.[1] || '')
}

function batchUidFromGeneratePath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/generate$/)?.[1] || '')
}

function batchUidFromGenerateDirectPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/generate-direct$/)?.[1] || '')
}

function batchUidFromGenerationRequestPollPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/generation-requests\/[^/]+\/poll$/)?.[1] || '')
}

function generationRequestUidFromPollPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/[^/]+\/generation-requests\/([^/]+)\/poll$/)?.[1] || '')
}

function batchUidFromReviewDetailPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/review-detail$/)?.[1] || '')
}

function batchUidFromImageResourcesPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/image-resources$/)?.[1] || '')
}

function batchUidFromMarkReadyPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/mark-ready$/)?.[1] || '')
}

function batchUidFromSubmitPlanPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/submit-plan$/)?.[1] || '')
}

function batchUidFromSubmitPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/submit$/)?.[1] || '')
}

function batchUidFromSubmitResultPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/ai-image-batches\/([^/]+)\/submit-result$/)?.[1] || '')
}

async function loadBatch(env: Env, batchUid: string): Promise<BatchRow | null> {
  return env.DB.prepare('SELECT * FROM ai_image_batches WHERE batch_uid = ? LIMIT 1').bind(batchUid).first<BatchRow>()
}

function submittedBatchGuard(batch: BatchRow): Response | null {
  if (!SUBMITTED_BATCH_STATUSES.has(batch.status)) return null
  return json({ error: 'batch has already been submitted' }, { status: 409 })
}

async function loadBatchPreviews(env: Env, batchUids: string[]): Promise<AssetPreviewRow[]> {
  if (batchUids.length === 0) return []
  const placeholders = batchUids.map(() => '?').join(', ')
  const { results } = await env.DB.prepare(
    `WITH ranked_previews AS (
       SELECT
         id,
         asset_uid,
         batch_uid,
         style_id,
         kind,
         status,
         object_key,
         filename,
         content_hash,
         parent_asset_uid,
         created_at,
         updated_at,
         ROW_NUMBER() OVER (
           PARTITION BY batch_uid, CASE WHEN kind IN ('source', 'reference') THEN 'source' ELSE 'ai' END
           ORDER BY
             CASE kind WHEN 'source' THEN 0 WHEN 'reference' THEN 1 ELSE 2 END,
             style_id ASC,
             id ASC
         ) AS preview_rank
       FROM ai_image_assets
       WHERE batch_uid IN (${placeholders})
         AND kind IN ('source', 'reference', 'ai')
         AND (
           lower(filename) LIKE '%.jpg'
           OR lower(filename) LIKE '%.jpeg'
           OR lower(filename) LIKE '%.png'
           OR lower(filename) LIKE '%.webp'
           OR lower(filename) LIKE '%.gif'
         )
     )
     SELECT
       id,
       asset_uid,
       batch_uid,
       style_id,
       kind,
       status,
       object_key,
       filename,
       content_hash,
       parent_asset_uid,
       created_at,
       updated_at
     FROM ranked_previews
     WHERE (kind IN ('source', 'reference') AND preview_rank <= 1)
        OR (kind = 'ai' AND preview_rank <= 4)
     ORDER BY batch_uid ASC, CASE kind WHEN 'source' THEN 0 WHEN 'reference' THEN 1 ELSE 2 END, style_id ASC, id ASC`,
  )
    .bind(...batchUids)
    .all<AssetPreviewRow>()
  return results
}

async function loadBatchSubmitSignals(env: Env, batchUids: string[]): Promise<Map<string, BatchSubmitSignal>> {
  const signals = new Map<string, BatchSubmitSignal>(
    batchUids.map((batchUid) => [batchUid, { hasSubmittedAsset: false }]),
  )
  if (batchUids.length === 0) return signals
  const placeholders = batchUids.map(() => '?').join(', ')
  const { results: submittedAssets } = await env.DB.prepare(
    `SELECT batch_uid
     FROM ai_image_assets
     WHERE batch_uid IN (${placeholders})
       AND kind = 'ai'
       AND status = 'submitted'
     GROUP BY batch_uid`,
  )
    .bind(...batchUids)
    .all<{ batch_uid: string }>()
  for (const row of submittedAssets) {
    const signal = signals.get(row.batch_uid)
    if (signal) signal.hasSubmittedAsset = true
  }
  const { results: jobs } = await env.DB.prepare(
    `SELECT batch_uid, status
     FROM dispatch_jobs
     WHERE batch_uid IN (${placeholders})
       AND job_type = 'submit_tmall_material_test'
     ORDER BY batch_uid ASC, id DESC`,
  )
    .bind(...batchUids)
    .all<{ batch_uid: string; status: string }>()
  for (const job of jobs) {
    const signal = signals.get(job.batch_uid)
    if (signal && !signal.latestSubmitStatus) signal.latestSubmitStatus = job.status
  }
  return signals
}

function derivedBatchListStatus(batch: BatchRow, signal?: BatchSubmitSignal): string {
  if (batch.status === 'submitted') return 'submitted'
  if (signal?.hasSubmittedAsset || signal?.latestSubmitStatus === 'succeeded') return 'submitted'
  if (signal?.latestSubmitStatus && activeDispatchStatuses.has(signal.latestSubmitStatus)) return 'submitting'
  return batch.status
}

function previewsForBatch(assets: AssetPreviewRow[], batchUid: string): AssetPreviewRow[] {
  const rows = assets.filter((asset) => asset.batch_uid === batchUid && isPreviewImage(asset.filename))
  const source = rows.find((asset) => asset.kind === 'source') ?? rows.find((asset) => asset.kind === 'reference')
  const aiRows = rows.filter((asset) => asset.kind === 'ai').slice(0, 4)
  return [...(source ? [source] : []), ...aiRows].slice(0, 5)
}

function isPreviewImage(filename: string): boolean {
  return /\.(jpe?g|png|webp|gif)$/i.test(filename)
}

async function appendApprovalEvent(env: Env, batchUid: string, styleId: number | null, assetUid: string | null, eventType: string, userId: number, payload: unknown, now: string): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO approval_events (batch_uid, style_id, asset_uid, event_type, actor, payload_json, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?)`,
  )
    .bind(batchUid, styleId, assetUid, eventType, `user:${userId}`, toJson(payload), now)
    .run()
}

async function recomputeReviewState(env: Env, batchUid: string): Promise<{ ready: boolean; batchStatus: string }> {
  const batch = await loadBatch(env, batchUid)
  if (batch && SUBMITTED_BATCH_STATUSES.has(batch.status)) {
    return { ready: true, batchStatus: batch.status }
  }
  const { results: styles } = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<StyleRow>()
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const now = nowIso()
  let ready = true
  let allSubmitted = true
  let hasReviewableStyle = false
  const storedApprovals = await readyBatchAssetUids(env, batchUid, assets.filter(asset => asset.kind === 'ai' && asset.status === 'approved'))
  for (const style of styles) {
    if (style.status === 'skipped') continue
    hasReviewableStyle = true
    const styleAiAssets = assets.filter((asset) => asset.style_id === style.id && asset.kind === 'ai')
    const decidedApprovals = styleAiAssets.filter((asset) => asset.status === 'approved')
    const approved = decidedApprovals.filter(asset => storedApprovals.has(asset.asset_uid)).length
    const submitted = styleAiAssets.filter((asset) => asset.status === 'submitted').length
    const rejected = styleAiAssets.filter((asset) => asset.status === 'rejected').length
    const pending = styleAiAssets.length - approved - submitted - rejected
    const status = submitted > 0 ? 'submitted' : approved > 0 ? 'approved' : rejected > 0 && pending === 0 ? 'rejected' : 'pending_review'
    if (approved + submitted === 0 || approved < decidedApprovals.length) ready = false
    if (submitted === 0) allSubmitted = false
    await env.DB.prepare(
      `UPDATE ai_image_styles SET status = ?, review_summary_json = ? WHERE id = ? AND batch_uid = ?
       AND NOT EXISTS (SELECT 1 FROM ai_image_batches WHERE batch_uid = ? AND status = 'submitted')`,
    )
      .bind(status, toJson({ approved, submitted, rejected, pending }), style.id, batchUid, batchUid)
      .run()
  }
  const batchStatus = ready && hasReviewableStyle ? allSubmitted ? 'submitted' : 'ready_to_submit' : 'pending_review'
  await env.DB.prepare("UPDATE ai_image_batches SET status = ?, updated_at = ? WHERE batch_uid = ? AND status != 'submitted'")
    .bind(batchStatus, now, batchUid)
    .run()
  return { ready: batchStatus === 'ready_to_submit' || batchStatus === 'submitted', batchStatus }
}

function reviewVersionConflict(): Response {
  return json({ error: 'review or submission changed; refresh the batch before submitting', code: 'batch_review_changed' }, { status: 409 })
}

async function buildSubmitPlan(env: Env, batchUid: string, revision: number) {
  const { results: styles } = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<StyleRow>()
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const reviewableStyles = styles.filter((style) => style.status !== 'skipped')
  const candidates = assets.filter((asset) => asset.kind === 'ai' && asset.status === 'approved'
    && reviewableStyles.some((style) => style.id === asset.style_id))
  const ready = await readyBatchAssetUids(env, batchUid, candidates)
  const approvedAiAssets = candidates.filter(asset => ready.has(asset.asset_uid))
  const styleIds = new Set(approvedAiAssets.map((asset) => asset.style_id))
  const sourceAssets = assets.filter((asset) => styleIds.has(asset.style_id) && ['source', 'reference'].includes(asset.kind) && asset.status === 'uploaded')
  return {
    batch_uid: batchUid,
    review_revision: revision,
    ready: candidates.length === approvedAiAssets.length && reviewableStyles.length > 0 && reviewableStyles.every((style) => styleIds.has(style.id)),
    styles: reviewableStyles.filter((style) => styleIds.has(style.id)),
    assets: [...sourceAssets, ...approvedAiAssets].map((asset) => ({ ...asset, meta: fromJsonObject(asset.meta_json) })),
  }
}

async function insertDispatchJob(env: Env, job: {
  batchUid: string
  jobType: string
  requestedBy: number
  assignedMachineId: string | null
  requiredCapabilities: string[]
  priority: number
  maxAttempts: number
  idempotencyKey: string
  payload: unknown
}): Promise<DispatchJobRow> {
  const now = nowIso()
  const jobUid = randomToken('job')
  await env.DB.prepare(
    `INSERT INTO dispatch_jobs
       (job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id, required_capabilities_json,
        priority, max_attempts, idempotency_key, payload_json, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(job_type, idempotency_key) DO NOTHING`,
  )
    .bind(jobUid, job.batchUid, job.jobType, 'queued', job.requestedBy, job.assignedMachineId, toJson(job.requiredCapabilities), job.priority, job.maxAttempts, job.idempotencyKey, toJson(job.payload), now, now)
    .run()
  const row = await findDispatchJob(env, job.jobType, job.idempotencyKey)
  if (!row) throw new Error(`dispatch job was not created: ${job.jobType}`)
  return row
}

async function requeueDispatchJob(env: Env, existing: DispatchJobRow, job: {
  batchUid: string
  jobType: string
  requestedBy: number
  assignedMachineId: string | null
  requiredCapabilities: string[]
  priority: number
  maxAttempts: number
  idempotencyKey: string
  payload: unknown
}): Promise<DispatchJobRow> {
  const now = nowIso()
  await env.DB.prepare(
    `UPDATE dispatch_jobs
     SET status = ?,
         assigned_machine_id = ?,
         required_capabilities_json = ?,
         priority = ?,
         attempt_count = ?,
         max_attempts = ?,
         cancel_requested = 0,
         lease_id = NULL,
         lease_expires_at = NULL,
         payload_json = ?,
         result_json = ?,
         updated_at = ?
     WHERE job_uid = ? AND status IN ('cancelled','retryable_failed','terminal_failed','lease_expired','blocked_needs_login','blocked_config_missing','created')`,
  )
    .bind('queued', job.assignedMachineId, toJson(job.requiredCapabilities), job.priority, 0, job.maxAttempts, toJson(job.payload), toJson({}), now, existing.job_uid)
    .run()
  const row = await findDispatchJob(env, job.jobType, job.idempotencyKey)
  if (!row) throw new Error(`dispatch job was not requeued: ${job.jobType}`)
  return row
}

async function findDispatchJob(env: Env, jobType: string, idempotencyKey: string): Promise<DispatchJobRow | null> {
  return env.DB.prepare('SELECT * FROM dispatch_jobs WHERE job_type = ? AND idempotency_key = ? LIMIT 1')
    .bind(jobType, idempotencyKey)
    .first<DispatchJobRow>()
}

const activeDispatchStatuses = new Set(['queued', 'leased', 'running', 'uploading_results', 'cancel_requested'])

function shouldRequeueExistingJob(job: DispatchJobRow | null): boolean {
  return Boolean(job && !activeDispatchStatuses.has(job.status) && job.status !== 'succeeded')
}

function safeJobResponse(job: DispatchJobRow): Record<string, unknown> {
  const { payload_json: payloadJson, result_json: resultJson, ...safeJob } = job
  return {
    ...safeJob,
    payload: redactSensitiveJson(fromJsonObject(payloadJson)),
    result: redactSensitiveJson(fromJsonObject(resultJson)),
  }
}

function safeGenerationRequestResponse(row: GenerationRequestRow): Record<string, unknown> {
  const meta = fromJsonObject(row.request_meta_json)
  return {
    request_uid: row.request_uid,
    batch_uid: row.batch_uid,
    style_id: row.style_id,
    source_asset_uid: row.source_asset_uid,
    prompt_template_version_id: row.prompt_template_version_id,
    prompt_text: row.prompt_text,
    status: row.status,
    dispatch_job_uid: row.dispatch_job_uid,
    reference_asset_uids: parseArray(row.reference_asset_uids_json),
    request_meta: Object.fromEntries(['mode', 'model', 'size', 'quality', 'output_format', 'count']
      .filter(key => typeof meta[key] === 'string' || typeof meta[key] === 'number')
      .map(key => [key, meta[key]])),
    result_asset_uids: parseArray(row.result_asset_uids_json || '[]'),
    error_message: publicGenerationError(row.error_message),
    retryable_count: row.retryable_count ?? 0,
    unknown_count: row.unknown_count ?? 0,
    created_at: row.created_at,
    updated_at: row.updated_at,
  }
}

async function insertDirectGenerationRequest(env: Env, request: {
  requestUid: string
  batchUid: string
  styleId: number
  sourceAssetUid: string
  referenceAssetUids: string[]
  promptTemplateVersionId: number | null
  promptText: string
  status: string
  requestMeta: Record<string, unknown>
  actorUserId: number
  now: string
  slotCount?: number
  slotWorkerToken: string | null
}): Promise<boolean> {
  const insert = env.DB.prepare(
    `INSERT INTO ai_generation_requests
       (request_uid, batch_uid, style_id, source_asset_uid, reference_asset_uids_json,
        prompt_template_version_id, prompt_text, status, dispatch_job_uid, request_meta_json,
        upstream_task_json, result_asset_uids_json, error_message, created_by, created_at, updated_at,
        slot_worker_token, slot_worker_expires_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(request_uid) DO NOTHING`,
  )
    .bind(
      request.requestUid,
      request.batchUid,
      request.styleId,
      request.sourceAssetUid,
      toJson(request.referenceAssetUids),
      request.promptTemplateVersionId,
      request.promptText,
      request.status,
      '',
      toJson(request.requestMeta),
      toJson({}),
      toJson([]),
      '',
      request.actorUserId,
      request.now,
      request.now,
      request.slotWorkerToken,
      request.slotWorkerToken ? slotWorkerExpiry() : null,
    )
  const result = request.slotCount
    ? (await env.DB.batch([
      insert,
      env.DB.prepare(`INSERT OR IGNORE INTO ai_generation_slots (request_uid, slot_no, status)
        SELECT ?, value, 'queued' FROM json_each(?) WHERE changes() = 1`).bind(request.requestUid,
        toJson(Array.from({ length: request.slotCount }, (_, index) => index + 1))),
    ]))[0]
    : await insert.run()
  return Number(result.meta.changes ?? 0) === 1
}

type DirectGenerationAudit = (event: 'pending' | 'complete' | 'failed', payload: Record<string, unknown>,
  where: string, bindings: unknown[]) => D1PreparedStatement

function directGenerationAudit(env: Env, request: Request, userId: number, details: DirectGenerationDetails, poll: boolean): DirectGenerationAudit {
  return (event, payload, where, bindings) => prepareAudit(
    env, { userId }, `jobs.generate_ai_image.direct_${poll ? 'poll_' : ''}${event}`, 'ai_generation_request',
    details.requestUid, { batch_uid: details.batchUid, style_id: details.style.id, model: details.model, ...payload }, request,
    { sql: `EXISTS (SELECT 1 FROM ai_generation_requests WHERE ${where})`, bindings },
  )
}

async function updateRunningDirectGeneration(env: Env, requestUid: string, upstreamTask: unknown, errorMessage: string,
  audit?: DirectGenerationAudit, snapshot?: GenerationRequestRow): Promise<boolean> {
  const taskJson = toJson(upstreamTask)
  let where = "request_uid = ? AND status IN ('queued', 'running')"
  const bindings = [requestUid]
  if (snapshot) {
    where += " AND updated_at = ? AND upstream_task_json = ? AND (upstream_task_json != ? OR error_message != ? OR status != 'running')"
    bindings.push(snapshot.updated_at, snapshot.upstream_task_json || '{}', taskJson, errorMessage)
  }
  const update = env.DB.prepare(
    `UPDATE ai_generation_requests SET status = 'running', upstream_task_json = ?, error_message = ?, updated_at = ?
     WHERE ${where}`,
  ).bind(taskJson, publicGenerationError(errorMessage), nowIso(), ...bindings)
  const result = audit ? (await env.DB.batch([audit('pending', {}, where, bindings), update]))[1] : await update.run()
  return Number(result.meta.changes ?? 0) === 1
}

async function claimDirectGenerationFinalization(env: Env, requestUid: string): Promise<string | null> {
  const now = nowIso()
  const result = await env.DB.prepare(
    `UPDATE ai_generation_requests
     SET status = 'finalizing', updated_at = ?
     WHERE request_uid = ? AND (status IN ('queued', 'running')
       OR (status = 'finalizing' AND updated_at <= ?))`,
  ).bind(now, requestUid, new Date(Date.now() - DIRECT_GENERATION_LEASE_MS).toISOString()).run()
  return Number(result.meta.changes ?? 0) === 1 ? now : null
}

function loadDirectGenerationRequest(env: Env, requestUid: string): Promise<GenerationRequestRow | null> {
  return env.DB.prepare('SELECT * FROM ai_generation_requests WHERE request_uid = ? LIMIT 1')
    .bind(requestUid)
    .first<GenerationRequestRow>()
}

async function saveDirectGenerationError(env: Env, requestUid: string, message: string, audit: DirectGenerationAudit,
  terminal: boolean, snapshot?: Pick<GenerationRequestRow, 'status' | 'updated_at' | 'upstream_task_json'>): Promise<boolean> {
  const bindings = [requestUid]
  let where = 'request_uid = ?'
  if (snapshot) {
    where += ' AND status = ? AND updated_at = ?'
    bindings.push(snapshot.status, snapshot.updated_at)
    if (snapshot.upstream_task_json !== undefined) {
      where += ' AND upstream_task_json = ?'
      bindings.push(snapshot.upstream_task_json)
    }
  } else {
    where += " AND status IN ('queued', 'running')"
  }
  const values = [message]
  let changes = 'error_message = ?'
  if (terminal) {
    changes += ", status = 'failed', updated_at = ?"
    values.push(nowIso())
  } else {
    where += ' AND error_message != ?'
    bindings.push(message)
  }
  const [, result] = await env.DB.batch([
    audit('failed', { error: message }, where, bindings),
    env.DB.prepare(`UPDATE ai_generation_requests SET ${changes} WHERE ${where}`).bind(...values, ...bindings),
  ])
  return Number(result.meta.changes ?? 0) === 1
}

function publicGenerationError(message?: string): string {
  return redactSensitiveText(message || '').replace(/https?:\/\/[^\s<>"']+/gi, '[upstream URL]')
}

function directGenerationErrorMessage(error: unknown): string {
  return publicGenerationError(error instanceof Error ? error.message : 'Cloud generation failed')
}

function directGenerationErrorStatus(error: unknown): number {
  const status = (error as { status?: unknown } | null)?.status
  return typeof status === 'number' && status >= 400 && status <= 599 ? status : 502
}

async function directGenerationResponse(env: Env, requestUid: string, snapshot?: GenerationRequestRow): Promise<Response> {
  const current = snapshot ?? await loadDirectGenerationRequest(env, requestUid)
  if (!current) return json({ error: 'Not found' }, { status: 404 })
  if (fromJsonObject(current.request_meta_json).slot_count) {
    const slots = await loadDirectGenerationSlots(env, requestUid)
    return json({
      status: current.status,
      request_uid: requestUid,
      assets: await directGenerationResultAssets(env, current),
      retryable_count: slots.filter(slot => slot.status === 'failed' || slot.status === 'queued').length,
      unknown_count: slots.filter(slot => slot.status === 'unknown').length,
      error_message: publicGenerationError(current.error_message),
      ...(current.status === 'running' ? { next_poll_after_ms: 3000 } : {}),
    }, { status: current.status === 'running' ? 202 : 200 })
  }
  if (current.status === 'completed') {
    return json({ status: 'completed', request_uid: requestUid, assets: await directGenerationResultAssets(env, current) })
  }
  if (['queued', 'running', 'finalizing'].includes(current.status)) {
    return json({ status: current.status, request_uid: requestUid, next_poll_after_ms: 3000 }, { status: 202 })
  }
  return json({ error: publicGenerationError(current.error_message) || `generation request is ${current.status}`, request_uid: requestUid }, { status: 409 })
}

async function directGenerationResultAssets(env: Env, generationRequest: GenerationRequestRow): Promise<Array<{ asset_uid: string; object_key: string; filename: string; status: string }>> {
  const assetUids = parseArray(generationRequest.result_asset_uids_json || '[]')
    .filter((value): value is string => typeof value === 'string' && value.length > 0)
  if (assetUids.length === 0) return []
  const { results } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC')
    .bind(generationRequest.batch_uid)
    .all<AssetRow>()
  const selected = new Set(assetUids)
  return results
    .filter((asset) => selected.has(asset.asset_uid))
    .map((asset) => ({
      asset_uid: asset.asset_uid,
      object_key: asset.object_key,
      filename: asset.filename,
      status: asset.status,
    }))
}

interface DirectGenerationDetails {
  requestUid: string
  batchUid: string
  style: StyleRow
  sourceAssetUid: string
  promptTemplateVersionId: number | null
  promptText: string
  model: string
  size: string
  quality: string
  outputFormat: string
  userId: number
}

interface StagedDirectAsset {
  assetUid: string
  objectKey: string
  filename: string
  contentHash: string
  uploadedEtag?: string
}

interface DirectGenerationSlot {
  slot_no: number
  status: 'queued' | 'running' | 'stored' | 'failed' | 'unknown'
  asset_uid: string | null
  error_message: string
  lease_expires_at: string | null
}

async function loadDirectGenerationSlots(env: Env, requestUid: string): Promise<DirectGenerationSlot[]> {
  const { results } = await env.DB.prepare('SELECT * FROM ai_generation_slots WHERE request_uid = ? ORDER BY slot_no')
    .bind(requestUid).all<DirectGenerationSlot>()
  return results
}

function generationSlotObjectKey(details: DirectGenerationDetails, slotNo: number): string {
  return batchObjectKey(details.batchUid, 'ai', `cloud-gen-${details.requestUid}-${slotNo}.asset`)
}

function slotWorkerExpiry(): string {
  return new Date(Date.now() + SLOT_WORKER_LEASE_MS).toISOString()
}

function renewSlotWorker(env: Env, requestUid: string, workerToken: string): D1PreparedStatement {
  return env.DB.prepare(`UPDATE ai_generation_requests SET slot_worker_expires_at = ?, updated_at = ?
    WHERE request_uid = ? AND status = 'running' AND slot_worker_token = ?`)
    .bind(slotWorkerExpiry(), nowIso(), requestUid, workerToken)
}

async function storeDirectGenerationSlot(env: Env, details: DirectGenerationDetails, slotNo: number, object: R2Object, workerToken?: string): Promise<void> {
  const assetUid = `cloud-gen-${details.requestUid}-${slotNo}`
  const filename = `${assetUid}.${extensionForMime(object.httpMetadata?.contentType || '', details.outputFormat)}`
  await storeDirectGenerationAssets(env, details, [{ assetUid, objectKey: object.key, filename,
    contentHash: object.customMetadata?.contentHash || '', uploadedEtag: object.etag }])
  const pendingSlot = "request_uid = ? AND slot_no = ? AND status IN ('running','unknown')"
  await env.DB.batch([
    env.DB.prepare(
      `INSERT INTO approval_events (batch_uid, style_id, asset_uid, event_type, actor, payload_json, created_at)
       SELECT ?, ?, ?, 'asset.cloud_generate', ?, ?, ?
       WHERE EXISTS (SELECT 1 FROM ai_generation_slots WHERE ${pendingSlot})`,
    ).bind(details.batchUid, details.style.id, assetUid, `user:${details.userId}`, toJson({ request_uid: details.requestUid, slot_no: slotNo }),
      nowIso(), details.requestUid, slotNo),
    env.DB.prepare(`UPDATE ai_generation_slots SET status = 'stored', asset_uid = ?, error_message = '', lease_expires_at = NULL
      WHERE ${pendingSlot}`).bind(assetUid, details.requestUid, slotNo),
    ...(workerToken ? [renewSlotWorker(env, details.requestUid, workerToken)] : []),
  ])
}

async function summarizeDirectGenerationSlots(env: Env, requestUid: string, mode: 'progress' | 'finished' | 'expired', owner?: string): Promise<void> {
  const now = nowIso()
  const guard = owner ? 'AND slot_worker_token = ?4'
    : mode === 'expired' ? `AND status = 'running' AND (slot_worker_expires_at <= ?3 OR (slot_worker_expires_at IS NULL AND updated_at <= ?4))
          AND NOT EXISTS (SELECT 1 FROM ai_generation_slots WHERE request_uid = ?1 AND status = 'running' AND lease_expires_at > ?3)` : ''
  const params = [requestUid, Number(mode !== 'progress'), now]
  if (owner) params.push(owner)
  else if (mode === 'expired') params.push(new Date(Date.now() - SLOT_WORKER_LEASE_MS).toISOString())
  await env.DB.prepare(`UPDATE ai_generation_requests SET
    status = CASE
      WHEN EXISTS (SELECT 1 FROM ai_generation_slots WHERE request_uid = ?1 AND status = 'running') THEN 'running'
      WHEN ?2 = 0 AND EXISTS (SELECT 1 FROM ai_generation_slots WHERE request_uid = ?1 AND status = 'queued')
        THEN status
      WHEN NOT EXISTS (SELECT 1 FROM ai_generation_slots WHERE request_uid = ?1 AND status != 'stored') THEN 'completed'
      WHEN EXISTS (SELECT 1 FROM ai_generation_slots WHERE request_uid = ?1 AND status = 'stored') THEN 'partial'
      WHEN EXISTS (SELECT 1 FROM ai_generation_slots WHERE request_uid = ?1 AND status = 'unknown') THEN 'unknown'
      ELSE 'failed' END,
    result_asset_uids_json = (SELECT json_group_array(asset_uid) FROM
       (SELECT asset_uid FROM ai_generation_slots WHERE request_uid = ?1 AND status = 'stored' ORDER BY slot_no)),
    error_message = COALESCE((SELECT error_message FROM ai_generation_slots
       WHERE request_uid = ?1 AND error_message != '' ORDER BY slot_no LIMIT 1), ''),
    updated_at = ?3,
    slot_worker_token = CASE WHEN ?2 THEN NULL ELSE slot_worker_token END,
    slot_worker_expires_at = CASE WHEN ?2 THEN NULL ELSE slot_worker_expires_at END
    WHERE request_uid = ?1 ${guard}`).bind(...params).run()
}

async function recoverDirectGenerationSlots(env: Env, details: DirectGenerationDetails): Promise<void> {
  const slots = await loadDirectGenerationSlots(env, details.requestUid)
  const snapshot = await loadDirectGenerationRequest(env, details.requestUid)
  const expired = snapshot?.status === 'running' && (snapshot.slot_worker_expires_at
    ? snapshot.slot_worker_expires_at <= nowIso()
    : snapshot.updated_at <= new Date(Date.now() - SLOT_WORKER_LEASE_MS).toISOString())
  let changed = false
  for (const slot of slots) {
    if (!['running', 'unknown'].includes(slot.status)) continue
    const object = await env.ASSETS.head(generationSlotObjectKey(details, slot.slot_no))
    if (object) {
      await storeDirectGenerationSlot(env, details, slot.slot_no, object)
      changed = true
    } else if (slot.status === 'running' && slot.lease_expires_at && slot.lease_expires_at < nowIso()) {
      await env.DB.prepare(`UPDATE ai_generation_slots SET status = 'unknown', error_message = ?
        WHERE request_uid = ? AND slot_no = ? AND status = 'running' AND lease_expires_at = ?`)
        .bind('生成提交回执未知，请核对上游。', details.requestUid, slot.slot_no, slot.lease_expires_at).run()
      changed = true
    }
  }
  if (changed || expired) {
    await summarizeDirectGenerationSlots(env, details.requestUid, expired ? 'expired' : 'progress')
    await recomputeReviewState(env, details.batchUid)
  }
}

async function runDirectGenerationSlots(env: Env, details: DirectGenerationDetails, workerToken: string, prompt: string, imageDataUrls: string[]): Promise<Response> {
  const slots = await loadDirectGenerationSlots(env, details.requestUid)
  for (const slot of slots) {
    if (slot.status !== 'queued') continue
    const claim = env.DB.prepare(`UPDATE ai_generation_slots SET status = 'running', lease_expires_at = ?, error_message = ''
      WHERE request_uid = ? AND slot_no = ? AND status = 'queued'
        AND EXISTS (SELECT 1 FROM ai_generation_requests WHERE request_uid = ? AND status = 'running' AND slot_worker_token = ?)`)
      .bind(slotWorkerExpiry(), details.requestUid, slot.slot_no, details.requestUid, workerToken)
    const [claimed] = await env.DB.batch([claim, renewSlotWorker(env, details.requestUid, workerToken)])
    if (!Number(claimed.meta.changes ?? 0)) break
    let dataUrl: string
    try {
      const result = await createAndPollOneXmImageTask(env, {
        model: details.model, size: details.size, quality: details.quality, outputFormat: details.outputFormat,
        prompt, imageDataUrls, count: 1,
      })
      if (result.status !== 'completed' || !result.dataUrls[0]) throw new Error('Model returned no image.')
      dataUrl = result.dataUrls[0]
    } catch (error) {
      const retryable = [400, 401, 403, 404, 422, 429].includes(directGenerationErrorStatus(error))
      const reason = directGenerationErrorMessage(error)
      const failed = env.DB.prepare(`UPDATE ai_generation_slots SET status = ?, error_message = ?, lease_expires_at = NULL
        WHERE request_uid = ? AND slot_no = ? AND status IN ('running','unknown')
          AND EXISTS (SELECT 1 FROM ai_generation_requests WHERE request_uid = ? AND slot_worker_token = ?)`)
        .bind(retryable ? 'failed' : 'unknown', retryable ? reason : `生成提交回执未知，请核对上游。 ${reason}`,
          details.requestUid, slot.slot_no, details.requestUid, workerToken)
      await env.DB.batch([failed, renewSlotWorker(env, details.requestUid, workerToken)])
      if (!retryable) break
      continue
    }
    const object = await savePaidGenerationObject(env, details, slot.slot_no, dataUrl)
    await storeDirectGenerationSlot(env, details, slot.slot_no, object, workerToken)
    await summarizeDirectGenerationSlots(env, details.requestUid, 'progress')
  }
  await summarizeDirectGenerationSlots(env, details.requestUid, 'finished', workerToken)
  await recomputeReviewState(env, details.batchUid)
  return directGenerationResponse(env, details.requestUid)
}

async function savePaidGenerationObject(env: Env, details: DirectGenerationDetails, slotNo: number, dataUrl: string): Promise<R2Object> {
  const key = generationSlotObjectKey(details, slotNo)
  const bytes = dataUrlToBytes(dataUrl)
  const options = {
    onlyIf: { etagDoesNotMatch: '*' },
    httpMetadata: { contentType: mimeFromDataUrl(dataUrl) },
    customMetadata: { contentHash: await sha256Hex(dataUrl) },
  }
  // The immutable download object doubles as the checkpoint if the D1 write is interrupted.
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      const object = await env.ASSETS.put(key, bytes, options) ?? await env.ASSETS.head(key)
      if (object) return object
    } catch (error) {
      const object = await env.ASSETS.head(key).catch(() => null)
      if (object) return object
      if (attempt === 2) throw error
    }
  }
  throw new Error('Generation checkpoint could not be saved')
}

async function retryDirectGenerationSlots(env: Env, batchUid: string, requestUid: string, userId: number): Promise<Response> {
  const row = await loadDirectGenerationRequest(env, requestUid)
  if (!row || row.batch_uid !== batchUid || row.created_by !== userId) return json({ error: 'Not found' }, { status: 404 })
  const meta = fromJsonObject(row.request_meta_json)
  if (!meta.slot_count) return badRequest('generation request does not support slot retry')
  const batch = await loadBatch(env, batchUid)
  if (!batch || batch.status === 'submitted') return json({ error: 'batch is already submitted' }, { status: 409 })
  if (!['partial', 'failed', 'unknown'].includes(row.status)) return directGenerationResponse(env, requestUid, row)
  const style = await env.DB.prepare('SELECT * FROM ai_image_styles WHERE id = ? AND batch_uid = ? LIMIT 1')
    .bind(row.style_id, batchUid).first<StyleRow>()
  if (!style) return badRequest('generation request style was not found')
  const { results: assets } = await env.DB.prepare('SELECT * FROM ai_image_assets WHERE batch_uid = ? ORDER BY id ASC').bind(batchUid).all<AssetRow>()
  const uids = uniqueStrings([row.source_asset_uid, ...stringArray(parseArray(row.reference_asset_uids_json))])
  const keys = stringArray(meta.input_keys)
  const inputs = uids.map((uid, index) => assets.find(asset => asset.asset_uid === uid && asset.object_key === keys[index] && asset.status === 'uploaded'))
  if (!inputs.every((asset): asset is AssetRow => Boolean(asset))) return json({ error: 'generation inputs changed; original image versions are required' }, { status: 409 })
  const details: DirectGenerationDetails = {
    requestUid, batchUid, style, userId, sourceAssetUid: row.source_asset_uid, promptTemplateVersionId: row.prompt_template_version_id,
    promptText: row.prompt_text, model: stringValue(meta.model), size: stringValue(meta.size), quality: stringValue(meta.quality), outputFormat: stringValue(meta.output_format),
  }
  await recoverDirectGenerationSlots(env, details)
  const retrySnapshot = await loadDirectGenerationRequest(env, requestUid)
  if (!retrySnapshot) return json({ error: 'Not found' }, { status: 404 })
  if (!(await loadDirectGenerationSlots(env, requestUid)).some(slot => slot.status === 'failed' || slot.status === 'queued')) {
    return directGenerationResponse(env, requestUid)
  }
  const imageDataUrls = await assetsToDataUrls(env, inputs)
  const workerToken = randomToken('worker')
  const [claimed] = await env.DB.batch([
    env.DB.prepare(`UPDATE ai_generation_requests SET status = 'running', updated_at = ?, slot_worker_token = ?, slot_worker_expires_at = ?
      WHERE request_uid = ? AND status IN ('partial','failed','unknown') AND updated_at = ?`)
      .bind(nowIso(), workerToken, slotWorkerExpiry(), requestUid, retrySnapshot.updated_at),
    env.DB.prepare(`UPDATE ai_generation_slots SET status = 'queued', error_message = ''
      WHERE changes() = 1 AND request_uid = ? AND status = 'failed'`).bind(requestUid),
  ])
  if (!Number(claimed.meta.changes ?? 0)) return directGenerationResponse(env, requestUid)
  try {
    return await runDirectGenerationSlots(env, details, workerToken, buildDirectGenerationPrompt(details.promptText, inputs, details.size, details.quality), imageDataUrls)
  } catch (error) {
    const message = directGenerationErrorMessage(error)
    return json({ error: message, request_uid: requestUid }, { status: directGenerationErrorStatus(error) })
  }
}


function directGenerationCheckpointKey(details: DirectGenerationDetails): string {
  return batchObjectKey(details.batchUid, 'generation-checkpoints', `${details.requestUid}.json`)
}

async function finalizeDirectGeneration(
  env: Env,
  details: DirectGenerationDetails,
  audit: DirectGenerationAudit,
  upstreamTask: unknown,
  dataUrls: string[],
  checkpoint?: StagedDirectAsset[],
): Promise<Response> {
  const lease = await claimDirectGenerationFinalization(env, details.requestUid)
  if (!lease) return directGenerationResponse(env, details.requestUid)
  const checkpointKey = directGenerationCheckpointKey(details)
  try {
    const staged = checkpoint ?? await stageDirectGenerationAssets(env, details, checkpointKey, dataUrls)
    const owner = await loadDirectGenerationRequest(env, details.requestUid)
    if (owner?.status !== 'finalizing' || owner.updated_at !== lease) return directGenerationResponse(env, details.requestUid, owner ?? undefined)
    await storeDirectGenerationAssets(env, details, staged)
    await recomputeReviewState(env, details.batchUid)
    const assetUids = staged.map((asset) => asset.assetUid)
    const payload = toJson({
      request_uid: details.requestUid,
      asset_uids: assetUids,
      model: details.model,
      size: details.size,
      quality: details.quality,
      output_format: details.outputFormat,
    })
    const now = nowIso()
    const [, , finished] = await env.DB.batch([
      audit('complete', { asset_count: assetUids.length }, "request_uid = ? AND status = 'finalizing' AND updated_at = ?", [details.requestUid, lease]),
      env.DB.prepare(
        `INSERT INTO approval_events (batch_uid, style_id, asset_uid, event_type, actor, payload_json, created_at)
         SELECT ?, ?, NULL, 'asset.cloud_generate', ?, ?, ?
         WHERE EXISTS (SELECT 1 FROM ai_generation_requests
                       WHERE request_uid = ? AND status = 'finalizing' AND updated_at = ?)`,
      ).bind(details.batchUid, details.style.id, `user:${details.userId}`, payload, now, details.requestUid, lease),
      env.DB.prepare(
        `UPDATE ai_generation_requests SET status = ?, upstream_task_json = ?, result_asset_uids_json = ?, error_message = ?, updated_at = ?
         WHERE request_uid = ? AND status = 'finalizing' AND updated_at = ?`,
      ).bind('completed', toJson(upstreamTask), toJson(assetUids), '', now, details.requestUid, lease),
    ])
    const current = await loadDirectGenerationRequest(env, details.requestUid)
    if (Number(finished.meta.changes ?? 0) !== 1 || !current) return directGenerationResponse(env, details.requestUid, current ?? undefined)
    await env.ASSETS.delete(checkpointKey).catch(() => {})
    return json({ status: 'completed', request_uid: details.requestUid, assets: await directGenerationResultAssets(env, current) }, { status: 201 })
  } catch (error) {
    // An expired lease can replay the checkpoint or re-read the upstream task.
    const message = directGenerationErrorMessage(error)
    await saveDirectGenerationError(env, details.requestUid, message, audit, false, { status: 'finalizing', updated_at: lease }).catch(() => {})
    return json({ error: message, request_uid: details.requestUid }, { status: directGenerationErrorStatus(error) })
  }
}

async function stageDirectGenerationAssets(
  env: Env, details: DirectGenerationDetails, checkpointKey: string, dataUrls: string[],
): Promise<StagedDirectAsset[]> {
  const assets: StagedDirectAsset[] = []
  for (const [index, dataUrl] of dataUrls.entries()) {
    const mime = mimeFromDataUrl(dataUrl)
    const assetUid = `cloud-gen-${details.requestUid}-${index + 1}`
    const filename = `${assetUid}.${extensionForMime(mime, details.outputFormat)}`
    const objectKey = batchObjectKey(details.batchUid, 'ai', filename)
    const bytes = dataUrlToBytes(dataUrl)
    const object = await env.ASSETS.put(objectKey, bytes, { httpMetadata: { contentType: mime } })
    assets.push({ assetUid, filename, objectKey, contentHash: await sha256Hex(dataUrl), uploadedEtag: object?.etag })
  }
  await env.ASSETS.put(checkpointKey, toJson(assets), { httpMetadata: { contentType: 'application/json' } })
  return assets
}

async function assetsToDataUrls(env: Env, assets: AssetRow[]): Promise<string[]> {
  const dataUrls: string[] = []
  let totalBytes = 0
  for (const asset of assets) {
    const result = await assetToDataUrl(env, asset)
    totalBytes += result.byteLength
    if (totalBytes > MAX_DIRECT_GENERATION_TOTAL_INPUT_BYTES) {
      throw directGenerationInputError(`direct cloud generation source/reference images exceed ${formatBytes(MAX_DIRECT_GENERATION_TOTAL_INPUT_BYTES)} total`)
    }
    dataUrls.push(result.dataUrl)
  }
  return dataUrls
}

async function assetToDataUrl(env: Env, asset: AssetRow): Promise<{ dataUrl: string; byteLength: number }> {
  const object = await env.ASSETS.get(asset.object_key)
  if (!object) throw new Error(`source asset object not found: ${asset.asset_uid}`)
  const objectSize = typeof (object as { size?: unknown }).size === 'number' ? (object as { size: number }).size : 0
  if (objectSize > MAX_DIRECT_GENERATION_INPUT_BYTES) {
    throw directGenerationInputError(`source/reference image is too large: ${asset.asset_uid}`)
  }
  const buffer = await object.arrayBuffer()
  if (buffer.byteLength > MAX_DIRECT_GENERATION_INPUT_BYTES) {
    throw directGenerationInputError(`source/reference image is too large: ${asset.asset_uid}`)
  }
  if (!await verifyAssetObject(env, asset, object, buffer)) {
    throw directGenerationInputError(`source/reference image is waiting for its registered version: ${asset.asset_uid}`)
  }
  return {
    dataUrl: arrayBufferToDataUrl(buffer, object.httpMetadata?.contentType || mimeFromFilename(asset.filename)),
    byteLength: buffer.byteLength,
  }
}

async function storeDirectGenerationAssets(env: Env, details: DirectGenerationDetails, assets: StagedDirectAsset[]): Promise<void> {
  const now = nowIso()
  for (const { assetUid, filename, objectKey, contentHash, uploadedEtag } of assets) {
    await upsertAsset(env, {
      assetUid,
      batchUid: details.batchUid,
      styleId: details.style.id,
      kind: 'ai',
      status: 'pending',
      statusPolicy: 'preserve-existing',
      objectKey,
      filename,
      contentHash,
      uploadedEtag,
      promptTemplateVersionId: details.promptTemplateVersionId,
      promptText: details.promptText,
      parentAssetUid: details.sourceAssetUid,
      generationJobId: details.requestUid,
      meta: {
        source_label: '云端直接生成',
        request_uid: details.requestUid,
        model: details.model,
        size: details.size,
        quality: details.quality,
        output_format: details.outputFormat,
        direct_cloud_generation: true,
      },
      now: now,
    })
    await upsertGeneratedImageResource(env, details.style, {
      assetUid,
      batchUid: details.batchUid,
      objectKey,
      filename,
      contentHash,
      userId: details.userId,
      now: now,
    })
  }
}

async function upsertGeneratedImageResource(env: Env, style: StyleRow, asset: {
  assetUid: string
  batchUid: string
  objectKey: string
  filename: string
  contentHash: string
  userId: number
  now: string
}): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO image_resources
       (resource_uid, batch_uid, style_code, item_id, kind, asset_uid, object_key, filename, content_hash,
        source_label, created_by_machine_id, created_by_user_id, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(resource_uid) DO UPDATE SET
       batch_uid = excluded.batch_uid,
       style_code = excluded.style_code,
       item_id = excluded.item_id,
       kind = excluded.kind,
       asset_uid = excluded.asset_uid,
       object_key = excluded.object_key,
       filename = excluded.filename,
       content_hash = excluded.content_hash,
       source_label = excluded.source_label,
       created_by_machine_id = excluded.created_by_machine_id,
       created_by_user_id = excluded.created_by_user_id,
       updated_at = excluded.updated_at`,
  )
    .bind(asset.assetUid, asset.batchUid, style.style_code, style.item_id, 'ai', asset.assetUid, asset.objectKey, asset.filename, asset.contentHash, '云端直接生成', null, asset.userId, asset.now, asset.now)
    .run()
}

function buildDirectGenerationPrompt(promptText: string, assets: AssetRow[], size: string, quality: string): string {
  const lines: string[] = []
  if (assets.length > 0) {
    lines.push('## Reference images')
    for (const [index, asset] of assets.entries()) {
      const role = index === 0 ? 'MAIN SOURCE' : asset.kind.toUpperCase()
      lines.push(`Image #${index + 1}: ${role}. Preserve useful product shape, color, fabric, branding, and styling details when they are relevant.`)
    }
  }
  lines.push('## Instructions')
  lines.push(promptText)
  if (size) lines.push(`Aspect or size target: ${size}.`)
  if (quality) lines.push(`Quality target: ${quality}.`)
  lines.push('Output one clean ecommerce-ready image. No watermark, border, UI chrome, or extra text unless the prompt explicitly asks for text.')
  return lines.join('\n')
}

function mimeFromFilename(filename: string): string {
  const lower = filename.toLowerCase()
  if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return 'image/jpeg'
  if (lower.endsWith('.webp')) return 'image/webp'
  if (lower.endsWith('.gif')) return 'image/gif'
  return 'image/png'
}

async function generationRequestUidForJob(env: Env, job: DispatchJobRow): Promise<string> {
  const payload = fromJsonObject(job.payload_json)
  const payloadRequestUid = typeof payload.request_uid === 'string' ? payload.request_uid : ''
  const row = await env.DB.prepare(`SELECT request_uid FROM ai_generation_requests WHERE dispatch_job_uid = ?
    ORDER BY CASE WHEN request_uid = ? THEN 0 ELSE 1 END, id LIMIT 1`)
    .bind(job.job_uid, payloadRequestUid)
    .first<{ request_uid: string }>()
  return row?.request_uid || payloadRequestUid
}

async function hasAmbiguousLegacySubmit(env: Env, batchUid: string): Promise<boolean> {
  const job = await env.DB.prepare(
    `SELECT id FROM dispatch_jobs
     WHERE batch_uid = ? AND job_type = 'submit_tmall_material_test'
       AND json_extract(payload_json, '$.submit_plan.checkpoint_version') IS NOT ?
       AND (attempt_count > 0 OR status = 'queued' OR EXISTS (
         SELECT 1 FROM dispatch_job_events e WHERE e.job_uid = dispatch_jobs.job_uid
           AND e.event_type IN ('leased', 'progress', 'lease_renewed', 'failed', 'completed', 'lease_expired_terminal')
       ))
     LIMIT 1`,
  ).bind(batchUid, TMALL_SUBMIT_CHECKPOINT_VERSION).first()
  return Boolean(job)
}

async function hasActiveSubmitJob(env: Env, batchUid: string): Promise<boolean> {
  const row = await env.DB.prepare(
    `SELECT id FROM dispatch_jobs
     WHERE batch_uid = ?
       AND job_type = 'submit_tmall_material_test'
       AND status IN ('queued', 'leased', 'running', 'uploading_results', 'cancel_requested')
     LIMIT 1`,
  )
    .bind(batchUid)
    .first<{ id: number }>()
  return Boolean(row)
}

async function hasSucceededSubmitJob(env: Env, batchUid: string): Promise<boolean> {
  const row = await env.DB.prepare(
    `SELECT id FROM dispatch_jobs
     WHERE batch_uid = ?
       AND job_type = 'submit_tmall_material_test'
       AND status = 'succeeded'
     LIMIT 1`,
  )
    .bind(batchUid)
    .first<{ id: number }>()
  return Boolean(row)
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0).map((item) => item.trim()) : []
}

function uniqueStrings(value: string[]): string[] {
  return [...new Set(value.filter(Boolean))]
}

function normalizeOutputFormat(value: string): string {
  return value.toLowerCase() === 'jpeg' ? 'jpg' : value.toLowerCase()
}

function normalizeGenerationCount(value: unknown): number {
  const count = Number(value)
  return Number.isInteger(count) && count >= 1 && count <= 8 ? count : 1
}

function directGenerationInputError(message: string): Error & { status?: number } {
  const error = new Error(message) as Error & { status?: number }
  error.status = 400
  return error
}

function formatBytes(value: number): string {
  if (value >= 1024 * 1024) return `${Math.round(value / 1024 / 1024)}MB`
  if (value >= 1024) return `${Math.round(value / 1024)}KB`
  return `${value}B`
}

function containsSecretishInput(value: unknown): boolean {
  if (typeof value === 'string') return /data:image/i.test(value)
  if (!value || typeof value !== 'object') return false
  if (Array.isArray(value)) return value.some(containsSecretishInput)
  for (const [key, child] of Object.entries(value as Record<string, unknown>)) {
    if (SECRET_FIELD_PATTERN.test(key)) return true
    if (containsSecretishInput(child)) return true
  }
  return false
}

function promptOverrideMap(value: unknown): Map<string, string> {
  const result = new Map<string, string>()
  if (!value || typeof value !== 'object' || Array.isArray(value)) return result
  for (const [assetUid, prompt] of Object.entries(value as Record<string, unknown>)) {
    const uid = stringValue(assetUid)
    const text = stringValue(prompt)
    if (uid && text) result.set(uid, text)
  }
  return result
}

function isFreshOnlineSubmitMachine(machine: MachineRow): boolean {
  if (!['online_idle', 'online_busy'].includes(machine.health)) return false
  if (!machine.last_seen_at) return false
  const lastSeen = Date.parse(machine.last_seen_at)
  return Number.isFinite(lastSeen) && Date.now() - lastSeen <= SUBMIT_MACHINE_MAX_AGE_MS
}

function stringValue(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

function isSafeIdentifier(value: string): boolean {
  return /^[a-zA-Z0-9._-]+$/.test(value)
}

function safeFilename(value: string): string {
  const base = value.split(/[\\/]/).filter(Boolean).at(-1) || 'asset'
  return base.trim().replace(/[^a-zA-Z0-9._-]+/g, '-').replace(/^-+|-+$/g, '') || 'asset'
}

function nullableString(value: unknown): string | null {
  const valueString = stringValue(value)
  return valueString || null
}

function numberOrNull(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

function parseArray(value: string): unknown[] {
  try {
    const parsed = JSON.parse(value)
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}
