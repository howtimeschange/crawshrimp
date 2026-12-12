import { describe, expect, it } from 'vitest'
import worker from '../worker/index'
import { sha256Hex } from '../worker/security/tokens'

interface UserRow { id: number; email: string; name: string; status: string }
interface RoleRow { id: number; role_key: string; name: string }
interface UserRoleRow { user_id: number; role_id: number }
interface SessionRow { user_id: number; session_hash: string; expires_at: string; revoked_at: string | null }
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
interface BatchRow {
  id: number
  batch_uid: string
  local_instance_uid: string
  local_run_id: string
  title: string
  status: string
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
  prompt_template_version_id: number | null
  prompt_text: string
  parent_asset_uid: string | null
  generation_job_id: string | null
  meta_json: string
  created_at: string
  updated_at: string
}
interface ApprovalEventRow { id: number; batch_uid: string; style_id: number | null; asset_uid: string | null; event_type: string; actor: string; payload_json: string; created_at: string }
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
  result_asset_uids_json?: string
  error_message?: string
  created_by: number | null
  created_at: string
  updated_at: string
}
interface State {
  users: UserRow[]
  roles: RoleRow[]
  userRoles: UserRoleRow[]
  sessions: SessionRow[]
  machines: MachineRow[]
  batches: BatchRow[]
  styles: StyleRow[]
  assets: AssetRow[]
  approvalEvents: ApprovalEventRow[]
  dispatchJobs: DispatchJobRow[]
  generationRequests: GenerationRequestRow[]
  audits: Array<{ action: string; payload_json: string }>
}

