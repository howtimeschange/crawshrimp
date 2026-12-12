import { describe, expect, it } from 'vitest'
import { applyWorkflowMigrations, createD1MigrationTestDatabase, type D1MigrationTestDatabase } from './migration-test-helper'
import worker from '../worker/index'
import { sha256Hex } from '../worker/security/tokens'

interface UserRow {
  id: number
  email: string
  name: string
  status: string
}

interface RoleRow {
  id: number
  role_key: string
  name: string
}

interface UserRoleRow {
  user_id: number
  role_id: number
}

interface SessionRow {
  user_id: number
  session_hash: string
  expires_at: string
  revoked_at: string | null
}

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

interface MachineRow {
  id: number
  machine_id: string
  machine_name: string
  owner_user_id: number | null
  app_version: string
  fingerprint_hash: string
  capabilities_json: string
  auth_status: string
  health: string
  current_job_id: string | null
  last_seen_at: string | null
  registered_at: string
  updated_at: string
}

interface MachineTokenRow {
  id: number
  machine_id: string
  token_hash: string
  token_version: number
  status: string
  issued_by: number | null
  issued_at: string
  last_used_at: string | null
  revoked_at: string | null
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
  cancel_requested: number
  payload_json: string
  result_json: string
  created_at: string
  updated_at: string
}

interface BatchRow {
  id: number
  batch_uid: string
  status: string
  updated_at: string
}

interface StyleRow {
  id: number
  batch_uid: string
  style_code: string
  status: string
  submit_summary_json: string
}

interface AssetRow {
  id: number
  asset_uid: string
  batch_uid: string
  style_id: number
  kind: string
  status: string
  updated_at: string
}

interface GenerationRequestRow {
  request_uid: string
  dispatch_job_uid: string
  status: string
  updated_at: string
}
interface DispatchJobEventRow {
  job_uid: string
  machine_id: string
  lease_id: string
  event_type: string
  message: string
  payload_json: string
  created_at: string
}

interface FakeState {
  users: UserRow[]
  roles: RoleRow[]
  userRoles: UserRoleRow[]
  sessions: SessionRow[]
  enrollmentTokens: EnrollmentTokenRow[]
  machines: MachineRow[]
  machineTokens: MachineTokenRow[]
  jobs: DispatchJobRow[]
  batches: BatchRow[]
  styles: StyleRow[]
  assets: AssetRow[]
  generationRequests: GenerationRequestRow[]
  events: DispatchJobEventRow[]
  audits: unknown[]
  claimRaceRequiredCapabilitiesJson?: string
  claimRaceMachineAuthStatus?: string
  claimRaceMachineHealth?: string
  claimRaceMachineCapabilitiesJson?: string
  cancelRaceStatus?: string
}

class FakeD1Statement {
  private params: unknown[] = []

  constructor(
    private readonly state: FakeState,
    private readonly sql: string,
  ) {}

  bind(...params: unknown[]): FakeD1Statement {
    this.params = params
    return this
  }

  async first<T>(): Promise<T | null> {
    const normalized = normalizeSql(this.sql)
    if (normalized.includes('from sessions') && normalized.includes('join users')) {
      const sessionHash = String(this.params[0])
      const now = String(this.params[1])
      const session = this.state.sessions.find((row) => row.session_hash === sessionHash && !row.revoked_at && row.expires_at > now)
      if (!session) return null
      return (this.state.users.find((user) => user.id === session.user_id && user.status === 'active') ?? null) as T | null
    }
    if (normalized.includes('from machine_enrollment_tokens') && normalized.includes('where used_by_machine_id = ?')) {
      const machineId = String(this.params[0])
      const rows = this.state.enrollmentTokens
        .filter((row) => row.used_by_machine_id === machineId)
        .sort((a, b) => {
          const usedAtOrder = String(b.used_at ?? '').localeCompare(String(a.used_at ?? ''))
          return usedAtOrder || b.id - a.id
        })
      return (rows[0] ?? null) as T | null
    }
    if (normalized.includes('from machine_enrollment_tokens') && normalized.includes('token_hash')) {
      const tokenHash = String(this.params[0])
      return (this.state.enrollmentTokens.find((row) => row.token_hash === tokenHash) ?? null) as T | null
    }
    if (normalized.includes('from machine_tokens') && normalized.includes('join task_machines')) {
      const tokenHash = String(this.params[0])
      const token = this.state.machineTokens.find((row) => row.token_hash === tokenHash && row.status === 'active' && !row.revoked_at)
      if (!token) return null
      const machine = this.state.machines.find((row) => row.machine_id === token.machine_id)
      return (machine ? { ...machine, token_hash: token.token_hash } : null) as T | null
    }
    if (normalized.includes('from task_machines') && normalized.includes('where fingerprint_hash = ?')) {
      return (this.state.machines.find((row) => row.fingerprint_hash === String(this.params[0])) ?? null) as T | null
    }
    if (normalized.includes('from task_machines') && normalized.includes('where machine_id = ?')) {
      return (this.state.machines.find((row) => row.machine_id === String(this.params[0])) ?? null) as T | null
    }
    if (normalized.includes('from dispatch_jobs') && normalized.includes("status = 'queued'")) {
      const machineId = String(this.params[0])
      const excludesCancelRequested = normalized.includes('cancel_requested != 1')
      const sorted = [...this.state.jobs]
        .filter((job) => job.status === 'queued' && (!excludesCancelRequested || job.cancel_requested !== 1) && (!job.assigned_machine_id || job.assigned_machine_id === machineId))
        .sort((a, b) => a.priority - b.priority || a.created_at.localeCompare(b.created_at))
      return (sorted[0] ?? null) as T | null
    }
    if (normalized.includes('from dispatch_jobs') && normalized.includes('where job_uid = ?')) {
      return (this.state.jobs.find((job) => job.job_uid === String(this.params[0])) ?? null) as T | null
    }
    return null
  }

  async all<T>(): Promise<{ results: T[] }> {
    const normalized = normalizeSql(this.sql)
    if (normalized.includes('from roles') && normalized.includes('join user_roles')) {
      const userId = Number(this.params[0])
      const results = this.state.userRoles
        .filter((userRole) => userRole.user_id === userId)
        .map((userRole) => this.state.roles.find((role) => role.id === userRole.role_id))
        .filter((role): role is RoleRow => Boolean(role))
      return { results: results as T[] }
    }
    if (normalized.includes('from machine_enrollment_tokens')) return { results: this.state.enrollmentTokens as T[] }
    if (normalized.includes('select status, count(*) as count from dispatch_jobs')) {
      const counts = new Map<string, number>()
      for (const job of this.state.jobs) counts.set(job.status, (counts.get(job.status) || 0) + 1)
      return { results: Array.from(counts.entries()).map(([status, count]) => ({ status, count })) as T[] }
    }
    if (normalized.includes('from task_machines')) return { results: this.state.machines as T[] }
    if (normalized.includes('from dispatch_jobs')) {
      const machineId = String(this.params[0])
      const excludesCancelRequested = normalized.includes('cancel_requested != 1')
      const results = [...this.state.jobs]
        .filter((job) => job.status === 'queued' && (!excludesCancelRequested || job.cancel_requested !== 1) && (!job.assigned_machine_id || job.assigned_machine_id === machineId))
        .sort((a, b) => a.priority - b.priority || a.created_at.localeCompare(b.created_at))
      return { results: results.map((job) => ({ ...job })) as T[] }
    }
    if (normalized.includes('from ai_image_assets') && normalized.includes("status = 'approved'")) {
      const batchUid = String(this.params[0])
      return {
        results: this.state.assets
          .filter((asset) => asset.batch_uid === batchUid && asset.kind === 'ai' && asset.status === 'approved')
          .map((asset) => ({ asset_uid: asset.asset_uid, style_id: asset.style_id })) as T[],
      }
    }
    return { results: [] }
  }

  private eligibleLease(sql: string, bindingStart: number): DispatchJobRow | undefined {
    const [uid, leaseId, machineId, ...conditions] = this.params.slice(bindingStart)
    const expiry = String(conditions.pop())
    return this.state.jobs.find(job => job.job_uid === uid && job.lease_id === leaseId
      && job.assigned_machine_id === machineId && conditions.includes(job.status)
      && Boolean(job.lease_expires_at) && String(job.lease_expires_at) > expiry
      && (!sql.includes('cancel_requested = 0') || !job.cancel_requested))
  }

  private cancelCandidate(bindingStart: number): DispatchJobRow | undefined {
    const [uid, status, leaseId] = this.params.slice(bindingStart)
    const job = this.state.jobs.find(row => row.job_uid === uid)
    if (job && this.state.cancelRaceStatus) job.status = this.state.cancelRaceStatus
    return job?.status === status && job?.lease_id === leaseId ? job : undefined
  }

