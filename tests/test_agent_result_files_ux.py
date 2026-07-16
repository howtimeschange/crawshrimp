"""UX flow: scripts.run publishes result_files; data.collect_run_outputs registers refs."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.capabilities.data import DataCapabilities
from core.agent.event_dto import public_agent_event
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class FakeRuntimeBridge:
    def __init__(self, task_run_id: int = 42):
        self.task_run_id = task_run_id
        self.prepared = []
        self._seq = 0

    async def prepare_run(self, adapter_id, task_id, params, task_execution_fingerprint):
        self._seq += 1
        prepared_id = f"prepared-{self._seq}"
        payload = {
            "prepared_id": prepared_id,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "params": params,
            "task_execution_fingerprint": task_execution_fingerprint,
            "task_run_id": self.task_run_id,
            "browser_binding_id": "bind-1",
            "adapter_label": adapter_id,
            "task_label": task_id,
        }
        self.prepared.append(payload)
        return payload

    async def capture_approval_evidence(self, prepared_id):
        return {
            "evidence_hash": f"sha256:evidence-{prepared_id}",
            "artifact_hash": f"sha256:evidence-{prepared_id}",
            "url": "https://example.test/page",
            "captured_at": "2026-07-14T00:00:00+00:00",
        }

    async def dispatch_prepared_run(self, prepared_id):
        return {
            "run_id": f"instance::{prepared_id}",
            "run_uid": f"uid-{prepared_id}",
            "task_run_id": self.task_run_id,
            "browser_binding_id": "bind-1",
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def wait_run_terminal(self, runtime_handle, timeout=None):
        return {
            "run_id": (runtime_handle or {}).get("run_id") or "run",
            "run_uid": (runtime_handle or {}).get("run_uid") or "",
            "task_run_id": (runtime_handle or {}).get("task_run_id") or self.task_run_id,
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def cancel_prepared_run(self, prepared_id, status="cancelled", error=""):
        return {"ok": True}


class CollectRunOutputsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = AgentStore(self.root / "agent.db")
        self.out_dir = self.root / "outputs"
        self.out_dir.mkdir()
        self.sheet = self.out_dir / "goods.xlsx"
        self.sheet.write_bytes(b"PK\x03\x04fake-xlsx")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_collect_run_outputs_registers_output_refs(self):
        out_root = self.out_dir.resolve()

        def _allowed(path: str) -> bool:
            try:
                return Path(path).resolve().is_relative_to(out_root)
            except Exception:
                return False

        data = DataCapabilities(self.store, output_path_checker=_allowed)
        session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

        with patch("core.data_sink.get_run", return_value={
            "id": 9,
            "adapter_id": "temu",
            "task_id": "goods_data",
            "run_uid": "uid-1",
            "output_files": json.dumps([str(self.sheet.resolve())]),
        }):
            result = data.collect_run_outputs(
                session["session_id"],
                task_run_id=9,
                adapter_id="temu",
                task_id="goods_data",
            )

        self.assertGreaterEqual(result["count"], 1)
        card = result["outputs"][0]
        self.assertTrue(str(card["output_ref"]).startswith("outref-"))
        self.assertEqual(card["filename"], "goods.xlsx")
        public = data.public_result_file_card(card)
        self.assertNotIn("path", public)
        self.assertEqual(public["output_ref"], card["output_ref"])

        opened = data.resolve_openable_path(session["session_id"], card["output_ref"])
        self.assertEqual(opened, self.sheet.resolve())


class ScriptsRunResultFilesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = AgentStore(self.root / "agent.db")
        self.out_dir = self.root / "outputs"
        self.out_dir.mkdir()
        self.sheet = self.out_dir / "export.xlsx"
        self.sheet.write_bytes(b"PK\x03\x04fake")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_collect_and_publish_emits_result_files_event(self):
        bridge = FakeRuntimeBridge(task_run_id=77)
        out_root = self.out_dir.resolve()

        def _allowed(path: str) -> bool:
            try:
                return Path(path).resolve().is_relative_to(out_root)
            except Exception:
                return False

        service = AgentService(
            self.store,
            data_root=self.root,
            runtime_bridge=bridge,
            output_path_checker=_allowed,
            development_zone=True,
        )
        session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = self.store.create_turn(
            session["session_id"],
            "export",
            "auto",
            ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"),
        )
        claimed = {
            "adapter_id": "temu",
            "task_id": "goods_data",
            "claim_owner": "tool-1",
        }
        with patch("core.data_sink.get_run", return_value={
            "id": 77,
            "adapter_id": "temu",
            "task_id": "goods_data",
            "run_uid": "uid-77",
            "output_files": json.dumps([str(self.sheet.resolve())]),
        }):
            cards = service._collect_and_publish_result_files(
                session_id=session["session_id"],
                turn_id=turn["turn_id"],
                tool_call_id="tool-1",
                runtime_handle={"task_run_id": 77, "run_uid": "uid-77"},
                terminal={"task_run_id": 77, "run_uid": "uid-77"},
                claimed=claimed,
                run_ref="runref-1",
            )
        self.assertEqual(len(cards), 1)
        events = self.store.list_events(turn["turn_id"], 0)
        types = [event.get("type") or event.get("event_type") for event in events]
        self.assertIn("result_files", types)
        result_event = next(event for event in events if (event.get("type") or event.get("event_type")) == "result_files")
        payload = result_event.get("payload") or {}
        self.assertEqual(payload.get("count"), 1)
        self.assertEqual(payload["files"][0]["filename"], "export.xlsx")
        self.assertTrue(payload["files"][0]["output_ref"].startswith("outref-"))
        self.assertEqual(
            payload["analysis_context"],
            [{
                "output_ref": payload["files"][0]["output_ref"],
                "filename": "export.xlsx",
                "kind": "sheet",
            }],
        )
        public_payload = public_agent_event(result_event)["payload"]
        self.assertEqual(public_payload["analysis_context"], payload["analysis_context"])
        self.assertNotIn("path", json.dumps(public_payload, ensure_ascii=False))


class ScriptsRunExperienceChainTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = AgentStore(self.root / "agent.db")
        self.out_dir = self.root / "outputs"
        self.out_dir.mkdir()
        self.sheet = self.out_dir / "semir-export.xlsx"
        self.sheet.write_bytes(b"PK\x03\x04fake")
        self.bridge = FakeRuntimeBridge(task_run_id=88)

        def _allowed(path: str) -> bool:
            try:
                return Path(path).resolve().is_relative_to(self.out_dir.resolve())
            except Exception:
                return False

        self.service = AgentService(
            self.store,
            data_root=self.root,
            runtime_bridge=self.bridge,
            output_path_checker=_allowed,
            development_zone=True,
        )
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "用森马云盘下载款号 208326102205 的图片",
            "auto",
            self.session["model_ref"],
        )

    async def asyncTearDown(self):
        self.service.close()
        self.store.close()
        self.tmp.cleanup()

    async def _wait_for_pending_approval(self):
        for _ in range(100):
            approvals = [
                approval for approval in self.store.list_approvals_for_turn(self.turn["turn_id"])
                if approval["state"] == "pending"
            ]
            if approvals:
                return approvals[-1]
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for pending approval")

    async def test_search_inspect_run_approval_emits_browser_preview_and_result_attachment(self):
        search = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-search-semir",
            "scripts_search",
            {"query": "森马云盘 图片 下载 款号", "limit": 10},
            "idem-search-semir",
        )
        self.assertTrue(any(
            item.get("adapter_id") == "semir-cloud-drive" and item.get("task_id") == "batch_image_download"
            for item in search["output"]["results"]
        ))
        inspected = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-inspect-semir",
            "scripts_inspect",
            {
                "search_token": search["output"]["search_token"],
                "adapter_id": "semir-cloud-drive",
                "task_id": "batch_image_download",
            },
            "idem-inspect-semir",
        )
        params = {
            "mode": "current",
            "cloud_path": "巴拉营运BU-商品//巴拉货控/02 产品上新模块/2-2 巴拉产品上新/",
            "item_codes": "208326102205",
            "spu_match_mode": "color_skc_all",
            "duplicate_mode": "first_per_stem",
            "package_layout": "by_code",
        }
        pending = asyncio.create_task(
            self.service.execute_tool(
                self.turn["turn_id"],
                "call-run-semir",
                "scripts_run",
                {"capability_ref": inspected["output"]["capability_ref"], "params": params},
                "idem-run-semir",
            )
        )
        approval = await self._wait_for_pending_approval()
        early_events = self.store.list_events(self.turn["turn_id"], 0)
        self.assertTrue(any(
            (event.get("type") or event.get("event_type")) == "browser_workspace_request"
            for event in early_events
        ))
        browser_events = [
            event for event in early_events
            if (event.get("type") or event.get("event_type")) == "browser_workspace_request"
        ]
        self.assertTrue(any((event.get("payload") or {}).get("browser_binding_id") == "bind-1" for event in browser_events))
        public_browser_payload = json.dumps(
            [public_agent_event(event)["payload"] for event in browser_events],
            ensure_ascii=False,
        )
        self.assertNotIn("9222", public_browser_payload)
        self.assertNotIn("手动 open Chrome", public_browser_payload)

        with patch("core.data_sink.get_run", return_value={
            "id": 88,
            "adapter_id": "semir-cloud-drive",
            "task_id": "batch_image_download",
            "run_uid": "uid-prepared-1",
            "output_files": json.dumps([str(self.sheet.resolve())]),
        }):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
            result = await asyncio.wait_for(pending, timeout=5)

        output = result["output"]
        self.assertTrue(output["success"])
        self.assertEqual(output["result_files"][0]["filename"], "semir-export.xlsx")
        self.assertTrue(output["result_files"][0]["output_ref"].startswith("outref-"))
        events = self.store.list_events(self.turn["turn_id"], 0)
        event_types = [event.get("type") or event.get("event_type") for event in events]
        self.assertIn("result_files", event_types)
        public_result_event = public_agent_event(next(
            event for event in events if (event.get("type") or event.get("event_type")) == "result_files"
        ))
        self.assertIn("analysis_context", public_result_event["payload"])
        self.assertNotIn("path", json.dumps(public_result_event, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
