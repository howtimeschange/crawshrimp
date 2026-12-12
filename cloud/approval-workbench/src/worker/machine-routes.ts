import { recordAudit } from './audit'
import { fromJsonObject, nowIso, toJson } from './db'
import type { Env } from './env'
import { badRequest, forbidden, json, readJsonObject, unauthorized } from './http'
import { canClaimJob, type DispatchStatus, type MachineAuthStatus, type MachineHealth } from './job-state'
import { requireAnyPermission, requirePermission } from './auth-routes'
import type { Permission } from './security/rbac'
import { redactSensitiveJson, redactSensitiveText } from './security/redact'
import { randomToken, sha256Hex } from './security/tokens'
import { recordSubmitCheckpoint, submitPlanForClaim, submitPlanForPayload, TMALL_SUBMIT_CHECKPOINT_VERSION } from './tmall-submit-checkpoints'

interface EnrollmentTokenRow {
  id: number
  token_hash: string
  label: string
  owner_user_id: number | null
  allowed_capabilities_json: string
  require_approval: number
  status: string
  expires_at: string
  used_by_machine_id: string | null
  created_by: number
  created_at: string
  used_at: string | null
  revoked_at: string | null
}

export interface MachineRow {
  id: number
  machine_id: string
  machine_name: string
  owner_user_id: number | null
  app_version: string
  fingerprint_hash: string
  capabilities_json: string
  auth_status: MachineAuthStatus
  health: MachineHealth
  current_job_id: string | null
  last_seen_at: string | null
  registered_at: string
  updated_at: string
  token_hash?: string
}

interface DispatchJobRow {
  id: number
  job_uid: string
  batch_uid: string
  job_type: string
  status: DispatchStatus
  requested_by: number | null
  assigned_machine_id: string | null
  required_capabilities_json: string
  priority: number
  attempt_count: number
  max_attempts: number
  idempotency_key: string
  lease_id: string | null
  lease_expires_at: string | null
  cancel_requested: number
  payload_json: string
  result_json: string
  created_at: string
  updated_at: string
}

const CLAIM_POLL_AFTER_SECONDS = 10
const JOB_LEASE_SECONDS = 300
const ACTIVE_LEASE_STATUSES: DispatchStatus[] = ['leased', 'running', 'uploading_results', 'cancel_requested']

function parseStringArray(value: unknown): string[] {
  if (Array.isArray(value)) return value.filter((item): item is string => typeof item === 'string' && item.length > 0)
  if (typeof value !== 'string' || !value) return []
  try {
    const parsed = JSON.parse(value)
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string' && item.length > 0) : []
  } catch {
    return []
  }
}

function publicEnrollmentToken(row: EnrollmentTokenRow): Omit<EnrollmentTokenRow, 'token_hash'> {
  const { token_hash: _tokenHash, ...safeRow } = row
  return safeRow
}

function bearerToken(request: Request): string | null {
  const header = request.headers.get('authorization') || ''
  const match = /^Bearer\s+(.+)$/i.exec(header)
  return match ? match[1].trim() : null
}

async function requireMachine(request: Request, env: Env): Promise<MachineRow | Response> {
  const token = bearerToken(request)
  if (!token) return unauthorized('Machine bearer token is required')
  const tokenHash = await sha256Hex(token)
  const machine = await env.DB.prepare(
    `SELECT m.id, m.machine_id, m.machine_name, m.owner_user_id, m.app_version, m.fingerprint_hash,
            m.capabilities_json, m.auth_status, m.health, m.current_job_id, m.last_seen_at,
            m.registered_at, m.updated_at, mt.token_hash
     FROM machine_tokens mt
     JOIN task_machines m ON m.machine_id = mt.machine_id
     WHERE mt.token_hash = ?
       AND mt.status = 'active'
       AND mt.revoked_at IS NULL
     LIMIT 1`,
  )
    .bind(tokenHash)
    .first<MachineRow>()
  if (!machine) return unauthorized('Invalid machine token', 'machine_token_invalid')
  await env.DB.prepare('UPDATE machine_tokens SET last_used_at = ? WHERE token_hash = ?').bind(nowIso(), tokenHash).run()
  return machine
}

export async function requireActiveMachine(request: Request, env: Env): Promise<MachineRow | Response> {
  const machine = await requireMachine(request, env)
  if (machine instanceof Response) return machine
  if (machine.auth_status !== 'active') return forbidden('Machine is not approved')
  return machine
}

async function allowedCapabilitiesForMachine(env: Env, machineId: string): Promise<string[] | null> {
  const tokenRow = await env.DB.prepare(
    `SELECT id, token_hash, label, owner_user_id, allowed_capabilities_json, require_approval, status,
            expires_at, used_by_machine_id, created_by, created_at, used_at, revoked_at
     FROM machine_enrollment_tokens
     WHERE used_by_machine_id = ?
     ORDER BY used_at DESC, id DESC
     LIMIT 1`,
  )
    .bind(machineId)
    .first<EnrollmentTokenRow>()
  if (!tokenRow) return null
  return parseStringArray(tokenRow.allowed_capabilities_json)
}

function secondsFromBody(value: unknown): number {
  const seconds = Number(value ?? 86_400)
  return Number.isFinite(seconds) && seconds > 0 ? Math.min(seconds, 31_536_000) : 86_400
}

