"""P1 catalog routing: full scan_all canary + Temu goods_data gold path."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import adapter_loader
from core.agent.capabilities import scripts as scripts_module
from core.agent.capabilities.scripts import (
    ScriptCapabilities,
    list_catalog_task_keys,
    score_script_search_match,
)
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class FakeRuntimeBridge:
    def __init__(self):
        self.prepared = []
        self.dispatched = []
        self.status_by_run = {}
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
            "task_run_id": f"run-{self._seq}",
        }
        self.prepared.append(payload)
        return payload

    async def capture_approval_evidence(self, prepared_id):
        return {
            "evidence_hash": f"sha256:evidence-{prepared_id}",
            "artifact_hash": f"sha256:evidence-{prepared_id}",
            "url": "https://agentseller.temu.com/newon/goods-data",
            "captured_at": "2026-07-14T00:00:00+00:00",
        }

    async def dispatch_prepared_run(self, prepared_id):
        self.dispatched.append(prepared_id)
        run_id = f"instance::{prepared_id}"
        self.status_by_run[run_id] = "completed"
        return {
            "run_id": run_id,
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def wait_run_terminal(self, runtime_handle, timeout=None):
        run_id = str((runtime_handle or {}).get("run_id") or "")
        return {
            "run_id": run_id or "run",
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    def get_run(self, run_id: str) -> dict:
        status = self.status_by_run.get(run_id, "completed")
        return {
            "run_id": run_id,
            "status": status,
            "terminal": status == "completed",
            "success": status == "completed",
            "live": {"status": status},
            "logs": ["temu goods_data gold path"],
        }

    async def cancel_prepared_run(self, prepared_id, status="cancelled", reason=""):
        return {"ok": True}


class AgentScriptCatalogTests(unittest.TestCase):
    def test_scan_all_catalog_has_temu_goods_data_and_semir_cloud(self):
        rows = list_catalog_task_keys()
        keys = {(row["adapter_id"], row["task_id"]) for row in rows}
        self.assertGreaterEqual(len(rows), 60, "expected full adapter task catalog")
        self.assertIn(("temu", "goods_data"), keys)
        self.assertIn(("semir-cloud-drive", "batch_image_download"), keys)

    def test_empty_search_returns_full_catalog_count(self):
        catalog = list_catalog_task_keys()
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)
            # Capture snapshots may need real files under adapters; scan_all returns installed+repo.
            result = scripts.search(session["session_id"], "")
            self.assertEqual(result["result_count"], len(catalog))
            # Model-facing list is truncated; full coverage stays on search_token.
            self.assertLessEqual(len(result["results"]), 12)
            self.assertEqual(len(result["results"]), result["returned_count"])
            self.assertEqual(len(result["top_hits"]), len(result["results"]))
            if len(catalog) > 12:
                self.assertTrue(result["truncated"])
            found = {(item["adapter_id"], item["task_id"]) for item in result["results"]}
            self.assertTrue(found)

    def test_search_top_hits_include_compact_capability_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(
                store,
                catalog_provider=adapter_loader.scan_all,
                execution_snapshot_provider=lambda adapter, task: scripts_module.capture_installed_task_execution_snapshot(adapter, task),
            )
            result = scripts.search(session["session_id"], "森马云盘 下载 款号")
            semir = next(
                item
                for item in result["top_hits"]
                if item["adapter_id"] == "semir-cloud-drive" and item["task_id"] == "batch_image_download"
            )

            self.assertIn("capability_profile", semir)
            self.assertIn("purpose_summary", semir["capability_profile"])
            self.assertIn("download", semir["capability_profile"]["supported_actions"])
            self.assertNotIn("raw_source", semir["capability_profile"])

    def test_inspect_returns_full_safe_capability_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)
            search = scripts.search(session["session_id"], "semir-cloud-drive batch_image_download")
            inspected = scripts.inspect(session["session_id"], search["search_token"], "semir-cloud-drive", "batch_image_download")

            self.assertIn("capability_profile", inspected)
            self.assertIn("profile_hash", inspected)
            self.assertIn("download_urls", inspected["capability_profile"]["runtime_actions"])
            self.assertNotIn("/Users/", str(inspected["capability_profile"]))

    def test_natural_language_search_ranks_temu_goods_data(self):
        haystack = (
            "temu Temu 运营助手 goods_data goods data 商品数据 "
            "抓取 Temu 商品数据（支付件数、趋势等） "
            "https://agentseller.temu.com/newon/goods-data"
        )
        score = score_script_search_match(haystack, "导出 Temu 近7天商品数据")
        self.assertGreater(score, 0)
        miss = score_script_search_match(haystack, "完全不相关的 spanner 查询 xyz")
        self.assertEqual(miss, 0)

        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)
            result = scripts.search(session["session_id"], "Temu 商品数据 近7日")
            keys = [(item["adapter_id"], item["task_id"]) for item in result["results"]]
            self.assertIn(("temu", "goods_data"), keys)
            # goods_data should rank at or near the top for this query
            top = keys[:5]
            self.assertIn(("temu", "goods_data"), top)

    def test_explicit_platform_and_action_queries_keep_expected_capability_in_top_hits(self):
        scenarios = [
            ("MOP 云盘下载文件夹", ("mop-ops-assistant", "cloud_folder_download")),
            ("唯品会导出商品数据", ("vipshop-ops-assistant", "light_supply_goods_report")),
            ("抖音下载商品数据", ("tiktok-ops-assistant", "product_management_export")),
            ("用森马云盘批量下载商品图", ("semir-cloud-drive", "batch_image_download")),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)

            for query, expected in scenarios:
                with self.subTest(query=query):
                    result = scripts.search(session["session_id"], query, limit=12)
                    keys = [(item["adapter_id"], item["task_id"]) for item in result["top_hits"]]
                    self.assertIn(expected, keys)

    def test_l0_every_catalog_task_is_inspectable(self):
        """L0: full empty-search coverage + inspect each task via precise query.

        Precise query keeps catalog capture cheap enough for CI (empty re-search
        per task would re-fingerprint the whole tree O(n^2)).
        """
        catalog = list_catalog_task_keys()
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(
                store,
                catalog_provider=adapter_loader.scan_all,
                execution_snapshot_provider=lambda adapter, task: scripts_module.build_task_execution_snapshot(adapter, task),
            )
            empty = scripts.search(session["session_id"], "")
            self.assertEqual(empty["result_count"], len(catalog))
            self.assertLessEqual(len(empty["results"]), 12)

            failures = []
            for row in catalog:
                query = f"{row['adapter_id']} {row['task_id']}"
                token = scripts.search(session["session_id"], query)["search_token"]
                try:
                    inspected = scripts.inspect(
                        session["session_id"],
                        token,
                        row["adapter_id"],
                        row["task_id"],
                    )
                except Exception as exc:  # noqa: BLE001 - collect matrix failures
                    failures.append(f"{row['adapter_id']}:{row['task_id']}: {exc}")
                    continue
                if not inspected.get("capability_ref"):
                    failures.append(f"{row['adapter_id']}:{row['task_id']}: missing capability_ref")
                if not inspected.get("capability_profile"):
                    failures.append(f"{row['adapter_id']}:{row['task_id']}: missing capability_profile")
            self.assertEqual(failures, [], "L0 inspect failures:\n" + "\n".join(failures[:20]))


class AgentTemuGoodsDataGoldPathTests(unittest.IsolatedAsyncioTestCase):
    """P1a gold path: real Temu adapter from scan_all, mocked only runtime bridge side effects."""

    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.bridge = FakeRuntimeBridge()
        self.service = AgentService(self.store, runtime_bridge=self.bridge)
        self.service.script_execution_snapshot_provider = (
            lambda adapter, task: scripts_module.build_task_execution_snapshot(adapter, task)
        )
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "导出 Temu 近7天商品数据",
            "auto",
            self.session["model_ref"],
        )

    async def asyncTearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    async def _wait_for_approval(self):
        for _ in range(80):
            approvals = [
                approval
                for approval in self.store.list_approvals_for_turn(self.turn["turn_id"])
                if approval["state"] == "pending"
            ]
            if approvals:
                return approvals[-1]
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for prepared approval")

    async def test_temu_goods_data_search_inspect_run_returns_terminal_result(self):
        adapters = list(adapter_loader.scan_all() or [])
        temu = next((item for item in adapters if getattr(item, "id", "") == "temu"), None)
        self.assertIsNotNone(temu, "temu adapter must be present in scan_all")

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=adapters):
            search = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-search-temu",
                "scripts_search",
                {"query": "Temu 商品数据"},
                "idem-search-temu-goods",
            )
            results = search["output"]["results"]
            self.assertTrue(any(item["adapter_id"] == "temu" and item["task_id"] == "goods_data" for item in results))

            inspect = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-inspect-temu",
                "scripts_inspect",
                {
                    "search_token": search["output"]["search_token"],
                    "adapter_id": "temu",
                    "task_id": "goods_data",
                },
                "idem-inspect-temu-goods",
            )
            ref = inspect["output"]["capability_ref"]
            self.assertTrue(ref)
            param_ids = {item.get("id") for item in inspect["output"].get("params") or []}
            self.assertIn("time_range", param_ids)
            self.assertIn("mode", param_ids)

            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-temu",
                    "scripts_run",
                    {
                        "capability_ref": ref,
                        "params": {"mode": "new", "time_range": "近7日"},
                    },
                    "idem-run-temu-goods",
                )
            )
            approval = await self._wait_for_approval()
            await self.service.decide_approval(approval["approval_id"], "allow_once")
            result = await asyncio.wait_for(pending, timeout=3)

        self.assertIn("run_ref", result["output"])
        self.assertEqual(result["output"].get("status"), "completed")
        self.assertTrue(result["output"].get("terminal"))
        self.assertTrue(result["output"].get("success"))
        self.assertEqual(len(self.bridge.prepared), 1)
        self.assertEqual(self.bridge.prepared[0]["adapter_id"], "temu")
        self.assertEqual(self.bridge.prepared[0]["task_id"], "goods_data")
        self.assertEqual(self.bridge.prepared[0]["params"].get("time_range"), "近7日")
        self.assertEqual(len(self.bridge.dispatched), 1)

        # get_run should resolve the reserved run_ref through the service tool surface.
        get_run = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-get-temu",
            "scripts_get_run",
            {"run_ref": result["output"]["run_ref"]},
            "idem-get-temu-goods",
        )
        self.assertIn(get_run["output"].get("status"), {"completed", "complete", "succeeded", "success", "running", "queued"})


if __name__ == "__main__":
    unittest.main()
