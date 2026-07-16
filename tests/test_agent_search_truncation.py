"""scripts.search returns truncated top hits while preserving full inspect tokens."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import adapter_loader
from core.agent.capabilities.scripts import ScriptCapabilities
from core.agent.event_dto import public_agent_event
from core.agent.models import ModelRef
from core.agent.store import AgentStore


class ScriptSearchTruncationTests(unittest.TestCase):
    def test_search_truncates_results_but_keeps_full_token_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AgentStore(Path(tmp) / "agent.db")
            session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            scripts = ScriptCapabilities(store, catalog_provider=adapter_loader.scan_all)
            result = scripts.search(session["session_id"], "", limit=8)
            self.assertGreater(result["result_count"], 8)
            self.assertEqual(result["returned_count"], 8)
            self.assertEqual(len(result["results"]), 8)
            self.assertEqual(len(result["top_hits"]), 8)
            self.assertTrue(result["truncated"])
            self.assertIn("search_token", result)
            # Inspect must still work for a non-top-visible task when query re-search hits it.
            token = scripts.search(session["session_id"], "temu goods_data")["search_token"]
            inspected = scripts.inspect(session["session_id"], token, "temu", "goods_data")
            self.assertTrue(inspected.get("capability_ref"))

    def test_tool_result_public_dto_keeps_top_hits_not_raw_result(self):
        event = public_agent_event(
            {
                "type": "tool_result",
                "payload": {
                    "tool_call_id": "call-1",
                    "name": "scripts_search",
                    "status": "tool_finished",
                    "result": {"path": "/secret/file.xlsx", "results": [{"adapter_id": "temu"}]},
                    "result_count": 12,
                    "returned_count": 2,
                    "truncated": True,
                    "top_hits": [
                        {
                            "adapter_id": "temu",
                            "adapter_name": "Temu",
                            "task_id": "goods_data",
                            "task_name": "商品数据",
                            "score": 90,
                            "capability_profile": {
                                "purpose_summary": "导出 Temu 商品数据",
                                "supported_actions": ["export"],
                            },
                        }
                    ],
                    "summary": {
                        "result_count": 12,
                        "top_hits": [
                            {
                                "adapter_id": "temu",
                                "task_id": "goods_data",
                                "adapter_name": "Temu",
                                "task_name": "商品数据",
                            }
                        ],
                    },
                },
            }
        )
        payload = event["payload"]
        self.assertNotIn("result", payload)
        self.assertEqual(payload["result_count"], 12)
        self.assertEqual(payload["top_hits"][0]["task_id"], "goods_data")
        self.assertIn("capability_profile", payload["top_hits"][0])
        self.assertNotIn("raw_source", str(payload["top_hits"][0]["capability_profile"]))
        self.assertIn("summary", payload)


if __name__ == "__main__":
    unittest.main()