class FakeD1Statement {
  private params: unknown[] = []
  constructor(private readonly state: State, private readonly sql: string) {}
  bind(...params: unknown[]): FakeD1Statement {
    this.params = params
    return this
  }
  async first<T>(): Promise<T | null> {
    const sql = normalizeSql(this.sql)
    if (sql.includes('from sessions') && sql.includes('join users')) {
      const session = this.state.sessions.find((row) => row.session_hash === String(this.params[0]) && !row.revoked_at && row.expires_at > String(this.params[1]))
      return (session ? this.state.users.find((user) => user.id === session.user_id && user.status === 'active') ?? null : null) as T | null
    }
    if (sql.includes('from ai_image_batches') && sql.includes('where batch_uid = ?')) return (this.state.batches.find((row) => row.batch_uid === String(this.params[0])) ?? null) as T | null
    if (sql.includes('from ai_image_styles') && sql.includes('where id = ? and batch_uid = ?')) return (this.state.styles.find((row) => row.id === Number(this.params[0]) && row.batch_uid === String(this.params[1])) ?? null) as T | null
    if (sql.includes('from ai_image_assets') && sql.includes('where asset_uid = ?')) return (this.state.assets.find((row) => row.asset_uid === String(this.params[0])) ?? null) as T | null
    if (sql.includes('from task_machines') && sql.includes('where machine_id = ?')) return (this.state.machines.find((row) => row.machine_id === String(this.params[0])) ?? null) as T | null
    if (sql.includes('from dispatch_jobs') && sql.includes('where job_type = ? and idempotency_key = ?')) return (this.state.dispatchJobs.find((row) => row.job_type === String(this.params[0]) && row.idempotency_key === String(this.params[1])) ?? null) as T | null
    if (sql.includes('from ai_generation_requests') && sql.includes('dispatch_job_uid = ?')) return (this.state.generationRequests.find((row) => row.dispatch_job_uid === String(this.params[0])) ?? null) as T | null
    if (sql.includes('from ai_generation_requests') && sql.includes('request_uid = ?')) return (this.state.generationRequests.find((row) => row.request_uid === String(this.params[0])) ?? null) as T | null
    if (sql.includes('from dispatch_jobs') && sql.includes("job_type = 'submit_tmall_material_test'")) {
      const batchUid = String(this.params[0])
      if (sql.includes("checkpoint_version")) {
        const legacy = this.state.dispatchJobs.find((row) => row.batch_uid === batchUid
          && row.job_type === 'submit_tmall_material_test'
          && JSON.parse(row.payload_json).submit_plan?.checkpoint_version !== 1
          && (row.attempt_count > 0 || row.status === 'queued'))
        return (legacy ? { id: legacy.id } : null) as T | null
      }
      if (sql.includes("status = 'succeeded'")) {
        const succeeded = this.state.dispatchJobs.find((row) => row.batch_uid === batchUid && row.job_type === 'submit_tmall_material_test' && row.status === 'succeeded')
        return (succeeded ? { id: succeeded.id } : null) as T | null
      }
      const active = this.state.dispatchJobs.find((row) => row.batch_uid === batchUid && row.job_type === 'submit_tmall_material_test' && ['queued', 'leased', 'running', 'uploading_results', 'cancel_requested'].includes(row.status))
      return (active ? { id: active.id } : null) as T | null
    }
    return null
  }
  async all<T>(): Promise<{ results: T[] }> {
    const sql = normalizeSql(this.sql)
    if (sql.includes('from roles') && sql.includes('join user_roles')) {
      const userId = Number(this.params[0])
      return { results: this.state.userRoles.filter((row) => row.user_id === userId).map((row) => this.state.roles.find((role) => role.id === row.role_id)).filter(Boolean) as T[] }
    }
    if (sql.includes('from ai_image_styles')) return { results: this.state.styles.filter((row) => row.batch_uid === String(this.params[0])) as T[] }
    if (sql.includes('from ai_image_assets')) return { results: this.state.assets.filter((row) => row.batch_uid === String(this.params[0])) as T[] }
    if (sql.includes('from approval_events')) return { results: this.state.approvalEvents.filter((row) => row.batch_uid === String(this.params[0])) as T[] }
    if (sql.includes('from dispatch_jobs') && sql.includes('batch_uid = ?')) return { results: this.state.dispatchJobs.filter((row) => row.batch_uid === String(this.params[0])) as T[] }
    return { results: [] }
  }
  async run(): Promise<D1Result> {
    const sql = normalizeSql(this.sql)
    if (sql.startsWith('update ai_image_assets set status')) {
      const asset = this.state.assets.find((row) => row.asset_uid === String(this.params[2]) && row.batch_uid === String(this.params[3]) && row.kind === 'ai')
      if (!asset) return result(0)
      asset.status = String(this.params[0])
      asset.updated_at = String(this.params[1])
      return result(1)
    }
    if (sql.startsWith('update ai_image_styles set status')) {
      const style = this.state.styles.find((row) => row.id === Number(this.params[2]) && row.batch_uid === String(this.params[3]))
      if (!style) return result(0)
      style.status = String(this.params[0])
      style.review_summary_json = String(this.params[1])
      return result(1)
    }
    if (sql.startsWith('update ai_image_batches set status')) {
      const batch = this.state.batches.find((row) => row.batch_uid === String(this.params[2]))
      if (!batch) return result(0)
      batch.status = String(this.params[0])
      batch.updated_at = String(this.params[1])
      return result(1)
    }
    if (sql.startsWith('insert into ai_image_assets')) {
      const assetUid = String(this.params[0])
      const existing = this.state.assets.find((row) => row.asset_uid === assetUid)
      if (existing) {
        existing.batch_uid = String(this.params[1])
        existing.style_id = Number(this.params[2])
        existing.kind = String(this.params[3])
        existing.status = String(this.params[4])
        existing.object_key = String(this.params[5])
        existing.filename = String(this.params[6])
        existing.content_hash = String(this.params[7])
        existing.prompt_template_version_id = numberOrNull(this.params[8])
        existing.prompt_text = String(this.params[9])
        existing.parent_asset_uid = stringOrNull(this.params[10])
        existing.generation_job_id = stringOrNull(this.params[11])
        existing.meta_json = String(this.params[12])
        existing.updated_at = String(this.params[14])
        return result(1, existing.id)
      }
      const id = this.state.assets.length + 1
      this.state.assets.push({
        id,
        asset_uid: assetUid,
        batch_uid: String(this.params[1]),
        style_id: Number(this.params[2]),
        kind: String(this.params[3]),
        status: String(this.params[4]),
        object_key: String(this.params[5]),
        filename: String(this.params[6]),
        content_hash: String(this.params[7]),
        prompt_template_version_id: numberOrNull(this.params[8]),
        prompt_text: String(this.params[9]),
        parent_asset_uid: stringOrNull(this.params[10]),
        generation_job_id: stringOrNull(this.params[11]),
        meta_json: String(this.params[12]),
        created_at: String(this.params[13]),
        updated_at: String(this.params[14]),
      })
      return result(1, id)
    }
    if (sql.startsWith('insert into approval_events')) {
      const id = this.state.approvalEvents.length + 1
      if (sql.includes('asset.cloud_generate')) {
        this.state.approvalEvents.push({ id, batch_uid: String(this.params[0]), style_id: numberOrNull(this.params[1]), asset_uid: null, event_type: 'asset.cloud_generate', actor: String(this.params[2]), payload_json: String(this.params[3]), created_at: String(this.params[4]) })
      } else {
        this.state.approvalEvents.push({ id, batch_uid: String(this.params[0]), style_id: numberOrNull(this.params[1]), asset_uid: stringOrNull(this.params[2]), event_type: String(this.params[3]), actor: String(this.params[4]), payload_json: String(this.params[5]), created_at: String(this.params[6]) })
      }
      return result(1, id)
    }
    if (sql.startsWith('insert into dispatch_jobs') && sql.includes('review_revision')) {
      const [jobUid, batchUid, userId, machineId, capabilities, idempotencyKey, payload, now] = this.params.map(String)
      const existing = this.state.dispatchJobs.find(row => row.idempotency_key === idempotencyKey)
      const row = dispatchJob({
        ...existing, job_uid: existing?.job_uid ?? jobUid, batch_uid: batchUid, job_type: 'submit_tmall_material_test',
        status: 'queued', requested_by: Number(userId), assigned_machine_id: machineId, required_capabilities_json: capabilities,
        priority: 40, attempt_count: 0, max_attempts: 1, idempotency_key: idempotencyKey, lease_id: null, lease_expires_at: null,
        payload_json: payload, result_json: '{}', updated_at: now,
      })
      if (existing) Object.assign(existing, row)
      else this.state.dispatchJobs.push(row)
      return result(1, row.id)
    }
    if (sql.startsWith('insert into dispatch_jobs')) {
      const jobType = String(this.params[2])
      const idempotencyKey = String(this.params[9])
      const existing = this.state.dispatchJobs.find((row) => row.job_type === jobType && row.idempotency_key === idempotencyKey)
      if (existing) {
        if (!sql.includes("json_set(excluded.payload_json") || !['cancelled', 'retryable_failed', 'terminal_failed',
          'lease_expired', 'blocked_needs_login', 'blocked_config_missing', 'created'].includes(existing.status)) {
          return result(0, existing.id)
        }
        const payload = JSON.parse(String(this.params[10]))
        const priorUid = JSON.parse(existing.payload_json).request_uid
          || this.state.generationRequests.find(row => row.dispatch_job_uid === existing.job_uid)?.request_uid
        Object.assign(existing, {
          status: 'queued',
          assigned_machine_id: stringOrNull(this.params[5]),
          required_capabilities_json: String(this.params[6]),
          priority: Number(this.params[7]),
          attempt_count: 0,
          max_attempts: Number(this.params[8]),
          lease_id: null,
          lease_expires_at: null,
          payload_json: JSON.stringify({ ...payload, request_uid: priorUid || payload.request_uid }),
          result_json: '{}',
          updated_at: String(this.params[12]),
        })
        return result(1, existing.id)
      }
      const id = this.state.dispatchJobs.length + 1
      this.state.dispatchJobs.push({
        id,
        job_uid: String(this.params[0]),
        batch_uid: String(this.params[1]),
        job_type: jobType,
        status: String(this.params[3]),
        requested_by: numberOrNull(this.params[4]),
        assigned_machine_id: stringOrNull(this.params[5]),
        required_capabilities_json: String(this.params[6]),
        priority: Number(this.params[7]),
        attempt_count: 0,
        max_attempts: Number(this.params[8]),
        idempotency_key: idempotencyKey,
        lease_id: null,
        lease_expires_at: null,
        payload_json: String(this.params[10]),
        result_json: '{}',
        created_at: String(this.params[11]),
        updated_at: String(this.params[12]),
      })
      return result(1, id)
    }
    if (sql.startsWith('update dispatch_jobs set status =')) {
      const jobUid = String(this.params[9])
      const job = this.state.dispatchJobs.find((row) => row.job_uid === jobUid)
      if (!job) return result(0)
      job.status = String(this.params[0])
      job.assigned_machine_id = stringOrNull(this.params[1])
      job.required_capabilities_json = String(this.params[2])
      job.priority = Number(this.params[3])
      job.attempt_count = Number(this.params[4])
      job.max_attempts = Number(this.params[5])
      job.lease_id = null
      job.lease_expires_at = null
      job.payload_json = String(this.params[6])
      job.result_json = String(this.params[7])
      job.updated_at = String(this.params[8])
      return result(1, job.id)
    }
    if (sql.startsWith('insert into ai_generation_requests') && sql.includes('from dispatch_jobs j')) {
      const [styleId, sourceId, refs, templateId, prompt, now, key] = this.params
      const job = this.state.dispatchJobs.find(row => row.job_type === 'generate_ai_image' && row.idempotency_key === key)
      if (!job || job.status !== 'queued' || this.state.generationRequests.some(row => row.dispatch_job_uid === job.job_uid)) return result(0)
      const id = this.state.generationRequests.length + 1
      this.state.generationRequests.push({
        id, request_uid: JSON.parse(job.payload_json).request_uid, batch_uid: job.batch_uid,
        style_id: Number(styleId), source_asset_uid: String(sourceId), reference_asset_uids_json: String(refs),
        prompt_template_version_id: numberOrNull(templateId), prompt_text: String(prompt), status: 'queued',
        dispatch_job_uid: job.job_uid, created_by: job.requested_by, created_at: job.created_at, updated_at: String(now),
      })
      return result(1, id)
    }
    if (sql.startsWith('insert into ai_generation_requests')) {
      const id = this.state.generationRequests.length + 1
      const hasDirectColumns = sql.includes('request_meta_json')
      this.state.generationRequests.push({
        id,
        request_uid: String(this.params[0]),
        batch_uid: String(this.params[1]),
        style_id: Number(this.params[2]),
        source_asset_uid: String(this.params[3]),
        reference_asset_uids_json: String(this.params[4]),
        prompt_template_version_id: numberOrNull(this.params[5]),
        prompt_text: String(this.params[6]),
        status: String(this.params[7]),
        dispatch_job_uid: String(this.params[8]),
        request_meta_json: hasDirectColumns ? String(this.params[9]) : '{}',
        upstream_task_json: hasDirectColumns ? String(this.params[10]) : '{}',
        result_asset_uids_json: hasDirectColumns ? String(this.params[11]) : '[]',
        error_message: hasDirectColumns ? String(this.params[12]) : '',
        created_by: numberOrNull(this.params[hasDirectColumns ? 13 : 9]),
        created_at: String(this.params[hasDirectColumns ? 14 : 10]),
        updated_at: String(this.params[hasDirectColumns ? 15 : 11]),
      })
      return result(1, id)
    }
    if (sql.startsWith("update ai_generation_requests set status = 'finalizing'")) {
      const request = this.state.generationRequests.find((row) => row.request_uid === String(this.params[1]))
      if (!request || (!['queued', 'running'].includes(request.status) &&
        !(request.status === 'finalizing' && request.updated_at <= String(this.params[2])))) return result(0)
      request.status = 'finalizing'
      request.updated_at = String(this.params[0])
      return result(1)
    }
    if (sql.startsWith("update ai_generation_requests set status = 'running'")) {
      const request = this.state.generationRequests.find((row) => row.request_uid === String(this.params[3]))
      if (!request || !['queued', 'running'].includes(request.status)) return result(0)
      if (this.params.length > 4 && (request.updated_at !== this.params[4] || request.upstream_task_json !== this.params[5])) return result(0)
      request.status = 'running'
      request.upstream_task_json = String(this.params[0])
      request.error_message = String(this.params[1])
      request.updated_at = String(this.params[2])
      return result(1)
    }
    if (sql.startsWith('update ai_generation_requests set status =') && sql.includes('request_uid = ?')) {
      const request = this.state.generationRequests.find((row) => row.request_uid === String(this.params[5]))
      if (!request || request.status !== 'finalizing' || request.updated_at !== this.params[6]) return result(0)
      request.status = String(this.params[0])
      request.upstream_task_json = String(this.params[1])
      request.result_asset_uids_json = String(this.params[2])
      request.error_message = String(this.params[3])
      request.updated_at = String(this.params[4])
      return result(1)
    }
    if (sql.startsWith("update ai_generation_requests set status = 'queued'")) {
      const [now, key] = this.params
      const job = this.state.dispatchJobs.find(row => row.job_type === 'generate_ai_image' && row.idempotency_key === key)
      const receipt = this.state.generationRequests.find(row => row.dispatch_job_uid === job?.job_uid)
      if (!receipt || job?.status !== 'queued' || receipt.status === 'queued') return result(0)
      receipt.status = 'queued'
      receipt.updated_at = String(now)
      return result(1)
    }
    if (sql.startsWith('update ai_generation_requests set status')) {
      const request = this.state.generationRequests.find((row) => row.dispatch_job_uid === String(this.params[2]))
      if (!request) return result(0)
      request.status = String(this.params[0])
      request.updated_at = String(this.params[1])
      return result(1)
    }
    if (sql.startsWith('insert into audit_logs')) {
      this.state.audits.push({ action: String(this.params[2]), payload_json: String(this.params[5]) })
      return result(1)
    }
    return result(1)
  }
}