  private recoverableJobs(sql: string, cutoff: unknown): DispatchJobRow[] {
    return this.state.jobs.filter((job) => {
      const exhausted = job.attempt_count >= job.max_attempts
      if (sql.includes('attempt_count >= max_attempts') && !exhausted) return false
      if (sql.includes('attempt_count < max_attempts') && exhausted) return false
      if (sql.includes("status = 'retryable_failed'")) return job.status === 'retryable_failed'
      const cancelled = sql.includes('cancel_requested = 1')
      return ['leased', 'running', 'uploading_results', 'cancel_requested'].includes(job.status)
        && (job.cancel_requested === 1) === cancelled
        && Boolean(job.lease_expires_at)
        && String(job.lease_expires_at) < String(cutoff)
    })
  }
  async run(): Promise<D1Result> {
    const normalized = normalizeSql(this.sql)
    if (normalized.startsWith('insert into machine_enrollment_tokens')) {
      const id = this.state.enrollmentTokens.length + 1
      this.state.enrollmentTokens.push({
        id,
        token_hash: String(this.params[0]),
        label: String(this.params[1]),
        owner_user_id: numberOrNull(this.params[2]),
        allowed_capabilities_json: String(this.params[3]),
        require_approval: Number(this.params[4]),
        status: 'issued',
        expires_at: String(this.params[5]),
        used_by_machine_id: null,
        created_by: Number(this.params[6]),
        created_at: String(this.params[7]),
        used_at: null,
        revoked_at: null,
      })
      return result(1, id)
    }
    if (normalized.startsWith('update machine_enrollment_tokens set')) {
      const machineId = String(this.params[1])
      const tokenHash = String(this.params[2])
      const token = this.state.enrollmentTokens.find((row) => row.token_hash === tokenHash && row.status === 'issued')
      if (!token) return result(0)
      token.status = 'used'
      token.used_by_machine_id = machineId
      token.used_at = String(this.params[0])
      return result(1)
    }
    if (normalized.startsWith('insert into task_machines')) {
      if (this.state.machines.some((row) => row.machine_id === String(this.params[0]))) {
        throw new Error('D1_ERROR: UNIQUE constraint failed: task_machines.machine_id')
      }
      if (this.state.machines.some((row) => row.fingerprint_hash === String(this.params[4]))) {
        throw new Error('D1_ERROR: UNIQUE constraint failed: task_machines.fingerprint_hash')
      }
      const id = this.state.machines.length + 1
      this.state.machines.push({
        id,
        machine_id: String(this.params[0]),
        machine_name: String(this.params[1]),
        owner_user_id: numberOrNull(this.params[2]),
        app_version: String(this.params[3]),
        fingerprint_hash: String(this.params[4]),
        capabilities_json: String(this.params[5]),
        auth_status: String(this.params[6]),
        health: 'offline',
        current_job_id: null,
        last_seen_at: null,
        registered_at: String(this.params[7]),
        updated_at: String(this.params[8]),
      })
      return result(1, id)
    }
    if (normalized.startsWith('insert into machine_tokens')) {
      const id = this.state.machineTokens.length + 1
      this.state.machineTokens.push({
        id,
        machine_id: String(this.params[0]),
        token_hash: String(this.params[1]),
        token_version: 1,
        status: 'active',
        issued_by: numberOrNull(this.params[2]),
        issued_at: String(this.params[3]),
        last_used_at: null,
        revoked_at: null,
      })
      return result(1, id)
    }
    if (normalized.startsWith('insert into dispatch_job_events')) {
      if (normalized.includes("coalesce(lease_id, ''), 'cancel_requested'")) {
        const job = this.cancelCandidate(2)
        if (!job) return result(0)
        this.state.events.push({
          job_uid: job.job_uid, machine_id: job.assigned_machine_id ?? '', lease_id: job.lease_id ?? '',
          event_type: 'cancel_requested', message: '', payload_json: String(this.params[0]), created_at: String(this.params[1]),
        })
        return result(1)
      }
      if (normalized.includes('select ?, ?, ?, ?, ?, ?, ? where exists') && !this.eligibleLease(normalized, 7)) return result(0)
      if (normalized.includes('select job_uid, coalesce')) {
        const [event, reason, now, cutoff] = this.params
        const jobs = this.recoverableJobs(normalized, cutoff)
        for (const job of jobs) this.state.events.push({
          job_uid: job.job_uid,
          machine_id: job.assigned_machine_id || '',
          lease_id: job.lease_id || '',
          event_type: String(event),
          message: '',
          payload_json: JSON.stringify({ reason, previous_status: job.status }),
          created_at: String(now),
        })
        return result(jobs.length)
      }
      this.state.events.push({
        job_uid: String(this.params[0]),
        machine_id: String(this.params[1]),
        lease_id: String(this.params[2]),
        event_type: String(this.params[3]),
        message: String(this.params[4]),
        payload_json: String(this.params[5]),
        created_at: String(this.params[6]),
      })
      return result(1, this.state.events.length)
    }
    if (normalized.startsWith('update task_machines set auth_status')) {
      const machine = this.state.machines.find((row) => row.machine_id === String(this.params[2]))
      if (machine) machine.auth_status = String(this.params[0])
      return result(machine ? 1 : 0)
    }
    if (normalized.startsWith("update task_machines set health = 'online_busy'")) {
      const machine = this.state.machines.find(row => row.machine_id === this.params[2] && row.current_job_id === this.params[3])
      if (!machine || !this.eligibleLease(normalized, 4)) return result(0)
      machine.health = 'online_busy'
      machine.last_seen_at = String(this.params[0])
      machine.updated_at = String(this.params[1])
      return result(1)
    }
    if (normalized.startsWith('update task_machines set health')) {
      const machineId = String(this.params[6])
      const machine = this.state.machines.find((row) => row.machine_id === machineId)
      if (!machine) return result(0)
      machine.health = String(this.params[0])
      machine.current_job_id = this.params[1] === null ? null : String(this.params[1])
      machine.last_seen_at = String(this.params[2])
      machine.app_version = String(this.params[3])
      machine.capabilities_json = String(this.params[4])
      machine.updated_at = String(this.params[5])
      return result(1)
    }
    if (normalized.startsWith('update machine_tokens set last_used_at')) {
      const tokenHash = String(this.params[1])
      const token = this.state.machineTokens.find((row) => row.token_hash === tokenHash)
      if (token) token.last_used_at = String(this.params[0])
      return result(token ? 1 : 0)
    }
    if (normalized.startsWith("update dispatch_jobs set status = 'cancelled'")) {
      const now = String(this.params[0])
      const cutoff = String(this.params[1])
      let changes = 0
      for (const job of this.state.jobs) {
        const expiredLease = job.cancel_requested === 1
          && ['leased', 'running', 'uploading_results', 'cancel_requested'].includes(job.status)
          && Boolean(job.lease_expires_at)
          && String(job.lease_expires_at) < cutoff
        if (expiredLease) {
          job.status = 'cancelled'
          job.assigned_machine_id = null
          job.lease_id = null
          job.lease_expires_at = null
          job.updated_at = now
          changes += 1
        }
      }
      return result(changes)
    }
    if (normalized.startsWith("update dispatch_jobs set status = 'queued'")) {
      const now = String(this.params[0])
      const cutoff = this.params.length > 1 ? String(this.params[1]) : ''
      let changes = 0
      for (const job of this.state.jobs) {
        const expiredLease = ['leased', 'running', 'uploading_results', 'cancel_requested'].includes(job.status)
          && job.cancel_requested !== 1
          && Boolean(job.lease_expires_at)
          && String(job.lease_expires_at) < cutoff
        const retryable = job.status === 'retryable_failed' && job.cancel_requested !== 1
        if ((expiredLease || retryable) && job.attempt_count < job.max_attempts) {
          job.status = 'queued'
          job.assigned_machine_id = null
          job.lease_id = null
          job.lease_expires_at = null
          job.updated_at = now
          changes += 1
        }
      }
      return result(changes)
    }
    if (normalized.startsWith("update dispatch_jobs set status = 'terminal_failed'")) {
      const resultJson = String(this.params[0])
      const now = String(this.params[1])
      const terminalizesRetryableFailures = normalized.includes("where status = 'retryable_failed'")
      const cutoff = terminalizesRetryableFailures ? '' : String(this.params[2])
      let changes = 0
      for (const job of this.state.jobs) {
        const exhausted = terminalizesRetryableFailures
          ? job.status === 'retryable_failed' && job.attempt_count >= job.max_attempts
          : ['leased', 'running', 'uploading_results', 'cancel_requested'].includes(job.status)
            && job.cancel_requested !== 1
            && Boolean(job.lease_expires_at)
            && String(job.lease_expires_at) < cutoff
            && job.attempt_count >= job.max_attempts
        if (!exhausted) continue
        job.status = 'terminal_failed'
        job.assigned_machine_id = null
        job.lease_id = null
        job.lease_expires_at = null
        job.result_json = resultJson
        job.updated_at = now
        changes += 1
      }
      return result(changes)
    }
    if (normalized.startsWith('update dispatch_jobs set lease_id')) {
      const machineId = String(this.params[2])
      const jobUid = String(this.params[4])
      const requiredCapabilitiesParam = normalized.includes('required_capabilities_json = ?') ? String(this.params[5]) : null
      const job = this.state.jobs.find((row) => row.job_uid === jobUid && row.status === 'queued' && (!row.assigned_machine_id || row.assigned_machine_id === machineId))
      if (!job) return result(0)
      if (normalized.includes('cancel_requested != 1') && job.cancel_requested === 1) return result(0)
      if (this.state.claimRaceRequiredCapabilitiesJson) job.required_capabilities_json = this.state.claimRaceRequiredCapabilitiesJson
      if (requiredCapabilitiesParam !== null && job.required_capabilities_json !== requiredCapabilitiesParam) return result(0)
      const machine = this.state.machines.find((row) => row.machine_id === machineId)
      if (machine) {
        if (this.state.claimRaceMachineAuthStatus) machine.auth_status = this.state.claimRaceMachineAuthStatus
        if (this.state.claimRaceMachineHealth) machine.health = this.state.claimRaceMachineHealth
        if (this.state.claimRaceMachineCapabilitiesJson) machine.capabilities_json = this.state.claimRaceMachineCapabilitiesJson
      }
      if (normalized.includes('from task_machines')) {
        if (!machine || machine.auth_status !== 'active') return result(0)
        if (normalized.includes("m.health = 'online_busy'") && machine.health !== 'online_busy') return result(0)
        if (normalized.includes('m.current_job_id = ?') && machine.current_job_id !== String(this.params[8])) return result(0)
        const machineCapabilities = parseStringArray(machine.capabilities_json)
        const machineCapabilitySet = new Set(machineCapabilities)
        const requiredCapabilities = parseStringArray(job.required_capabilities_json)
        if (requiredCapabilities.some((capability) => !machineCapabilitySet.has(capability))) return result(0)
      }
      job.lease_id = String(this.params[0])
      job.lease_expires_at = String(this.params[1])
      job.assigned_machine_id = machineId
      job.status = 'leased'
      job.attempt_count += 1
      job.updated_at = String(this.params[3])
      return result(1)
    }
    if (normalized.startsWith('update task_machines set current_job_id = null')) {
      if (normalized.includes('lease_id is ?')) {
        if (!this.cancelCandidate(3)) return result(0)
        for (const machine of this.state.machines.filter(row => row.current_job_id === this.params[2])) {
          machine.current_job_id = null
          machine.health = String(this.params[0])
          machine.updated_at = String(this.params[1])
        }
        return result(1)
      }
      if (normalized.includes('assigned_machine_id = task_machines.machine_id')) {
        const jobs = this.recoverableJobs(normalized, this.params[1])
        const machines = this.state.machines.filter(machine =>
          jobs.some(job => machine.current_job_id === job.job_uid && machine.machine_id === job.assigned_machine_id))
        for (const machine of machines) {
          machine.current_job_id = null
          machine.health = 'online_idle'
          machine.updated_at = String(this.params[0])
        }
        return result(machines.length)
      }
      if (normalized.includes('and current_job_id = ?')) {
        const machine = this.state.machines.find((row) => row.machine_id === String(this.params[1]) && row.current_job_id === String(this.params[2]))
        if (!machine) return result(0)
        machine.current_job_id = null
        machine.health = 'online_idle'
        machine.updated_at = String(this.params[0])
        return result(1)
      }
      const machine = this.state.machines.find((row) => row.machine_id === String(this.params[2]))
      if (!machine) return result(0)
      machine.current_job_id = null
      machine.health = String(this.params[0])
      machine.updated_at = String(this.params[1])
      return result(1)
    }
    if (normalized.startsWith('update task_machines set current_job_id')) {
      if (normalized.includes('last_seen_at = case')) {
        const machine = this.state.machines.find(row => row.machine_id === this.params[5]
          && (!row.current_job_id || row.current_job_id === this.params[6]))
        if (!machine || !this.eligibleLease(normalized, 7)) return result(0)
        machine.current_job_id = this.params[0] == null ? null : String(this.params[0])
        machine.health = String(this.params[1])
        if (machine.health === 'online_busy') machine.last_seen_at = String(this.params[3])
        machine.updated_at = String(this.params[4])
        return result(1)
      }
      const hasLastSeen = normalized.includes('last_seen_at')
      const literalBusy = normalized.includes("health = 'online_busy'")
      const machineId = String(literalBusy ? this.params[3] : hasLastSeen ? this.params[4] : this.params[3])
      const machine = this.state.machines.find((row) => row.machine_id === machineId)
      if (!machine) return result(0)
      if (this.state.claimRaceMachineAuthStatus) machine.auth_status = this.state.claimRaceMachineAuthStatus
      if (this.state.claimRaceMachineHealth) machine.health = this.state.claimRaceMachineHealth
      if (this.state.claimRaceMachineCapabilitiesJson) machine.capabilities_json = this.state.claimRaceMachineCapabilitiesJson
      if (normalized.includes("auth_status = 'active'") && machine.auth_status !== 'active') return result(0)
      if (normalized.includes("health = 'online_idle'") && machine.health !== 'online_idle') return result(0)
      if (normalized.includes("current_job_id is null") && machine.current_job_id) return result(0)
      if (normalized.includes('capabilities_json = ?') && machine.capabilities_json !== String(this.params[4])) return result(0)
      machine.current_job_id = String(this.params[0])
      machine.health = literalBusy ? 'online_busy' : String(this.params[1])
      if (hasLastSeen) {
        machine.last_seen_at = String(this.params[2])
        machine.updated_at = String(this.params[3])
      } else {
        machine.updated_at = String(this.params[2])
      }
      return result(1)
    }
    if (normalized.startsWith('update dispatch_jobs set lease_expires_at')) {
      const job = this.eligibleLease(normalized, 2)
      if (!job) return result(0)
      job.lease_expires_at = String(this.params[0])
      job.updated_at = String(this.params[1])
      return result(1)
    }
    if (normalized.startsWith('update dispatch_jobs set cancel_requested')) {
      const status = String(this.params[0])
      const job = this.cancelCandidate(2)
      if (!job) return result(0)
      job.cancel_requested = 1
      job.status = status
      job.updated_at = String(this.params[1])
      return result(1)
    }
    if (normalized.startsWith('update dispatch_jobs set status')) {
      const status = String(this.params[0])
      const jobUid = String(this.params[3])
      const leaseId = String(this.params[4])
      const machineId = String(this.params[5])
      const dynamicStatuses = normalized.includes('status in (?') ? this.params.slice(6, -1).map(String) : []
      const allowedStatuses = dynamicStatuses.length > 0
        ? dynamicStatuses
        : normalized.includes("status = 'uploading_results'")
          ? ['uploading_results']
          : normalized.includes('cancel_requested')
            ? ['leased', 'running', 'uploading_results', 'cancel_requested']
            : ['leased', 'running', 'uploading_results']
      const job = this.state.jobs.find((row) => row.job_uid === jobUid && row.lease_id === leaseId && row.assigned_machine_id === machineId && allowedStatuses.includes(row.status))
      if (!job || (normalized.includes('cancel_requested = 0') && job.cancel_requested)) return result(0)
      if (normalized.includes('lease_expires_at > ?') && (!job.lease_expires_at || String(job.lease_expires_at) <= String(this.params[this.params.length - 1]))) return result(0)
      job.status = status
      job.result_json = String(this.params[1])
      job.updated_at = String(this.params[2])
      return result(1)
    }
    if (normalized.startsWith('update ai_generation_requests set status')) {
      if (normalized.includes('dispatch_job_uid in (select job_uid')) {
        const jobs = this.recoverableJobs(normalized, this.params[1]).filter(job => job.job_type === 'generate_ai_image')
        const requests = this.state.generationRequests.filter(request => jobs.some(job => request.dispatch_job_uid === job.job_uid))
        for (const request of requests) {
          request.status = normalized.includes("set status = 'cancelled'") ? 'cancelled' : 'failed'
          request.updated_at = String(this.params[0])
        }
        return result(requests.length)
      }
      if (normalized.includes('exists (select 1 from dispatch_jobs')) {
        const job = normalized.includes('lease_id is ?') ? this.cancelCandidate(3) : this.eligibleLease(normalized, 3)
        if (job?.job_type !== 'generate_ai_image') return result(0)
      }
      const status = String(this.params[0])
      const jobUid = String(this.params[2])
      const request = this.state.generationRequests.find((row) => row.dispatch_job_uid === jobUid)
      if (!request) return result(0)
      request.status = status
      request.updated_at = String(this.params[1])
      return result(1)
    }
    return result(1)
  }
}

