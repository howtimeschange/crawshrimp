#!/usr/bin/env node
import { spawnSync } from 'node:child_process'
import assert from 'node:assert/strict'
import { parseContinuationDecision, parseTaskIntent } from '../app/agent-worker/src/intentPlanner.mjs'
import { pickHitFromFit, resolveCapabilityFit } from '../app/agent-worker/src/capabilityBroker.mjs'

const PY_GATEWAY = String.raw`
import json
import tempfile
from pathlib import Path
import sys

from core import adapter_loader
from core.agent.capabilities.scripts import ScriptCapabilities
from core.agent.models import ModelRef
from core.agent.store import AgentStore

payload = json.loads(sys.stdin.read())
with tempfile.TemporaryDirectory() as tmp:
    store = AgentStore(Path(tmp) / "agent.db")
    session = store.create_session("auto", ModelRef(provider_id="dry-run", model_id="profile-routing"))
    scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)
    search = scripts.search(session["session_id"], payload["query"], limit=12)
    inspected = scripts.inspect(
        session["session_id"],
        search["search_token"],
        payload["expected_adapter_id"],
        payload["expected_task_id"],
    )
    print(json.dumps({"search": search, "inspect": inspected}, ensure_ascii=False))
`

function gatewaySearchInspect(scenario) {
  const child = spawnSync(
    'python',
    ['-c', PY_GATEWAY],
    {
      cwd: process.cwd(),
      input: JSON.stringify({
        query: scenario.query,
        expected_adapter_id: scenario.expected.adapter_id,
        expected_task_id: scenario.expected.task_id,
      }),
      encoding: 'utf8',
      maxBuffer: 20 * 1024 * 1024,
    },
  )
  if (child.status !== 0) {
    throw new Error(`gateway dry-run failed for ${scenario.name}\nSTDOUT:\n${child.stdout}\nSTDERR:\n${child.stderr}`)
  }
  return JSON.parse(child.stdout)
}

function defaultValueForParam(param) {
  if (Object.prototype.hasOwnProperty.call(param, 'default') && param.default !== undefined && param.default !== null && param.default !== '') {
    return param.default
  }
  if (param.type === 'number') return param.min ?? 1
  if (param.type === 'checkbox') return []
  if (param.type === 'date_range') return { start: '2026-01-01', end: '2026-01-07' }
  if (Array.isArray(param.options) && param.options.length) {
    const first = param.options.find(item => item && item.value !== undefined && item.value !== '')
    if (first) return first.value
  }
  return `__dry_run__${param.id}`
}

function buildDryRunParams(paramsSchema = [], feedback = {}) {
  const params = {}
  for (const param of paramsSchema) {
    const id = String(param.id || '')
    if (!id) continue
    if (Object.prototype.hasOwnProperty.call(feedback, id)) {
      params[id] = feedback[id]
    } else if (param.required || Object.prototype.hasOwnProperty.call(param, 'default')) {
      params[id] = defaultValueForParam(param)
    }
  }
  return params
}

const scenarios = [
  {
    name: 'semir-image-download',
    query: '帮我在森马云盘找款号 208326102205，下载这个款的模拍原图和平拍原图两个文件夹',
    expected: { adapter_id: 'semir-cloud-drive', task_id: 'batch_image_download', fit: 'fully_satisfies' },
    feedback: {
      cloud_path: '巴拉营运BU-商品//巴拉货控/02 产品上新模块/2-2 巴拉产品上新/',
      item_codes: '208326102205',
      mode: 'current',
    },
  },
  {
    name: 'temu-goods-export',
    query: '导出 Temu 近7天商品数据',
    expected: { adapter_id: 'temu', task_id: 'goods_data', fit: 'fully_satisfies' },
    feedback: { mode: 'new', time_range: 'last_7_days' },
  },
  {
    name: 'semir-download-plus-analysis-partial',
    query: '下载森马云盘款号 208326102205 的模拍原图，并自动生成主图评分报告',
    expected: { adapter_id: 'semir-cloud-drive', task_id: 'batch_image_download', fit: 'partially_satisfies' },
    feedback: {
      cloud_path: '巴拉营运BU-商品//巴拉货控/02 产品上新模块/2-2 巴拉产品上新/',
      item_codes: '208326102205',
    },
  },
]

const report = {
  execution_kind: 'dry_run_no_script_execution',
  scenarios: [],
}

for (const scenario of scenarios) {
  const gateway = gatewaySearchInspect(scenario)
  const intent = parseTaskIntent(scenario.query, { sessionId: 'dry-run-session', turnId: scenario.name })
  const fit = resolveCapabilityFit(intent, gateway.search)
  const hit = pickHitFromFit(gateway.search, fit)
  const params = buildDryRunParams(gateway.inspect.params || [], scenario.feedback)

  assert.equal(fit.fit, scenario.expected.fit, `${scenario.name}: fit`)
  assert.equal(fit.capability_id, `script:${scenario.expected.adapter_id}/${scenario.expected.task_id}`, `${scenario.name}: capability`)
  assert.ok(hit, `${scenario.name}: pickHitFromFit`)
  assert.equal(hit.adapter_id, scenario.expected.adapter_id, `${scenario.name}: adapter`)
  assert.equal(hit.task_id, scenario.expected.task_id, `${scenario.name}: task`)
  assert.ok(gateway.inspect.capability_ref, `${scenario.name}: inspect capability_ref`)
  assert.ok(gateway.inspect.capability_profile?.purpose_summary, `${scenario.name}: inspected profile`)
  assert.doesNotMatch(JSON.stringify(gateway.inspect.capability_profile), /\/Users\/|authorization|bearer |cookie/i, `${scenario.name}: no sensitive profile leak`)

  for (const required of (gateway.inspect.params || []).filter(item => item.required)) {
    assert.ok(Object.prototype.hasOwnProperty.call(params, required.id), `${scenario.name}: missing dry-run param ${required.id}`)
  }

  report.scenarios.push({
    name: scenario.name,
    user_text: scenario.query,
    intent: {
      goal: intent.goal,
      platforms: intent.platforms,
      actions: intent.actions,
      entities: intent.entities,
      missing_inputs: intent.missing_inputs,
    },
    fit,
    selected: { adapter_id: hit.adapter_id, task_id: hit.task_id },
    inspected_profile: {
      capability_id: gateway.inspect.capability_profile.capability_id,
      supported_actions: gateway.inspect.capability_profile.supported_actions,
      supported_entities: gateway.inspect.capability_profile.supported_entities,
      required_inputs: (gateway.inspect.capability_profile.required_inputs || []).map(item => item.id),
      outputs: gateway.inspect.capability_profile.outputs,
    },
    dry_run_would_call: {
      tool: 'scripts.run',
      capability_ref_present: Boolean(gateway.inspect.capability_ref),
      params,
      executed: false,
    },
  })
}

const pendingDecision = parseContinuationDecision('款号是 208326102205', {
  state: 'awaiting_input',
  missing_inputs: ['item_codes'],
})
assert.equal(pendingDecision.action, 'update_params')
assert.match(String(pendingDecision.params?.item_codes || ''), /208326102205/)
report.pending_feedback = pendingDecision

console.log(JSON.stringify(report, null, 2))