export async function createEnrollmentToken(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'machines:write')
  if (actor instanceof Response) return actor
  const body = await readJsonObject(request)
  const label = typeof body.label === 'string' && body.label.trim() ? body.label.trim() : 'Machine enrollment token'
  const allowedCapabilities = parseStringArray(body.allowed_capabilities ?? body.allowedCapabilities)
  const ownerUserId = typeof body.owner_user_id === 'number' ? body.owner_user_id : null
  const requireApproval = body.require_approval === false || body.requireApproval === false ? 0 : 1
  const plainToken = randomToken('csr_enroll')
  const tokenHash = await sha256Hex(plainToken)
  const now = nowIso()
  const expiresAt = new Date(Date.now() + secondsFromBody(body.expires_in_seconds ?? body.expiresInSeconds) * 1000).toISOString()
  const result = await env.DB.prepare(
    `INSERT INTO machine_enrollment_tokens
       (token_hash, label, owner_user_id, allowed_capabilities_json, require_approval, expires_at, created_by, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
  )
    .bind(tokenHash, label, ownerUserId, toJson(allowedCapabilities), requireApproval, expiresAt, actor.user.id, now)
    .run()
  const enrollmentToken: Omit<EnrollmentTokenRow, 'token_hash'> = {
    id: Number(result.meta.last_row_id),
    label,
    owner_user_id: ownerUserId,
    allowed_capabilities_json: toJson(allowedCapabilities),
    require_approval: requireApproval,
    status: 'issued',
    expires_at: expiresAt,
    used_by_machine_id: null,
    created_by: actor.user.id,
    created_at: now,
    used_at: null,
    revoked_at: null,
  }
  await recordAudit(env, { userId: actor.user.id }, 'machines.enrollment_token.create', 'machine_enrollment_token', String(enrollmentToken.id), { label, allowedCapabilities }, request)
  return json({ token: plainToken, enrollment_token: enrollmentToken }, { status: 201 })
}

export async function revokeEnrollmentToken(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'machines:write')
  if (actor instanceof Response) return actor
  const id = Number(new URL(request.url).pathname.match(/^\/api\/admin\/machine-enrollment-tokens\/(\d+)$/)?.[1])
  if (!Number.isInteger(id) || id <= 0) return badRequest('valid token id is required')
  await env.DB.prepare("UPDATE machine_enrollment_tokens SET status = 'revoked', revoked_at = ? WHERE id = ?").bind(nowIso(), id).run()
  await recordAudit(env, { userId: actor.user.id }, 'machines.enrollment_token.revoke', 'machine_enrollment_token', String(id), {}, request)
  return json({ ok: true })
}

export async function listEnrollmentTokens(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'machines:read')
  if (actor instanceof Response) return actor
  const { results } = await env.DB.prepare(
    `SELECT id, token_hash, label, owner_user_id, allowed_capabilities_json, require_approval, status,
            expires_at, used_by_machine_id, created_by, created_at, used_at, revoked_at
     FROM machine_enrollment_tokens
     ORDER BY id DESC
     LIMIT 100`,
  ).all<EnrollmentTokenRow>()
  return json({ enrollment_tokens: results.map(publicEnrollmentToken) })
}

export async function listMachines(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'machines:read')
  if (actor instanceof Response) return actor
  await recoverClaimableJobs(env)
  const { results } = await env.DB.prepare(
    `SELECT id, machine_id, machine_name, owner_user_id, app_version, fingerprint_hash, capabilities_json,
            auth_status, health, current_job_id, last_seen_at, registered_at, updated_at
     FROM task_machines
     ORDER BY id DESC
     LIMIT 100`,
  ).all<MachineRow>()
  const queueSummary = await dispatchQueueSummary(env)
  return json({ machines: results, queue_summary: queueSummary })
}

export async function approveMachine(request: Request, env: Env): Promise<Response> {
  return setMachineStatus(request, env, 'active', 'machines.approve')
}

export async function disableMachine(request: Request, env: Env): Promise<Response> {
  return setMachineStatus(request, env, 'disabled', 'machines.disable')
}

export async function revokeMachine(request: Request, env: Env): Promise<Response> {
  const response = await setMachineStatus(request, env, 'revoked', 'machines.revoke')
  if (response.status < 300) {
    const machineId = machineIdFromAdminPath(request)
    await env.DB.prepare("UPDATE machine_tokens SET status = 'revoked', revoked_at = ? WHERE machine_id = ?").bind(nowIso(), machineId).run()
  }
  return response
}

async function setMachineStatus(request: Request, env: Env, status: MachineAuthStatus, action: string): Promise<Response> {
  const actor = await requirePermission(request, env, 'machines:write')
  if (actor instanceof Response) return actor
  const machineId = machineIdFromAdminPath(request)
  if (!machineId) return badRequest('valid machine id is required')
  await env.DB.prepare('UPDATE task_machines SET auth_status = ?, updated_at = ? WHERE machine_id = ?').bind(status, nowIso(), machineId).run()
  await recordAudit(env, { userId: actor.user.id }, action, 'machine', machineId, { status }, request)
  return json({ ok: true })
}

export async function rotateMachineToken(request: Request, env: Env): Promise<Response> {
  const actor = await requirePermission(request, env, 'machines:write')
  if (actor instanceof Response) return actor
  const machineId = machineIdFromAdminPath(request)
  if (!machineId) return badRequest('valid machine id is required')
  const plainToken = randomToken('csr_machine')
  const tokenHash = await sha256Hex(plainToken)
  await env.DB.prepare("UPDATE machine_tokens SET status = 'revoked', revoked_at = ? WHERE machine_id = ? AND status = 'active'").bind(nowIso(), machineId).run()
  await env.DB.prepare('INSERT INTO machine_tokens (machine_id, token_hash, issued_by, issued_at) VALUES (?, ?, ?, ?)')
    .bind(machineId, tokenHash, actor.user.id, nowIso())
    .run()
  await recordAudit(env, { userId: actor.user.id }, 'machines.token.rotate', 'machine', machineId, {}, request)
  return json({ machine_id: machineId, machine_token: plainToken })
}

export async function enrollMachine(request: Request, env: Env): Promise<Response> {
  const body = await readJsonObject(request)
  const enrollmentToken = typeof body.enrollment_token === 'string' ? body.enrollment_token : ''
  const machineId = typeof body.machine_id === 'string' ? body.machine_id.trim() : ''
  const machineName = typeof body.machine_name === 'string' && body.machine_name.trim() ? body.machine_name.trim() : machineId
  const fingerprint = typeof body.fingerprint === 'string' ? body.fingerprint : ''
  const appVersion = typeof body.app_version === 'string' ? body.app_version : ''
  const capabilities = parseStringArray(body.capabilities)
  if (!enrollmentToken || !machineId || !fingerprint) return badRequest('enrollment_token, machine_id, and fingerprint are required')

  const tokenHash = await sha256Hex(enrollmentToken)
  const fingerprintHash = await sha256Hex(fingerprint)
  const tokenRow = await env.DB.prepare(
    `SELECT id, token_hash, label, owner_user_id, allowed_capabilities_json, require_approval, status,
            expires_at, used_by_machine_id, created_by, created_at, used_at, revoked_at
     FROM machine_enrollment_tokens
     WHERE token_hash = ?
     LIMIT 1`,
  )
    .bind(tokenHash)
    .first<EnrollmentTokenRow>()
  if (!tokenRow || tokenRow.status !== 'issued' || tokenRow.revoked_at || tokenRow.used_at || tokenRow.expires_at <= nowIso()) {
    return badRequest('Enrollment token is invalid')
  }
  const existingMachine = await env.DB.prepare('SELECT id FROM task_machines WHERE machine_id = ? LIMIT 1')
    .bind(machineId)
    .first<{ id: number }>()
  if (existingMachine) {
    return json({ error: 'machine_id is already enrolled' }, { status: 409 })
  }
  const existingDevice = await env.DB.prepare('SELECT machine_id FROM task_machines WHERE fingerprint_hash = ? LIMIT 1')
    .bind(fingerprintHash)
    .first<{ machine_id: string }>()
  if (existingDevice) {
    return json({ error: 'device is already enrolled as a task machine', machine_id: existingDevice.machine_id }, { status: 409 })
  }
  const allowedCapabilities = parseStringArray(tokenRow.allowed_capabilities_json)
  const allowed = new Set(allowedCapabilities)
  const invalidCapabilities = capabilities.filter((capability) => !allowed.has(capability))
  if (invalidCapabilities.length > 0) return badRequest(`capability not allowed: ${invalidCapabilities.join(', ')}`)

  const now = nowIso()
  const authStatus: MachineAuthStatus = tokenRow.require_approval ? 'pending_approval' : 'active'
  const machineToken = randomToken('csr_machine')
  const machineTokenHash = await sha256Hex(machineToken)
  const tokenUpdate = await env.DB.prepare(
    `UPDATE machine_enrollment_tokens
     SET used_at = ?, used_by_machine_id = ?, status = 'used'
     WHERE token_hash = ?
       AND status = 'issued'
       AND used_at IS NULL`,
  )
    .bind(now, machineId, tokenHash)
    .run()
  if (Number(tokenUpdate.meta.changes ?? 0) === 0) return badRequest('Enrollment token is invalid')
  try {
    await env.DB.prepare(
      `INSERT INTO task_machines
         (machine_id, machine_name, owner_user_id, app_version, fingerprint_hash, capabilities_json, auth_status, registered_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    )
      .bind(machineId, machineName, tokenRow.owner_user_id, appVersion, fingerprintHash, toJson(capabilities), authStatus, now, now)
      .run()
  } catch (error) {
    await env.DB.prepare(
      `UPDATE machine_enrollment_tokens
       SET used_at = NULL, used_by_machine_id = NULL, status = 'issued'
       WHERE token_hash = ?
         AND used_by_machine_id = ?
         AND status = 'used'`,
    )
      .bind(tokenHash, machineId)
      .run()
    if (isUniqueConstraintFailure(error)) {
      return json({ error: 'machine_id or device fingerprint is already enrolled' }, { status: 409 })
    }
    throw error
  }
  await env.DB.prepare('INSERT INTO machine_tokens (machine_id, token_hash, issued_by, issued_at) VALUES (?, ?, ?, ?)')
    .bind(machineId, machineTokenHash, null, now)
    .run()
  await recordAudit(env, { machineId }, 'machines.enroll', 'machine', machineId, { capabilities, authStatus }, request)
  return json({ machine_id: machineId, auth_status: authStatus, machine_token: machineToken }, { status: 201 })
}