class FakeD1Database {
  constructor(private readonly state: FakeState) {}

  async batch(statements: FakeD1Statement[]) {
    const results = []
    for (const statement of statements) results.push(await statement.run())
    return results
  }

  prepare(sql: string): FakeD1Statement {
    return new FakeD1Statement(this.state, sql)
  }
}

async function withSubmitDatabase<T>(state: FakeState, callback: (db: D1MigrationTestDatabase) => Promise<T>): Promise<T> {
  const db = await createD1MigrationTestDatabase()
  try {
    await applyWorkflowMigrations(db)
    const groups = [
      ['task_machines', state.machines],
      ['machine_tokens', state.machineTokens],
      ['dispatch_jobs', state.jobs],
      ['ai_image_batches', state.batches.map(row => ({ ...row, title: row.batch_uid, created_at: row.updated_at }))],
      ['ai_image_styles', state.styles],
      ['ai_image_assets', state.assets.map(row => ({ ...row, filename: row.asset_uid, object_key: row.asset_uid, created_at: row.updated_at }))],
    ] as const
    for (const [table, rows] of groups) {
      if (rows.length === 0) continue
      await db.batch(rows.map(row => {
        const columns = Object.keys(row)
        return db.prepare(`INSERT INTO ${table} (${columns.join(', ')}) VALUES (${columns.map(() => '?').join(', ')})`)
          .bind(...Object.values(row))
      }))
    }
    return await callback(db)
  } finally {
    await db.dispose()
  }
}

async function submitCompletionOnD1(state: FakeState, request: Request): Promise<Response> {
  return withSubmitDatabase(state, async db => {
    const response = await fetchWorker(request, { ...fakeEnv(state), DB: db.database })
    state.jobs = (await db.prepare('SELECT * FROM dispatch_jobs ORDER BY id').all<DispatchJobRow>()).results
    state.batches = (await db.prepare('SELECT * FROM ai_image_batches ORDER BY id').all<BatchRow>()).results
    state.styles = (await db.prepare('SELECT * FROM ai_image_styles ORDER BY id').all<StyleRow>()).results
    state.assets = (await db.prepare('SELECT * FROM ai_image_assets ORDER BY id').all<AssetRow>()).results
    return response
  })
}

function normalizeSql(sql: string): string {
  return sql.replace(/\s+/g, ' ').trim().toLowerCase()
}

function numberOrNull(value: unknown): number | null {
  return value === null || value === undefined ? null : Number(value)
}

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

function result(changes: number, lastRowId = 0): D1Result {
  return { success: true, meta: { changes, last_row_id: lastRowId } } as D1Result
}

function fakeEnv(state: FakeState) {
  return {
    DB: new FakeD1Database(state) as unknown as D1Database,
    ASSETS: {} as R2Bucket,
    SESSION_TTL_SECONDS: '604800',
  }
}

function fetchWorker(request: Request, env: ReturnType<typeof fakeEnv>): Promise<Response> {
  return (worker.fetch as unknown as (request: Request, env: ReturnType<typeof fakeEnv>) => Promise<Response>)(request, env)
}