class FakeD1Database {
  constructor(private readonly state: State) {}
  async batch(statements: FakeD1Statement[]) {
    const results = []
    for (const statement of statements) results.push(await statement.run())
    return results
  }
  prepare(sql: string): FakeD1Statement {
    return new FakeD1Statement(this.state, sql)
  }
}

class FakeR2Bucket {
  readonly objects = new Map<string, { body: Uint8Array; contentType: string }>()

  constructor(state: State) {
    const encoder = new TextEncoder()
    for (const asset of state.assets) {
      if (['source', 'reference'].includes(asset.kind) && asset.status === 'uploaded') {
        this.objects.set(asset.object_key, {
          body: encoder.encode(`fake-${asset.asset_uid}`),
          contentType: asset.filename.endsWith('.png') ? 'image/png' : 'image/jpeg',
        })
      }
    }
  }

  async get(key: string) {
    const object = this.objects.get(key)
    if (!object) return null
    return {
      httpMetadata: { contentType: object.contentType },
      arrayBuffer: async () => object.body.buffer.slice(object.body.byteOffset, object.body.byteOffset + object.body.byteLength),
    }
  }

  async delete(key: string) {
    this.objects.delete(key)
  }

  async put(key: string, body: ReadableStream | ArrayBuffer | ArrayBufferView | string | null, options?: { httpMetadata?: { contentType?: string } }) {
    let bytes: Uint8Array
    if (typeof body === 'string') {
      bytes = new TextEncoder().encode(body)
    } else if (body instanceof ArrayBuffer) {
      bytes = new Uint8Array(body)
    } else if (ArrayBuffer.isView(body)) {
      bytes = new Uint8Array(body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength))
    } else {
      bytes = new Uint8Array()
    }
    this.objects.set(key, { body: bytes, contentType: options?.httpMetadata?.contentType || 'application/octet-stream' })
  }
}

function fakeEnv(state: State) {
  return {
    DB: new FakeD1Database(state) as unknown as D1Database,
    ASSETS: Object.assign(new FakeR2Bucket(state), {
      async head(key: string) {
        return state.assets.some(asset => asset.object_key === key && asset.status !== 'planned') ? { key } : null
      },
    }) as unknown as R2Bucket,
    SESSION_TTL_SECONDS: '604800',
    ONE_XM_API_KEY: 'sk-test',
    ONE_XM_IMAGE_MAX_POLLS: '1',
    ONE_XM_IMAGE_POLL_INTERVAL_MS: '0',
  }
}

function fetchWorker(request: Request, env: ReturnType<typeof fakeEnv>): Promise<Response> {
  return (worker.fetch as unknown as (request: Request, env: ReturnType<typeof fakeEnv>) => Promise<Response>)(request, env)
}