function isUniqueConstraintFailure(error: unknown): boolean {
  const message = String(error instanceof Error ? error.message : error || '').toLowerCase()
  return message.includes('unique') || message.includes('constraint')
}

export async function heartbeat(request: Request, env: Env): Promise<Response> {
  const machine = await requireMachine(request, env)
  if (machine instanceof Response) return machine
  const body = await readJsonObject(request)
  const health = typeof body.health === 'string' ? body.health : 'online_idle'
  if (!['offline', 'online_idle', 'online_busy', 'needs_login', 'config_missing', 'version_blocked'].includes(health)) return badRequest('invalid health')
  const appVersion = typeof body.app_version === 'string' ? body.app_version : machine.app_version
  const registeredCapabilities = await allowedCapabilitiesForMachine(env, machine.machine_id)
  if (!registeredCapabilities) return forbidden('Machine enrollment authorization is unavailable')
  const heartbeatCapabilities = parseStringArray(body.capabilities)
  const registeredCapabilitySet = new Set(registeredCapabilities)
  const unsupportedCapabilities = heartbeatCapabilities.filter((capability) => !registeredCapabilitySet.has(capability))
  if (unsupportedCapabilities.length > 0) return badRequest(`capability not registered: ${unsupportedCapabilities.join(', ')}`)
  const now = nowIso()
  const currentJobId = stringValue(body.current_job_id ?? body.currentJobId)
  const nextCurrentJobId = health === 'online_busy' ? currentJobId || machine.current_job_id || null : null
  await env.DB.prepare(
    `UPDATE task_machines
     SET health = ?, current_job_id = ?, last_seen_at = ?, app_version = ?, capabilities_json = ?, updated_at = ?
     WHERE machine_id = ?`,
  )
    .bind(health, nextCurrentJobId, now, appVersion, toJson(heartbeatCapabilities), now, machine.machine_id)
    .run()
  await recordAudit(env, { machineId: machine.machine_id }, 'machines.heartbeat', 'machine', machine.machine_id, { health }, request)
  return json({ ok: true, machine_id: machine.machine_id, auth_status: machine.auth_status, health })
}