async function emptyState(): Promise<FakeState> {
  return {
    users: [{ id: 1, email: 'admin@example.com', name: 'Admin', status: 'active' }],
    roles: [{ id: 1, role_key: 'admin', name: '管理员' }],
    userRoles: [{ user_id: 1, role_id: 1 }],
    sessions: [],
    enrollmentTokens: [],
    machines: [],
    machineTokens: [],
    jobs: [],
    batches: [],
    styles: [],
    assets: [],
    generationRequests: [],
    events: [],
    audits: [],
  }
}

async function addSession(state: FakeState, userId: number, token: string): Promise<string> {
  state.sessions.push({
    user_id: userId,
    session_hash: await sha256Hex(token),
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    revoked_at: null,
  })
  return `cs_session=${token}`
}

async function seedEnrollmentToken(state: FakeState, overrides: Partial<EnrollmentTokenRow> = {}): Promise<string> {
  const plainToken = overrides.token_hash ? 'unused' : `csr_enroll_${state.enrollmentTokens.length + 1}`
  state.enrollmentTokens.push({
    id: state.enrollmentTokens.length + 1,
    token_hash: overrides.token_hash ?? await sha256Hex(plainToken),
    label: 'test-token',
    owner_user_id: null,
    allowed_capabilities_json: JSON.stringify(['regenerate_ai_image']),
    require_approval: 1,
    status: 'issued',
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    used_by_machine_id: null,
    created_by: 1,
    created_at: new Date().toISOString(),
    used_at: null,
    revoked_at: null,
    ...overrides,
  })
  return plainToken
}

async function enrollMachine(state: FakeState, token: string, capabilities = ['regenerate_ai_image']): Promise<string> {
  const nextMachineNumber = state.machines.length + 1
  const response = await fetchWorker(
    new Request('https://example.test/api/machines/enroll', {
      method: 'POST',
      body: JSON.stringify({
        enrollment_token: token,
        machine_id: `machine-${nextMachineNumber}`,
        machine_name: 'Workbench Mac',
        fingerprint: `fingerprint-${nextMachineNumber}`,
        app_version: '1.0.0',
        capabilities,
      }),
    }),
    fakeEnv(state),
  )
  const body = await response.json() as { machine_token: string }
  return body.machine_token
}

function bearer(token: string): { authorization: string } {
  return { authorization: `Bearer ${token}` }
}

