import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import vm from 'node:vm'
import { reactive, ref, watch } from 'vue'
import { summarizePrecheckRows } from './utils/precheckSummary.js'

const view = fs.readFileSync(new URL('./views/TaskRunner.vue', import.meta.url), 'utf8')
const flow = view.slice(view.indexOf('async function inspectPlanOutput'), view.indexOf('async function runTaskAndSyncOdps'))

function createRunner(artifacts, options = {}) {
  const runCalls = []
  const readCalls = []
  const current = reactive({ input_file: { path: 'A.xlsx' }, mode: 'current', shop_url: 'https://a.invalid' })
  const plan = Promise.withResolvers()
  const planStarted = Promise.withResolvers()
  const buildRunParams = overrides => JSON.parse(JSON.stringify({ ...current, ...overrides }))
  const context = {
    window: { cs: {
      getTaskInstance: async uid => {
        assert.equal(uid, 'precheck-instance')
        return { artifacts }
      },
      readExcel: async file => {
        readCalls.push(file)
        return { rows: [{ 状态: file.startsWith('ready') ? 'ready_for_live' : 'invalid' }] }
      },
    } },
    watch, summarizePrecheckRows, buildRunParams,
    isRunning: ref(false),
    autoPrecheckFlow: ref(true),
    taskParams: ref([]),
    executeModeParam: ref({ options: [{ value: 'plan' }, { value: options.mode || 'live' }] }),
    runStage: ref(''),
    lastResult: ref(null),
    logs: ref([]),
    currentRunId: null,
    runAbortToken: 1,
    props: { instanceUid: 'precheck-instance' },
    resetRunUi() {},
    scrollToBottom() {},
    now: () => '00:00',
    prepareRunParams: async overrides => buildRunParams(overrides),
    resolveCurrentTabId: async () => 'target-tab',
    startTaskRun: async (params, _message, precheck) => {
      runCalls.push({ params, precheck })
      if (precheck.stage === 'plan') {
        planStarted.resolve()
        return plan.promise
      }
      precheck.assertUnchanged()
      return { status: 'done', run_id: 3, instance_uid: 'precheck-instance' }
    },
    finishRun: async (_result, options) => {
      context.lastResult.value = options
    },
    finishRunAndSyncOdps() {},
  }
  const runTask = vm.runInNewContext(flow + '\nrunTask', context)
  const completePlan = () => plan.resolve({ status: 'done', run_id: 2, instance_uid: 'precheck-instance' })
  return { runTask, runCalls, readCalls, current, planStarted: planStarted.promise, completePlan, lastResult: context.lastResult }
}

for (const latestPasses of [true, false]) {
  test(`only the current plan decides live when the old workbook ${latestPasses ? 'fails' : 'passes'}`, async () => {
    const oldPath = latestPasses ? 'invalid-old.xlsx' : 'ready-old.xlsx'
    const newPath = latestPasses ? 'ready-current.xlsx' : 'invalid-current.xlsx'
    const runner = createRunner([
      { path: oldPath, meta: { run_id: 1 } },
      { path: newPath, meta: { run_id: 2 } },
    ], { mode: 'live_publish' })
    const run = runner.runTask()
    await runner.planStarted
    runner.completePlan()
    await run

    assert.deepEqual(runner.readCalls, [newPath])
    assert.equal(runner.runCalls.length, latestPasses ? 2 : 1)
    if (latestPasses) {
      const [plan, live] = runner.runCalls
      assert.equal(live.precheck.runId, 2)
      assert.equal(live.precheck.currentTabId, plan.precheck.currentTabId)
      assert.deepEqual(JSON.parse(JSON.stringify(live.params)), { ...plan.params, execute_mode: 'live_publish' })
    } else {
      assert.match(runner.lastResult.value.message, /预检未通过/)
    }
  })
}

test('a changed spreadsheet or store while validation is pending prevents the live request', async () => {
  const runner = createRunner([{ path: 'ready-current.xlsx', meta: { run_id: 2 } }])
  const run = runner.runTask()
  await runner.planStarted
  runner.current.input_file.path = 'B.xlsx'
  runner.current.shop_url = 'https://b.invalid'
  runner.completePlan()
  await run
  assert.equal(runner.runCalls.length, 1)
  assert.match(runner.lastResult.value.msg, /任务输入已变化/)
})

test('missing or ambiguous artifacts prevent live without reading any older workbook', async () => {
  const artifact = { path: 'ready-current.xlsx', meta: { run_id: 2 } }
  for (const artifacts of [[{ path: 'ready-old.xlsx', meta: { run_id: 1 } }], [artifact, { ...artifact, path: 'ready-other.xlsx' }]]) {
    const runner = createRunner(artifacts)
    const run = runner.runTask()
    await runner.planStarted
    runner.completePlan()
    await run
    assert.deepEqual(runner.readCalls, [])
    assert.equal(runner.runCalls.length, 1)
    assert.match(runner.lastResult.value.message, /重新预检/)
  }
})
