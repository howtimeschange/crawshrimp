import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.models import AdapterManifest, TaskDefinition


class PreparedRuntimeBridge:
    def __init__(self):
        self.prepared = []
        self.evidence = []
        self.dispatched = []
        self.cancelled = []
        self.dispatch_error = None
        self.terminal = asyncio.Event()
        self.terminal_payload = {"status": "completed", "success": True, "terminal": True}

    async def prepare_run(self, adapter_id, task_id, params):
        descriptor = {
            "prepared_id": f"prepared-{len(self.prepared) + 1}",
            "run_uid": "run_uid_1",
            "task_run_id": 41,
            "browser_binding_id": "binding-1",
            "runtime_generation": "runtime-gen-1",
            "target_generation": 7,
            "adapter_label": "Temu",
            "task_label": "商品数据",
        }
        self.prepared.append((adapter_id, task_id, dict(params or {}), descriptor))
        return descriptor

    async def capture_approval_evidence(self, prepared_id):
        payload = {
            "evidence_hash": "sha256:evidence-1",
            "evidence_url": "/agent/evidence/evidence-1.png",
            "url": "https://agentseller.temu.com/goods",
            "captured_at": "2026-07-13T00:00:00+00:00",
        }
        self.evidence.append((prepared_id, payload))
        return payload

    async def dispatch_prepared_run(self, prepared_id):
        self.dispatched.append(prepared_id)
        if self.dispatch_error is not None:
            raise self.dispatch_error
        return {"run_id": "runtime-run-1", "prepared_id": prepared_id}

    async def wait_run_terminal(self, runtime_handle, signal=None):
        await self.terminal.wait()
        return dict(self.terminal_payload)

    async def cancel_prepared_run(self, prepared_id, status="cancelled", error="cancelled"):
        self.cancelled.append((prepared_id, status, error))
        return {"ok": True}


class LegacyRuntimeBridge:
    def __init__(self):
        self.start_calls = []

    async def start_run(self, adapter_id, task_id, params):
        self.start_calls.append((adapter_id, task_id, dict(params or {})))
        return {"run_id": "legacy-run-1"}

    def get_run(self, run_id):
        return {"run_id": run_id, "status": "running"}

    def control(self, run_id, action):
        return {"run_id": run_id, "action": action}


class AgentApprovalOrchestrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.bridge = PreparedRuntimeBridge()
        self.service = AgentService(self.store, runtime_bridge=self.bridge)
        self.session = self.service.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(self.session["session_id"], "run temu", "执行", self.session["model_ref"])
        self.store.transition_turn(self.turn["turn_id"], {"queued"}, "running", {})
        self.adapter = AdapterManifest(
            id="temu",
            name="Temu",
            entry_url="https://agentseller.temu.com",
            tasks=[
                TaskDefinition(
                    id="goods_data",
                    name="商品数据",
                    script="goods.js",
                    params=[
                        {"id": "time_range", "label": "时间范围", "type": "text", "required": True},
                        {"id": "limit", "label": "条数", "type": "number", "default": 20},
                    ],
                )
            ],
        )

    def tearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    async def _capability_ref(self) -> str:
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            search = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-search",
                "scripts_search",
                {"query": "temu"},
                "idem-search",
            )
            inspect = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-inspect",
                "scripts_inspect",
                {
                    "search_token": search["output"]["search_token"],
                    "adapter_id": "temu",
                    "task_id": "goods_data",
                },
                "idem-inspect",
            )
        return inspect["output"]["capability_ref"]

    async def _wait_for_approval(self):
        for _ in range(50):
            with self.store._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM agent_approvals WHERE turn_id=? ORDER BY created_at ASC",
                    (self.turn["turn_id"],),
                ).fetchall()
            approvals = [self.store._approval_from_row(row) for row in rows]
            if approvals:
                return approvals[0]
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for prepared approval")

    async def test_scripts_run_waits_for_exact_approval_before_dispatch_and_terminal_success(self):
        ref = await self._capability_ref()

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run",
                )
            )
            approval = await self._wait_for_approval()

        self.assertEqual(self.bridge.prepared[0][0:3], ("temu", "goods_data", {"time_range": "近7日", "limit": 20}))
        self.assertEqual(self.bridge.evidence[0][0], "prepared-1")
        self.assertEqual(self.bridge.dispatched, [])
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_approval")
        self.assertFalse(pending.done())
        self.assertEqual(approval["canonical_tool"], "scripts.run")
        self.assertEqual(approval["browser_binding_id"], "binding-1")
        self.assertEqual(approval["runtime_generation"], "runtime-gen-1")
        self.assertEqual(approval["target_generation"], 7)
        self.assertEqual(approval["evidence_hash"], "sha256:evidence-1")

        decided = await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(decided["state"], "consumed")
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "running")
        self.assertFalse(pending.done())

        self.bridge.terminal.set()
        result = await asyncio.wait_for(pending, timeout=1)

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output"]["status"], "completed")
        self.assertTrue(result["output"]["success"])
        self.assertEqual(result["output"]["run_ref"], self.store.get_run_ref_by_tool_call("call-run")["run_ref"])
        self.assertEqual(self.store.get_tool_call("call-run")["status"], "completed")

    async def test_reject_cancels_prepared_run_without_dispatch(self):
        ref = await self._capability_ref()

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-reject",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-reject",
                )
            )
            approval = await self._wait_for_approval()

        decided = await self.service.decide_approval(approval["approval_id"], "reject")

        self.assertEqual(decided["state"], "rejected")
        self.assertEqual(self.bridge.dispatched, [])
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "rejected", "approval_rejected")])
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(pending, timeout=1)
        self.assertEqual(self.store.get_tool_call("call-run-reject")["status"], "failed")

    async def test_scripts_run_fails_closed_when_runtime_bridge_lacks_prepared_interface(self):
        ref = await self._capability_ref()
        legacy_bridge = LegacyRuntimeBridge()
        self.service.runtime_bridge = legacy_bridge

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            with self.assertRaisesRegex(RuntimeError, "prepared runtime bridge"):
                await self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-legacy",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-legacy",
                )

        self.assertEqual(legacy_bridge.start_calls, [])
        self.assertEqual(self.store.get_tool_call("call-run-legacy")["status"], "failed")

    async def test_allow_dispatch_failure_compensates_intent_waiter_and_reserved_run_ref(self):
        ref = await self._capability_ref()
        self.bridge.dispatch_error = RuntimeError("dispatch exploded")

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-dispatch-fail",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-dispatch-fail",
                )
            )
            approval = await self._wait_for_approval()

        with self.assertRaisesRegex(RuntimeError, "prepared dispatch failed"):
            await self.service.decide_approval(approval["approval_id"], "allow_once")

        with self.assertRaisesRegex(RuntimeError, "dispatch exploded"):
            await asyncio.wait_for(pending, timeout=1)

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "failed")
        self.assertIn("dispatch exploded", intent["terminal_reason"])
        self.assertEqual(self.store.get_run_ref_by_tool_call("call-run-dispatch-fail")["state"], "failed")
        self.assertEqual(self.store.get_tool_call("call-run-dispatch-fail")["status"], "failed")
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])

        with self.assertRaises(Exception):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])
