#!/usr/bin/env node
import { spawnSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { parseArgs } from 'node:util'

import { pickHitFromFit, resolveCapabilityFit } from '../app/agent-worker/src/capabilityBroker.mjs'

const PY_GENERATE_CASES = String.raw`
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] if "__file__" in globals() else Path.cwd()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import adapter_loader
from core.agent.capabilities.script_profiles import build_script_capability_profile, profile_hash
from core.agent.capabilities.scripts import capture_installed_task_execution_snapshot


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _json_ready(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): _json_ready(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(v) for v in value]
    return value


def _safe_default(param):
    pid = str(param.get("id") or "param")
    if "default" in param and param.get("default") not in (None, ""):
        value = param.get("default")
        text = str(value).lower()
        if "/users/" not in text and "authorization" not in text and "bearer " not in text and "cookie" not in text:
            return value
    ptype = str(param.get("type") or "").lower()
    options = param.get("options") if isinstance(param.get("options"), list) else []
    if ptype in {"radio", "select"} and options:
        for opt in options:
            if isinstance(opt, dict) and opt.get("value") not in (None, ""):
                return opt.get("value")
    if ptype == "number":
        return int(param.get("min") or 1)
    if ptype == "checkbox":
        return []
    if ptype in {"date_range", "week_range", "month_range"}:
        return {"start": "2026-01-01", "end": "2026-01-07"}
    if ptype in {"file_excel", "file", "file_csv"}:
        return f"/tmp/crawshrimp-dry-run-{pid}.xlsx"
    if ptype in {"file_images"}:
        return [f"/tmp/crawshrimp-dry-run-{pid}.png"]
    if ptype in {"file_zip"}:
        return [f"/tmp/crawshrimp-dry-run-{pid}.zip"]
    if ptype == "directory":
        return f"/tmp/crawshrimp-dry-run-{pid}"
    return f"__dry_run__{pid}"


def _dry_params(params_schema):
    params = {}
    for param in params_schema or []:
        if not isinstance(param, dict):
            continue
        pid = str(param.get("id") or "")
        if not pid:
            continue
        if param.get("required") or "default" in param:
            params[pid] = _safe_default(param)
    return params


def _prompt(adapter, task, profile):
    adapter_name = str(_get(adapter, "name") or _get(adapter, "id") or "")
    task_name = str(_get(task, "name") or _get(task, "id") or "")
    purpose = str(profile.get("purpose_summary") or task_name)
    actions = "、".join(profile.get("supported_actions") or [])
    entities = "、".join(profile.get("supported_entities") or [])
    return f"请帮我用{adapter_name}的「{task_name}」完成：{purpose}。目标动作：{actions}；对象：{entities}。"


cases = []
for adapter in adapter_loader.scan_all() or []:
    adapter_id = str(_get(adapter, "id") or "")
    for task in _get(adapter, "tasks", []) or []:
        task_id = str(_get(task, "id") or "")
        snapshot = capture_installed_task_execution_snapshot(adapter, task)
        profile = build_script_capability_profile(
            adapter,
            task,
            executable_files=dict(snapshot.executable_files),
            manifest_sha256=snapshot.manifest_sha256,
        )
        params_schema = _json_ready(_get(task, "params", []) or [])
        case = {
            "case_id": f"{adapter_id}/{task_id}",
            "user_text": _prompt(adapter, task, profile),
            "expected": {
                "adapter_id": adapter_id,
                "task_id": task_id,
                "capability_id": profile["capability_id"],
            },
            "intent": {
                "goal": profile.get("purpose_summary") or "",
                "platforms": profile.get("platform_aliases") or [adapter_id],
                "actions": profile.get("supported_actions") or ["operate"],
                "entities": [
                    {"type": item, "values": [], "confidence": 0.8}
                    for item in (profile.get("supported_entities") or ["web_task"])
                ],
                "outputs": profile.get("outputs") or [],
                "missing_inputs": [],
            },
            "dry_run_params": _dry_params(params_schema),
            "profile_summary": {
                "profile_hash": profile_hash(profile),
                "purpose_summary": profile.get("purpose_summary") or "",
                "supported_actions": profile.get("supported_actions") or [],
                "supported_entities": profile.get("supported_entities") or [],
                "required_inputs": [item.get("id") for item in profile.get("required_inputs") or []],
                "outputs": profile.get("outputs") or [],
            },
        }
        cases.append(case)

print(json.dumps({
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "execution_kind": "test_cases_only",
    "total_cases": len(cases),
    "cases": cases,
}, ensure_ascii=False, indent=2))
`

const PY_BATCH_RUN = String.raw`
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] if "__file__" in globals() else Path.cwd()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core import adapter_loader
from core.agent.capabilities import scripts as scripts_module
from core.agent.catalog_matrix import default_params_from_schema, required_param_ids
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class FakeRuntimeBridge:
    def __init__(self):
        self.prepared = []
        self.dispatched = []
        self.status_by_run = {}
        self.seq = 0

    async def prepare_run(self, adapter_id, task_id, params, task_execution_fingerprint):
        self.seq += 1
        prepared_id = f"full-dry-prepared-{self.seq}"
        payload = {
            "prepared_id": prepared_id,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "params": params,
            "task_execution_fingerprint": task_execution_fingerprint,
            "task_run_id": self.seq,
            "run_uid": f"full-dry-run-{self.seq}",
            "browser_binding_id": f"full-dry-binding-{self.seq}",
            "adapter_label": adapter_id,
            "task_label": task_id,
        }
        self.prepared.append(payload)
        return payload

    async def capture_approval_evidence(self, prepared_id):
        return {
            "evidence_hash": f"sha256:{prepared_id}",
            "artifact_hash": f"sha256:{prepared_id}",
            "url": "https://dry-run.example.test/",
            "captured_at": "2026-07-14T00:00:00+00:00",
        }

    async def dispatch_prepared_run(self, prepared_id):
        self.dispatched.append(prepared_id)
        run_id = f"instance::{prepared_id}"
        self.status_by_run[run_id] = "completed"
        return {
            "run_id": run_id,
            "run_uid": f"uid-{prepared_id}",
            "task_run_id": self.seq,
            "browser_binding_id": "full-dry-binding",
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def wait_run_terminal(self, runtime_handle, timeout=None):
        return {
            "run_id": (runtime_handle or {}).get("run_id") or "run",
            "run_uid": (runtime_handle or {}).get("run_uid") or "",
            "task_run_id": (runtime_handle or {}).get("task_run_id") or self.seq,
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    def get_run(self, run_id):
        status = self.status_by_run.get(run_id, "completed")
        return {
            "run_id": run_id,
            "status": status,
            "terminal": True,
            "success": True,
            "live": {"status": status},
            "logs": ["full catalog dry run"],
        }

    async def cancel_prepared_run(self, prepared_id, status="cancelled", error=""):
        return {"ok": True}


async def wait_for_approval(store, turn_id):
    for _ in range(100):
        approvals = [a for a in store.list_approvals_for_turn(turn_id) if a["state"] == "pending"]
        if approvals:
            return approvals[-1]
        await asyncio.sleep(0.01)
    raise TimeoutError("timed out waiting for approval")


async def main():
    payload = json.loads(sys.stdin.read())
    cases = payload.get("cases") or []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = AgentStore(root / "agent-runtime.db")
        bridge = FakeRuntimeBridge()
        service = AgentService(store, data_root=root, runtime_bridge=bridge, development_zone=True)
        service.script_execution_snapshot_provider = (
            lambda adapter, task: scripts_module.build_task_execution_snapshot(adapter, task)
        )
        session = service.create_session("auto", ModelRef(provider_id="dry-run", model_id="full-catalog"))
        turn = service.create_turn(session["session_id"], "full catalog script dry run", "auto", session["model_ref"])
        rows = []
        failures = []
        for index, case in enumerate(cases):
            expected = case.get("expected") or {}
            adapter_id = expected.get("adapter_id")
            task_id = expected.get("task_id")
            record = {
                "case_id": case.get("case_id"),
                "adapter_id": adapter_id,
                "task_id": task_id,
                "search_ok": False,
                "route_expected_in_top_hits": False,
                "inspect_ok": False,
                "params_ok": False,
                "approval_ok": False,
                "run_ok": False,
                "browser_workspace_request_ok": False,
                "error": "",
            }
            try:
                search = await service.execute_tool(
                    turn["turn_id"],
                    f"full-dry-search-{index}",
                    "scripts_search",
                    {"query": case.get("user_text") or "", "limit": 12},
                    f"idem-full-dry-search-{adapter_id}-{task_id}-{index}",
                )
                output = search.get("output") or {}
                top_hits = output.get("top_hits") or output.get("results") or []
                record["search_ok"] = bool(output.get("search_token"))
                record["route_expected_in_top_hits"] = any(
                    item.get("adapter_id") == adapter_id and item.get("task_id") == task_id
                    for item in top_hits
                )
                if not record["route_expected_in_top_hits"]:
                    raise AssertionError("expected script is not in top_hits")

                inspected = await service.execute_tool(
                    turn["turn_id"],
                    f"full-dry-inspect-{index}",
                    "scripts_inspect",
                    {
                        "search_token": output["search_token"],
                        "adapter_id": adapter_id,
                        "task_id": task_id,
                    },
                    f"idem-full-dry-inspect-{adapter_id}-{task_id}-{index}",
                )
                inspect_output = inspected.get("output") or {}
                ref = inspect_output.get("capability_ref")
                if not ref:
                    raise AssertionError("missing capability_ref")
                record["inspect_ok"] = True
                params_schema = inspect_output.get("params") or []
                params = default_params_from_schema(params_schema)
                params.update(case.get("dry_run_params") or {})
                missing = [param for param in required_param_ids(params_schema) if param not in params]
                if missing:
                    raise AssertionError(f"missing dry-run params: {missing}")
                record["params_ok"] = True

                pending = asyncio.create_task(
                    service.execute_tool(
                        turn["turn_id"],
                        f"full-dry-run-{index}",
                        "scripts_run",
                        {"capability_ref": ref, "params": params},
                        f"idem-full-dry-run-{adapter_id}-{task_id}-{index}",
                    )
                )
                approval = await wait_for_approval(store, turn["turn_id"])
                record["approval_ok"] = bool(approval.get("approval_id"))
                events = store.list_events(turn["turn_id"], 0)
                record["browser_workspace_request_ok"] = any(
                    (event.get("type") or event.get("event_type")) == "browser_workspace_request"
                    for event in events
                )
                await service.decide_approval(approval["approval_id"], "allow_once")
                result = await asyncio.wait_for(pending, timeout=5)
                run_output = result.get("output") or {}
                record["run_ok"] = bool(run_output.get("success") and run_output.get("terminal") and run_output.get("run_ref"))
                if not record["run_ok"]:
                    raise AssertionError(f"dry-run did not reach terminal success: {run_output}")
            except Exception as exc:
                record["error"] = str(exc)
                failures.append(f"{adapter_id}/{task_id}: {exc}")
            rows.append(record)
        service.close()
    print(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "execution_kind": "full_catalog_fake_runtime_dry_run",
        "total_cases": len(cases),
        "search_ok": sum(1 for row in rows if row["search_ok"]),
        "route_expected_in_top_hits": sum(1 for row in rows if row["route_expected_in_top_hits"]),
        "inspect_ok": sum(1 for row in rows if row["inspect_ok"]),
        "params_ok": sum(1 for row in rows if row["params_ok"]),
        "approval_ok": sum(1 for row in rows if row["approval_ok"]),
        "run_ok": sum(1 for row in rows if row["run_ok"]),
        "browser_workspace_request_ok": sum(1 for row in rows if row["browser_workspace_request_ok"]),
        "failures": failures,
        "rows": rows,
    }, ensure_ascii=False, indent=2))


asyncio.run(main())
`

function runPython(source, input = '') {
  const child = spawnSync('python', ['-c', source], {
    cwd: process.cwd(),
    input,
    encoding: 'utf8',
    maxBuffer: 200 * 1024 * 1024,
  })
  if (child.status !== 0) {
    throw new Error(`python helper failed\nSTDOUT:\n${child.stdout}\nSTDERR:\n${child.stderr}`)
  }
  return child.stdout
}

function parseCli() {
  return parseArgs({
    options: {
      'write-cases': { type: 'string' },
      cases: { type: 'string' },
      'write-report': { type: 'string' },
    },
    allowPositionals: false,
  }).values
}

function summarizeSensitiveLeaks(value) {
  return /\/Users\/|authorization|bearer |cookie/i.test(JSON.stringify(value))
}

const options = parseCli()

if (options['write-cases']) {
  const casesPayload = JSON.parse(runPython(PY_GENERATE_CASES))
  if (casesPayload.total_cases < 60) {
    throw new Error(`expected full catalog cases, got ${casesPayload.total_cases}`)
  }
  if (summarizeSensitiveLeaks(casesPayload)) {
    throw new Error('generated test cases contain sensitive text')
  }
  writeFileSync(options['write-cases'], `${JSON.stringify(casesPayload, null, 2)}\n`)
  if (!options['write-report']) {
    console.log(JSON.stringify({
      generated_cases: casesPayload.total_cases,
      path: options['write-cases'],
    }, null, 2))
    process.exit(0)
  }
}

if (!options.cases) {
  throw new Error('missing --cases when --write-report is requested')
}

const casesPayload = JSON.parse(readFileSync(options.cases, 'utf8'))
const gatewayReport = JSON.parse(runPython(PY_BATCH_RUN, JSON.stringify(casesPayload)))

const brokerRows = []
const brokerFailures = []
for (const row of gatewayReport.rows || []) {
  const testCase = (casesPayload.cases || []).find(item => item.case_id === row.case_id)
  if (!testCase || row.error) {
    continue
  }
  try {
    const searchLike = {
      top_hits: [
        {
          adapter_id: row.adapter_id,
          task_id: row.task_id,
          capability_atom: {
            capability_id: testCase.expected.capability_id,
            platform_atoms: testCase.intent.platforms,
            action_atoms: testCase.intent.actions,
            object_atoms: (testCase.intent.entities || []).map(item => item.type),
            output_atoms: testCase.intent.outputs,
            risk: 'L2',
          },
          capability_profile: {
            capability_id: testCase.expected.capability_id,
            platform_aliases: testCase.intent.platforms,
            supported_actions: testCase.intent.actions,
            supported_entities: (testCase.intent.entities || []).map(item => item.type),
            outputs: testCase.intent.outputs,
            purpose_summary: testCase.profile_summary.purpose_summary,
            risk: 'L2',
          },
        },
      ],
    }
    const fit = resolveCapabilityFit(testCase.intent, searchLike)
    const hit = pickHitFromFit(searchLike, fit)
    const ok = fit.fit === 'fully_satisfies'
      && hit
      && hit.adapter_id === row.adapter_id
      && hit.task_id === row.task_id
    if (!ok) {
      throw new Error(`broker selected ${fit.capability_id || '<none>'} fit=${fit.fit}`)
    }
    brokerRows.push({
      case_id: row.case_id,
      fit: fit.fit,
      capability_id: fit.capability_id,
      reason: fit.reason,
    })
  } catch (error) {
    brokerFailures.push(`${row.case_id}: ${error.message}`)
  }
}

const report = {
  ...gatewayReport,
  ai_broker_route_ok: brokerRows.length,
  ai_broker_failures: brokerFailures,
  ai_broker_rows: brokerRows,
}

if (options['write-report']) {
  writeFileSync(options['write-report'], `${JSON.stringify(report, null, 2)}\n`)
}
console.log(JSON.stringify({
  total_cases: report.total_cases,
  route_expected_in_top_hits: report.route_expected_in_top_hits,
  run_ok: report.run_ok,
  ai_broker_route_ok: report.ai_broker_route_ok,
  failures: report.failures.length,
  ai_broker_failures: report.ai_broker_failures.length,
}, null, 2))

if (report.failures.length || report.ai_broker_failures.length) {
  process.exitCode = 1
}