describe('review routes', () => {
  it('lets reviewers change AI asset decisions and appends approval events', async () => {
    const { state, reviewerCookie } = await baseState()
    const env = fakeEnv(state)
    for (const decision of ['approved', 'rejected', 'pending']) {
      const response = await fetchWorker(decisionRequest('asset-ai-1', decision, reviewerCookie), env)
      expect(response.status).toBe(200)
      expect(state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')?.status).toBe(decision)
    }
    expect(state.approvalEvents.map((event) => event.event_type)).toEqual(['asset.approved', 'asset.rejected', 'asset.pending'])
  })

  it('blocks review decision changes while a submit job is active', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-submit-active',
      batch_uid: 'batch-1',
      job_type: 'submit_tmall_material_test',
      status: 'leased',
      assigned_machine_id: 'machine-1',
      lease_id: 'lease-submit',
    }))

    const response = await fetchWorker(decisionRequest('asset-ai-1', 'rejected', reviewerCookie), fakeEnv(state))
    const body = await response.json() as { error: string }

    expect(response.status).toBe(409)
    expect(body.error).toContain('submit job')
    expect(state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')?.status).toBe('approved')
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('redacts secret-like job results when returning batch detail', async () => {
    const { state, viewerCookie } = await baseState()
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-secret-read',
      result_json: JSON.stringify({
        Authorization: 'Bearer seller-secret',
        nested: {
          access_token: 'access-secret',
          machine_token: 'machine-token-secret',
          local_path: '/Users/xingyicheng/raw/source.jpg',
        },
      }),
    }))

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1', {
      headers: { cookie: viewerCookie },
    }), fakeEnv(state))
    const body = await response.json() as { batch: { jobs: Array<{ result: unknown }> } }

    expect(response.status).toBe(200)
    expect(body.batch.jobs[0].result).toEqual({
      Authorization: '[redacted]',
      nested: {
        access_token: '[redacted]',
        machine_token: '[redacted]',
        local_path: '[redacted]',
      },
    })
    expect(JSON.stringify(body)).not.toMatch(/seller-secret|access-secret|machine-token-secret|xingyicheng/)
  })

  it('does not let viewers change review decisions', async () => {
    const { state, viewerCookie } = await baseState()
    const response = await fetchWorker(decisionRequest('asset-ai-1', 'approved', viewerCookie), fakeEnv(state))
    expect(response.status).toBe(403)
    expect(state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')?.status).toBe('pending')
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('builds a submit plan with source assets and only approved AI assets', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-2')!.status = 'rejected'
    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/submit-plan', { headers: { cookie: reviewerCookie } }), fakeEnv(state))
    const body = await response.json() as { submit_plan: { assets: AssetRow[] } }
    expect(response.status).toBe(200)
    expect(body.submit_plan.assets.map((asset) => asset.asset_uid)).toEqual(['asset-source-1', 'asset-ai-1'])
    expect(body.submit_plan.assets.filter((asset) => asset.kind === 'ai').map((asset) => asset.asset_uid)).toEqual(['asset-ai-1'])
  })

  it('marks a batch ready only when each non-skipped style has an approved AI asset', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    let response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/mark-ready', { method: 'POST', headers: { cookie: reviewerCookie } }), fakeEnv(state))
    expect(response.status).toBe(409)
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'
    response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/mark-ready', { method: 'POST', headers: { cookie: reviewerCookie } }), fakeEnv(state))
    expect(response.status).toBe(200)
    expect(state.batches[0].status).toBe('ready_to_submit')
  })

  it('keeps already submitted AI results out of pending review when recomputing batch state', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'submitted'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-2')!.status = 'rejected'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'submitted'

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/mark-ready', { method: 'POST', headers: { cookie: reviewerCookie } }), fakeEnv(state))

    expect(response.status).toBe(200)
    expect(state.batches[0].status).toBe('submitted')
    expect(state.styles.map((style) => [style.style_code, style.status])).toEqual([
      ['style-1', 'submitted'],
      ['style-2', 'submitted'],
      ['style-3', 'skipped'],
    ])
    expect(state.styles.map((style) => JSON.parse(style.review_summary_json))).toEqual([
      { approved: 0, submitted: 1, rejected: 1, pending: 0 },
      { approved: 0, submitted: 1, rejected: 0, pending: 0 },
      {},
    ])
  })

  it('rejects decision changes for submitted AI assets even if the batch status is stale', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'submitted'

    const response = await fetchWorker(decisionRequest('asset-ai-1', 'rejected', reviewerCookie), fakeEnv(state))
    const body = await response.json() as { error: string }

    expect(response.status).toBe(409)
    expect(body.error).toContain('submitted')
    expect(state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')?.status).toBe('submitted')
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('rejects manual asset creation for a nonexistent style_id in the route batch', async () => {
    const { state, reviewerCookie } = await baseState()
    const response = await fetchWorker(manualAssetRequest(reviewerCookie, 999, 'manual-missing-style'), fakeEnv(state))
    expect(response.status).toBe(400)
    expect(state.assets.some((asset) => asset.asset_uid === 'manual-missing-style')).toBe(false)
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('rejects manual asset creation for a style_id from another batch', async () => {
    const { state, reviewerCookie } = await baseState()
    state.styles.push({ id: 4, batch_uid: 'batch-2', style_code: 'style-other', item_id: 'item-other', skc_code: 'skc-other', category: 'cat', gender: 'girl', status: 'pending_review', missing_prompt_reason: '', source_summary_json: '{}', review_summary_json: '{}', submit_summary_json: '{}' })
    const response = await fetchWorker(manualAssetRequest(reviewerCookie, 4, 'manual-cross-batch'), fakeEnv(state))
    expect(response.status).toBe(400)
    expect(state.assets.some((asset) => asset.asset_uid === 'manual-cross-batch')).toBe(false)
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('rejects manual asset creation with an unsafe asset_uid', async () => {
    const { state, reviewerCookie } = await baseState()
    const response = await fetchWorker(manualAssetRequest(reviewerCookie, 2, '../manual-<img>'), fakeEnv(state))
    expect(response.status).toBe(400)
    expect(state.assets.some((asset) => asset.asset_uid === '../manual-<img>')).toBe(false)
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('creates a planned manual asset for a style_id in the route batch', async () => {
    const { state, reviewerCookie } = await baseState()
    const response = await fetchWorker(manualAssetRequest(reviewerCookie, 2, 'manual-valid-style'), fakeEnv(state))
    expect(response.status).toBe(201)
    expect(state.assets.find((asset) => asset.asset_uid === 'manual-valid-style')).toMatchObject({
      batch_uid: 'batch-1',
      style_id: 2,
      kind: 'ai',
      status: 'planned',
      filename: 'manual.jpg',
    })
    expect(state.approvalEvents.map((event) => event.event_type)).toEqual(['asset.manual_create'])
  })

  it('creates manual source uploads as planned even if the client asks for uploaded', async () => {
    const { state, reviewerCookie } = await baseState()
    const response = await fetchWorker(manualAssetRequest(reviewerCookie, 2, 'manual-source-planned', 'source', 'uploaded'), fakeEnv(state))

    expect(response.status).toBe(201)
    expect(state.assets.find((asset) => asset.asset_uid === 'manual-source-planned')).toMatchObject({
      kind: 'source',
      status: 'planned',
    })
  })

  it('creates one idempotent regeneration job per selected rejected asset', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.push(asset(99, 'asset-reference-planned', 1, 'reference', 'planned', '', null))
    const request = new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'] }),
    })
    const first = await fetchWorker(request, fakeEnv(state))
    const firstBody = await first.json() as { jobs: DispatchJobRow[] }
    const second = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'] }),
    }), fakeEnv(state))
    expect(first.status).toBe(201)
    expect(second.status).toBe(200)
    expect(state.dispatchJobs).toHaveLength(1)
    expect(state.dispatchJobs[0]).toMatchObject({
      job_type: 'regenerate_ai_image',
      idempotency_key: `regenerate_ai_image:batch-1:asset-ai-2:${await sha256Hex('Prompt 2')}`,
    })
    expect(JSON.parse(state.dispatchJobs[0].required_capabilities_json)).toEqual(['regenerate_ai_image'])
    const payload = JSON.parse(state.dispatchJobs[0].payload_json)
    expect(payload).toMatchObject({
      batch_uid: 'batch-1',
      style_id: 1,
      rejected_asset_uid: 'asset-ai-2',
      prompt_text: 'Prompt 2',
      reference_asset_uids: ['asset-source-1'],
      parent_asset_uid: 'asset-ai-2',
    })
    expect(payload.asset_uid).toMatch(/^regen-/)
    expect(payload.asset_uid).not.toBe('asset-ai-2')
    expect(firstBody.jobs[0].job_uid).toBe(state.dispatchJobs[0].job_uid)
  })

  it('passes per-asset prompt overrides into regeneration payloads', async () => {
    const { state, reviewerCookie } = await baseState()
    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'], prompt_overrides: { 'asset-ai-2': 'override prompt' } }),
    }), fakeEnv(state))

    expect(response.status).toBe(201)
    expect(JSON.parse(state.dispatchJobs[0].payload_json)).toMatchObject({
      prompt_text: 'override prompt',
      original_prompt_text: 'Prompt 2',
    })
  })

  it('creates a distinct normal regeneration job when the prompt override changes', async () => {
    const { state, reviewerCookie } = await baseState()

    const first = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'], prompt_overrides: { 'asset-ai-2': 'first prompt' } }),
    }), fakeEnv(state))
    const second = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'], prompt_overrides: { 'asset-ai-2': 'second prompt' } }),
    }), fakeEnv(state))
    const repeatSecond = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'], prompt_overrides: { 'asset-ai-2': 'second prompt' } }),
    }), fakeEnv(state))

    expect(first.status).toBe(201)
    expect(second.status).toBe(201)
    expect(repeatSecond.status).toBe(200)
    expect(state.dispatchJobs).toHaveLength(2)
    expect(state.dispatchJobs.map((job) => job.idempotency_key)).toEqual([
      `regenerate_ai_image:batch-1:asset-ai-2:${await sha256Hex('first prompt')}`,
      `regenerate_ai_image:batch-1:asset-ai-2:${await sha256Hex('second prompt')}`,
    ])
    expect(state.dispatchJobs.map((job) => JSON.parse(job.payload_json).prompt_text)).toEqual(['first prompt', 'second prompt'])
  })

  it('uses regeneration request nonce to allow repeated same-prompt variants', async () => {
    const { state, reviewerCookie } = await baseState()

    const first = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'], request_nonce: 'variant-1' }),
    }), fakeEnv(state))
    const second = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'], request_nonce: 'variant-2' }),
    }), fakeEnv(state))

    expect(first.status).toBe(201)
    expect(second.status).toBe(201)
    expect(state.dispatchJobs).toHaveLength(2)
    expect(state.dispatchJobs.map((job) => job.idempotency_key)).toEqual([
      `regenerate_ai_image:batch-1:asset-ai-2:${await sha256Hex('Prompt 2')}:variant-1`,
      `regenerate_ai_image:batch-1:asset-ai-2:${await sha256Hex('Prompt 2')}:variant-2`,
    ])
    expect(state.dispatchJobs.map((job) => JSON.parse(job.payload_json).request_nonce)).toEqual(['variant-1', 'variant-2'])
  })

  it('requeues terminal regeneration jobs with a fresh result asset', async () => {
    const { state, reviewerCookie } = await baseState()
    const idempotencyKey = `regenerate_ai_image:batch-1:asset-ai-2:${await sha256Hex('Prompt 2')}`
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-old-regenerate',
      status: 'terminal_failed',
      attempt_count: 1,
      idempotency_key: idempotencyKey,
      payload_json: JSON.stringify({
        batch_uid: 'batch-1',
        style_id: 1,
        asset_uid: 'old-result-asset',
        rejected_asset_uid: 'asset-ai-2',
        prompt_text: 'Prompt 2',
      }),
      result_json: JSON.stringify({ error: 'old failure' }),
    }))

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'] }),
    }), fakeEnv(state))
    const payload = JSON.parse(state.dispatchJobs[0].payload_json)

    expect(response.status).toBe(201)
    expect(state.dispatchJobs).toHaveLength(1)
    expect(state.dispatchJobs[0]).toMatchObject({
      job_uid: 'job-old-regenerate',
      status: 'queued',
      attempt_count: 0,
      result_json: '{}',
    })
    expect(payload.asset_uid).toMatch(/^regen-/)
    expect(payload.asset_uid).not.toBe('old-result-asset')
  })

  it('rejected asset batch rerun creates one job per rejected AI asset with prompt-hash idempotency', async () => {
    const { state, reviewerCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'rejected'

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate-rejected', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ prompt_overrides: { 'asset-ai-2': 'override prompt' } }),
    }), fakeEnv(state))

    expect(response.status).toBe(201)
    expect(state.dispatchJobs.map((job) => job.job_type)).toEqual(['regenerate_ai_image', 'regenerate_ai_image'])
    expect(state.dispatchJobs.map((job) => job.idempotency_key)).toEqual([
      'regenerate_ai_image:batch-1:asset-ai-2:cb79718d18e173d5c2ea554c080c41c94a6bd5394e5b6d7348355056231304c0',
      'regenerate_ai_image:batch-1:asset-ai-3:9b1adf0c46edaef90badf75c98cab9558bbf1085684b1b36d4c852d01e8c2251',
    ])
    const payload = JSON.parse(state.dispatchJobs[0].payload_json)
    expect(payload).toMatchObject({
      rejected_asset_uid: 'asset-ai-2',
      prompt_text: 'override prompt',
      original_prompt_text: 'Prompt 2',
      parent_asset_uid: 'asset-ai-2',
    })
    expect(payload.asset_uid).toMatch(/^regen-/)
    expect(payload.asset_uid).not.toBe('asset-ai-2')
  })

  it('online generation from a style creates a generate_ai_image job and request row', async () => {
    const { state, reviewerCookie } = await baseState()
    state.machines[0].capabilities_json = '["generate_ai_image","submit_tmall_material_test"]'

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({
        style_id: 1,
        source_asset_uid: 'asset-source-1',
        reference_asset_uids: ['asset-source-1'],
        prompt_template_version_id: 31,
        prompt_text: 'fresh prompt',
        model: 'gpt-image-2',
        size: '1024x1024',
        quality: 'high',
        output_format: 'jpeg',
        count: 3,
        machine_id: 'machine-1',
      }),
    }), fakeEnv(state))

    expect(response.status).toBe(201)
    expect(state.dispatchJobs[0]).toMatchObject({
      job_type: 'generate_ai_image',
      assigned_machine_id: 'machine-1',
    })
    expect(JSON.parse(state.dispatchJobs[0].required_capabilities_json)).toEqual(['generate_ai_image'])
    expect(JSON.parse(state.dispatchJobs[0].payload_json)).toMatchObject({
      batch_uid: 'batch-1',
      style_id: 1,
      source_asset_uid: 'asset-source-1',
      reference_asset_uids: ['asset-source-1'],
      prompt_template_version_id: 31,
      prompt_text: 'fresh prompt',
      model: 'gpt-image-2',
      size: '1024x1024',
      quality: 'high',
      output_format: 'jpg',
      count: 3,
      machine_id: 'machine-1',
    })
    expect(state.dispatchJobs[0].payload_json).not.toMatch(/api_key|webhook_secret|Authorization|data:image/i)
    expect(state.generationRequests[0]).toMatchObject({
      batch_uid: 'batch-1',
      style_id: 1,
      source_asset_uid: 'asset-source-1',
      prompt_template_version_id: 31,
      prompt_text: 'fresh prompt',
      status: 'queued',
      dispatch_job_uid: state.dispatchJobs[0].job_uid,
    })
    expect(state.generationRequests[0].reference_asset_uids_json).not.toMatch(/api_key|webhook_secret|Authorization|data:image/i)
    expect(JSON.stringify(state.audits)).not.toMatch(/api_key|webhook_secret|Authorization|data:image/i)
  })

  it('rejects unsupported or unsafe online generation parameters', async () => {
    const { state, reviewerCookie } = await baseState()
    const cases: Array<[string, Record<string, unknown>]> = [
      ['unsupported model', { model: 'dall-e-3' }],
      ['invalid size', { size: '10000x1' }],
      ['invalid ratio', { size: '2:3' }],
      ['invalid quality', { quality: 'ultra' }],
      ['invalid format', { output_format: 'tiff' }],
      ['count too small', { count: 0 }],
      ['count too large', { count: 9 }],
      ['secret field', { api_key: 'sk-secret' }],
      ['prefixed secret field', { openai_api_key: 'sk-secret' }],
      ['hyphenated secret field', { provider: { 'x-api-key': 'sk-secret' } }],
      ['nested access token', { provider: { auth: { access_token: 'token' } } }],
      ['nested refresh token', { provider: { auth: { refresh_token: 'token' } } }],
      ['nested password', { provider: { auth: { password: 'secret' } } }],
      ['nested secret suffix', { provider: { client_secret: 'secret' } }],
      ['data url prompt', { prompt_text: 'use data:image/png;base64,abc' }],
    ]

    for (const [label, override] of cases) {
      const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
        method: 'POST',
        headers: { cookie: reviewerCookie },
        body: JSON.stringify({
          style_id: 1,
          source_asset_uid: 'asset-source-1',
          prompt_text: 'fresh prompt',
          model: 'gpt-image-2',
          size: '1:1',
          quality: 'auto',
          output_format: 'png',
          count: 1,
          ...override,
        }),
      }), fakeEnv(state))

      expect(response.status, label).toBe(400)
    }
    expect(state.dispatchJobs).toHaveLength(0)
    expect(state.generationRequests).toHaveLength(0)
  })

  it('online generation idempotency includes template version and target machine choices', async () => {
    const { state, reviewerCookie } = await baseState()
    state.machines[0].capabilities_json = '["generate_ai_image","submit_tmall_material_test"]'
    state.machines.push({ ...state.machines[0], id: 2, machine_id: 'machine-2', machine_name: 'Machine 2' })
    const basePayload = {
      style_id: 1,
      source_asset_uid: 'asset-source-1',
      reference_asset_uids: ['asset-source-1'],
      prompt_text: 'fresh prompt',
      machine_id: 'machine-1',
    }

    const first = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ ...basePayload, prompt_template_version_id: 31 }),
    }), fakeEnv(state))
    const differentTemplate = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ ...basePayload, prompt_template_version_id: 32 }),
    }), fakeEnv(state))
    const differentMachine = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ ...basePayload, prompt_template_version_id: 31, machine_id: 'machine-2' }),
    }), fakeEnv(state))
    const repeatFirst = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ ...basePayload, prompt_template_version_id: 31 }),
    }), fakeEnv(state))
    const firstBody = await first.json() as { request_uid: string }
    const repeatFirstBody = await repeatFirst.json() as { request_uid: string }

    expect(first.status).toBe(201)
    expect(differentTemplate.status).toBe(201)
    expect(differentMachine.status).toBe(201)
    expect(repeatFirst.status).toBe(200)
    expect(firstBody.request_uid).toMatch(/^gen_/)
    expect(repeatFirstBody.request_uid).toBe(firstBody.request_uid)
    expect(state.dispatchJobs).toHaveLength(3)
    expect(new Set(state.dispatchJobs.map((job) => job.idempotency_key)).size).toBe(3)
    expect(state.dispatchJobs.map((job) => job.assigned_machine_id)).toEqual(['machine-1', 'machine-1', 'machine-2'])
    expect(state.generationRequests).toHaveLength(3)
  })

  it('requeues terminal online generation jobs and resets the request status', async () => {
    const { state, reviewerCookie } = await baseState()
    const promptHash = await sha256Hex('fresh prompt')
    const refsHash = await sha256Hex(JSON.stringify([]))
    const settingsHash = await sha256Hex(JSON.stringify({ model: 'gpt-image-2', size: '1:1', quality: 'auto', output_format: 'png', count: 1 }))
    const idempotencyKey = `generate_ai_image:batch-1:1:asset-source-1:${promptHash}:${refsHash}::${settingsHash}::`
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-old-generate',
      job_type: 'generate_ai_image',
      status: 'terminal_failed',
      required_capabilities_json: JSON.stringify(['generate_ai_image']),
      attempt_count: 1,
      idempotency_key: idempotencyKey,
      payload_json: JSON.stringify({
        request_uid: 'gen-old',
        batch_uid: 'batch-1',
        style_id: 1,
        source_asset_uid: 'asset-source-1',
        prompt_text: 'fresh prompt',
        result_asset_uids: ['old-result-asset'],
      }),
      result_json: JSON.stringify({ error: 'old failure' }),
    }))
    state.generationRequests.push({
      id: 1,
      request_uid: 'gen-old',
      batch_uid: 'batch-1',
      style_id: 1,
      source_asset_uid: 'asset-source-1',
      reference_asset_uids_json: '[]',
      prompt_template_version_id: null,
      prompt_text: 'fresh prompt',
      status: 'failed',
      dispatch_job_uid: 'job-old-generate',
      created_by: 2,
      created_at: '2026-01-01T00:00:00.000Z',
      updated_at: '2026-01-01T00:00:00.000Z',
    })

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({
        style_id: 1,
        source_asset_uid: 'asset-source-1',
        prompt_text: 'fresh prompt',
      }),
    }), fakeEnv(state))
    const payload = JSON.parse(state.dispatchJobs[0].payload_json)

    expect(response.status).toBe(201)
    expect(state.dispatchJobs).toHaveLength(1)
    expect(state.dispatchJobs[0]).toMatchObject({
      job_uid: 'job-old-generate',
      status: 'queued',
      attempt_count: 0,
      result_json: '{}',
    })
    expect(payload.result_asset_uids).toHaveLength(1)
    expect(payload.result_asset_uids[0]).not.toBe('old-result-asset')
    expect(state.generationRequests[0].status).toBe('queued')
  })

  it('online generation persists prompt override in job payload', async () => {
    const { state, reviewerCookie } = await baseState()

    const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({
        style_id: 1,
        source_asset_uid: 'asset-source-1',
        prompt_text: 'manual override prompt',
      }),
    }), fakeEnv(state))

    expect(response.status).toBe(201)
    expect(JSON.parse(state.dispatchJobs[0].payload_json).prompt_text).toBe('manual override prompt')
    expect(state.generationRequests[0].prompt_text).toBe('manual override prompt')
  })

  it('direct cloud generation calls 1XM and appends AI assets without dispatching a task-machine job', async () => {
    const { state, reviewerCookie } = await baseState()
    const originalFetch = globalThis.fetch
    const upstreamCalls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = async (input, init) => {
      upstreamCalls.push({ url: String(input), init })
      return new Response(JSON.stringify({
        status: 'succeeded',
        data: [{ b64_json: 'Z2VuZXJhdGVkLWltYWdl' }],
      }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    }

    try {
      const env = fakeEnv(state)
      const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate-direct', {
        method: 'POST',
        headers: { cookie: reviewerCookie },
        body: JSON.stringify({
          style_id: 1,
          source_asset_uid: 'asset-source-1',
          reference_asset_uids: ['asset-source-1'],
          prompt_template_version_id: 31,
          prompt_text: 'fresh prompt',
          model: 'gpt-image-2',
          size: '1024x1024',
          quality: 'high',
          output_format: 'png',
          count: 1,
        }),
      }), env)
      const body = await response.json() as { status: string; request_uid: string; assets: Array<{ asset_uid: string }> }

      expect(response.status).toBe(201)
      expect(body.status).toBe('completed')
      expect(body.request_uid).toMatch(/^gen_/)
      expect(body.assets).toHaveLength(1)
      expect(upstreamCalls).toHaveLength(1)
      expect(upstreamCalls[0].url).toBe('https://api.1xm.ai/v1/images/tasks')
      expect(upstreamCalls[0].init?.headers).toMatchObject({
        Authorization: 'Bearer sk-test',
        'Content-Type': 'application/json',
      })
      const upstreamPayload = JSON.parse(String(upstreamCalls[0].init?.body))
      expect(upstreamPayload).toMatchObject({
        model: 'gpt-image-2',
        prompt: expect.stringContaining('fresh prompt'),
        n: 1,
        size: '1024x1024',
        quality: 'high',
        output_format: 'png',
      })
      expect(upstreamPayload.image).toEqual(['data:image/jpeg;base64,ZmFrZS1hc3NldC1zb3VyY2UtMQ=='])
      expect(state.dispatchJobs).toHaveLength(0)
      expect(state.generationRequests[0]).toMatchObject({
        batch_uid: 'batch-1',
        style_id: 1,
        source_asset_uid: 'asset-source-1',
        prompt_text: 'fresh prompt',
        status: 'completed',
        dispatch_job_uid: '',
      })
      const generated = state.assets.find((asset) => asset.asset_uid === body.assets[0].asset_uid)
      expect(generated).toMatchObject({
        batch_uid: 'batch-1',
        style_id: 1,
        kind: 'ai',
        status: 'pending',
        prompt_template_version_id: 31,
        prompt_text: 'fresh prompt',
        generation_job_id: body.request_uid,
      })
      expect((env.ASSETS as unknown as FakeR2Bucket).objects.has(generated!.object_key)).toBe(true)
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('rejects direct cloud generation when too many source and reference images are requested', async () => {
    const { state, reviewerCookie } = await baseState()
    for (let index = 1; index <= 8; index += 1) {
      state.assets.push(asset(100 + index, `asset-ref-${index}`, 1, 'reference', 'uploaded', '', null))
    }
    const originalFetch = globalThis.fetch
    let upstreamCalled = false
    globalThis.fetch = async () => {
      upstreamCalled = true
      throw new Error('1XM should not be called')
    }

    try {
      const response = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate-direct', {
        method: 'POST',
        headers: { cookie: reviewerCookie },
        body: JSON.stringify({
          style_id: 1,
          source_asset_uid: 'asset-source-1',
          reference_asset_uids: Array.from({ length: 8 }, (_, index) => `asset-ref-${index + 1}`),
          prompt_text: 'fresh prompt',
          model: 'gpt-image-2',
          size: '1024x1024',
          quality: 'high',
          output_format: 'png',
          count: 1,
        }),
      }), fakeEnv(state))
      const body = await response.json() as { error: string }

      expect(response.status).toBe(400)
      expect(body.error).toContain('at most 8')
      expect(upstreamCalled).toBe(false)
      expect(state.generationRequests).toHaveLength(0)
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('direct cloud generation can continue polling a pending 1XM task without dispatching a task-machine job', async () => {
    const { state, reviewerCookie } = await baseState()
    const originalFetch = globalThis.fetch
    const upstreamCalls: Array<{ url: string; init?: RequestInit }> = []
    globalThis.fetch = async (input, init) => {
      upstreamCalls.push({ url: String(input), init })
      if (upstreamCalls.length === 1) {
        return new Response(JSON.stringify({
          id: 'task-1',
          model: 'gpt-image-2',
          status: 'queued',
          poll_after: 0,
        }), {
          status: 202,
          headers: { 'content-type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({
        id: 'task-1',
        model: 'gpt-image-2',
        status: 'succeeded',
        data: [{ b64_json: 'cG9sbGVkLWltYWdl' }],
      }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    }

    try {
      const env = fakeEnv(state)
      env.ONE_XM_IMAGE_MAX_POLLS = '0'
      const pending = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate-direct', {
        method: 'POST',
        headers: { cookie: reviewerCookie },
        body: JSON.stringify({
          style_id: 1,
          source_asset_uid: 'asset-source-1',
          prompt_text: 'fresh prompt',
          model: 'gpt-image-2',
          size: '1024x1024',
          quality: 'high',
          output_format: 'png',
          count: 1,
        }),
      }), env)
      const pendingBody = await pending.json() as { request_uid: string; status: string }
      env.ONE_XM_IMAGE_MAX_POLLS = '1'
      const completed = await fetchWorker(new Request(`https://example.test/api/ai-image-batches/batch-1/generation-requests/${pendingBody.request_uid}/poll`, {
        method: 'POST',
        headers: { cookie: reviewerCookie },
      }), env)
      const completedBody = await completed.json() as { status: string; assets: Array<{ asset_uid: string }> }

      expect(pending.status).toBe(202)
      expect(pendingBody.status).toBe('running')
      expect(completed.status).toBe(201)
      expect(completedBody.status).toBe('completed')
      expect(completedBody.assets).toHaveLength(1)
      expect(upstreamCalls.map((call) => call.url)).toEqual([
        'https://api.1xm.ai/v1/images/tasks',
        'https://api.1xm.ai/v1/images/tasks/task-1',
      ])
      expect(state.dispatchJobs).toHaveLength(0)
      expect(state.generationRequests[0]).toMatchObject({
        status: 'completed',
        dispatch_job_uid: '',
      })
      expect(JSON.parse(state.generationRequests[0].upstream_task_json || '{}')).toMatchObject({ status: 'succeeded' })
      expect(state.assets.find((asset) => asset.asset_uid === completedBody.assets[0].asset_uid)).toMatchObject({
        kind: 'ai',
        status: 'pending',
        generation_job_id: pendingBody.request_uid,
      })
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('finalizes one direct generation request only once under concurrent polling', async () => {
    const { state, reviewerCookie } = await baseState()
    const requestUid = 'gen-race'
    state.generationRequests.push({
      id: 1,
      request_uid: requestUid,
      batch_uid: 'batch-1',
      style_id: 1,
      source_asset_uid: 'asset-source-1',
      reference_asset_uids_json: '[]',
      prompt_template_version_id: 31,
      prompt_text: 'race prompt',
      status: 'running',
      dispatch_job_uid: '',
      request_meta_json: JSON.stringify({ model: 'gpt-image-2', size: '1024x1024', quality: 'high', output_format: 'png', count: 1 }),
      upstream_task_json: JSON.stringify({ id: 'task-race', status: 'running' }),
      result_asset_uids_json: '[]',
      error_message: '',
      created_by: 2,
      created_at: '2026-01-01T00:00:00.000Z',
      updated_at: '2026-01-01T00:00:00.000Z',
    })
    const originalFetch = globalThis.fetch
    let pollCalls = 0
    let releaseBoth!: () => void
    const bothStarted = new Promise<void>((resolve) => { releaseBoth = resolve })
    globalThis.fetch = async () => {
      pollCalls += 1
      if (pollCalls === 2) releaseBoth()
      await bothStarted
      return new Response(JSON.stringify({
        id: 'task-race',
        status: 'succeeded',
        data: [{ b64_json: 'cmFjZS1pbWFnZQ==' }],
      }), { status: 200, headers: { 'content-type': 'application/json' } })
    }
    const pollRequest = () => new Request(`https://example.test/api/ai-image-batches/batch-1/generation-requests/${requestUid}/poll`, {
      method: 'POST',
      headers: { cookie: reviewerCookie },
    })

    try {
      const env = fakeEnv(state)
      const responses = await Promise.all([
        fetchWorker(pollRequest(), env),
        fetchWorker(pollRequest(), env),
      ])

      expect(responses.map((response) => response.status).sort()).toEqual([201, 202])
      expect(state.generationRequests[0].status).toBe('completed')
      expect(JSON.parse(state.generationRequests[0].result_asset_uids_json || '[]')).toEqual([`cloud-gen-${requestUid}-1`])
      expect(state.assets.filter((asset) => asset.generation_job_id === requestUid).map((asset) => asset.asset_uid)).toEqual([`cloud-gen-${requestUid}-1`])
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  it('does not let viewers create generation or rerun jobs', async () => {
    const { state, viewerCookie } = await baseState()
    const generate = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: viewerCookie },
      body: JSON.stringify({ style_id: 1, source_asset_uid: 'asset-source-1', prompt_text: 'prompt' }),
    }), fakeEnv(state))
    const rerun = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate-rejected', {
      method: 'POST',
      headers: { cookie: viewerCookie },
      body: JSON.stringify({}),
    }), fakeEnv(state))

    expect(generate.status).toBe(403)
    expect(rerun.status).toBe(403)
    expect(state.dispatchJobs).toHaveLength(0)
  })

  it('requires jobs:submit, an active selected machine, and recomputes stale batch status for submit jobs', async () => {
    const { state, reviewerCookie, operatorCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'
    state.assets.push(asset(99, 'asset-source-planned', 1, 'source', 'planned', '', null))
    let response = await fetchWorker(submitRequest(reviewerCookie, 'machine-1'), fakeEnv(state))
    expect(response.status).toBe(403)
    response = await fetchWorker(submitRequest(operatorCookie, 'missing-machine'), fakeEnv(state))
    expect(response.status).toBe(400)
    expect(state.batches[0].status).toBe('ready_to_submit')
    state.machines[0].last_seen_at = '2026-01-01T00:00:00.000Z'
    response = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    expect(response.status).toBe(409)
    state.machines[0].last_seen_at = '2999-01-01T00:00:00.000Z'
    response = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    expect(response.status).toBe(201)
    expect(state.dispatchJobs[0]).toMatchObject({ job_type: 'submit_tmall_material_test', assigned_machine_id: 'machine-1' })
    expect(JSON.parse(state.dispatchJobs[0].required_capabilities_json)).toEqual(['submit_tmall_material_test'])
    expect(JSON.parse(state.dispatchJobs[0].payload_json).submit_plan.assets.map((asset: AssetRow) => asset.asset_uid)).toEqual(['asset-source-1', 'asset-source-2', 'asset-ai-1', 'asset-ai-3'])
  })

  it('reuses one logical submit job when the same batch is submitted to another machine', async () => {
    const { state, operatorCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'
    state.machines.push({ ...state.machines[0], id: 2, machine_id: 'machine-2', machine_name: 'Machine 2' })

    const first = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    const second = await fetchWorker(submitRequest(operatorCookie, 'machine-2'), fakeEnv(state))

    expect(first.status).toBe(201)
    expect(second.status).toBe(200)
    expect(state.dispatchJobs).toHaveLength(1)
    expect(state.dispatchJobs[0]).toMatchObject({
      idempotency_key: 'submit_tmall_material_test:batch-1',
      assigned_machine_id: 'machine-1',
    })
  })

  it('blocks a canonical submit while a legacy machine-scoped submit job is active', async () => {
    const { state, operatorCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'
    state.machines.push({ ...state.machines[0], id: 2, machine_id: 'machine-2', machine_name: 'Machine 2' })
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-legacy-submit',
      job_type: 'submit_tmall_material_test',
      status: 'running',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      idempotency_key: 'submit_tmall_material_test:batch-1:machine-1',
    }))

    const response = await fetchWorker(submitRequest(operatorCookie, 'machine-2'), fakeEnv(state))
    const body = await response.json() as { code?: string }

    expect(response.status).toBe(409)
    expect(body.code).toBe('batch_submit_active')
    expect(state.dispatchJobs).toHaveLength(1)
  })

  it('requeues terminal submit jobs with a fresh submit plan instead of returning the old job unchanged', async () => {
    const { state, operatorCookie } = await baseState()
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-old-submit',
      job_type: 'submit_tmall_material_test',
      status: 'terminal_failed',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      priority: 40,
      attempt_count: 1,
      max_attempts: 1,
      idempotency_key: 'submit_tmall_material_test:batch-1',
      payload_json: JSON.stringify({
        submit_plan: {
          checkpoint_version: 1,
          batch_uid: 'batch-1',
          assets: [{ asset_uid: 'asset-ai-1', style_id: 1, kind: 'ai' }],
        },
      }),
      result_json: JSON.stringify({ error: 'old failure' }),
    }))

    const response = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    const body = await response.json() as { job: DispatchJobRow; submit_plan: { assets: AssetRow[] } }

    expect(response.status).toBe(201)
    expect(body.job.job_uid).toBe('job-old-submit')
    expect(state.dispatchJobs).toHaveLength(1)
    expect(state.dispatchJobs[0]).toMatchObject({
      status: 'queued',
      attempt_count: 0,
      result_json: '{}',
    })
    expect(JSON.parse(state.dispatchJobs[0].payload_json).submit_plan.assets.map((asset: AssetRow) => asset.asset_uid)).toEqual(['asset-source-1', 'asset-source-2', 'asset-ai-1', 'asset-ai-3'])
    expect(body.submit_plan.assets.map((asset) => asset.asset_uid)).toEqual(['asset-source-1', 'asset-source-2', 'asset-ai-1', 'asset-ai-3'])
  })

  it('blocks repeat submit after the batch has already been submitted', async () => {
    const { state, operatorCookie } = await baseState()
    state.batches[0].status = 'submitted'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'

    const response = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    const body = await response.json() as { error: string }

    expect(response.status).toBe(409)
    expect(body.error).toContain('already been submitted')
    expect(state.dispatchJobs).toHaveLength(0)
  })

  it('rejects review decisions on already submitted batches without reopening review state', async () => {
    const { state, reviewerCookie } = await baseState()
    state.batches[0].status = 'submitted'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'submitted'

    const response = await fetchWorker(decisionRequest('asset-ai-1', 'rejected', reviewerCookie), fakeEnv(state))
    const body = await response.json() as { error: string }

    expect(response.status).toBe(409)
    expect(body.error).toContain('submitted')
    expect(state.batches[0].status).toBe('submitted')
    expect(state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')?.status).toBe('submitted')
    expect(state.approvalEvents).toHaveLength(0)
  })

  it('rejects manual assets, regeneration, generation, and mark-ready on submitted batches', async () => {
    const { state, reviewerCookie } = await baseState()
    state.batches[0].status = 'submitted'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'

    const manual = await fetchWorker(manualAssetRequest(reviewerCookie, 1, 'manual-after-submit'), fakeEnv(state))
    const regenerate = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ asset_uids: ['asset-ai-2'] }),
    }), fakeEnv(state))
    const regenerateRejected = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/regenerate-rejected', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({}),
    }), fakeEnv(state))
    const generate = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/generate', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
      body: JSON.stringify({ style_id: 1, source_asset_uid: 'asset-source-1', prompt_text: 'fresh prompt' }),
    }), fakeEnv(state))
    const ready = await fetchWorker(new Request('https://example.test/api/ai-image-batches/batch-1/mark-ready', {
      method: 'POST',
      headers: { cookie: reviewerCookie },
    }), fakeEnv(state))

    expect([manual.status, regenerate.status, regenerateRejected.status, generate.status, ready.status]).toEqual([409, 409, 409, 409, 409])
    expect(state.batches[0].status).toBe('submitted')
    expect(state.assets.some((asset) => asset.asset_uid === 'manual-after-submit')).toBe(false)
    expect(state.dispatchJobs).toHaveLength(0)
  })

  it('does not requeue a previously succeeded submit job even if the batch status drifted back to ready', async () => {
    const { state, operatorCookie } = await baseState()
    state.batches[0].status = 'ready_to_submit'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'approved'
    state.dispatchJobs.push(dispatchJob({
      job_uid: 'job-succeeded-submit',
      job_type: 'submit_tmall_material_test',
      status: 'succeeded',
      assigned_machine_id: 'machine-1',
      required_capabilities_json: JSON.stringify(['submit_tmall_material_test']),
      priority: 40,
      attempt_count: 1,
      max_attempts: 1,
      idempotency_key: 'submit_tmall_material_test:batch-1:machine-1',
      payload_json: JSON.stringify({ submit_plan: { batch_uid: 'batch-1', assets: [{ asset_uid: 'asset-ai-1', style_id: 1, kind: 'ai' }] } }),
      result_json: JSON.stringify({ status: 'created', submitted: 2 }),
    }))

    const response = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    const body = await response.json() as { error: string }

    expect(response.status).toBe(409)
    expect(body.error).toContain('already been submitted')
    expect(state.dispatchJobs).toHaveLength(1)
    expect(state.dispatchJobs[0]).toMatchObject({
      job_uid: 'job-succeeded-submit',
      status: 'succeeded',
      attempt_count: 1,
    })
  })

  it('blocks submit when any non-skipped style has no approved AI asset even if batch status is stale ready_to_submit', async () => {
    const { state, operatorCookie } = await baseState()
    state.batches[0].status = 'ready_to_submit'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-1')!.status = 'approved'
    state.assets.find((asset) => asset.asset_uid === 'asset-ai-3')!.status = 'rejected'

    const response = await fetchWorker(submitRequest(operatorCookie, 'machine-1'), fakeEnv(state))
    const body = await response.json() as { error: string }

    expect(response.status).toBe(409)
    expect(body.error).toContain('every non-skipped style')
    expect(state.dispatchJobs).toHaveLength(0)
  })
})

