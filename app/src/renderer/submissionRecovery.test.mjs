import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'
import { computed, reactive, ref } from 'vue'

function loadFlow(viewName, start, end, exported, context) {
  const view = readFileSync(new URL(`./views/${viewName}.vue`, import.meta.url), 'utf8')
  const startAt = view.indexOf(start)
  const endAt = view.indexOf(end, startAt)
  assert.ok(startAt >= 0 && endAt > startAt)
  return vm.runInNewContext(`${view.slice(startAt, endAt)}\n({ ${exported.join(', ')} })`, context)
}

const ignore = () => {}
const plain = value => JSON.parse(JSON.stringify(value))

test('a queued submission cannot finish or sync using a previous run on the same instance', async () => {
  const older = { id: 7, status: 'done', records_count: 12 }
  const requestId = 'request-new'
  const finished = { id: 8, status: 'done', records_count: 3, queued_request_id: requestId }
  const polls = [
    { live: { status: 'done', run_id: 7 }, last_run: older, queue: [{ request_id: requestId }] },
    { live: null, last_run: { ...finished, status: 'running' } },
    { live: { status: 'running', run_id: 9, queued_request_id: 'request-newer' }, last_run: finished },
  ]
  const displayed = []
  const statusRequests = []
  const api = {
    updateTaskInstance: ignore,
    runTaskInstance: async () => ({ ok: true, status: 'queued', queued_request_id: requestId }),
    getTaskStatus: async (_adapter, _task, instance, request) => {
      statusRequests.push([instance, request])
      if (!polls.length) context.runAbortToken += 1
      return polls.shift() || {}
    },
    getTaskLogs: async () => ({ logs: [] }),
  }
  const context = {
    window: { cs: api }, console,
    props: { adapterId: 'bala-ai-video-assistant', task: { task_id: 'bala_ai_face_background_generate' } },
    resolveCurrentTabId: async () => '', ensureTaskInstanceForRun: async () => 'same-instance',
    runAbortToken: 1, currentRunId: null, logs: ref([]),
    ref, now: () => '00:00', emit: ignore, scrollToBottom: ignore, setTimeout: callback => callback(),
    isTaskActiveStatus: status => ['queued', 'running'].includes(status),
    applyLocalLiveStatus: status => displayed.push(status),
  }
  const { startTaskRun } = loadFlow('TaskRunner', 'async function startTaskRun(', 'function scrollToBottom()', ['startTaskRun'], context)
  const result = await startTaskRun({}, '等待任务回执')
  assert.equal(result.run_id, finished.id)
  assert.equal(result.records, 3)
  assert.deepEqual(statusRequests, Array.from({ length: 3 }, () => ['same-instance', requestId]))
  assert.deepEqual(displayed.map(({ status, run_id }) => [status, run_id]), [
    ['queued', null], ['running', 8], ['done', 8],
  ])
})

function memoryStorage() {
  const values = new Map()
  return {
    getItem: key => values.get(key) || null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  }
}

