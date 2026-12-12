import { fromJsonObject, nowIso, toJson } from './db'
import type { Env } from './env'
import { badRequest, forbidden, json } from './http'
import { sha256Hex } from './security/tokens'

export const TMALL_SUBMIT_CHECKPOINT_VERSION = 1

type RecordValue = Record<string, unknown>

interface SubmitCheckpointRow {
  style_id: number
  item_id: string
  asset_version: string
  status: 'unknown' | 'failed' | 'succeeded'
  task_id: string
  evidence_json: string
}

export function submitPlanForPayload(payload: RecordValue): RecordValue {
  return objectValue(payload.submit_plan)
}

export async function submitPlanForClaim(env: Env, plan: RecordValue): Promise<RecordValue & {
  styles: RecordValue[]
  assets: RecordValue[]
  completed_styles: RecordValue[]
  has_unknown_previous_version: boolean
}> {
  const batchUid = String(plan.batch_uid)
  const { results } = await env.DB.prepare('SELECT * FROM tmall_submit_checkpoints WHERE batch_uid = ?')
    .bind(batchUid)
    .all<SubmitCheckpointRow>()
  const checkpoints = new Map(results.map(row => [toJson([row.style_id, row.item_id, row.asset_version]), row]))
  const unknownVersions = new Map<string, Set<string>>()
  for (const row of results) {
    if (row.status !== 'unknown') continue
    const identity = toJson([row.style_id, row.item_id])
    const versions = unknownVersions.get(identity) ?? new Set()
    versions.add(row.asset_version)
    unknownVersions.set(identity, versions)
  }
  const assets = records(plan.assets)
  const pendingStyles: RecordValue[] = []
  const completedStyles: RecordValue[] = []
  let hasUnknownPreviousVersion = false
  for (const style of records(plan.styles)) {
    const version = await assetVersionForStyle(assets, Number(style.id))
    const itemId = String(style.item_id || '')
    const older = unknownVersions.get(toJson([style.id, itemId]))
    if (older && [...older].some(previous => previous !== version)) hasUnknownPreviousVersion = true
    const checkpoint = checkpoints.get(toJson([style.id, itemId, version]))
    const styleWithProgress = checkpoint ? {
      ...style,
      submit_checkpoint: {
        status: checkpoint.status,
        task_id: checkpoint.task_id,
        evidence: fromJsonObject(checkpoint.evidence_json),
      },
    } : style
    const styles = checkpoint?.status === 'succeeded' ? completedStyles : pendingStyles
    styles.push(styleWithProgress)
  }
  const pendingIds = new Set(pendingStyles.map(style => style.id))
  return {
    ...plan,
    styles: pendingStyles,
    assets: assets.filter(asset => pendingIds.has(asset.style_id)),
    completed_styles: completedStyles,
    has_unknown_previous_version: hasUnknownPreviousVersion,
  }
}

export async function recordSubmitCheckpoint(
  env: Env, plan: RecordValue, jobUid: string, leaseId: string, machineId: string, checkpoint: RecordValue,
): Promise<Response> {
  const styleId = Number(checkpoint.style_id)
  const style = records(plan.styles).find(entry => entry.id === styleId)
  const status = checkpoint.status
  const taskId = typeof checkpoint.task_id === 'string' ? checkpoint.task_id : ''
  const evidence = objectValue(checkpoint.evidence)
  if (plan.checkpoint_version !== TMALL_SUBMIT_CHECKPOINT_VERSION || !style
    || (status !== 'unknown' && status !== 'failed' && status !== 'succeeded')
    || (taskId && !/^[\w.:-]{1,128}$/.test(taskId)) || (status === 'succeeded' && !taskId)
    || Object.entries(evidence).some(([field, values]) =>
      !['material_urls', 'previous_task_ids'].includes(field) || !Array.isArray(values)
      || values.length > 200 || values.some(value => typeof value !== 'string' || !value || value.length > 2048 || value === '[redacted]'))) {
    return badRequest('invalid Tmall submission checkpoint')
  }
  const batchUid = String(plan.batch_uid)
  const assetVersion = await assetVersionForStyle(records(plan.assets), styleId)
  const now = nowIso()
  const update = await env.DB.prepare(
    `INSERT INTO tmall_submit_checkpoints
        (batch_uid, style_id, item_id, asset_version, status, task_id, evidence_json, job_uid, updated_at)
     SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?
     WHERE EXISTS (SELECT 1 FROM dispatch_jobs
       WHERE job_uid = ? AND lease_id = ? AND assigned_machine_id = ? AND batch_uid = ?
         AND job_type = 'submit_tmall_material_test' AND cancel_requested = 0 AND lease_expires_at > ?
         AND status IN ('leased', 'running', 'uploading_results'))
     ON CONFLICT(batch_uid, style_id, item_id, asset_version) DO UPDATE SET
       status = excluded.status,
       task_id = CASE WHEN tmall_submit_checkpoints.status != 'failed' AND excluded.task_id = ''
         THEN tmall_submit_checkpoints.task_id ELSE excluded.task_id END,
       evidence_json = CASE WHEN tmall_submit_checkpoints.status != 'failed'
         THEN json_patch(tmall_submit_checkpoints.evidence_json, excluded.evidence_json) ELSE excluded.evidence_json END,
       job_uid = excluded.job_uid, updated_at = excluded.updated_at
     WHERE tmall_submit_checkpoints.status != 'succeeded'
       OR (excluded.status = 'succeeded' AND tmall_submit_checkpoints.task_id = excluded.task_id)`,
  ).bind(batchUid, styleId, String(style.item_id || ''), assetVersion, status, taskId, toJson(evidence), jobUid, now,
    jobUid, leaseId, machineId, batchUid, now).run()
  return Number(update.meta.changes ?? 0)
    ? json({ ok: true, checkpoint_saved: true })
    : forbidden('Stale lease or a Tmall submission checkpoint has already been confirmed')
}

function records(value: unknown): RecordValue[] {
  return Array.isArray(value) ? value.map(objectValue) : []
}

function objectValue(value: unknown): RecordValue {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as RecordValue : {}
}

function assetVersionForStyle(assets: RecordValue[], styleId: number): Promise<string> {
  const version = assets.filter(asset => asset.style_id === styleId && asset.kind === 'ai' && asset.status === 'approved')
    .map(asset => toJson([asset.asset_uid, asset.object_key, asset.content_version, asset.content_hash, asset.uploaded_etag]))
    .sort()
  return sha256Hex(toJson(version))
}