export async function claimJob(request: Request, env: Env): Promise<Response> {
  const machine = await requireActiveMachine(request, env)
  if (machine instanceof Response) return machine
  if (machine.health !== 'online_idle' || machine.current_job_id) return json({ job: null, next_poll_after_seconds: CLAIM_POLL_AFTER_SECONDS })
  const body = await readJsonObject(request)
  const machineCapabilities = parseStringArray(machine.capabilities_json)
  await recoverClaimableJobs(env)
  const { results } = await env.DB.prepare(
    `SELECT id, job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id, required_capabilities_json,
            priority, attempt_count, max_attempts, idempotency_key, lease_id, lease_expires_at, cancel_requested, payload_json,
            result_json, created_at, updated_at
     FROM dispatch_jobs
     WHERE status = 'queued'
       AND cancel_requested != 1
       AND (assigned_machine_id IS NULL OR assigned_machine_id = '' OR assigned_machine_id = ?)
     ORDER BY priority ASC, created_at ASC
    `,
  )
    .bind(machine.machine_id)
    .all<DispatchJobRow>()
  const selected = results.find((job) => {
    if (job.job_type === 'submit_tmall_material_test') {
      const plan = submitPlanForPayload(fromJsonObject(job.payload_json))
      if (body.submit_checkpoint_version !== TMALL_SUBMIT_CHECKPOINT_VERSION
        || plan.checkpoint_version !== TMALL_SUBMIT_CHECKPOINT_VERSION) return false
    }
    return canClaimJob({
      jobStatus: job.status,
      assignedMachineId: job.assigned_machine_id || '',
      requiredCapabilities: parseStringArray(job.required_capabilities_json),
      machineId: machine.machine_id,
      machineAuthStatus: machine.auth_status,
      machineHealth: machine.health,
      machineCapabilities,
    })
  })
  if (!selected) return json({ job: null, next_poll_after_seconds: CLAIM_POLL_AFTER_SECONDS })

  const leaseId = randomToken('lease')
  const now = nowIso()
  const leaseExpiresAt = new Date(Date.now() + JOB_LEASE_SECONDS * 1000).toISOString()
  const reservation = await env.DB.prepare(
    `UPDATE task_machines
     SET current_job_id = ?,
         health = 'online_busy',
         last_seen_at = ?,
         updated_at = ?
     WHERE machine_id = ?
       AND auth_status = 'active'
       AND health = 'online_idle'
       AND (current_job_id IS NULL OR current_job_id = '')
       AND capabilities_json = ?`,
  )
    .bind(selected.job_uid, now, now, machine.machine_id, machine.capabilities_json)
    .run()
  if (Number(reservation.meta.changes ?? 0) === 0) return json({ job: null, next_poll_after_seconds: CLAIM_POLL_AFTER_SECONDS })
  const update = await env.DB.prepare(
    `UPDATE dispatch_jobs
     SET lease_id = ?,
         lease_expires_at = ?,
         status = 'leased',
         assigned_machine_id = ?,
         attempt_count = attempt_count + 1,
         updated_at = ?
     WHERE job_uid = ?
       AND status = 'queued'
       AND cancel_requested != 1
       AND required_capabilities_json = ?
       AND (assigned_machine_id IS NULL OR assigned_machine_id = '' OR assigned_machine_id = ?)
       AND EXISTS (
         SELECT 1
         FROM task_machines m
         WHERE m.machine_id = ?
           AND m.auth_status = 'active'
           AND m.health = 'online_busy'
           AND m.current_job_id = ?
           AND NOT EXISTS (
             SELECT 1
             FROM json_each(dispatch_jobs.required_capabilities_json) req
             WHERE req.type = 'text'
               AND NOT EXISTS (
                 SELECT 1
                 FROM json_each(m.capabilities_json) capability
                 WHERE capability.value = req.value
               )
           )
       )`,
  )
    .bind(leaseId, leaseExpiresAt, machine.machine_id, now, selected.job_uid, selected.required_capabilities_json, machine.machine_id, machine.machine_id, selected.job_uid)
    .run()
  if (Number(update.meta.changes ?? 0) === 0) {
    await releaseMachineReservation(env, machine.machine_id, selected.job_uid, now)
    return json({ job: null, next_poll_after_seconds: CLAIM_POLL_AFTER_SECONDS })
  }
  await recordJobEvent(env, selected.job_uid, machine.machine_id, leaseId, 'leased', '', { attempt_count: selected.attempt_count + 1 })
  const payload = fromJsonObject(selected.payload_json)
  if (selected.job_type === 'submit_tmall_material_test') {
    payload.submit_plan = await submitPlanForClaim(env, submitPlanForPayload(payload))
  }
  return json({
    job: {
      job_uid: selected.job_uid,
      batch_uid: selected.batch_uid,
      job_type: selected.job_type,
      lease_id: leaseId,
      lease_expires_at: leaseExpiresAt,
      payload,
      required_capabilities: parseStringArray(selected.required_capabilities_json),
      attempt_count: selected.attempt_count + 1,
    },
    next_poll_after_seconds: 0,
  })
}