function imageWorkbench(storage, api, received) {
  const job = { job_uid: 'job-image', title: '任务' }
  const dialog = reactive({
    open: true, submitting: false, modelId: 'fixture', referenceImagePaths: [],
    prompts: [{ title: '主图', prompt: 'First prompt', count: 2 }, { title: '细节', prompt: 'Second prompt', count: 3 }],
  })
  const context = {
    window: { localStorage: storage, cs: api },
    pendingBatchSubmission: ref(null), BATCH_SUBMISSION_STORAGE_KEY: 'pending-image',
    batchGenerationDialog: dialog,
    generating: ref(false), connectionNotice: ref(''), batchConfigMessage: ref(''), inputImportBusy: ref(false),
    selectedResults: new Set(), batchPromptCards: computed(() => dialog.prompts),
    assertAdvancedJsonValid: ignore, formSnapshot: () => ({ title: '任务' }),
    serializeInputs: () => ({}), inputStateFromParams: () => ({}),
    ensureCurrentTask: async () => job, generatingJobUid: ref(''), generatingSnapshot: ref(null),
    buildBatchJobPayload: () => ({}), form: { title: '任务' },
    activeJobUid: ref(job.job_uid), currentJob: ref(job), upsertJob: item => received.push(item),
    logs: ref([]), errorMessage: ref(''), compactPane: ref(''), batchNanoBanana: ref(false),
    normalizeBatchPromptCount: count => count, normalizeGenerateError: error => error.message,
    hasActiveRuns: () => false, retainSubmittedTaskInputs: ignore, closeBatchPromptLibraryPicker: ignore,
    persistWorkbenchState: ignore, batchSettingsFromForm: snapshot => ({ modelId: snapshot.modelId }),
    createBatchPromptCard: card => ({ ...card }), restoredBatchDraftUid: '',
    mainPaths: () => [], refreshImagePreview: ignore,
  }
  context.pendingBatchConfirmation = computed(() => context.pendingBatchSubmission.value?.rejectionMessage
    ? null : context.pendingBatchSubmission.value)
  context.openBatchGenerationDialog = () => { context.batchGenerationDialog.open = true }
  const flow = loadFlow('AiImageWorkbench', 'async function submitBatchGeneration()', 'async function generate()', [
    'submitBatchGeneration', 'readPendingBatchSubmission', 'resumePendingBatchSubmission', 'startNewBatchSubmission',
  ], context)
  context.pendingBatchSubmission.value = flow.readPendingBatchSubmission()
  return { ...flow, dialog: context.batchGenerationDialog, pending: context.pendingBatchSubmission }
}

test('image workbench reloads an unacknowledged batch, reuses the snapshot, and changes ID only for a new batch', async () => {
  const storage = memoryStorage()
  const submissions = []
  const acceptedJobs = []
  let persisted = null
  let lostBeforeWrite = true
  let lostAfterWrite = false
  const api = {
    getAiImageJob: async () => persisted || { job_uid: 'job-image', status: 'draft' },
    batchRunAiImageJob: async (uid, payload) => {
      assert.equal(uid, 'job-image')
      assert.deepEqual(plain(payload), JSON.parse(storage.getItem('pending-image')).payload)
      submissions.push(plain(payload))
      if (lostBeforeWrite) throw Error('connection interrupted')
      persisted = { job_uid: uid, summary: { runs: [{ request_uid: payload.request_uid }] } }
      if (lostAfterWrite) throw Error('acknowledgment lost')
      return { accepted: true, job: persisted }
    },
  }
  const firstWindow = imageWorkbench(storage, api, acceptedJobs)
  await firstWindow.submitBatchGeneration()
  assert.match(firstWindow.dialog.error, /connection interrupted/)
  const reloaded = imageWorkbench(storage, api, acceptedJobs)
  await reloaded.resumePendingBatchSubmission()
  assert.equal(reloaded.dialog.open, true)
  assert.equal(submissions.length, 1)
  lostBeforeWrite = false
  lostAfterWrite = true
  await reloaded.submitBatchGeneration()
  assert.deepEqual(submissions[0], submissions[1])

  const afterWrite = imageWorkbench(storage, api, acceptedJobs)
  await afterWrite.resumePendingBatchSubmission()
  assert.equal(afterWrite.pending.value, null)
  assert.equal(afterWrite.dialog.open, false)
  assert.equal(submissions.length, 2)
  assert.equal(acceptedJobs.length, 1)

  lostBeforeWrite = true
  await afterWrite.submitBatchGeneration()
  afterWrite.startNewBatchSubmission()
  assert.deepEqual(plain(afterWrite.dialog.prompts), submissions[2].prompts)
  lostBeforeWrite = false
  lostAfterWrite = false
  await afterWrite.submitBatchGeneration()
  assert.notEqual(submissions[2].request_uid, submissions[3].request_uid)
  assert.equal(afterWrite.pending.value, null)
})