async function baseState(): Promise<{ state: State; reviewerCookie: string; viewerCookie: string; operatorCookie: string }> {
  const reviewerSession = 'sess_reviewer_task6'
  const viewerSession = 'sess_viewer_task6'
  const operatorSession = 'sess_operator_task6'
  const state: State = {
    users: [
      { id: 1, email: 'reviewer@example.com', name: 'Reviewer', status: 'active' },
      { id: 2, email: 'viewer@example.com', name: 'Viewer', status: 'active' },
      { id: 3, email: 'operator@example.com', name: 'Operator', status: 'active' },
    ],
    roles: [
      { id: 1, role_key: 'reviewer', name: 'Reviewer' },
      { id: 2, role_key: 'viewer', name: 'Viewer' },
      { id: 3, role_key: 'operator', name: 'Operator' },
    ],
    userRoles: [{ user_id: 1, role_id: 1 }, { user_id: 2, role_id: 2 }, { user_id: 3, role_id: 3 }],
    sessions: [
      { user_id: 1, session_hash: await sha256Hex(reviewerSession), expires_at: '2999-01-01T00:00:00.000Z', revoked_at: null },
      { user_id: 2, session_hash: await sha256Hex(viewerSession), expires_at: '2999-01-01T00:00:00.000Z', revoked_at: null },
      { user_id: 3, session_hash: await sha256Hex(operatorSession), expires_at: '2999-01-01T00:00:00.000Z', revoked_at: null },
    ],
    machines: [
      { id: 1, machine_id: 'machine-1', machine_name: 'Machine 1', owner_user_id: null, app_version: '1.0.0', fingerprint_hash: 'fp', capabilities_json: '["submit_tmall_material_test"]', auth_status: 'active', health: 'online_idle', current_job_id: null, last_seen_at: '2999-01-01T00:00:00.000Z', registered_at: '2026-01-01T00:00:00.000Z', updated_at: '2026-01-01T00:00:00.000Z' },
    ],
    batches: [{ id: 1, batch_uid: 'batch-1', local_instance_uid: 'local-1', local_run_id: 'run-1', title: 'Batch 1', status: 'pending_review', prompt_library_id: 1, prompt_version_set_json: '[]', source_machine_id: null, created_by: 1, created_at: '2026-01-01T00:00:00.000Z', updated_at: '2026-01-01T00:00:00.000Z' }],
    styles: [
      { id: 1, batch_uid: 'batch-1', style_code: 'style-1', item_id: 'item-1', skc_code: 'skc-1', category: 'cat', gender: 'girl', status: 'pending_review', missing_prompt_reason: '', source_summary_json: '{}', review_summary_json: '{}', submit_summary_json: '{}' },
      { id: 2, batch_uid: 'batch-1', style_code: 'style-2', item_id: 'item-2', skc_code: 'skc-2', category: 'cat', gender: 'girl', status: 'pending_review', missing_prompt_reason: '', source_summary_json: '{}', review_summary_json: '{}', submit_summary_json: '{}' },
      { id: 3, batch_uid: 'batch-1', style_code: 'style-3', item_id: 'item-3', skc_code: 'skc-3', category: 'cat', gender: 'girl', status: 'skipped', missing_prompt_reason: 'missing prompt', source_summary_json: '{}', review_summary_json: '{}', submit_summary_json: '{}' },
    ],
    assets: [
      asset(1, 'asset-source-1', 1, 'source', 'uploaded', '', null),
      asset(2, 'asset-ai-1', 1, 'ai', 'pending', 'Prompt 1', 'asset-source-1'),
      asset(3, 'asset-ai-2', 1, 'ai', 'rejected', 'Prompt 2', 'asset-source-1'),
      asset(4, 'asset-source-2', 2, 'source', 'uploaded', '', null),
      asset(5, 'asset-ai-3', 2, 'ai', 'pending', 'Prompt 3', 'asset-source-2'),
    ],
    approvalEvents: [],
    dispatchJobs: [],
    generationRequests: [],
    audits: [],
  }
  return {
    state,
    reviewerCookie: `cs_session=${reviewerSession}`,
    viewerCookie: `cs_session=${viewerSession}`,
    operatorCookie: `cs_session=${operatorSession}`,
  }
}

