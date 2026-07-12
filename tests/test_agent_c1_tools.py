import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs, canonical_id_for_wire
from core.agent.capabilities.scripts import CapabilityBindingError, ScriptCapabilities
from core.models import AdapterManifest, TaskDefinition


EXPECTED_C1_IDS = [
    "scripts.search",
    "scripts.inspect",
    "scripts.run",
    "scripts.get_run",
    "scripts.control",
    "chrome.health",
    "chrome.list_tabs",
    "data.list_outputs",
    "data.preview_table",
    "data.summarize_output",
]


class AgentC1ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.session_a = self.store.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.session_b = self.store.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.adapter = AdapterManifest(
            id="temu",
            name="Temu",
            entry_url="https://agentseller.temu.com",
            tasks=[
                TaskDefinition(
                    id="goods_data",
                    name="商品数据",
                    script="goods.js",
                    params=[],
                )
            ],
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_execution_mode_contains_only_ten_c1_tools(self):
        tools = build_tool_specs(mode="执行", development_zone=False)

        self.assertEqual([tool.canonical_id for tool in tools], EXPECTED_C1_IDS)
        self.assertEqual([tool.wire_name for tool in tools], [item.replace(".", "_") for item in EXPECTED_C1_IDS])
        self.assertTrue(all("." not in tool.wire_name for tool in tools))
        self.assertTrue(all(tool.schema_version == 1 for tool in tools))
        self.assertNotIn("shell.run", [tool.canonical_id for tool in tools])
        self.assertNotIn("files.read", [tool.canonical_id for tool in tools])
        self.assertNotIn("author.install_adapter", [tool.canonical_id for tool in tools])

    def test_wire_name_round_trips_canonical_ids_that_contain_underscores(self):
        for canonical_id in EXPECTED_C1_IDS:
            with self.subTest(canonical_id=canonical_id):
                self.assertEqual(canonical_id_for_wire(canonical_id.replace(".", "_")), canonical_id)

    def test_run_requires_capability_ref_from_same_session(self):
        scripts = ScriptCapabilities(
            self.store,
            catalog_provider=lambda: [self.adapter],
            run_dispatcher=lambda adapter_id, task_id, params: {"run_id": "run-1"},
        )

        token = scripts.search(self.session_a["session_id"], "temu")["search_token"]
        ref = scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")["capability_ref"]

        with self.assertRaises(CapabilityBindingError):
            scripts.run(self.session_b["session_id"], ref, {"time_range": "近7日"})

    def test_search_token_and_capability_ref_bind_catalog_and_arguments(self):
        scripts = ScriptCapabilities(
            self.store,
            catalog_provider=lambda: [self.adapter],
            run_dispatcher=lambda adapter_id, task_id, params: {"adapter_id": adapter_id, "task_id": task_id, "params": params},
        )

        token = scripts.search(self.session_a["session_id"], "temu")["search_token"]
        ref = scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")["capability_ref"]
        result = scripts.run(self.session_a["session_id"], ref, {"time_range": "近7日"})

        self.assertEqual(result["status"], "submitted")
        self.assertEqual(result["run"]["adapter_id"], "temu")
        self.assertEqual(result["run"]["task_id"], "goods_data")
        with self.assertRaises(CapabilityBindingError):
            scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")
        with self.assertRaises(CapabilityBindingError):
            scripts.run(self.session_a["session_id"], ref, {"time_range": "近30日"})


class AgentC1ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store)
        self.session = self.service.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "查看 Chrome",
            "执行",
            self.session["model_ref"],
        )

    def tearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    def _api_request(self, method: str, path: str, json_body: dict | None = None):
        async def run_request():
            from core import api_server

            body = json.dumps(json_body or {}).encode("utf-8") if json_body is not None else b""
            messages = []
            sent = False

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message)

            original_service = api_server.agent_service
            api_server.agent_service = self.service
            try:
                await api_server.app(
                    {
                        "type": "http",
                        "asgi": {"version": "3.0"},
                        "http_version": "1.1",
                        "method": method,
                        "scheme": "http",
                        "path": path,
                        "raw_path": path.encode("utf-8"),
                        "query_string": b"",
                        "headers": [
                            (api_server.API_TOKEN_HEADER.encode("latin-1"), b"test-token"),
                            (b"content-type", b"application/json"),
                        ],
                        "client": ("127.0.0.1", 12345),
                        "server": ("127.0.0.1", 18765),
                    },
                    receive,
                    send,
                )
            finally:
                api_server.agent_service = original_service

            status = next(item["status"] for item in messages if item["type"] == "http.response.start")
            response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            return status, json.loads(response_body.decode("utf-8") or "{}")

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "test-token"}, clear=False):
            return asyncio.run(run_request())

    def test_tool_execute_persists_before_dispatch_and_reuses_idempotent_result(self):
        with patch("core.agent.capabilities.chrome.get_bridge") as get_bridge:
            get_bridge.return_value.is_available.return_value = True
            first_status, first_body = self._api_request(
                "POST",
                "/agent/tools/execute",
                {
                    "turn_id": self.turn["turn_id"],
                    "tool_call_id": "call-chrome-health",
                    "name": "chrome_health",
                    "args": {},
                    "idempotency_key": "idem-1",
                },
            )
            get_bridge.return_value.is_available.return_value = False
            second_status, second_body = self._api_request(
                "POST",
                "/agent/tools/execute",
                {
                    "turn_id": self.turn["turn_id"],
                    "tool_call_id": "call-chrome-health",
                    "name": "chrome_health",
                    "args": {},
                    "idempotency_key": "idem-1",
                },
            )

        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertEqual(first_body, second_body)
        self.assertTrue(first_body["output"]["available"])
        self.assertEqual(self.store.get_tool_call("call-chrome-health")["status"], "completed")


if __name__ == "__main__":
    unittest.main()