async function recoverClaimableJobs(env: Env): Promise<void> {
  const now = nowIso()
  const expiredLease = `status IN ('leased', 'running', 'uploading_results', 'cancel_requested')
    AND lease_expires_at IS NOT NULL AND lease_expires_at < ?`
  const expired = `${expiredLease} AND cancel_requested != 1`
  const exhausted = 'attempt_count >= max_attempts'
  const pending = 'attempt_count < max_attempts'
  const retryable = "status = 'retryable_failed'"

  // Read the machine and lease from the rows transitioning in this transaction.
  // A concurrent renewal or a later lease cannot be affected by a stale scan.
  const statements: D1PreparedStatement[] = []
  const transitions = [
    { where: `${expiredLease} AND cancel_requested = 1`, args: [now], status: 'cancelled',
      event: 'cancelled', reason: 'lease_expired_after_cancel_requested' },
    { where: `${expired} AND ${pending}`, args: [now], status: 'queued' },
    { where: `${expired} AND ${exhausted}`, args: [now], status: 'terminal_failed',
      event: 'lease_expired_terminal', reason: 'lease_expired_attempts_exhausted' },
    { where: `${retryable} AND ${exhausted}`, args: [], status: 'terminal_failed',
      event: 'attempts_exhausted_terminal', reason: 'attempts_exhausted' },
    { where: `${retryable} AND ${pending}`, args: [], status: 'queued' },
  ]
  for (const { where, args, status, event, reason } of transitions) {
    statements.push(env.DB.prepare(
      `UPDATE task_machines SET current_job_id = NULL, health = 'online_idle', updated_at = ?
       WHERE EXISTS (SELECT 1 FROM dispatch_jobs
         WHERE job_uid = task_machines.current_job_id AND assigned_machine_id = task_machines.machine_id
           AND ${where})`,
    ).bind(now, ...args))
    if (event) {
      const eventPayload = status === 'cancelled'
        ? "json_object('previous_status', status, 'status', 'cancelled', 'reason', ?)"
        : "json_object('previous_status', status, 'reason', ?, 'attempt_count', attempt_count, 'max_attempts', max_attempts)"
      statements.push(env.DB.prepare(
        `INSERT INTO dispatch_job_events (job_uid, machine_id, lease_id, event_type, message, payload_json, created_at)
         SELECT job_uid, COALESCE(assigned_machine_id, ''), COALESCE(lease_id, ''), ?, '', ${eventPayload}, ?
         FROM dispatch_jobs WHERE ${where}`,
      ).bind(event, reason, now, ...args))
    }
    if (status === 'terminal_failed' || status === 'cancelled') {
      const requestStatus = status === 'cancelled' ? 'cancelled' : 'failed'
      statements.push(env.DB.prepare(
        `UPDATE ai_generation_requests SET status = '${requestStatus}', updated_at = ?
         WHERE dispatch_job_uid IN (SELECT job_uid FROM dispatch_jobs
           WHERE job_type = 'generate_ai_image' AND ${where})`,
      ).bind(now, ...args))
    }
    const resultAssignment = status === 'terminal_failed' ? 'result_json = ?,' : ''
    const resultArgs = status === 'terminal_failed' ? [toJson({ reason })] : []
    statements.push(env.DB.prepare(
      `UPDATE dispatch_jobs
       SET status = '${status}', assigned_machine_id = NULL, lease_id = NULL, lease_expires_at = NULL,
           ${resultAssignment} updated_at = ?
       WHERE ${where}`,
    ).bind(...resultArgs, now, ...args))
  }
  await env.DB.batch(statements)
}

export async function renewJob(request: Request, env: Env): Promise<Response> {
  const machine = await requireActiveMachine(request, env)
  if (machine instanceof Response) return machine
  const body = await readJsonObject(request)
  const jobUid = typeof body.job_uid === 'string' ? body.job_uid : jobUidFromPath(request)
  const leaseId = typeof body.lease_id === 'string' ? body.lease_id : ''
  if (!jobUid || !leaseId) return badRequest('job_uid and lease_id are required')
  const now = nowIso()
  const leaseExpiresAt = new Date(Date.now() + JOB_LEASE_SECONDS * 1000).toISOString()
  const statusPlaceholders = ACTIVE_LEASE_STATUSES.map(() => '?').join(', ')
  const eligibleLease = `job_uid = ? AND lease_id = ? AND assigned_machine_id = ?
    AND status IN (${statusPlaceholders}) AND lease_expires_at > ?`
  const expected = [jobUid, leaseId, machine.machine_id, ...ACTIVE_LEASE_STATUSES, now]
  const [, , update] = await env.DB.batch([
    env.DB.prepare(
      `UPDATE task_machines SET health = 'online_busy', last_seen_at = ?, updated_at = ?
       WHERE machine_id = ? AND current_job_id = ?
         AND EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${eligibleLease})`,
    ).bind(now, now, machine.machine_id, jobUid, ...expected),
    env.DB.prepare(
      `INSERT INTO dispatch_job_events (job_uid, machine_id, lease_id, event_type, message, payload_json, created_at)
       SELECT ?, ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${eligibleLease})`,
    ).bind(jobUid, machine.machine_id, leaseId, 'lease_renewed', '', toJson({ lease_expires_at: leaseExpiresAt }), now, ...expected),
    env.DB.prepare(
      `UPDATE dispatch_jobs SET lease_expires_at = ?, updated_at = ? WHERE ${eligibleLease}`,
    ).bind(leaseExpiresAt, now, ...expected),
  ])
  if (Number(update.meta.changes ?? 0) === 0) return forbidden('Stale lease')
  const job = await jobForLease(env, jobUid, leaseId, machine.machine_id)
  return json({ ok: true, lease_expires_at: leaseExpiresAt, cancel_requested: Boolean(job?.cancel_requested) })
}

export async function progressJob(request: Request, env: Env): Promise<Response> {
  return updateJobWithLease(request, env, 'running', 'progress')
}

export async function completeJob(request: Request, env: Env): Promise<Response> {
  return updateJobWithLease(request, env, 'succeeded', 'completed')
}

export async function failJob(request: Request, env: Env): Promise<Response> {
  const body = await readJsonObject(request)
  const terminal = body.terminal === true
  const explicitStatus = explicitStatusFromBody(body)
  return updateJobWithLease(request, env, explicitStatus === 'cancelled' ? 'cancelled' : terminal ? 'terminal_failed' : failStatusFromBody(body), explicitStatus === 'cancelled' ? 'cancelled' : 'failed', body)
}