describe('machine routes', () => {
  it('returns a stable error code for invalid machine credentials', async () => {
    const response = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer('invalid-machine-token'),
        body: JSON.stringify({ health: 'online_idle', capabilities: [] }),
      }),
      fakeEnv(await emptyState()),
    )
    const body = await response.json() as { error: string; code?: string }

    expect(response.status).toBe(401)
    expect(body.error).toBe('Invalid machine token')
    expect(body.code).toBe('machine_token_invalid')
  })

  it('admin can create an enrollment token and receives the plain token once', async () => {
    const state = await emptyState()
    const cookie = await addSession(state, 1, 'admin-token')
    const response = await fetchWorker(
      new Request('https://example.test/api/admin/machine-enrollment-tokens', {
        method: 'POST',
        headers: { cookie },
        body: JSON.stringify({ label: 'Mac Studio', allowed_capabilities: ['regenerate_ai_image'], expires_in_seconds: 3600 }),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { token: string; enrollment_token: { token_hash?: string } }

    expect(response.status).toBe(201)
    expect(body.token).toMatch(/^csr_enroll_/)
    expect(body.enrollment_token.token_hash).toBeUndefined()
    expect(state.enrollmentTokens).toHaveLength(1)
    expect(state.enrollmentTokens[0].token_hash).not.toBe(body.token)
  })

  it('reusing an enrollment token fails', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    await enrollMachine(state, token)

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/enroll', {
        method: 'POST',
        body: JSON.stringify({
          enrollment_token: token,
          machine_id: 'machine-2',
          machine_name: 'Second Mac',
          fingerprint: 'fingerprint-2',
          app_version: '1.0.0',
          capabilities: ['regenerate_ai_image'],
        }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(400)
  })

  it('rejects duplicate machine ids without consuming the enrollment token', async () => {
    const state = await emptyState()
    const firstToken = await seedEnrollmentToken(state)
    await enrollMachine(state, firstToken)
    const secondToken = await seedEnrollmentToken(state)
    const secondTokenHash = state.enrollmentTokens.at(-1)?.token_hash

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/enroll', {
        method: 'POST',
        body: JSON.stringify({
          enrollment_token: secondToken,
          machine_id: 'machine-1',
          machine_name: 'Duplicate Mac',
          fingerprint: 'fingerprint-duplicate',
          app_version: '1.0.0',
          capabilities: ['regenerate_ai_image'],
        }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(409)
    const tokenRow = state.enrollmentTokens.find((row) => row.token_hash === secondTokenHash)
    expect(tokenRow).toMatchObject({ status: 'issued', used_by_machine_id: null, used_at: null })
    expect(state.machines).toHaveLength(1)
  })

  it('rejects duplicate device fingerprints without consuming the enrollment token', async () => {
    const state = await emptyState()
    const firstToken = await seedEnrollmentToken(state)
    await enrollMachine(state, firstToken)
    const secondToken = await seedEnrollmentToken(state)
    const secondTokenHash = state.enrollmentTokens.at(-1)?.token_hash
    const duplicateFingerprint = state.machines[0].fingerprint_hash

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/enroll', {
        method: 'POST',
        body: JSON.stringify({
          enrollment_token: secondToken,
          machine_id: 'machine-second-id',
          machine_name: 'Same Physical Mac',
          fingerprint: 'fingerprint-1',
          app_version: '1.0.0',
          capabilities: ['regenerate_ai_image'],
        }),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { error: string; machine_id: string }

    expect(response.status).toBe(409)
    expect(body.machine_id).toBe('machine-1')
    expect(state.enrollmentTokens.find((row) => row.token_hash === secondTokenHash)).toMatchObject({ status: 'issued', used_by_machine_id: null, used_at: null })
    expect(state.machines).toHaveLength(1)
    expect(state.machines[0].fingerprint_hash).toBe(duplicateFingerprint)
  })

  it('expired enrollment token fails', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, { expires_at: new Date(Date.now() - 60_000).toISOString() })
    const response = await fetchWorker(
      new Request('https://example.test/api/machines/enroll', {
        method: 'POST',
        body: JSON.stringify({
          enrollment_token: token,
          machine_id: 'machine-1',
          machine_name: 'Expired Mac',
          fingerprint: 'fingerprint-1',
          app_version: '1.0.0',
          capabilities: ['regenerate_ai_image'],
        }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(400)
  })

  it('enrollment with capability outside allowed_capabilities_json fails', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const response = await fetchWorker(
      new Request('https://example.test/api/machines/enroll', {
        method: 'POST',
        body: JSON.stringify({
          enrollment_token: token,
          machine_id: 'machine-1',
          machine_name: 'Wrong Mac',
          fingerprint: 'fingerprint-1',
          app_version: '1.0.0',
          capabilities: ['submit_tmall_material_test'],
        }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(400)
  })

  it('pending approval machine cannot claim', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.jobs.push(jobRow({ job_uid: 'job-1' }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(403)
    expect(state.jobs[0].status).toBe('queued')
  })

  it('active machine can heartbeat and claim a queued job with matching capability', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.jobs.push(jobRow({ job_uid: 'job-1', payload_json: JSON.stringify({ style_code: 'S1' }) }))

    const heartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', app_version: '1.0.1', capabilities: ['regenerate_ai_image'] }),
      }),
      fakeEnv(state),
    )
    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await claim.json() as { job: { job_uid: string; lease_id: string; payload: { style_code: string } } }

    expect(heartbeat.status).toBe(200)
    expect(claim.status).toBe(200)
    expect(body.job.job_uid).toBe('job-1')
    expect(body.job.lease_id).toMatch(/^lease_/)
    expect(body.job.payload.style_code).toBe('S1')
    expect(state.jobs[0].status).toBe('leased')
    expect(state.jobs[0].attempt_count).toBe(1)
    expect(state.jobs[0].assigned_machine_id).toBe('machine-1')
    expect(state.machines[0].capabilities_json).toBe(JSON.stringify(['regenerate_ai_image']))
    expect(state.machines[0].health).toBe('online_busy')
    expect(state.machines[0].current_job_id).toBe('job-1')
  })

  it('busy machines do not claim another queued job', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-running'
    state.jobs.push(jobRow({ job_uid: 'job-next' }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: null }

    expect(response.status).toBe(200)
    expect(body.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
    expect(state.machines[0].current_job_id).toBe('job-running')
  })

  it.each([
    { label: 'expired leased', status: 'leased' },
    { label: 'expired running', status: 'running' },
    { label: 'expired uploading', status: 'uploading_results' },
    { label: 'retryable failed', status: 'retryable_failed' },
  ])('recovers and claims $label jobs when attempts remain', async ({ status }) => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: `job-${status}`,
      status,
      assigned_machine_id: 'machine-old',
      lease_id: 'lease-old',
      lease_expires_at: new Date(Date.now() - 60_000).toISOString(),
      attempt_count: 1,
      max_attempts: 3,
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: { job_uid: string; attempt_count: number } }

    expect(response.status).toBe(200)
    expect(body.job.job_uid).toBe(`job-${status}`)
    expect(body.job.attempt_count).toBe(2)
    expect(state.jobs[0].status).toBe('leased')
    expect(state.jobs[0].assigned_machine_id).toBe('machine-1')
  })

  it('releases stale busy machine state when an expired lease is recovered', async () => {
    const state = await emptyState()
    const oldToken = await seedEnrollmentToken(state)
    await enrollMachine(state, oldToken)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-expired-stuck'
    const newToken = await seedEnrollmentToken(state)
    const newMachineToken = await enrollMachine(state, newToken)
    state.machines[1].auth_status = 'active'
    state.machines[1].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-expired-stuck',
      status: 'running',
      assigned_machine_id: 'machine-1',
      lease_id: 'lease-old',
      lease_expires_at: new Date(Date.now() - 60_000).toISOString(),
      attempt_count: 1,
      max_attempts: 3,
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(newMachineToken),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(200)
    expect(state.machines[0].health).toBe('online_idle')
    expect(state.machines[0].current_job_id).toBeNull()
    expect(state.jobs[0].status).toBe('leased')
    expect(state.jobs[0].assigned_machine_id).toBe('machine-2')
  })

  it('terminalizes an exhausted expired lease and releases its machine exactly once', async () => {
    const state = await emptyState()
    const oldToken = await seedEnrollmentToken(state)
    await enrollMachine(state, oldToken)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-expired-final'
    const newToken = await seedEnrollmentToken(state)
    const newMachineToken = await enrollMachine(state, newToken)
    state.machines[1].auth_status = 'active'
    state.machines[1].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-expired-final',
      status: 'running',
      assigned_machine_id: 'machine-1',
      lease_id: 'lease-final',
      lease_expires_at: new Date(Date.now() - 60_000).toISOString(),
      attempt_count: 1,
      max_attempts: 1,
    }))
    const claim = () => fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(newMachineToken),
      }),
      fakeEnv(state),
    )

    await claim()
    await claim()

    expect(state.jobs[0]).toMatchObject({
      status: 'terminal_failed',
      assigned_machine_id: null,
      lease_id: null,
      lease_expires_at: null,
    })
    expect(JSON.parse(state.jobs[0].result_json)).toMatchObject({ reason: 'lease_expired_attempts_exhausted' })
    expect(state.machines[0]).toMatchObject({ health: 'online_idle', current_job_id: null })
    expect(state.events.filter((event) => event.job_uid === 'job-expired-final' && event.event_type === 'lease_expired_terminal')).toHaveLength(1)
  })

  it('expires cancel-requested leases as cancelled instead of reclaiming them', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-cancel-expired',
      status: 'cancel_requested',
      cancel_requested: 1,
      assigned_machine_id: 'machine-old',
      lease_id: 'lease-old',
      lease_expires_at: new Date(Date.now() - 60_000).toISOString(),
      attempt_count: 1,
      max_attempts: 3,
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: null }

    expect(response.status).toBe(200)
    expect(body.job).toBeNull()
    expect(state.jobs[0].status).toBe('cancelled')
    expect(state.jobs[0].assigned_machine_id).toBeNull()
    expect(state.jobs[0].lease_id).toBeNull()
    expect(state.jobs[0].lease_expires_at).toBeNull()
  })

  it('does not claim queued jobs with cancel requested even if state is malformed', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-cancel-queued',
      status: 'queued',
      cancel_requested: 1,
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: null }

    expect(response.status).toBe(200)
    expect(body.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
    expect(state.jobs[0].lease_id).toBeNull()
    expect(state.jobs[0].assigned_machine_id).toBeNull()
  })

  it.each([
    { label: 'expired leased', status: 'leased', lease_expires_at: new Date(Date.now() - 60_000).toISOString(), reason: 'lease_expired_attempts_exhausted' },
    { label: 'retryable failed', status: 'retryable_failed', lease_expires_at: null, reason: 'attempts_exhausted' },
  ])('terminalizes $label jobs after attempts are exhausted', async ({ status, lease_expires_at, reason }) => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: `job-exhausted-${status}`,
      status,
      assigned_machine_id: 'machine-old',
      lease_id: 'lease-old',
      lease_expires_at,
      attempt_count: 3,
      max_attempts: 3,
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: null }

    expect(response.status).toBe(200)
    expect(body.job).toBeNull()
    expect(state.jobs[0].status).toBe('terminal_failed')
    expect(state.jobs[0].assigned_machine_id).toBeNull()
    expect(JSON.parse(state.jobs[0].result_json)).toMatchObject({ reason })
  })

  it('does not recover terminal submit failures during claim', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-terminal-submit',
      job_type: 'submit_tmall_material_test',
      status: 'terminal_failed',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      attempt_count: 1,
      max_attempts: 3,
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: null }

    expect(response.status).toBe(200)
    expect(body.job).toBeNull()
    expect(state.jobs[0].status).toBe('terminal_failed')
  })

  it('rejects heartbeat capability expansion and blocks submit-only claims', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-submit',
      job_type: 'submit_tmall_material_test',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    }))

    const heartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', capabilities: ['regenerate_ai_image', 'submit_tmall_material_test'] }),
      }),
      fakeEnv(state),
    )
    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const claimBody = await claim.json() as { job: null }

    expect(heartbeat.status).toBe(400)
    expect(state.machines[0].capabilities_json).toBe(JSON.stringify(['regenerate_ai_image']))
    expect(claim.status).toBe(200)
    expect(claimBody.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
  })

  it('persists heartbeat capability narrowing and stops claiming dropped capabilities', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['regenerate_ai_image', 'submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image', 'submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-submit',
      job_type: 'submit_tmall_material_test',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    }))

    const heartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', capabilities: ['regenerate_ai_image'] }),
      }),
      fakeEnv(state),
    )
    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const claimBody = await claim.json() as { job: null }

    expect(heartbeat.status).toBe(200)
    expect(state.machines[0].capabilities_json).toBe(JSON.stringify(['regenerate_ai_image']))
    expect(claim.status).toBe(200)
    expect(claimBody.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
  })

  it('restores originally authorized capabilities after a narrowed heartbeat', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['regenerate_ai_image', 'submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image', 'submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({
      job_uid: 'job-submit',
      job_type: 'submit_tmall_material_test',
      payload_json: JSON.stringify({ submit_plan: { checkpoint_version: 1 } }),
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    }))

    const narrowHeartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', capabilities: ['regenerate_ai_image'] }),
      }),
      fakeEnv(state),
    )
    const blockedClaim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ submit_checkpoint_version: 1 }),
      }),
      fakeEnv(state),
    )
    const blockedClaimBody = await blockedClaim.json() as { job: null }

    expect(narrowHeartbeat.status).toBe(200)
    expect(blockedClaim.status).toBe(200)
    expect(blockedClaimBody.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')

    const restoredHeartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', capabilities: ['submit_tmall_material_test'] }),
      }),
      fakeEnv(state),
    )
    const restoredClaim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ submit_checkpoint_version: 1 }),
      }),
      fakeEnv(state),
    )
    const restoredClaimBody = await restoredClaim.json() as { job: { job_uid: string } }

    expect(restoredHeartbeat.status).toBe(200)
    expect(state.machines[0].capabilities_json).toBe(JSON.stringify(['submit_tmall_material_test']))
    expect(restoredClaim.status).toBe(200)
    expect(restoredClaimBody.job.job_uid).toBe('job-submit')
    expect(state.jobs[0].status).toBe('leased')
  })

  it('rejects never-authorized heartbeat capabilities without expanding current capabilities', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['regenerate_ai_image', 'submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image', 'submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'

    const narrowHeartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', capabilities: ['regenerate_ai_image'] }),
      }),
      fakeEnv(state),
    )
    const invalidHeartbeat = await fetchWorker(
      new Request('https://example.test/api/machines/heartbeat', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ health: 'online_idle', capabilities: ['regenerate_ai_image', 'export_platform_product'] }),
      }),
      fakeEnv(state),
    )

    expect(narrowHeartbeat.status).toBe(200)
    expect(invalidHeartbeat.status).toBe(400)
    expect(state.machines[0].capabilities_json).toBe(JSON.stringify(['regenerate_ai_image']))
  })

  it('does not lease a selected job when required capabilities changed before update', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['regenerate_ai_image', 'submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({ job_uid: 'job-race' }))
    state.claimRaceRequiredCapabilitiesJson = JSON.stringify(['submit_tmall_material_test'])

    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const claimBody = await claim.json() as { job: null }

    expect(claim.status).toBe(200)
    expect(claimBody.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
    expect(state.jobs[0].assigned_machine_id).toBeNull()
    expect(state.jobs[0].required_capabilities_json).toBe(JSON.stringify(['submit_tmall_material_test']))
  })

  it.each([
    { label: 'disabled', authStatus: 'disabled', health: undefined },
    { label: 'revoked', authStatus: 'revoked', health: undefined },
    { label: 'unhealthy', authStatus: undefined, health: 'needs_login' },
  ])('does not lease a selected job when the machine becomes $label before update', async ({ authStatus, health }) => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({ job_uid: 'job-machine-race' }))
    state.claimRaceMachineAuthStatus = authStatus
    state.claimRaceMachineHealth = health

    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const claimBody = await claim.json() as { job: null }

    expect(claim.status).toBe(200)
    expect(claimBody.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
    expect(state.jobs[0].assigned_machine_id).toBeNull()
  })

  it('does not lease a selected job when current machine capabilities narrow before update', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['regenerate_ai_image', 'submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image', 'submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.jobs.push(jobRow({ job_uid: 'job-capability-race' }))
    state.claimRaceMachineCapabilitiesJson = JSON.stringify(['submit_tmall_material_test'])

    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const claimBody = await claim.json() as { job: null }

    expect(claim.status).toBe(200)
    expect(claimBody.job).toBeNull()
    expect(state.jobs[0].status).toBe('queued')
    expect(state.jobs[0].assigned_machine_id).toBeNull()
    expect(state.machines[0].capabilities_json).toBe(JSON.stringify(['submit_tmall_material_test']))
  })

  it('claim returns next_poll_after_seconds when no jobs are available', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: null; next_poll_after_seconds: number }

    expect(response.status).toBe(200)
    expect(body.job).toBeNull()
    expect(body.next_poll_after_seconds).toBe(10)
  })

  it('rejects stale lease writes', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-1'
    state.jobs.push(jobRow({ job_uid: 'job-1', status: 'leased', lease_id: 'lease-current' }))

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-1/progress', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-old', result: { pct: 50 } }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(403)
    expect(state.jobs[0].status).toBe('leased')
  })

  it('rejects expired lease renewals before extending the lease', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-expired'
    const expiredAt = new Date(Date.now() - 60_000).toISOString()
    state.jobs.push(jobRow({
      job_uid: 'job-expired',
      status: 'leased',
      lease_id: 'lease-expired',
      lease_expires_at: expiredAt,
      assigned_machine_id: 'machine-1',
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-expired/renew', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-expired' }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(403)
    expect(state.jobs[0].lease_expires_at).toBe(expiredAt)
  })

  it('rejects expired lease completion writes', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-expired'
    state.jobs.push(jobRow({
      job_uid: 'job-expired',
      status: 'leased',
      lease_id: 'lease-expired',
      lease_expires_at: new Date(Date.now() - 60_000).toISOString(),
      assigned_machine_id: 'machine-1',
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-expired/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-expired', result: { ok: true } }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(403)
    expect(state.jobs[0].status).toBe('leased')
    expect(state.jobs[0].result_json).toBe('{}')
  })

  it('lets user sessions request cancellation and leased machines observe it on renew', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-1'
    state.jobs.push(jobRow({ job_uid: 'job-1', status: 'running', assigned_machine_id: 'machine-1', lease_id: 'lease-current' }))
    const cookie = await addSession(state, 1, 'admin-cancel-token')

    const cancel = await fetchWorker(
      new Request('https://example.test/api/jobs/job-1/cancel', {
        method: 'POST',
        headers: { cookie },
      }),
      fakeEnv(state),
    )
    const renew = await fetchWorker(
      new Request('https://example.test/api/jobs/job-1/renew', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-current' }),
      }),
      fakeEnv(state),
    )
    const body = await renew.json() as { cancel_requested: boolean }

    expect(cancel.status).toBe(200)
    expect(state.jobs[0].status).toBe('cancel_requested')
    expect(state.jobs[0].cancel_requested).toBe(1)
    expect(body.cancel_requested).toBe(true)
  })

  it('rejects success completion after cancellation has been requested', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-cancelled'
    state.jobs.push(jobRow({
      job_uid: 'job-cancelled',
      status: 'cancel_requested',
      cancel_requested: 1,
      assigned_machine_id: 'machine-1',
      lease_id: 'lease-current',
      lease_expires_at: new Date(Date.now() + 60_000).toISOString(),
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-cancelled/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-current', result: { ok: true } }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(409)
    expect(await response.json()).toEqual({ error: 'job cancellation has been requested' })
    expect(state.jobs[0].status).toBe('cancel_requested')
    expect(state.jobs[0].result_json).toBe('{}')
  })

  it('requires submit permission to cancel submit jobs', async () => {
    const state = await emptyState()
    state.users.push({ id: 2, email: 'reviewer@example.com', name: 'Reviewer', status: 'active' })
    state.roles.push({ id: 2, role_key: 'reviewer', name: '审图人员' })
    state.userRoles.push({ user_id: 2, role_id: 2 })
    state.jobs.push(jobRow({
      job_uid: 'job-submit-cancel',
      job_type: 'submit_tmall_material_test',
      status: 'queued',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    }))
    const cookie = await addSession(state, 2, 'reviewer-cancel-token')

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-submit-cancel/cancel', {
        method: 'POST',
        headers: { cookie },
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(403)
    expect(state.jobs[0].status).toBe('queued')
    expect(state.jobs[0].cancel_requested).toBe(0)
    expect(state.events).toHaveLength(0)
  })

  it('returns conflict when a cancellable job changes status during cancellation', async () => {
    const state = await emptyState()
    state.jobs.push(jobRow({
      job_uid: 'job-race-cancel',
      status: 'running',
      assigned_machine_id: 'machine-1',
      lease_id: 'lease-current',
    }))
    state.cancelRaceStatus = 'succeeded'
    const cookie = await addSession(state, 1, 'admin-race-cancel-token')

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-race-cancel/cancel', {
        method: 'POST',
        headers: { cookie },
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(409)
    expect(await response.json()).toEqual({ error: 'job status changed while cancelling' })
    expect(state.jobs[0].status).toBe('succeeded')
    expect(state.jobs[0].cancel_requested).toBe(0)
    expect(state.events).toHaveLength(0)
  })

  it('persists blocked_needs_login failures and keeps machine health needs_login', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-login'
    state.jobs.push(jobRow({
      job_uid: 'job-login',
      status: 'leased',
      lease_id: 'lease-login',
      assigned_machine_id: 'machine-1',
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-login/fail', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({
          lease_id: 'lease-login',
          status: 'blocked_needs_login',
          terminal: false,
          message: 'Chrome CDP unavailable',
          result: { status: 'blocked_needs_login' },
        }),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { status: string }

    expect(response.status).toBe(200)
    expect(body.status).toBe('blocked_needs_login')
    expect(state.jobs[0].status).toBe('blocked_needs_login')
    expect(JSON.parse(state.jobs[0].result_json)).toEqual({ status: 'blocked_needs_login' })
    expect(state.machines[0].current_job_id).toBeNull()
    expect(state.machines[0].health).toBe('needs_login')
  })

  it('redacts secret-like job result fields before persisting job state and events', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-secret'
    state.jobs.push(jobRow({
      job_uid: 'job-secret',
      status: 'leased',
      lease_id: 'lease-secret',
      assigned_machine_id: 'machine-1',
      lease_expires_at: new Date(Date.now() + 60_000).toISOString(),
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/jobs/job-secret/fail', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({
          lease_id: 'lease-secret',
          terminal: true,
          message: 'failed with Bearer seller-secret from /Users/xingyicheng/raw/source.jpg',
          result: {
            ok: false,
            Authorization: 'Bearer seller-secret',
            nested: {
              api_key: 'sk-secret',
              cookie: 'seller-cookie',
              local_path: '/Users/xingyicheng/raw/source.jpg',
              machine_token: 'machine-token-secret',
            },
            values: ['keep-me', { password: 'plain-password' }],
          },
        }),
      }),
      fakeEnv(state),
    )

    expect(response.status).toBe(200)
    expect(JSON.parse(state.jobs[0].result_json)).toEqual({
      ok: false,
      Authorization: '[redacted]',
      nested: {
        api_key: '[redacted]',
        cookie: '[redacted]',
        local_path: '[redacted]',
        machine_token: '[redacted]',
      },
      values: ['keep-me', { password: '[redacted]' }],
    })
    expect(JSON.stringify(state.events)).not.toMatch(/seller-secret|sk-secret|seller-cookie|machine-token-secret|plain-password|xingyicheng/)
    expect(state.events).toEqual(expect.arrayContaining([
      expect.objectContaining({ message: '[redacted]' }),
    ]))
  })

  it('persists submitted batch, style, and approved AI asset state when a submit job completes', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-submit'
    state.batches.push({ id: 1, batch_uid: 'batch-1', status: 'ready_to_submit', updated_at: '2026-01-01T00:00:00.000Z' })
    state.styles.push({ id: 10, batch_uid: 'batch-1', style_code: 'style-1', status: 'approved', submit_summary_json: '{}' })
    state.assets.push(
      { id: 1, asset_uid: 'source-1', batch_uid: 'batch-1', style_id: 10, kind: 'source', status: 'uploaded', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 2, asset_uid: 'ai-approved-1', batch_uid: 'batch-1', style_id: 10, kind: 'ai', status: 'approved', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 3, asset_uid: 'ai-rejected-1', batch_uid: 'batch-1', style_id: 10, kind: 'ai', status: 'rejected', updated_at: '2026-01-01T00:00:00.000Z' },
    )
    state.jobs.push(jobRow({
      job_uid: 'job-submit',
      batch_uid: 'batch-1',
      job_type: 'submit_tmall_material_test',
      status: 'leased',
      lease_id: 'lease-submit',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      payload_json: JSON.stringify({
        submit_plan: {
          batch_uid: 'batch-1',
          assets: [
            { asset_uid: 'source-1', style_id: 10, kind: 'source' },
            { asset_uid: 'ai-approved-1', style_id: 10, kind: 'ai' },
          ],
        },
      }),
    }))

    const response = await submitCompletionOnD1(state,
      new Request('https://example.test/api/jobs/job-submit/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-submit', result: { dry_run: true } }),
      }),
    )

    expect(response.status).toBe(200)
    expect(state.jobs[0].status).toBe('succeeded')
    expect(state.batches[0].status).toBe('submitted')
    expect(state.assets.map((asset) => [asset.asset_uid, asset.status])).toEqual([
      ['source-1', 'uploaded'],
      ['ai-approved-1', 'submitted'],
      ['ai-rejected-1', 'rejected'],
    ])
    expect(state.styles[0].status).toBe('submitted')
    expect(JSON.parse(state.styles[0].submit_summary_json)).toMatchObject({
      job_uid: 'job-submit',
      submitted_asset_uids: ['ai-approved-1'],
    })
  })

  // Includes a fresh Miniflare database, rollback injection and two competing completions.
  it.each([98, 99, 201])('atomically finalizes %i approved assets and replays a lost completion receipt', { timeout: 15_000 }, async count => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, { allowed_capabilities_json: '["submit_tmall_material_test"]' })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    Object.assign(state.machines[0], { auth_status: 'active', health: 'online_busy', current_job_id: 'job-large' })
    const now = new Date().toISOString()
    // Exercise a pre-fix partial completion for the 99-image case.
    state.batches.push({ id: 1, batch_uid: 'batch-large', status: count === 99 ? 'submitted' : 'ready_to_submit', updated_at: now })
    const styleCount = count === 201 ? count : 2
    for (let id = 1; id <= styleCount; id += 1) {
      state.styles.push({ id, batch_uid: 'batch-large', style_code: `style-${id}`, status: 'approved', submit_summary_json: '{}' })
    }
    for (let index = 1; index <= count; index += 1) {
      state.assets.push({
        id: index, asset_uid: `ai-${index}`, batch_uid: 'batch-large', style_id: (index - 1) % styleCount + 1,
        kind: 'ai', status: count === 99 && index === 1 ? 'submitted' : 'approved', updated_at: now,
      })
    }
    state.jobs.push(jobRow({
      job_uid: 'job-large', batch_uid: 'batch-large', job_type: 'submit_tmall_material_test',
      lease_id: 'lease-large', assigned_machine_id: 'machine-1',
      status: count === 99 ? 'uploading_results' : 'running',
      payload_json: JSON.stringify({ submit_plan: { batch_uid: 'batch-large', assets: state.assets } }),
    }))
    const complete = (env: ReturnType<typeof fakeEnv>, leaseId = 'lease-large') =>
      fetchWorker(new Request('https://example.test/api/jobs/job-large/complete', {
        method: 'POST', headers: bearer(machineToken), body: JSON.stringify({ lease_id: leaseId, result: { submitted: count } }),
      }), env)
    await withSubmitDatabase(state, async db => {
      const env = { ...fakeEnv(state), DB: db.database }
      expect((await complete(env, 'wrong-lease')).status).toBe(403)
      if (count === 201) {
        await db.exec("CREATE TRIGGER deny_submit BEFORE UPDATE ON ai_image_styles BEGIN SELECT RAISE(ABORT, 'simulated style write failure'); END")
        await expect(complete(env)).rejects.toThrow('simulated style write failure')
        expect(await db.prepare('SELECT status FROM dispatch_jobs').first('status')).toBe('running')
        expect(await db.prepare('SELECT status FROM ai_image_batches').first('status')).toBe('ready_to_submit')
        expect(await db.prepare("SELECT COUNT(*) AS total FROM ai_image_assets WHERE status = 'approved'").first('total')).toBe(count)
        expect(await db.prepare('SELECT COUNT(*) AS total FROM dispatch_job_events').first('total')).toBe(0)
        await db.exec('DROP TRIGGER deny_submit')
      }
      const replies = await Promise.all([complete(env), complete(env)])
      expect(replies.map(reply => reply.status)).toEqual([200, 200])
      expect(await db.prepare('SELECT status FROM dispatch_jobs').first('status')).toBe('succeeded')
      expect(await db.prepare('SELECT status FROM ai_image_batches').first('status')).toBe('submitted')
      expect(await db.prepare("SELECT COUNT(*) AS total FROM ai_image_assets WHERE status = 'submitted'").first('total')).toBe(count)
      expect(await db.prepare("SELECT COUNT(*) AS total FROM ai_image_styles WHERE status = 'submitted'").first('total')).toBe(styleCount)
      expect(await db.prepare('SELECT COUNT(*) AS total FROM dispatch_job_events').first('total')).toBe(1)
      expect(await db.prepare('SELECT current_job_id FROM task_machines').first('current_job_id')).toBeNull()
    })
  })

  it('does not mark batch or style submitted when a submit plan asset is no longer approved', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-submit-stale'
    state.batches.push({ id: 1, batch_uid: 'batch-1', status: 'ready_to_submit', updated_at: '2026-01-01T00:00:00.000Z' })
    state.styles.push({ id: 10, batch_uid: 'batch-1', style_code: 'style-1', status: 'approved', submit_summary_json: '{}' })
    state.assets.push(
      { id: 1, asset_uid: 'source-1', batch_uid: 'batch-1', style_id: 10, kind: 'source', status: 'uploaded', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 2, asset_uid: 'ai-approved-1', batch_uid: 'batch-1', style_id: 10, kind: 'ai', status: 'rejected', updated_at: '2026-01-01T00:00:00.000Z' },
    )
    state.jobs.push(jobRow({
      job_uid: 'job-submit-stale',
      batch_uid: 'batch-1',
      job_type: 'submit_tmall_material_test',
      status: 'leased',
      lease_id: 'lease-submit',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      payload_json: JSON.stringify({
        submit_plan: {
          batch_uid: 'batch-1',
          assets: [
            { asset_uid: 'source-1', style_id: 10, kind: 'source' },
            { asset_uid: 'ai-approved-1', style_id: 10, kind: 'ai' },
          ],
        },
      }),
    }))

    const response = await submitCompletionOnD1(state,
      new Request('https://example.test/api/jobs/job-submit-stale/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-submit', result: { dry_run: true } }),
      }),
    )

    expect(response.status).toBe(200)
    expect(state.jobs[0].status).toBe('succeeded')
    expect(state.batches[0].status).toBe('ready_to_submit')
    expect(state.assets.map((asset) => [asset.asset_uid, asset.status])).toEqual([
      ['source-1', 'uploaded'],
      ['ai-approved-1', 'rejected'],
    ])
    expect(state.styles[0].status).toBe('approved')
    expect(state.styles[0].submit_summary_json).toBe('{}')
  })

  it('does not mark the batch submitted when only part of the submit plan remains approved', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-submit-partial-stale'
    state.batches.push({ id: 1, batch_uid: 'batch-1', status: 'ready_to_submit', updated_at: '2026-01-01T00:00:00.000Z' })
    state.styles.push(
      { id: 10, batch_uid: 'batch-1', style_code: 'style-1', status: 'approved', submit_summary_json: '{}' },
      { id: 11, batch_uid: 'batch-1', style_code: 'style-2', status: 'approved', submit_summary_json: '{}' },
    )
    state.assets.push(
      { id: 1, asset_uid: 'source-1', batch_uid: 'batch-1', style_id: 10, kind: 'source', status: 'uploaded', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 2, asset_uid: 'ai-approved-1', batch_uid: 'batch-1', style_id: 10, kind: 'ai', status: 'approved', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 3, asset_uid: 'source-2', batch_uid: 'batch-1', style_id: 11, kind: 'source', status: 'uploaded', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 4, asset_uid: 'ai-stale-2', batch_uid: 'batch-1', style_id: 11, kind: 'ai', status: 'rejected', updated_at: '2026-01-01T00:00:00.000Z' },
    )
    state.jobs.push(jobRow({
      job_uid: 'job-submit-partial-stale',
      batch_uid: 'batch-1',
      job_type: 'submit_tmall_material_test',
      status: 'leased',
      lease_id: 'lease-submit',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      payload_json: JSON.stringify({
        submit_plan: {
          batch_uid: 'batch-1',
          assets: [
            { asset_uid: 'source-1', style_id: 10, kind: 'source' },
            { asset_uid: 'ai-approved-1', style_id: 10, kind: 'ai' },
            { asset_uid: 'source-2', style_id: 11, kind: 'source' },
            { asset_uid: 'ai-stale-2', style_id: 11, kind: 'ai' },
          ],
        },
      }),
    }))

    const response = await submitCompletionOnD1(state,
      new Request('https://example.test/api/jobs/job-submit-partial-stale/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-submit', result: { dry_run: true } }),
      }),
    )

    expect(response.status).toBe(200)
    expect(state.jobs[0].status).toBe('succeeded')
    expect(state.batches[0].status).toBe('ready_to_submit')
    expect(state.assets.map((asset) => [asset.asset_uid, asset.status])).toEqual([
      ['source-1', 'uploaded'],
      ['ai-approved-1', 'approved'],
      ['source-2', 'uploaded'],
      ['ai-stale-2', 'rejected'],
    ])
    expect(state.styles.map((style) => [style.style_code, style.status, style.submit_summary_json])).toEqual([
      ['style-1', 'approved', '{}'],
      ['style-2', 'approved', '{}'],
    ])
  })

  it('does not mark the batch submitted when current approvals include AI assets missing from the submit plan', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-submit-extra-approved'
    state.batches.push({ id: 1, batch_uid: 'batch-1', status: 'ready_to_submit', updated_at: '2026-01-01T00:00:00.000Z' })
    state.styles.push(
      { id: 10, batch_uid: 'batch-1', style_code: 'style-1', status: 'approved', submit_summary_json: '{}' },
      { id: 11, batch_uid: 'batch-1', style_code: 'style-2', status: 'approved', submit_summary_json: '{}' },
    )
    state.assets.push(
      { id: 1, asset_uid: 'source-1', batch_uid: 'batch-1', style_id: 10, kind: 'source', status: 'uploaded', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 2, asset_uid: 'ai-approved-1', batch_uid: 'batch-1', style_id: 10, kind: 'ai', status: 'approved', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 3, asset_uid: 'source-2', batch_uid: 'batch-1', style_id: 11, kind: 'source', status: 'uploaded', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 4, asset_uid: 'ai-extra-2', batch_uid: 'batch-1', style_id: 11, kind: 'ai', status: 'approved', updated_at: '2026-01-01T00:00:00.000Z' },
    )
    state.jobs.push(jobRow({
      job_uid: 'job-submit-extra-approved',
      batch_uid: 'batch-1',
      job_type: 'submit_tmall_material_test',
      status: 'leased',
      lease_id: 'lease-submit',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      payload_json: JSON.stringify({
        submit_plan: {
          batch_uid: 'batch-1',
          assets: [
            { asset_uid: 'source-1', style_id: 10, kind: 'source' },
            { asset_uid: 'ai-approved-1', style_id: 10, kind: 'ai' },
          ],
        },
      }),
    }))

    const response = await submitCompletionOnD1(state,
      new Request('https://example.test/api/jobs/job-submit-extra-approved/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-submit', result: { dry_run: true } }),
      }),
    )

    expect(response.status).toBe(200)
    expect(state.jobs[0].status).toBe('succeeded')
    expect(state.batches[0].status).toBe('ready_to_submit')
    expect(state.assets.map((asset) => [asset.asset_uid, asset.status])).toEqual([
      ['source-1', 'uploaded'],
      ['ai-approved-1', 'approved'],
      ['source-2', 'uploaded'],
      ['ai-extra-2', 'approved'],
    ])
    expect(state.styles.map((style) => [style.style_code, style.status, style.submit_summary_json])).toEqual([
      ['style-1', 'approved', '{}'],
      ['style-2', 'approved', '{}'],
    ])
  })

  it('does not treat duplicate planned AI asset IDs as a full approved set match', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
    })
    const machineToken = await enrollMachine(state, token, ['submit_tmall_material_test'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-submit-duplicate-plan'
    state.batches.push({ id: 1, batch_uid: 'batch-1', status: 'ready_to_submit', updated_at: '2026-01-01T00:00:00.000Z' })
    state.styles.push(
      { id: 10, batch_uid: 'batch-1', style_code: 'style-1', status: 'approved', submit_summary_json: '{}' },
      { id: 11, batch_uid: 'batch-1', style_code: 'style-2', status: 'approved', submit_summary_json: '{}' },
    )
    state.assets.push(
      { id: 1, asset_uid: 'ai-approved-1', batch_uid: 'batch-1', style_id: 10, kind: 'ai', status: 'approved', updated_at: '2026-01-01T00:00:00.000Z' },
      { id: 2, asset_uid: 'ai-approved-2', batch_uid: 'batch-1', style_id: 11, kind: 'ai', status: 'approved', updated_at: '2026-01-01T00:00:00.000Z' },
    )
    state.jobs.push(jobRow({
      job_uid: 'job-submit-duplicate-plan',
      batch_uid: 'batch-1',
      job_type: 'submit_tmall_material_test',
      status: 'leased',
      lease_id: 'lease-submit',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      payload_json: JSON.stringify({
        submit_plan: {
          batch_uid: 'batch-1',
          assets: [
            { asset_uid: 'ai-approved-1', style_id: 10, kind: 'ai' },
            { asset_uid: 'ai-approved-1', style_id: 10, kind: 'ai' },
          ],
        },
      }),
    }))

    const response = await submitCompletionOnD1(state,
      new Request('https://example.test/api/jobs/job-submit-duplicate-plan/complete', {
        method: 'POST',
        headers: bearer(machineToken),
        body: JSON.stringify({ lease_id: 'lease-submit', result: { dry_run: true } }),
      }),
    )

    expect(response.status).toBe(200)
    expect(state.jobs[0].status).toBe('succeeded')
    expect(state.batches[0].status).toBe('ready_to_submit')
    expect(state.assets.map((asset) => [asset.asset_uid, asset.status])).toEqual([
      ['ai-approved-1', 'approved'],
      ['ai-approved-2', 'approved'],
    ])
    expect(state.styles.map((style) => [style.style_code, style.status, style.submit_summary_json])).toEqual([
      ['style-1', 'approved', '{}'],
      ['style-2', 'approved', '{}'],
    ])
  })

  it('records the dispatch job lease holder and rejects same-lease writes from another machine', async () => {
    const state = await emptyState()
    const tokenOne = await seedEnrollmentToken(state, { id: 1 })
    const tokenTwo = await seedEnrollmentToken(state, { id: 2 })
    const machineTokenOne = await enrollMachine(state, tokenOne)
    const machineTokenTwo = await enrollMachine(state, tokenTwo)
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    state.machines[1].auth_status = 'active'
    state.machines[1].health = 'online_busy'
    state.jobs.push(jobRow({ job_uid: 'job-lease-holder' }))

    const claim = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineTokenOne),
      }),
      fakeEnv(state),
    )
    const claimBody = await claim.json() as { job: { lease_id: string } }

    expect(claim.status).toBe(200)
    expect(state.jobs[0].assigned_machine_id).toBe('machine-1')

    for (const action of ['renew', 'progress', 'complete', 'fail']) {
      state.jobs[0].status = 'leased'
      const response = await fetchWorker(
        new Request(`https://example.test/api/jobs/job-lease-holder/${action}`, {
          method: 'POST',
          headers: bearer(machineTokenTwo),
          body: JSON.stringify({ lease_id: claimBody.job.lease_id, result: { ok: true } }),
        }),
        fakeEnv(state),
      )
      expect(response.status).toBe(403)
      expect(state.jobs[0].assigned_machine_id).toBe('machine-1')
      expect(state.jobs[0].status).toBe('leased')
    }
  })

  it('updates generation request status when generate_ai_image jobs complete or fail', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['generate_ai_image']),
    })
    const machineToken = await enrollMachine(state, token, ['generate_ai_image'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.jobs.push(
      jobRow({
        job_uid: 'job-generate-complete',
        job_type: 'generate_ai_image',
        status: 'running',
        assigned_machine_id: 'machine-1',
        required_capabilities_json: JSON.stringify(['generate_ai_image']),
        lease_id: 'lease-complete',
      }),
      jobRow({
        id: 2,
        job_uid: 'job-generate-fail',
        job_type: 'generate_ai_image',
        status: 'running',
        assigned_machine_id: 'machine-1',
        required_capabilities_json: JSON.stringify(['generate_ai_image']),
        lease_id: 'lease-fail',
      }),
    )
    state.generationRequests.push(
      { request_uid: 'gen-request-complete', dispatch_job_uid: 'job-generate-complete', status: 'queued', updated_at: '2026-01-01T00:00:00.000Z' },
      { request_uid: 'gen-request-fail', dispatch_job_uid: 'job-generate-fail', status: 'queued', updated_at: '2026-01-01T00:00:00.000Z' },
    )

    const complete = await fetchWorker(new Request('https://example.test/api/jobs/job-generate-complete/complete', {
      method: 'POST',
      headers: bearer(machineToken),
      body: JSON.stringify({ lease_id: 'lease-complete', result: { generated_asset_uids: ['asset-ai-result-1'] } }),
    }), fakeEnv(state))
    state.machines[0].health = 'online_busy'
    const fail = await fetchWorker(new Request('https://example.test/api/jobs/job-generate-fail/fail', {
      method: 'POST',
      headers: bearer(machineToken),
      body: JSON.stringify({ lease_id: 'lease-fail', result: { error: 'provider timeout' } }),
    }), fakeEnv(state))

    expect(complete.status).toBe(200)
    expect(fail.status).toBe(200)
    expect(state.generationRequests.map((request) => [request.request_uid, request.status])).toEqual([
      ['gen-request-complete', 'completed'],
      ['gen-request-fail', 'failed'],
    ])
  })

  it('does not fail generation requests on generate_ai_image progress updates', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state, {
      allowed_capabilities_json: JSON.stringify(['generate_ai_image']),
    })
    const machineToken = await enrollMachine(state, token, ['generate_ai_image'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_busy'
    state.machines[0].current_job_id = 'job-generate-progress'
    state.jobs.push(jobRow({
      job_uid: 'job-generate-progress',
      job_type: 'generate_ai_image',
      status: 'leased',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['generate_ai_image']),
      lease_id: 'lease-progress',
    }))
    state.generationRequests.push({
      request_uid: 'gen-request-progress',
      dispatch_job_uid: 'job-generate-progress',
      status: 'queued',
      updated_at: '2026-01-01T00:00:00.000Z',
    })

    const response = await fetchWorker(new Request('https://example.test/api/jobs/job-generate-progress/progress', {
      method: 'POST',
      headers: bearer(machineToken),
      body: JSON.stringify({ lease_id: 'lease-progress', result: { pct: 50 } }),
    }), fakeEnv(state))

    expect(response.status).toBe(200)
    expect(state.jobs[0].status).toBe('running')
    expect(state.generationRequests[0].status).toBe('queued')
  })

  it('claims a matching job beyond earlier non-matching queued jobs', async () => {
    const state = await emptyState()
    const token = await seedEnrollmentToken(state)
    const machineToken = await enrollMachine(state, token, ['regenerate_ai_image'])
    state.machines[0].auth_status = 'active'
    state.machines[0].health = 'online_idle'
    const baseTime = Date.now()
    for (let index = 0; index < 25; index += 1) {
      state.jobs.push(jobRow({
        id: index + 1,
        job_uid: `job-submit-${index}`,
        job_type: 'submit_tmall_material_test',
        required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
        priority: index + 1,
        created_at: new Date(baseTime + index).toISOString(),
      }))
    }
    state.jobs.push(jobRow({
      id: 26,
      job_uid: 'job-regenerate-claimable',
      priority: 26,
      created_at: new Date(baseTime + 26).toISOString(),
    }))

    const response = await fetchWorker(
      new Request('https://example.test/api/machines/jobs/claim', {
        method: 'POST',
        headers: bearer(machineToken),
      }),
      fakeEnv(state),
    )
    const body = await response.json() as { job: { job_uid: string } }

    expect(response.status).toBe(200)
    expect(body.job.job_uid).toBe('job-regenerate-claimable')
    expect(state.jobs[25].status).toBe('leased')
    expect(state.jobs[25].assigned_machine_id).toBe('machine-1')
  })
})

function jobRow(overrides: Partial<DispatchJobRow>): DispatchJobRow {
  const row = {
    id: 1,
    job_uid: 'job-1',
    batch_uid: 'batch-1',
    job_type: 'regenerate_ai_image',
    status: 'queued',
    requested_by: null,
    assigned_machine_id: null,
    required_capabilities_json: JSON.stringify(['regenerate_ai_image']),
    priority: 10,
    attempt_count: 0,
    max_attempts: 3,
    idempotency_key: 'idem-1',
    lease_id: null,
    lease_expires_at: null,
    cancel_requested: 0,
    payload_json: '{}',
    result_json: '{}',
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    ...overrides,
  }
  if (row.lease_id && !row.lease_expires_at && ['leased', 'running', 'uploading_results', 'cancel_requested'].includes(row.status)) {
    row.lease_expires_at = '2999-01-01T00:00:00.000Z'
  }
  return row
}