test('an explicit image batch rejection makes all original prompts editable and keeps the draft after reload', async () => {
  const storage = memoryStorage()
  const submissions = []
  const api = {
    getAiImageJob: async () => { throw Error('明确拒绝后无需查询回执') },
    batchRunAiImageJob: async (_uid, payload) => {
      submissions.push(plain(payload))
      if (submissions.length === 1) return { accepted: false, rejected: true, message: '模型连接已变更，请核对配置' }
      return { accepted: true, job: { job_uid: 'job-image' } }
    },
  }
  const first = imageWorkbench(storage, api, [])
  await first.submitBatchGeneration()
  assert.match(first.dialog.error, /核对配置/)
  assert.deepEqual(plain(first.dialog.prompts), submissions[0].prompts)
  assert.equal(first.dialog.expectedConnectionVersion, '')

  const reloaded = imageWorkbench(storage, api, [])
  await reloaded.resumePendingBatchSubmission()
  assert.equal(reloaded.dialog.open, true)
  assert.match(reloaded.pending.value.rejectionMessage, /核对配置/)
  assert.deepEqual(plain(reloaded.dialog.prompts), submissions[0].prompts)
  reloaded.dialog.prompts[0].prompt = 'Corrected prompt'
  await reloaded.submitBatchGeneration()
  assert.notEqual(submissions[1].request_uid, submissions[0].request_uid)
  assert.equal(submissions[1].prompts[0].prompt, 'Corrected prompt')
  assert.deepEqual(submissions[1].prompts[1], submissions[0].prompts[1])
  assert.equal(reloaded.pending.value, null)
})

for (const code of ['PATH_CAPABILITY_INVALID', 'PATH_CAPABILITY_EXPIRED']) {
  test(`video workbench recovers ${code} with fresh file and directory grants and the original ID`, async () => {
    const storage = memoryStorage()
    const original = {
      requestUid: 'original-video', payload: {
        prompt: 'fixture', outputDirToken: 'old-directory',
        assets: [{ role: 'video_url', fileToken: 'old-file' }],
      },
    }
    storage.setItem('pending-video', JSON.stringify(original))
    const accepted = []
    const calls = []
    const context = {
      window: { localStorage: storage, cs: {
        lookupAiVideoSubmission: async request => {
          calls.push(['lookup', request])
          return { ok: true, data: { job: null } }
        },
        createAiVideoJob: async payload => {
          calls.push(['submit', plain(payload)])
          if (payload.outputDirToken === 'old-directory') {
            return { ok: false, error: { code, message: '路径授权失效' } }
          }
          return { ok: true, data: { job: { id: 'video-1', requestUid: payload.requestUid } } }
        },
        selectAiVideoDirectory: async options => {
          assert.equal(options.scope, 'output')
          return { directoryToken: 'new-directory' }
        },
        selectAiVideoMedia: async options => {
          assert.equal(options.mediaKind, 'video')
          return { items: [{ fileToken: 'new-file' }] }
        },
      } },
      submissionStorageKey: 'pending-video', pendingSubmission: ref(original), submitting: ref(false),
      formError: ref(''), activeMeta: ref(null), isPathCapabilityError: error => error.code === code,
      upsertJob: job => accepted.push(job), editingDraftJobId: ref(''), statusFilter: ref(''),
      isCompact: ref(false), reloadJobs: ignore, jobs: ref([{ id: 'video-1' }]),
      normalizeSelectedAsset: asset => asset,
    }
    const flow = loadFlow('AiVideoGenerationWorkbench', 'function requestUid()', 'function upsertJob(', [
      'submitJob', 'readPendingSubmission',
    ], context)
    await flow.submitJob()
    assert.equal(flow.readPendingSubmission().reauthorize, true)
    assert.match(context.formError.value, /再用原请求号继续/)
    context.pendingSubmission.value = flow.readPendingSubmission()
    await flow.submitJob()
    const replacement = calls.at(-1)[1]
    assert.deepEqual(calls.map(([kind]) => kind), ['lookup', 'submit', 'lookup', 'lookup', 'submit'])
    assert.equal(replacement.requestUid, original.requestUid)
    assert.equal(replacement.outputDirToken, 'new-directory')
    assert.deepEqual(replacement.assets, [{ role: 'video_url', fileToken: 'new-file' }])
    assert.equal(accepted[0].id, 'video-1')
    assert.equal(flow.readPendingSubmission(), null)
  })
}