export async function cancelJob(request: Request, env: Env): Promise<Response> {
  const actor = await requireAnyPermission(request, env, ['jobs:generate', 'jobs:regenerate', 'jobs:submit'])
  if (actor instanceof Response) return actor
  const jobUid = jobUidFromCancelPath(request)
  if (!jobUid) return badRequest('job_uid is required')
  const job = await env.DB.prepare(
    `SELECT id, job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id,
            required_capabilities_json, priority, attempt_count, max_attempts, idempotency_key,
            lease_id, lease_expires_at, cancel_requested, payload_json, result_json, created_at, updated_at
     FROM dispatch_jobs
     WHERE job_uid = ?
     LIMIT 1`,
  )
    .bind(jobUid)
    .first<DispatchJobRow>()
  if (!job) return json({ error: 'Not found' }, { status: 404 })
  const requiredPermission = cancelPermissionForJobType(job.job_type)
  if (!requiredPermission || !actor.permissions.includes(requiredPermission)) {
    return forbidden('Missing permission to cancel this job type')
  }
  if (!['queued', 'leased', 'running', 'uploading_results', 'cancel_requested'].includes(job.status)) {
    return json({ error: 'job is not cancellable' }, { status: 409 })
  }
  const now = nowIso()
  const nextStatus: DispatchStatus = job.status === 'queued' ? 'cancelled' : 'cancel_requested'
  const matching = "job_uid = ? AND status = ? AND lease_id IS ?"
  const expected = [jobUid, job.status, job.lease_id]
  const statements = []
  if (nextStatus === 'cancelled') {
    statements.push(
      env.DB.prepare(
        `UPDATE task_machines SET current_job_id = NULL, health = ?, updated_at = ?
         WHERE current_job_id = ? AND EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${matching})`,
      ).bind('online_idle', now, jobUid, ...expected),
      env.DB.prepare(
        `UPDATE ai_generation_requests SET status = ?, updated_at = ? WHERE dispatch_job_uid = ?
         AND EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${matching} AND job_type = 'generate_ai_image')`,
      ).bind('cancelled', now, jobUid, ...expected),
    )
  }
  statements.push(
    env.DB.prepare(
      `INSERT INTO dispatch_job_events (job_uid, machine_id, lease_id, event_type, message, payload_json, created_at)
       SELECT job_uid, COALESCE(assigned_machine_id, ''), COALESCE(lease_id, ''), 'cancel_requested', '', ?, ?
       FROM dispatch_jobs WHERE ${matching}`,
    ).bind(toJson({ previous_status: job.status, status: nextStatus }), now, ...expected),
    env.DB.prepare(
      `UPDATE dispatch_jobs SET cancel_requested = 1, status = ?, updated_at = ? WHERE ${matching}`,
    ).bind(nextStatus, now, ...expected),
  )
  const update = (await env.DB.batch(statements)).at(-1)
  if (!Number(update?.meta.changes ?? 0)) {
    return json({ error: 'job status changed while cancelling' }, { status: 409 })
  }
  await recordAudit(env, { userId: actor.user.id }, 'jobs.cancel.request', 'dispatch_job', jobUid, { status: nextStatus, previous_status: job.status }, request)
  return json({ ok: true, job_uid: jobUid, status: nextStatus, cancel_requested: true })
}

function cancelPermissionForJobType(jobType: string): Permission | null {
  if (jobType === 'submit_tmall_material_test') return 'jobs:submit'
  if (jobType === 'generate_ai_image') return 'jobs:generate'
  if (jobType === 'regenerate_ai_image') return 'jobs:regenerate'
  if (jobType === 'crawl_tmall_material_test_data') return 'jobs:generate'
  return null
}

async function updateJobWithLease(request: Request, env: Env, status: DispatchStatus, eventType: string, existingBody?: Record<string, unknown>): Promise<Response> {
  const machine = await requireActiveMachine(request, env)
  if (machine instanceof Response) return machine
  const body = existingBody ?? await readJsonObject(request)
  const jobUid = typeof body.job_uid === 'string' ? body.job_uid : jobUidFromPath(request)
  const leaseId = typeof body.lease_id === 'string' ? body.lease_id : ''
  if (!jobUid || !leaseId) return badRequest('job_uid and lease_id are required')
  const rawResult = body.result && typeof body.result === 'object' && !Array.isArray(body.result) ? body.result as Record<string, unknown> : {}
  const result = redactSensitiveJson(rawResult) as Record<string, unknown>
  const message = redactSensitiveText(body.message)
  const activeJob = await activeJobForLease(env, jobUid, leaseId, machine.machine_id)
  if (activeJob?.cancel_requested && status !== 'cancelled') {
    return json({ error: 'job cancellation has been requested' }, { status: 409 })
  }
  if (status === 'running' && Object.hasOwn(result, 'tmall_submit_checkpoint')) {
    if (!activeJob) return forbidden('Stale lease')
    if (activeJob.job_type !== 'submit_tmall_material_test') return badRequest('Tmall checkpoint requires a Tmall submission job')
    return recordSubmitCheckpoint(env, submitPlanForPayload(fromJsonObject(activeJob.payload_json)),
      jobUid, leaseId, machine.machine_id, objectValue(result.tmall_submit_checkpoint))
  }
  if (status === 'succeeded') {
    if (activeJob?.job_type === 'submit_tmall_material_test') {
      return completeSubmitJobWithLease(env, machine, activeJob, leaseId, body, result, eventType)
    }
    if (!activeJob) return completedSubmitReceipt(env, jobUid, leaseId, machine.machine_id)
  }
  const now = nowIso()
  const isReleased = ['succeeded', 'retryable_failed', 'terminal_failed', 'blocked_needs_login', 'cancelled'].includes(status)
  const health = isReleased ? (status === 'blocked_needs_login' ? 'needs_login' : 'online_idle') : 'online_busy'
  const allowedStatuses = status === 'cancelled'
    ? ['leased', 'running', 'uploading_results', 'cancel_requested']
    : ['leased', 'running', 'uploading_results']
  const statusPlaceholders = allowedStatuses.map(() => '?').join(', ')
  const cancellationGuard = status === 'cancelled' ? '' : 'AND cancel_requested = 0'
  const eligibleLease = `job_uid = ? AND lease_id = ? AND assigned_machine_id = ?
    AND status IN (${statusPlaceholders}) ${cancellationGuard} AND lease_expires_at > ?`
  const expected = [jobUid, leaseId, machine.machine_id, ...allowedStatuses, now]
  const statements = [
    env.DB.prepare(
      `UPDATE task_machines SET current_job_id = ?, health = ?,
         last_seen_at = CASE WHEN ? = 'online_busy' THEN ? ELSE last_seen_at END, updated_at = ?
       WHERE machine_id = ? AND (current_job_id IS NULL OR current_job_id = ?)
         AND EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${eligibleLease})`,
    ).bind(isReleased ? null : jobUid, health, health, now, now, machine.machine_id, jobUid, ...expected),
  ]
  const requestStatus = generationRequestStatus(status)
  if (requestStatus) {
    statements.push(env.DB.prepare(
      `UPDATE ai_generation_requests SET status = ?, updated_at = ? WHERE dispatch_job_uid = ?
       AND EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${eligibleLease} AND job_type = 'generate_ai_image')`,
    ).bind(requestStatus, now, jobUid, ...expected))
  }
  statements.push(
    env.DB.prepare(
      `INSERT INTO dispatch_job_events (job_uid, machine_id, lease_id, event_type, message, payload_json, created_at)
       SELECT ?, ?, ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM dispatch_jobs WHERE ${eligibleLease})`,
    ).bind(jobUid, machine.machine_id, leaseId, eventType, message, toJson({ status, result }), now, ...expected),
    env.DB.prepare(
      `UPDATE dispatch_jobs SET status = ?, result_json = ?, updated_at = ? WHERE ${eligibleLease}`,
    ).bind(status, toJson(result), now, ...expected),
  )
  const update = (await env.DB.batch(statements)).at(-1)
  if (!Number(update?.meta.changes ?? 0)) return forbidden('Stale lease')
  const nextJob = await jobForLease(env, jobUid, leaseId, machine.machine_id)
  return json({ ok: true, status, cancel_requested: Boolean(nextJob?.cancel_requested) })
}