function asset(id: number, assetUid: string, styleId: number, kind: string, status: string, promptText: string, parentAssetUid: string | null): AssetRow {
  return {
    id,
    asset_uid: assetUid,
    batch_uid: 'batch-1',
    style_id: styleId,
    kind,
    status,
    object_key: `batches/batch-1/${kind}/${assetUid}.jpg`,
    filename: `${assetUid}.jpg`,
    content_hash: '',
    prompt_template_version_id: kind === 'ai' ? 100 + id : null,
    prompt_text: promptText,
    parent_asset_uid: parentAssetUid,
    generation_job_id: null,
    meta_json: '{}',
    created_at: '2026-01-01T00:00:00.000Z',
    updated_at: '2026-01-01T00:00:00.000Z',
  }
}

function dispatchJob(overrides: Partial<DispatchJobRow>): DispatchJobRow {
  return {
    id: 1,
    job_uid: 'job-1',
    batch_uid: 'batch-1',
    job_type: 'regenerate_ai_image',
    status: 'queued',
    requested_by: 1,
    assigned_machine_id: null,
    required_capabilities_json: JSON.stringify(['regenerate_ai_image']),
    priority: 50,
    attempt_count: 0,
    max_attempts: 1,
    idempotency_key: 'job-1',
    lease_id: null,
    lease_expires_at: null,
    payload_json: '{}',
    result_json: '{}',
    created_at: '2026-01-01T00:00:00.000Z',
    updated_at: '2026-01-01T00:00:00.000Z',
    ...overrides,
  }
}

