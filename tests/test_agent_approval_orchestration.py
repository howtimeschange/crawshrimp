import asyncio
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.models import ApprovalStateConflict, ModelRef
from core.agent.capabilities.scripts import task_execution_fingerprint
from core.agent.service import AgentService, _public_params_summary
from core.agent.store import AgentStore
from core.models import AdapterManifest, TaskDefinition


class PreparedRuntimeBridge:
    def __init__(self):
        self.prepared = []
        self.evidence = []
        self.dispatched = []
        self.cancelled = []
        self.stopped = []
        self.recovered = []
        self.dispatch_error = None
        self.block_dispatch = False
        self.dispatch_entered = asyncio.Event()
        self.dispatch_release = asyncio.Event()
        self.terminal = asyncio.Event()
        self.terminal_payload = {"status": "completed", "success": True, "terminal": True}
        self.terminal_error = None
        self.recover_error = None
        self.next_descriptor_overrides = {}
        self.next_evidence_overrides = {}
        self.stop_error = None
        self.cancel_error = None
        self.actual_task_fingerprint = ""
        self.expected_task_fingerprints = []
        self.prepare_error = None

    async def prepare_run(self, adapter_id, task_id, params, expected_task_execution_fingerprint=""):
        if self.prepare_error is not None:
            raise self.prepare_error
        self.expected_task_fingerprints.append(str(expected_task_execution_fingerprint or ""))
        if (
            self.actual_task_fingerprint
            and self.actual_task_fingerprint != str(expected_task_execution_fingerprint or "")
        ):
            raise RuntimeError("task execution definition changed before prepare")
        descriptor = {
            "prepared_id": f"prepared-{len(self.prepared) + 1}",
            "run_uid": "run_uid_1",
            "task_run_id": 41,
            "browser_binding_id": "binding-1",
            "runtime_generation": "runtime-gen-1",
            "target_generation": 7,
            "adapter_label": "Temu",
            "task_label": "商品数据",
            "task_execution_fingerprint": str(expected_task_execution_fingerprint or ""),
        }
        descriptor.update(self.next_descriptor_overrides)
        self.next_descriptor_overrides = {}
        self.prepared.append((adapter_id, task_id, dict(params or {}), descriptor))
        return descriptor

    async def capture_approval_evidence(self, prepared_id):
        payload = {
            "evidence_hash": "sha256:evidence-1",
            "evidence_url": "/agent/evidence/evidence-1.png",
            "url": "https://agentseller.temu.com/goods",
            "captured_at": "2026-07-13T00:00:00+00:00",
        }
        payload.update(self.next_evidence_overrides)
        self.next_evidence_overrides = {}
        self.evidence.append((prepared_id, payload))
        return payload

    async def dispatch_prepared_run(self, prepared_id):
        self.dispatched.append(prepared_id)
        self.dispatch_entered.set()
        if self.block_dispatch:
            await self.dispatch_release.wait()
        if self.dispatch_error is not None:
            raise self.dispatch_error
        return {"run_id": "runtime-run-1", "prepared_id": prepared_id}

    async def wait_run_terminal(self, runtime_handle, signal=None):
        await self.terminal.wait()
        if self.terminal_error is not None:
            raise self.terminal_error
        return dict(self.terminal_payload)

    async def cancel_prepared_run(self, prepared_id, status="cancelled", error="cancelled"):
        self.cancelled.append((prepared_id, status, error))
        if self.cancel_error is not None:
            raise self.cancel_error
        return {"ok": True}

    async def stop_dispatched_run(self, runtime_handle, reason="cancelled"):
        self.stopped.append((dict(runtime_handle or {}), reason))
        if self.stop_error is not None:
            raise self.stop_error
        self.terminal_payload = {"status": reason, "success": False, "terminal": True}
        self.terminal.set()
        return dict(self.terminal_payload)

    async def recover_prepared_intent(self, intent, status="interrupted", reason="gateway_recovered"):
        self.recovered.append((dict(intent or {}), status, reason))
        if self.recover_error is not None:
            raise self.recover_error
        return {"ok": True, "status": status}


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
    def test_declared_text_param_stays_editable_in_public_approval_payload(self):
        self.assertEqual(
            _public_params_summary(
                {"cloud_path": "/safe-logical-value"},
                [{"id": "cloud_path", "type": "text"}],
            ),
            {"cloud_path": "/safe-logical-value"},
        )

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.bridge = PreparedRuntimeBridge()
        self.service = AgentService(self.store, runtime_bridge=self.bridge)
        self.script_sources = {}
        self.service.script_execution_snapshot_provider = self._execution_snapshot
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
        self.activity_task = TaskDefinition(
            id="activity_data",
            name="活动数据",
            script="activity.js",
            params=[
                {"id": "time_range", "label": "时间范围", "type": "text", "required": True},
                {"id": "limit", "label": "条数", "type": "number", "default": 20},
            ],
        )
        self.other_adapter = AdapterManifest(
            id="shein",
            name="SHEIN",
            entry_url="https://seller.shein.com",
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

    def _execution_snapshot(self, adapter, task):
        adapter_id = str(getattr(adapter, "id", "") or adapter.get("id", "")) if isinstance(adapter, dict) else str(adapter.id)
        task_script = str(getattr(task, "script", "") or task.get("script", "")) if isinstance(task, dict) else str(task.script)
        source = self.script_sources.get((adapter_id, task_script), f"// frozen {adapter_id}/{task_script}".encode())
        manifest_fingerprint = task_execution_fingerprint(adapter, task)
        fingerprint = hashlib.sha256(manifest_fingerprint.encode() + b"\0" + bytes(source)).hexdigest()
        return {"fingerprint": fingerprint}

    def tearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    def _extended_catalog(self) -> list[AdapterManifest]:
        return [AdapterManifest.model_validate({
            **self.adapter.model_dump(),
            "tasks": [task.model_dump() for task in [*self.adapter.tasks, self.activity_task]],
        }), self.other_adapter]

    async def _capability_ref(
        self,
        adapter_id: str = "temu",
        task_id: str = "goods_data",
        suffix: str = "",
        adapters: list[AdapterManifest] | None = None,
    ) -> str:
        adapters = adapters or [self.adapter]
        suffix = suffix or f"{adapter_id}-{task_id}"
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=adapters):
            search = await self.service.execute_tool(
                self.turn["turn_id"],
                f"call-search-{suffix}",
                "scripts_search",
                {"query": adapter_id},
                f"idem-search-{suffix}",
            )
            inspect = await self.service.execute_tool(
                self.turn["turn_id"],
                f"call-inspect-{suffix}",
                "scripts_inspect",
                {
                    "search_token": search["output"]["search_token"],
                    "adapter_id": adapter_id,
                    "task_id": task_id,
                },
                f"idem-inspect-{suffix}",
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

    async def _wait_for_approval_for_tool_call(self, tool_call_id: str):
        for _ in range(50):
            with self.store._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM agent_approvals WHERE tool_call_id=? ORDER BY created_at ASC LIMIT 1",
                    (tool_call_id,),
                ).fetchone()
            if row:
                return self.store._approval_from_row(row)
            await asyncio.sleep(0.01)
        self.fail(f"timed out waiting for prepared approval for {tool_call_id}")

    def _capability_row(self, capability_ref: str) -> dict:
        with self.store._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agent_capability_refs WHERE capability_ref=?",
                (capability_ref,),
            ).fetchone()
        return dict(row)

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
        events = [
            event for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "approval_required"
        ]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["payload"]["approval_id"], approval["approval_id"])
        self.assertEqual(events[0]["payload"]["session_id"], self.session["session_id"])

        decided = await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(decided["state"], "consumed")
        self.assertEqual(decided["approval_id"], approval["approval_id"])
        self.assertNotIn("nonce", decided)
        self.assertNotIn("args_hash", decided)
        self.assertNotIn("artifact_hash", decided)
        self.assertNotIn("runtime_handle", decided)
        self.assertNotIn("canonical_args", decided)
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

    async def test_missing_required_params_pause_for_input_without_preparing_or_autofilling(self):
        ref = await self._capability_ref(suffix="required-input-pause")

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-required-input-pause",
                    "scripts_run",
                    {"capability_ref": ref, "params": {}},
                    "idem-run-required-input-pause",
                )
            )
            approval = await self._wait_for_approval()

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "awaiting_input")
        self.assertEqual(self.bridge.prepared, [])
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_input")
        events = [
            event for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "approval_required"
        ]
        self.assertEqual(events[-1]["payload"]["input_state"], "awaiting_input")
        self.assertEqual(events[-1]["payload"]["params_schema"][0]["id"], "time_range")
        self.assertNotIn("__agent_auto__time_range", json.dumps(events[-1], ensure_ascii=False))

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            submitted = await self.service.update_pending_approval_params(
                approval["approval_id"],
                {"time_range": "近7日"},
            )
        self.assertEqual(submitted["input_state"], "awaiting_approval")
        self.assertEqual(self.bridge.prepared[0][2], {"time_range": "近7日", "limit": 20})

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertTrue(result["output"]["success"])

    async def test_parameter_submission_rejects_raw_or_cross_session_files_and_rebinds_args(self):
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
                        {"id": "item_codes_attachment_id", "label": "商品数据表", "type": "file_excel", "required": True},
                    ],
                )
            ],
        )
        ref = await self._capability_ref(suffix="file-input-pause", adapters=[self.adapter])
        source = self.root / "items.csv"
        source.write_text("sku\nA1\n", encoding="utf-8")
        staged = self.service.stage_attachments(self.session["session_id"], [source])[0]
        other_session = self.service.create_session("auto", self.session["model_ref"])
        other_source = self.root / "other.csv"
        other_source.write_text("sku\nB2\n", encoding="utf-8")
        cross_session = self.service.stage_attachments(other_session["session_id"], [other_source])[0]

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-file-input-pause",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-file-input-pause",
                )
            )
            approval = await self._wait_for_approval()

        original_hash = approval["args_hash"]
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            with self.assertRaisesRegex(ValueError, "attachment id"):
                await self.service.update_pending_approval_params(
                    approval["approval_id"],
                    {"time_range": "近7日", "item_codes_attachment_id": "/tmp/not-allowed.xlsx"},
                )
            with self.assertRaisesRegex(PermissionError, "attachment session mismatch"):
                await self.service.update_pending_approval_params(
                    approval["approval_id"],
                    {"time_range": "近7日", "item_codes_attachment_id": cross_session["attachment_id"]},
                )

            updated = await self.service.update_pending_approval_params(
                approval["approval_id"],
                {"time_range": "近30日", "item_codes_attachment_id": staged["attachment_id"]},
            )
        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        rebound = self.store.get_approval(approval["approval_id"])
        self.assertEqual(updated["input_state"], "awaiting_approval")
        self.assertNotEqual(rebound["args_hash"], original_hash)
        self.assertEqual(intent["state"], "awaiting_approval")
        self.assertEqual(self.bridge.prepared[-1][2]["time_range"], "近30日")
        runtime_file = self.bridge.prepared[-1][2]["item_codes_attachment_id"]
        self.assertIsInstance(runtime_file, dict)
        self.assertTrue(Path(runtime_file["path"]).is_file())
        payloads = [
            event["payload"] for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "approval_required"
        ]
        self.assertNotIn(str(source), json.dumps(payloads, ensure_ascii=False))
        self.assertIn(staged["sanitized_name"], json.dumps(payloads, ensure_ascii=False))

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertTrue(result["output"]["success"])

    async def test_editing_an_existing_approval_cancels_old_prepared_run_and_dispatches_replacement(self):
        ref = await self._capability_ref(suffix="edit-before-confirm")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-edit-before-confirm",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-edit-before-confirm",
                )
            )
            approval = await self._wait_for_approval()

        original_hash = approval["args_hash"]
        original_evidence = approval["evidence_hash"]
        self.bridge.next_evidence_overrides = {
            "evidence_hash": "sha256:evidence-rebound",
            "evidence_url": "/agent/evidence/evidence-rebound.png",
        }
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            updated = await self.service.update_pending_approval_params(
                approval["approval_id"],
                {"time_range": "近30日"},
            )

        rebound = self.store.get_approval(approval["approval_id"])
        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(updated["input_state"], "awaiting_approval")
        self.assertNotEqual(rebound["args_hash"], original_hash)
        self.assertNotEqual(rebound["evidence_hash"], original_evidence)
        self.assertEqual(intent["prepared_id"], "prepared-2")
        self.assertEqual(intent["state"], "awaiting_approval")
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "cancelled", "approval_params_changed")])
        self.assertEqual(self.bridge.dispatched, [])

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(self.bridge.dispatched, ["prepared-2"])
        self.bridge.terminal.set()
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertTrue(result["output"]["success"])

    async def test_failed_parameter_reprepare_returns_safely_to_editable_input(self):
        ref = await self._capability_ref(suffix="edit-prepare-failure")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-edit-prepare-failure",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-edit-prepare-failure",
                )
            )
            approval = await self._wait_for_approval()

        self.bridge.prepare_error = RuntimeError("browser prepare failed")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            with self.assertRaisesRegex(RuntimeError, "browser prepare failed"):
                await self.service.update_pending_approval_params(
                    approval["approval_id"],
                    {"time_range": "近30日"},
                )

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "awaiting_input")
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_input")
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "cancelled", "approval_params_changed")])
        with self.assertRaisesRegex(ValueError, "parameters must be submitted"):
            await self.service.decide_approval(approval["approval_id"], "allow_once")

        self.bridge.prepare_error = None
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            updated = await self.service.update_pending_approval_params(
                approval["approval_id"],
                {"time_range": "近30日"},
            )
        self.assertEqual(updated["input_state"], "awaiting_approval")
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertTrue(result["output"]["success"])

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

    async def test_reject_after_allow_reaches_dispatching_returns_conflict_without_stopping_run(self):
        ref = await self._capability_ref(suffix="reject-after-dispatching")
        self.bridge.block_dispatch = True
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-reject-after-dispatching",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-reject-after-dispatching",
                )
            )
            approval = await self._wait_for_approval()

        allow = asyncio.create_task(self.service.decide_approval(approval["approval_id"], "allow_once"))
        await asyncio.wait_for(self.bridge.dispatch_entered.wait(), timeout=1)
        reject_error = None
        try:
            await self.service.decide_approval(approval["approval_id"], "reject")
        except Exception as exc:  # asserted after releasing the blocked dispatcher
            reject_error = exc
        self.bridge.dispatch_release.set()
        allow_result = (await asyncio.gather(allow, return_exceptions=True))[0]
        self.bridge.terminal.set()
        pending_result = (await asyncio.gather(pending, return_exceptions=True))[0]

        self.assertIsInstance(reject_error, ApprovalStateConflict)
        self.assertIsInstance(allow_result, dict)
        self.assertIsInstance(pending_result, dict)
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])
        self.assertEqual(self.bridge.cancelled, [])
        self.assertEqual(self.bridge.stopped, [])
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "completed")

    async def test_reject_after_allow_reaches_dispatched_returns_conflict_without_stopping_run(self):
        ref = await self._capability_ref(suffix="reject-after-dispatched")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-reject-after-dispatched",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-reject-after-dispatched",
                )
            )
            approval = await self._wait_for_approval()

        allowed = await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(allowed["state"], "consumed")
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "dispatched")
        reject_error = None
        try:
            await self.service.decide_approval(approval["approval_id"], "reject")
        except Exception as exc:
            reject_error = exc
        self.bridge.terminal.set()
        pending_result = (await asyncio.gather(pending, return_exceptions=True))[0]

        self.assertIsInstance(reject_error, ApprovalStateConflict)
        self.assertIsInstance(pending_result, dict)
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])
        self.assertEqual(self.bridge.cancelled, [])
        self.assertEqual(self.bridge.stopped, [])

    async def test_concurrent_allow_and_reject_have_exactly_one_winner(self):
        ref = await self._capability_ref(suffix="concurrent-decision")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-concurrent-decision",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-concurrent-decision",
                )
            )
            approval = await self._wait_for_approval()

        outcomes = await asyncio.gather(
            self.service.decide_approval(approval["approval_id"], "allow_once"),
            self.service.decide_approval(approval["approval_id"], "reject"),
            return_exceptions=True,
        )
        self.bridge.terminal.set()
        await asyncio.gather(pending, return_exceptions=True)

        winners = [outcome for outcome in outcomes if isinstance(outcome, dict)]
        conflicts = [outcome for outcome in outcomes if isinstance(outcome, ApprovalStateConflict)]
        self.assertEqual(len(winners), 1, outcomes)
        self.assertEqual(len(conflicts), 1, outcomes)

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

    async def test_claimed_task_risk_uses_one_bound_catalog_snapshot(self):
        ref = await self._capability_ref(suffix="single-risk-snapshot")
        with patch(
            "core.agent.capabilities.scripts.adapter_loader.scan_all",
            return_value=[self.adapter],
        ) as scan:
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-single-risk-snapshot",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-single-risk-snapshot",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "reject")
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(pending, timeout=1)
        self.assertEqual(scan.call_count, 1)

    async def test_risk_only_change_before_prepare_fails_closed_and_compensates_claim(self):
        original = AdapterManifest.model_validate({
            **self.adapter.model_dump(),
            "tasks": [{
                **self.adapter.tasks[0].model_dump(),
                "risk": {"effect_level": "irreversible", "egress_level": "business_detail"},
            }],
        })
        changed = AdapterManifest.model_validate({
            **original.model_dump(),
            "tasks": [{
                **original.tasks[0].model_dump(),
                "risk": {"effect_level": "local_read", "egress_level": "none"},
            }],
        })
        ref = await self._capability_ref(suffix="risk-prepare-toctou", adapters=[original])
        expected_fingerprint = self._execution_snapshot(original, original.tasks[0])["fingerprint"]
        self.bridge.actual_task_fingerprint = self._execution_snapshot(changed, changed.tasks[0])["fingerprint"]

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[original]):
            with self.assertRaisesRegex(RuntimeError, "task execution definition changed before prepare"):
                await self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-risk-prepare-toctou",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-risk-prepare-toctou",
                )

        self.assertEqual(self.bridge.expected_task_fingerprints, [expected_fingerprint])
        self.assertEqual(self.bridge.prepared, [])
        self.assertEqual(self.bridge.cancelled, [])
        self.assertEqual(self.store.list_approvals_for_turn(self.turn["turn_id"]), [])
        self.assertEqual(self.store.list_prepared_intents_for_turn(self.turn["turn_id"]), [])
        run_ref = self.store.get_run_ref_by_tool_call("call-run-risk-prepare-toctou")
        self.assertEqual(run_ref["state"], "failed")
        claim = self._capability_row(ref)
        self.assertIsNone(claim["claimed_at"])
        self.assertIsNone(claim["claim_owner"])
        with self.store._connect() as conn:
            grant_count = conn.execute("SELECT COUNT(*) FROM agent_approval_grants").fetchone()[0]
        self.assertEqual(grant_count, 0)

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
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")
        self.assertEqual(self.store.get_run_ref_by_tool_call("call-run-dispatch-fail")["state"], "failed")
        self.assertEqual(self.store.get_tool_call("call-run-dispatch-fail")["status"], "failed")
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "failed", "dispatch exploded")])
        self.assertIsNotNone(self._capability_row(ref)["consumed_at"])
        with self.assertRaises(Exception):
            self.store.claim_capability_ref(ref, self.session["session_id"], "script_run", "second-owner")

        with self.assertRaises(Exception):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])

    async def test_allow_session_reuses_fresh_capability_ref_only_for_same_stable_prepared_identity(self):
        catalog = self._extended_catalog()
        ref_a = await self._capability_ref(suffix="session-a", adapters=catalog)
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=catalog):
            first = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-session-a",
                    "scripts_run",
                    {"capability_ref": ref_a, "params": {"time_range": "近7日"}},
                    "idem-run-session-a",
                )
            )
            approval = await self._wait_for_approval()
        await self.service.decide_approval(approval["approval_id"], "allow_session")
        self.bridge.terminal.set()
        await asyncio.wait_for(first, timeout=1)

        ref_b = await self._capability_ref(suffix="session-b", adapters=catalog)
        self.bridge.next_evidence_overrides = {
            "evidence_hash": "sha256:evidence-2",
            "evidence_url": "/agent/evidence/evidence-2.png",
        }
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=catalog):
            reused = await asyncio.wait_for(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-session-b",
                    "scripts_run",
                    {"capability_ref": ref_b, "params": {"time_range": "近7日"}},
                    "idem-run-session-b",
                ),
                timeout=1,
            )
        self.assertEqual(reused["status"], "completed")
        self.assertEqual(self.bridge.dispatched[-1], "prepared-2")
        self.assertIsNotNone(self._capability_row(ref_b)["consumed_at"])

        mismatch_cases = [
            ("adapter", await self._capability_ref(adapter_id="shein", task_id="goods_data", suffix="session-other-adapter", adapters=catalog), {"time_range": "近7日"}, {}),
            ("task", await self._capability_ref(adapter_id="temu", task_id="activity_data", suffix="session-other-task", adapters=catalog), {"time_range": "近7日"}, {}),
            ("params", await self._capability_ref(suffix="session-other-params", adapters=catalog), {"time_range": "近30日"}, {}),
            ("binding", await self._capability_ref(suffix="session-other-binding", adapters=catalog), {"time_range": "近7日"}, {"browser_binding_id": "binding-2"}),
            ("generation", await self._capability_ref(suffix="session-other-generation", adapters=catalog), {"time_range": "近7日"}, {"runtime_generation": "runtime-gen-2"}),
            ("target-generation", await self._capability_ref(suffix="session-other-target-generation", adapters=catalog), {"time_range": "近7日"}, {"target_generation": 8}),
        ]
        for label, ref, params, descriptor_overrides in mismatch_cases:
            with self.subTest(label=label):
                self.bridge.next_descriptor_overrides = descriptor_overrides
                with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=catalog):
                    pending = asyncio.create_task(
                        self.service.execute_tool(
                            self.turn["turn_id"],
                            f"call-run-session-mismatch-{label}",
                            "scripts_run",
                            {"capability_ref": ref, "params": params},
                            f"idem-run-session-mismatch-{label}",
                        )
                    )
                    new_approval = await self._wait_for_approval_for_tool_call(f"call-run-session-mismatch-{label}")
                self.assertNotEqual(new_approval["approval_id"], approval["approval_id"])
                self.assertFalse(pending.done())
                await self.service.decide_approval(new_approval["approval_id"], "reject")
                with self.assertRaises(RuntimeError):
                    await asyncio.wait_for(pending, timeout=1)

    async def test_allow_session_does_not_reuse_after_same_path_script_bytes_change(self):
        catalog = [self.adapter]
        self.script_sources[("temu", "goods.js")] = b"window.__approvedVersion = 'a';"
        ref_a = await self._capability_ref(suffix="content-grant-a", adapters=catalog)
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=catalog):
            first = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-content-grant-a",
                    "scripts_run",
                    {"capability_ref": ref_a, "params": {"time_range": "近7日"}},
                    "idem-run-content-grant-a",
                )
            )
            first_approval = await self._wait_for_approval_for_tool_call("call-run-content-grant-a")
        await self.service.decide_approval(first_approval["approval_id"], "allow_session")
        self.bridge.terminal.set()
        await asyncio.wait_for(first, timeout=1)

        first_intent = self.store.get_prepared_intent_by_approval(first_approval["approval_id"])
        self.assertIn("task_execution_fingerprint", first_approval)
        self.assertIn("task_execution_fingerprint", first_intent)
        self.assertRegex(first_approval["task_execution_fingerprint"], r"^[0-9a-f]{64}$")
        self.assertEqual(first_intent["task_execution_fingerprint"], first_approval["task_execution_fingerprint"])

        self.script_sources[("temu", "goods.js")] = b"window.__approvedVersion = 'b';"
        ref_b = await self._capability_ref(suffix="content-grant-b", adapters=catalog)
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=catalog):
            second = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-content-grant-b",
                    "scripts_run",
                    {"capability_ref": ref_b, "params": {"time_range": "近7日"}},
                    "idem-run-content-grant-b",
                )
            )
            second_approval = await self._wait_for_approval_for_tool_call("call-run-content-grant-b")

        self.assertFalse(second.done())
        self.assertNotEqual(
            second_approval["task_execution_fingerprint"],
            first_approval["task_execution_fingerprint"],
        )
        approval_events = [
            event for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "approval_required"
            and event["payload"].get("approval_id") == second_approval["approval_id"]
        ]
        self.assertEqual(len(approval_events), 1)
        await self.service.decide_approval(second_approval["approval_id"], "reject")
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(second, timeout=1)

    async def test_declared_irreversible_task_risk_rejects_session_allow_but_permits_once(self):
        catalog = [
            {
                "id": "temu",
                "name": "Temu",
                "version": "1.0.0",
                "tasks": [
                    {
                        "id": "goods_data",
                        "name": "商品数据",
                        "script": "goods.js",
                        "params": [
                            {"id": "time_range", "label": "时间范围", "type": "text", "required": True},
                            {"id": "limit", "label": "条数", "type": "number", "default": 20},
                        ],
                        "risk": {"effect_level": "irreversible", "egress_level": "business_detail"},
                    }
                ],
            }
        ]
        ref = await self._capability_ref(suffix="irreversible-risk", adapters=catalog)
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=catalog):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-irreversible-risk",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-irreversible-risk",
                )
            )
            approval = await self._wait_for_approval()

        events = [
            event for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "approval_required"
        ]
        session_error = None
        try:
            await self.service.decide_approval(approval["approval_id"], "allow_session")
        except Exception as exc:
            session_error = exc
        if session_error is None:
            self.bridge.terminal.set()
            await asyncio.gather(pending, return_exceptions=True)
        self.assertEqual(approval["risk_effect_level"], "irreversible")
        self.assertEqual(approval["risk_egress_level"], "business_detail")
        self.assertEqual(events[-1]["payload"]["risk"], {
            "effect_level": "irreversible",
            "egress_level": "business_detail",
        })
        self.assertIsInstance(session_error, ValueError)
        self.assertIn("irreversible", str(session_error))
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "awaiting_approval")
        self.assertEqual(self.bridge.dispatched, [])

        allowed = await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.assertEqual(allowed["state"], "consumed")
        self.bridge.terminal.set()
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertEqual(result["status"], "completed")

    async def test_wait_failure_preserves_original_error_when_stop_cleanup_fails_retryably(self):
        ref = await self._capability_ref()
        self.bridge.terminal_error = RuntimeError("wait exploded")
        self.bridge.stop_error = RuntimeError("stop cleanup failed")

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-wait-stop-cleanup-fail",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-wait-stop-cleanup-fail",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()
        with self.assertRaisesRegex(RuntimeError, "wait exploded"):
            await asyncio.wait_for(pending, timeout=1)

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "terminal_cleanup")
        self.assertEqual(intent["cleanup_target"], "failed")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")

    async def test_attach_failure_preserves_original_error_when_ref_tool_and_capability_cleanup_fail(self):
        ref = await self._capability_ref()
        cleanup_failures = {
            "mark_run_ref_failed": RuntimeError("ref cleanup failed"),
            "fail_tool_call": RuntimeError("tool cleanup failed"),
            "consume_claimed_capability_ref": RuntimeError("capability cleanup failed"),
        }

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-attach-cleanup-fail",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-attach-cleanup-fail",
                )
            )
            approval = await self._wait_for_approval()
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()

        with patch.object(self.store, "attach_reserved_run_ref", side_effect=KeyError("attach failed")), \
                patch.object(self.store, "mark_run_ref_failed", side_effect=cleanup_failures["mark_run_ref_failed"]), \
                patch.object(self.store, "fail_tool_call", side_effect=cleanup_failures["fail_tool_call"]), \
                patch.object(self.store, "consume_claimed_capability_ref", side_effect=cleanup_failures["consume_claimed_capability_ref"]):
            with self.assertRaisesRegex(KeyError, "attach failed"):
                await asyncio.wait_for(pending, timeout=1)

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "terminal_cleanup")
        self.assertEqual(intent["cleanup_target"], "failed")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")

    async def test_cancelled_error_is_preserved_when_terminal_cleanup_fails_after_dispatch(self):
        ref = await self._capability_ref()
        self.bridge.stop_error = RuntimeError("stop cleanup failed")

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-cancel-cleanup-fail",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-cancel-cleanup-fail",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "terminal_cleanup")
        self.assertEqual(intent["cleanup_target"], "cancelled")

    async def test_wait_terminal_failure_terminalizes_consumed_approval_once_and_seals_capability(self):
        ref = await self._capability_ref()
        self.bridge.terminal_error = RuntimeError("wait exploded")

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-wait-fail",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-wait-fail",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()

        with self.assertRaisesRegex(RuntimeError, "wait exploded"):
            await asyncio.wait_for(pending, timeout=1)

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "failed")
        self.assertIn("wait exploded", intent["terminal_reason"])
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")
        self.assertEqual(self.store.get_run_ref_by_tool_call("call-run-wait-fail")["state"], "failed")
        self.assertEqual(self.store.get_tool_call("call-run-wait-fail")["status"], "failed")
        self.assertEqual(len(self.bridge.stopped), 1)
        self.assertEqual(self.bridge.cancelled, [])
        with self.assertRaises(Exception):
            self.store.claim_capability_ref(ref, self.session["session_id"], "script_run", "second-owner")

        await self.service._terminalize_prepared_intent(intent, "failed", "wait exploded")
        self.assertEqual(len(self.bridge.stopped), 1)
        failed_events = [
            event for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "turn_status" and event["payload"].get("status") == "failed"
        ]
        self.assertLessEqual(len(failed_events), 1)
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")

    async def test_attach_reserved_run_ref_failure_terminalizes_dispatched_intent_and_preserves_consumed(self):
        ref = await self._capability_ref()
        original_attach = self.store.attach_reserved_run_ref

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-attach-fail",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-attach-fail",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        self.bridge.terminal.set()

        with patch.object(self.store, "attach_reserved_run_ref", side_effect=KeyError("attach failed")):
            with self.assertRaisesRegex(KeyError, "attach failed"):
                await asyncio.wait_for(pending, timeout=1)

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "failed")
        self.assertIn("attach failed", intent["terminal_reason"])
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "consumed")
        self.assertEqual(original_attach, self.store.attach_reserved_run_ref)
        self.assertEqual(self.store.get_run_ref_by_tool_call("call-run-attach-fail")["state"], "failed")
        self.assertEqual(len(self.bridge.stopped), 1)
        with self.assertRaises(Exception):
            self.store.claim_capability_ref(ref, self.session["session_id"], "script_run", "second-owner")

    async def test_active_approval_expiry_cleans_prepared_resources_and_fails_worker_call(self):
        self.service.prepared_approval_ttl_seconds = 0.05
        ref = await self._capability_ref()

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-expire",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-expire",
                )
            )
            approval = await self._wait_for_approval()

        with self.assertRaisesRegex(RuntimeError, "approval_expired"):
            await asyncio.wait_for(pending, timeout=1)

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "expired")
        self.assertEqual(intent["state"], "expired")
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "expired")
        self.assertEqual(self.store.get_run_ref_by_tool_call("call-run-expire")["state"], "failed")
        self.assertEqual(self.store.get_tool_call("call-run-expire")["status"], "failed")
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "expired", "approval_expired")])
        self.assertEqual(self.bridge.dispatched, [])

    async def test_cancel_and_interrupt_awaiting_approval_share_one_cleanup_winner(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-cancel",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-cancel",
                )
            )
            approval = await self._wait_for_approval()

        cancelled, interrupted = await asyncio.gather(
            self.service.cancel_turn(self.turn["turn_id"]),
            self.service.interrupt_turn(self.turn["turn_id"], "worker_exit_23"),
        )

        with self.assertRaisesRegex(RuntimeError, "user_cancelled|worker_exit_23"):
            await asyncio.wait_for(pending, timeout=1)
        self.assertEqual(cancelled["status"], self.store.get_turn(self.turn["turn_id"])["status"])
        self.assertEqual(interrupted["status"], self.store.get_turn(self.turn["turn_id"])["status"])
        self.assertEqual(len(self.bridge.cancelled), 1)
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], self.store.get_turn(self.turn["turn_id"])["status"])
        terminal_events = [
            e for e in self.store.list_events(self.turn["turn_id"], 0)
            if e["type"] == "turn_status" and e["payload"].get("status") in {"cancelled", "interrupted"}
        ]
        self.assertEqual(len(terminal_events), 1)
        self.assertEqual(self.store.get_tool_call("call-run-cancel")["status"], "failed")

    async def test_decision_racing_cancel_does_not_dispatch_after_cancel_wins(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-decision-cancel",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-decision-cancel",
                )
            )
            approval = await self._wait_for_approval()

        cancelled = await self.service.cancel_turn(self.turn["turn_id"])
        with self.assertRaises(Exception):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        with self.assertRaisesRegex(RuntimeError, "user_cancelled"):
            await asyncio.wait_for(pending, timeout=1)

        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.bridge.dispatched, [])
        self.assertEqual(len(self.bridge.cancelled), 1)

    async def test_cancel_while_dispatching_stops_runtime_if_dispatch_later_succeeds(self):
        ref = await self._capability_ref()
        self.bridge.block_dispatch = True
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-dispatching-cancel",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-dispatching-cancel",
                )
            )
            approval = await self._wait_for_approval()

        decision = asyncio.create_task(self.service.decide_approval(approval["approval_id"], "allow_once"))
        await asyncio.wait_for(self.bridge.dispatch_entered.wait(), timeout=1)
        cancelled = await self.service.cancel_turn(self.turn["turn_id"])
        self.bridge.dispatch_release.set()

        with self.assertRaisesRegex(RuntimeError, "user_cancelled|cancelled"):
            await decision
        with self.assertRaisesRegex(RuntimeError, "user_cancelled|cancelled"):
            await asyncio.wait_for(pending, timeout=1)

        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.bridge.dispatched, ["prepared-1"])
        self.assertEqual(len(self.bridge.stopped), 1)
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "cancelled")

    async def test_http_worker_cancellation_releases_prepared_waiter_and_refs(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-http-cancel",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-http-cancel",
                )
            )
            approval = await self._wait_for_approval()
        pending.cancel()

        with self.assertRaises(asyncio.CancelledError):
            await pending

        self.assertNotIn(approval["approval_id"], self.service._approval_waiters)
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "cancelled")
        self.assertEqual(self.store.get_run_ref_by_tool_call("call-run-http-cancel")["state"], "failed")
        self.assertEqual(self.store.get_tool_call("call-run-http-cancel")["status"], "failed")
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "cancelled", "worker_request_cancelled")])

    async def test_cancel_after_dispatch_stops_runtime_once_without_prepared_cancel(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-stop",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-stop",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(intent["state"], "dispatched")
        self.assertEqual(intent["runtime_handle"], {"run_id": "runtime-run-1", "prepared_id": "prepared-1"})

        await asyncio.gather(
            self.service.cancel_turn(self.turn["turn_id"]),
            self.service.cancel_turn(self.turn["turn_id"]),
        )
        with self.assertRaisesRegex(RuntimeError, "脚本未能完成，请检查页面状态后重试。") as failure:
            await asyncio.wait_for(pending, timeout=1)
        self.assertNotRegex(str(failure.exception), r"cancelled|user_cancelled")

        self.assertEqual(len(self.bridge.stopped), 1)
        self.assertEqual(self.bridge.cancelled, [])
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "cancelled")

    async def test_repeated_stale_dispatched_terminalization_stops_runtime_once(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-stale-stop",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-stale-stop",
                )
            )
            approval = await self._wait_for_approval()

        await self.service.decide_approval(approval["approval_id"], "allow_once")
        stale_dispatched = self.store.get_prepared_intent_by_approval(approval["approval_id"])

        await asyncio.gather(
            self.service._terminalize_prepared_intent(stale_dispatched, "cancelled", "user_cancelled"),
            self.service._terminalize_prepared_intent(stale_dispatched, "cancelled", "user_cancelled"),
        )
        with self.assertRaisesRegex(RuntimeError, "脚本未能完成，请检查页面状态后重试。") as failure:
            await asyncio.wait_for(pending, timeout=1)
        self.assertNotRegex(str(failure.exception), r"cancelled|user_cancelled")

        self.assertEqual(len(self.bridge.stopped), 1)
        terminal_events = [
            e for e in self.store.list_events(self.turn["turn_id"], 0)
            if e["type"] == "turn_status" and e["payload"].get("status") == "cancelled"
        ]
        self.assertEqual(len(terminal_events), 1)

    async def test_terminalize_sqlite_claim_error_propagates_without_false_terminal_transition(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-claim-error",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-claim-error",
                )
            )
            approval = await self._wait_for_approval()

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        with patch.object(self.store, "update_prepared_intent_state", side_effect=sqlite3.OperationalError("database is locked")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "database is locked"):
                await self.service._terminalize_prepared_intent(intent, "cancelled", "user_cancelled")

        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "awaiting_approval")
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_approval")
        self.assertEqual(self.bridge.cancelled, [])

        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending

    async def test_terminalize_expected_state_conflict_is_idempotent_noop(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-claim-race",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-claim-race",
                )
            )
            approval = await self._wait_for_approval()

        intent = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        with patch.object(
            self.store,
            "update_prepared_intent_state",
            side_effect=ApprovalStateConflict(intent["intent_id"], "cancelled", {"awaiting_approval"}),
        ):
            result = await self.service._terminalize_prepared_intent(intent, "cancelled", "user_cancelled")

        self.assertEqual(result["intent_id"], intent["intent_id"])
        self.assertEqual(self.bridge.cancelled, [])

        pending.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await pending

    async def test_startup_recovery_interrupts_old_generation_intents_and_is_idempotent(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-recover",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-recover",
                )
            )
            approval = await self._wait_for_approval()

        replacement = AgentService(self.store, runtime_bridge=self.bridge)
        try:
            recovered = await replacement.recover_prepared_intents()
            recovered_again = await replacement.recover_prepared_intents()
        finally:
            replacement.close()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered_again, [])
        self.assertEqual(len(self.bridge.recovered), 1)
        self.assertEqual(self.bridge.recovered[0][0]["approval_id"], approval["approval_id"])
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "interrupted")
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "interrupted")
        self.assertEqual(self.store.get_tool_call("call-run-recover")["status"], "failed")

    async def test_startup_recovery_treats_missing_old_prepared_run_as_idempotent_cleanup(self):
        class MissingPreparedRuntimeBridge(PreparedRuntimeBridge):
            async def cancel_prepared_run(self, prepared_id, status="cancelled", error="cancelled"):
                raise RuntimeError("prepared run is unknown or no longer cancellable")

        ref = await self._capability_ref(suffix="missing-old-prepared")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-recover-missing-prepared",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-recover-missing-prepared",
                )
            )
            approval = await self._wait_for_approval()

        fresh_bridge = MissingPreparedRuntimeBridge()
        replacement = AgentService(self.store, runtime_bridge=fresh_bridge)
        try:
            recovered = await replacement.recover_prepared_intents()
            recovered_again = await replacement.recover_prepared_intents()
        finally:
            replacement.close()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered_again, [])
        self.assertEqual(len(fresh_bridge.recovered), 1)
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "interrupted")
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "interrupted")
        self.assertEqual(self.store.get_tool_call("call-run-recover-missing-prepared")["status"], "failed")

    async def test_recovery_bridge_failure_leaves_retryable_cleanup_claim_then_retries_once(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-recover-fail-then-retry",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-recover-fail-then-retry",
                )
            )
            approval = await self._wait_for_approval()

        replacement = AgentService(self.store, runtime_bridge=self.bridge)
        self.bridge.recover_error = RuntimeError("bridge cleanup failed")
        try:
            with self.assertRaisesRegex(RuntimeError, "bridge cleanup failed"):
                await replacement.recover_prepared_intents()

            retryable = self.store.get_prepared_intent_by_approval(approval["approval_id"])
            self.assertEqual(retryable["state"], "terminal_cleanup")
            self.assertEqual(retryable["cleanup_target"], "interrupted")
            self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_approval")
            self.assertEqual(self.bridge.cancelled, [])

            self.bridge.recover_error = None
            recovered = await replacement.recover_prepared_intents()
            recovered_again = await replacement.recover_prepared_intents()
        finally:
            replacement.close()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered_again, [])
        self.assertEqual(len(self.bridge.recovered), 2)
        self.assertEqual(self.bridge.cancelled, [("prepared-1", "interrupted", "gateway_recovered")])
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "interrupted")
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "interrupted")

    async def test_reject_cleanup_failure_recovers_rejected_intent_to_interrupted_turn_idempotently(self):
        ref = await self._capability_ref(suffix="reject-cleanup-recovery")
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-reject-cleanup-recovery",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-reject-cleanup-recovery",
                )
            )
            approval = await self._wait_for_approval()

        self.bridge.cancel_error = RuntimeError("cancel cleanup failed")
        with self.assertRaisesRegex(RuntimeError, "cancel cleanup failed"):
            await self.service.decide_approval(approval["approval_id"], "reject")

        retryable = self.store.get_prepared_intent_by_approval(approval["approval_id"])
        self.assertEqual(retryable["state"], "terminal_cleanup")
        self.assertEqual(retryable["cleanup_target"], "rejected")
        self.assertEqual(retryable["cleanup_reason"], "approval_rejected")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "rejected")
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_approval")

        replacement = AgentService(self.store, runtime_bridge=self.bridge)
        self.bridge.cancel_error = None
        try:
            recovered = await replacement.recover_prepared_intents()
            recovered_again = await replacement.recover_prepared_intents()
        finally:
            replacement.close()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending

        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered_again, [])
        self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "rejected")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "rejected")
        turn = self.store.get_turn(self.turn["turn_id"])
        self.assertEqual(turn["status"], "interrupted")
        self.assertEqual(turn["checkpoint"]["interrupt_reason"], "approval_rejected")
        self.assertEqual(turn["checkpoint"]["prepared_intent_state"], "rejected")
        self.assertEqual(
            self.bridge.cancelled,
            [
                ("prepared-1", "rejected", "approval_rejected"),
                ("prepared-1", "rejected", "approval_rejected"),
            ],
        )

    async def test_recovery_operational_claim_error_propagates(self):
        ref = await self._capability_ref()
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-recover-claim-error",
                    "scripts_run",
                    {"capability_ref": ref, "params": {"time_range": "近7日"}},
                    "idem-run-recover-claim-error",
                )
            )
            approval = await self._wait_for_approval()

        replacement = AgentService(self.store, runtime_bridge=self.bridge)
        try:
            with patch.object(self.store, "update_prepared_intent_state", side_effect=sqlite3.OperationalError("disk I/O error")):
                with self.assertRaisesRegex(sqlite3.OperationalError, "disk I/O error"):
                    await replacement.recover_prepared_intents()
            self.assertEqual(self.store.get_prepared_intent_by_approval(approval["approval_id"])["state"], "awaiting_approval")
            self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_approval")
        finally:
            replacement.close()
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