function generationRequestStatus(status: DispatchStatus): string | undefined {
  const terminal: Partial<Record<DispatchStatus, string>> = {
    succeeded: 'completed',
    retryable_failed: 'failed',
    terminal_failed: 'failed',
    blocked_needs_login: 'failed',
    cancelled: 'cancelled',
  }
  return terminal[status]
}

async function activeJobForLease(env: Env, jobUid: string, leaseId: string, machineId: string): Promise<DispatchJobRow | null> {
  return env.DB.prepare(
    `SELECT id, job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id,
            required_capabilities_json, priority, attempt_count, max_attempts, idempotency_key,
            lease_id, lease_expires_at, cancel_requested, payload_json, result_json, created_at, updated_at
     FROM dispatch_jobs
     WHERE job_uid = ?
       AND lease_id = ?
       AND assigned_machine_id = ?
       AND status IN ('leased', 'running', 'uploading_results', 'cancel_requested')
       AND lease_expires_at > ?
     LIMIT 1`,
  )
    .bind(jobUid, leaseId, machineId, nowIso())
    .first<DispatchJobRow>()
}

async function jobForLease(env: Env, jobUid: string, leaseId: string, machineId: string): Promise<DispatchJobRow | null> {
  return env.DB.prepare(
    `SELECT id, job_uid, batch_uid, job_type, status, requested_by, assigned_machine_id,
            required_capabilities_json, priority, attempt_count, max_attempts, idempotency_key,
            lease_id, lease_expires_at, cancel_requested, payload_json, result_json, created_at, updated_at
     FROM dispatch_jobs
     WHERE job_uid = ?
       AND lease_id = ?
       AND assigned_machine_id = ?
     LIMIT 1`,
  )
    .bind(jobUid, leaseId, machineId)
    .first<DispatchJobRow>()
}

async function completeSubmitJobWithLease(
  env: Env,
  machine: MachineRow,
  job: DispatchJobRow,
  leaseId: string,
  body: Record<string, unknown>,
  result: Record<string, unknown>,
  eventType: string,
): Promise<Response> {
  const plan = objectValue(fromJsonObject(job.payload_json).submit_plan)
  const taskIds = new Map<number, string>()
  if (plan.checkpoint_version === TMALL_SUBMIT_CHECKPOINT_VERSION) {
    const remaining = await submitPlanForClaim(env, plan)
    if (remaining.has_unknown_previous_version || remaining.styles.length > 0) {
      return json({ error: 'Tmall submission still has unconfirmed styles' }, { status: 409 })
    }
    for (const style of remaining.completed_styles) {
      taskIds.set(Number(style.id), stringValue(objectValue(style.submit_checkpoint).task_id))
    }
  }
  const planAssets = Array.isArray(plan.assets) ? plan.assets.map(objectValue) : []
  const byStyle = new Map<number, string[]>()
  const plannedAssets = planAssets
    .filter((asset) => asset.kind === 'ai')
    .map((asset) => ({ uid: stringValue(asset.asset_uid), style: Number(asset.style_id) }))
    .filter((asset) => asset.uid && Number.isInteger(asset.style) && asset.style > 0)
  const validPlan = (!plan.batch_uid || plan.batch_uid === job.batch_uid)
    && plannedAssets.length > 0 && new Set(plannedAssets.map((asset) => asset.uid)).size === plannedAssets.length

  const now = nowIso()
  // These markers exist only inside this transaction. A failed lease check leaves
  // every subsequent statement without a matching marker.
  const completionMarker = toJson(randomToken('submit'))
  const skipMarker = toJson(randomToken('stale_plan'))
  const claimed = 'EXISTS (SELECT 1 FROM dispatch_jobs WHERE job_uid = ? AND result_json = ?)'
  const eligibleStatus = "(a.status = 'approved' OR (a.status = 'submitted' AND b.status = 'submitted'))"
  const assetsInBatch = `FROM ai_image_assets a JOIN ai_image_batches b USING (batch_uid)
    WHERE a.batch_uid = ? AND a.kind = 'ai' AND ${eligibleStatus}`
  const statements = [
    env.DB.prepare(
      `UPDATE dispatch_jobs
       SET status = 'uploading_results', result_json = CASE WHEN
         (SELECT COUNT(*) ${assetsInBatch}) = ?
         AND (SELECT COUNT(*) FROM json_each(?) p
              JOIN ai_image_assets a ON a.asset_uid = json_extract(p.value, '$.uid')
                AND a.style_id = json_extract(p.value, '$.style')
              JOIN ai_image_batches b ON b.batch_uid = a.batch_uid
              WHERE a.batch_uid = ? AND a.kind = 'ai' AND ${eligibleStatus}) = ?
         THEN ? ELSE ? END, updated_at = ?
       WHERE job_uid = ? AND lease_id = ? AND assigned_machine_id = ?
         AND status IN ('leased', 'running', 'uploading_results')
         AND cancel_requested = 0 AND lease_expires_at > ?`,
    ).bind(job.batch_uid, validPlan ? plannedAssets.length : -1, toJson(plannedAssets), job.batch_uid,
      plannedAssets.length, completionMarker, skipMarker, now, job.job_uid, leaseId, machine.machine_id, now),
  ]
  if (validPlan) {
    statements.push(env.DB.prepare(
      `UPDATE ai_image_batches SET status = 'submitted', updated_at = ?
       WHERE batch_uid = ? AND ${claimed}`,
    ).bind(now, job.batch_uid, job.job_uid, completionMarker))

    // D1 accepts 100 bindings per statement. Four are reserved for the batch and lease guard.
    const assetsPerStatement = 96
    for (let offset = 0; offset < plannedAssets.length; offset += assetsPerStatement) {
      const uids = plannedAssets.slice(offset, offset + assetsPerStatement).map((asset) => asset.uid)
      statements.push(env.DB.prepare(
        `UPDATE ai_image_assets SET status = 'submitted', updated_at = ?
         WHERE batch_uid = ? AND kind = 'ai' AND status = 'approved'
           AND ${claimed} AND asset_uid IN (${uids.map(() => '?').join(', ')})`,
      ).bind(now, job.batch_uid, job.job_uid, completionMarker, ...uids))
    }
    for (const asset of plannedAssets) {
      const uids = byStyle.get(asset.style) || []
      uids.push(asset.uid)
      byStyle.set(asset.style, uids)
    }
    statements.push(env.DB.prepare(
      `UPDATE ai_image_styles SET status = 'submitted',
         submit_summary_json = json_object('job_uid', ?, 'submitted_at', ?,
           'submitted_asset_uids', json_extract(planned.value, '$.uids'),
           'platform_task_id', json_extract(planned.value, '$.taskId'), 'result', json(?))
       FROM json_each(?) AS planned
       WHERE batch_uid = ? AND ai_image_styles.id = json_extract(planned.value, '$.styleId') AND ${claimed}`,
    ).bind(job.job_uid, now, toJson(result), toJson([...byStyle].map(([styleId, uids]) => ({ styleId, uids, taskId: taskIds.get(styleId) }))),
      job.batch_uid, job.job_uid, completionMarker))
  }

  statements.push(
    env.DB.prepare(
      `UPDATE task_machines SET current_job_id = NULL, health = 'online_idle', updated_at = ?
       WHERE machine_id = ? AND (current_job_id IS NULL OR current_job_id = ?)
         AND EXISTS (SELECT 1 FROM dispatch_jobs WHERE job_uid = ? AND result_json IN (?, ?))`,
    ).bind(now, machine.machine_id, job.job_uid, job.job_uid, completionMarker, skipMarker),
    env.DB.prepare(
      `INSERT INTO dispatch_job_events (job_uid, machine_id, lease_id, event_type, message, payload_json, created_at)
       SELECT ?, ?, ?, ?, ?, ?, ?
       WHERE EXISTS (SELECT 1 FROM dispatch_jobs WHERE job_uid = ? AND result_json IN (?, ?))`,
    ).bind(job.job_uid, machine.machine_id, leaseId, eventType, redactSensitiveText(body.message),
      toJson({ status: 'succeeded', result }), now, job.job_uid, completionMarker, skipMarker),
    env.DB.prepare(
      `UPDATE dispatch_jobs SET status = 'succeeded', result_json = ?, updated_at = ?
       WHERE job_uid = ? AND result_json IN (?, ?)`,
    ).bind(toJson(result), now, job.job_uid, completionMarker, skipMarker),
  )

  const [staged] = await env.DB.batch(statements)
  if (Number(staged.meta.changes ?? 0) === 0) return completedSubmitReceipt(env, job.job_uid, leaseId, machine.machine_id)
  return json({ ok: true, status: 'succeeded' })
}