function decisionRequest(assetUid: string, decision: string, cookie: string): Request {
  return new Request(`https://example.test/api/ai-image-batches/batch-1/assets/${assetUid}/decision`, {
    method: 'PATCH',
    headers: { cookie },
    body: JSON.stringify({ decision, note: `mark ${decision}` }),
  })
}

function submitRequest(cookie: string, machineId: string): Request {
  return new Request('https://example.test/api/ai-image-batches/batch-1/submit', {
    method: 'POST',
    headers: { cookie },
    body: JSON.stringify({ machine_id: machineId }),
  })
}

function manualAssetRequest(cookie: string, styleId: number, assetUid: string, kind = 'ai', status = 'approved'): Request {
  return new Request('https://example.test/api/ai-image-batches/batch-1/manual-assets', {
    method: 'POST',
    headers: { cookie },
    body: JSON.stringify({
      style_id: styleId,
      asset_uid: assetUid,
      kind,
      filename: 'manual.jpg',
      status,
      prompt_text: 'Manual prompt',
    }),
  })
}

function normalizeSql(sql: string): string {
  return sql.replace(/\s+/g, ' ').trim().toLowerCase()
}

function result(changes: number, lastRowId = 0): D1Result {
  return { success: true, meta: { changes, last_row_id: lastRowId } } as D1Result
}

function stringOrNull(value: unknown): string | null {
  return typeof value === 'string' && value ? value : null
}

function numberOrNull(value: unknown): number | null {
  return typeof value === 'number' ? value : null
}