async function completedSubmitReceipt(env: Env, jobUid: string, leaseId: string, machineId: string): Promise<Response> {
  const job = await jobForLease(env, jobUid, leaseId, machineId)
  return job?.job_type === 'submit_tmall_material_test' && job.status === 'succeeded'
    ? json({ ok: true, status: 'succeeded' })
    : forbidden('Stale lease')
}

function failStatusFromBody(body: Record<string, unknown>): DispatchStatus {
  const explicitStatus = explicitStatusFromBody(body)
  if (explicitStatus === 'cancelled') return 'cancelled'
  return explicitStatus === 'blocked_needs_login' ? 'blocked_needs_login' : 'retryable_failed'
}

function explicitStatusFromBody(body: Record<string, unknown>): string {
  const result = body.result && typeof body.result === 'object' ? body.result as Record<string, unknown> : {}
  return typeof body.status === 'string' ? body.status : typeof result.status === 'string' ? result.status : ''
}

function objectValue(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function stringValue(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

async function dispatchQueueSummary(env: Env): Promise<{ queued: number; active: number; terminal: number; by_status: Record<string, number> }> {
  const { results } = await env.DB.prepare(
    `SELECT status, COUNT(*) AS count
     FROM dispatch_jobs
     GROUP BY status`,
  ).all<{ status: string; count: number }>()
  const byStatus: Record<string, number> = {}
  for (const row of results) {
    byStatus[row.status] = Number(row.count) || 0
  }
  const active = ACTIVE_LEASE_STATUSES.reduce((sum, status) => sum + (byStatus[status] || 0), 0)
  const terminal = ['succeeded', 'cancelled', 'terminal_failed', 'blocked_needs_login', 'blocked_config_missing'].reduce((sum, status) => sum + (byStatus[status] || 0), 0)
  return {
    queued: byStatus.queued || 0,
    active,
    terminal,
    by_status: byStatus,
  }
}

async function releaseMachineReservation(env: Env, machineId: string, jobUid: string, now: string): Promise<void> {
  await env.DB.prepare(
    `UPDATE task_machines
     SET current_job_id = NULL,
         health = 'online_idle',
         updated_at = ?
     WHERE machine_id = ?
       AND current_job_id = ?`,
  )
    .bind(now, machineId, jobUid)
    .run()
}

async function recordJobEvent(env: Env, jobUid: string, machineId: string, leaseId: string, eventType: string, message: string, payload: unknown): Promise<void> {
  await env.DB.prepare(
    `INSERT INTO dispatch_job_events (job_uid, machine_id, lease_id, event_type, message, payload_json, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?)`,
  )
    .bind(jobUid, machineId, leaseId, eventType, message, toJson(payload), nowIso())
    .run()
}

function machineIdFromAdminPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/admin\/machines\/([^/]+)/)?.[1] || '')
}

function jobUidFromPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/jobs\/([^/]+)\//)?.[1] || '')
}

function jobUidFromCancelPath(request: Request): string {
  return decodeURIComponent(new URL(request.url).pathname.match(/^\/api\/jobs\/([^/]+)\/cancel$/)?.[1] || '')
}
