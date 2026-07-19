import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from core import api_server, data_sink
from core.api_server import _read_local_excel
from core.agent.capabilities.data import DataCapabilities
from core.agent.models import AgentStateConflict, ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs, canonical_id_for_wire
from core.agent.capabilities.scripts import CapabilityBindingError, ScriptCapabilities
from core.agent.capabilities import scripts as scripts_module
from core.agent.capabilities.chrome import ChromeCapabilities
from core.models import AdapterManifest, TaskDefinition


EXPECTED_C1_IDS = [
    "scripts.search",
    "scripts.inspect",
    "scripts.run",
    "scripts.get_run",
    "scripts.control",
    "chrome.health",
    "chrome.ensure_open",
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
        self.turn_a = self.store.create_turn(self.session_a["session_id"], "run", "执行", self.session_a["model_ref"])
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
        self.temp_dir.cleanup()

    def test_execution_mode_contains_orchestration_c1_c2_tools(self):
        # Product: 执行/auto/ask/manual share C1+C2 and the low-risk memory
        # pack so the model can observe when scripts miss and reuse preferences.
        tools = build_tool_specs(mode="执行", development_zone=False)
        expected = list(EXPECTED_C1_IDS) + [
            "browser.observe",
            "knowledge.search",
            "memory.remember",
            "memory.search",
            "memory.forget",
        ]

        self.assertEqual([tool.canonical_id for tool in tools], expected)
        self.assertEqual([tool.wire_name for tool in tools], [item.replace(".", "_") for item in expected])
        self.assertEqual(len(tools), 16)
        self.assertTrue(all("." not in tool.wire_name for tool in tools))
        self.assertTrue(all(tool.schema_version == 1 for tool in tools))
        self.assertNotIn("shell.run", [tool.canonical_id for tool in tools])
        self.assertNotIn("files.read", [tool.canonical_id for tool in tools])
        self.assertNotIn("author.install_adapter", [tool.canonical_id for tool in tools])

    def test_wire_name_round_trips_canonical_ids_that_contain_underscores(self):
        for canonical_id in EXPECTED_C1_IDS:
            with self.subTest(canonical_id=canonical_id):
                self.assertEqual(canonical_id_for_wire(canonical_id.replace(".", "_")), canonical_id)

    def test_chrome_list_tabs_exposes_no_target_or_cdp_selector_values(self):
        with patch("core.agent.capabilities.chrome.get_bridge") as get_bridge:
            get_bridge.return_value.get_tabs.return_value = [
                {
                    "id": "target-raw-secret",
                    "type": "page",
                    "title": "Seller Center",
                    "url": "https://seller.example.test/orders",
                    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/target-raw-secret",
                }
            ]

            result = ChromeCapabilities().list_tabs(self.session_a["session_id"])

        self.assertEqual(result, {
            "tabs": [
                {
                    "type": "page",
                    "title": "Seller Center",
                    "url": "https://seller.example.test/orders",
                }
            ],
            "count": 1,
        })
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("target-raw-secret", serialized)
        self.assertNotIn("webSocketDebuggerUrl", serialized)
        self.assertNotIn("9222", serialized)

    def test_run_requires_capability_ref_from_same_session(self):
        scripts = ScriptCapabilities(
            self.store,
            catalog_provider=lambda: [self.adapter],
            run_dispatcher=lambda adapter_id, task_id, params: {"run_id": "run-1"},
        )

        token = scripts.search(self.session_a["session_id"], "temu")["search_token"]
        ref = scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")["capability_ref"]

        with self.assertRaises(CapabilityBindingError):
            asyncio.run(scripts.run(self.session_b["session_id"], self.turn_a["turn_id"], "call-cross-session", ref, {"time_range": "近7日"}))

    def test_search_token_and_capability_ref_bind_catalog_and_arguments_without_direct_start(self):
        scripts = ScriptCapabilities(
            self.store,
            catalog_provider=lambda: [self.adapter],
            run_dispatcher=lambda adapter_id, task_id, params: {
                "run_id": f"{adapter_id}::{task_id}",
                "adapter_id": adapter_id,
                "task_id": task_id,
                "params": params,
            },
        )

        token = scripts.search(self.session_a["session_id"], "temu")["search_token"]
        ref = scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")["capability_ref"]
        claimed = scripts.validate_and_claim_run(
            self.session_a["session_id"],
            "call-claim-run",
            ref,
            {"time_range": "近7日"},
        )

        self.assertEqual(claimed["adapter_id"], "temu")
        self.assertEqual(claimed["task_id"], "goods_data")
        self.assertEqual(claimed["params"], {"time_range": "近7日", "limit": 20})
        self.assertEqual(claimed["risk"], {
            "effect_level": "remote_mutate",
            "egress_level": "business_detail",
        })
        self.assertRegex(claimed["task_execution_fingerprint"], r"^[0-9a-f]{64}$")
        with self.store._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM agent_capability_refs WHERE capability_ref=?",
                (ref,),
            ).fetchone()
        persisted = json.loads(row["payload_json"])
        self.assertEqual(
            persisted["task_execution_fingerprint"],
            claimed["task_execution_fingerprint"],
        )
        self.assertEqual(persisted["risk"], claimed["risk"])
        with self.assertRaises(CapabilityBindingError):
            scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")
        self.store.release_capability_ref_claim(ref, "call-claim-run")
        with self.assertRaisesRegex(CapabilityBindingError, "direct"):
            asyncio.run(scripts.run(self.session_a["session_id"], self.turn_a["turn_id"], "call-direct-run", ref, {"time_range": "近7日"}))

    def test_scripts_run_revalidates_params_schema_hash_before_dispatch(self):
        scripts = ScriptCapabilities(
            self.store,
            catalog_provider=lambda: [self.adapter],
            run_dispatcher=lambda adapter_id, task_id, params: {"run_id": f"{adapter_id}::{task_id}"},
        )
        token = scripts.search(self.session_a["session_id"], "temu")["search_token"]
        ref = scripts.inspect(self.session_a["session_id"], token, "temu", "goods_data")["capability_ref"]
        with sqlite3.connect(self.root / "agent-runtime.db") as conn:
            row = conn.execute("SELECT payload_json FROM agent_capability_refs WHERE capability_ref=?", (ref,)).fetchone()
            payload = json.loads(row[0])
            payload["params_schema"].append({"id": "__task_instance_uid", "type": "text", "required": False})
            conn.execute(
                "UPDATE agent_capability_refs SET payload_json=? WHERE capability_ref=?",
                (json.dumps(payload, ensure_ascii=False), ref),
            )

        with self.assertRaisesRegex(CapabilityBindingError, "schema"):
            scripts.validate_and_claim_run(
                self.session_a["session_id"],
                "call-schema-tamper",
                ref,
                {"time_range": "近7日", "__task_instance_uid": "escape"},
            )

    def test_catalog_revision_and_task_fingerprint_bind_execution_definition(self):
        base_task = {
            "id": "goods_data",
            "name": "商品数据",
            "script": "goods.js",
            "entry_url": "https://agentseller.temu.com/goods",
            "browser_workspace": True,
            "browser_concurrency": {
                "mode": "read_safe",
                "site_scope": "temu-seller",
                "requires_foreground": False,
            },
            "params": [{"id": "time_range", "type": "text", "required": True}],
            "risk": {"effect_level": "irreversible", "egress_level": "business_detail"},
        }
        base_adapter = {
            "id": "temu",
            "version": "1.0.0",
            "entry_url": "https://agentseller.temu.com",
            "tab_match_prefixes": ["https://agentseller.temu.com/goods"],
            "tasks": [base_task],
        }
        base_fingerprint = scripts_module.task_execution_fingerprint(base_adapter, base_task)
        base_revision = scripts_module._catalog_revision([base_adapter])
        mutations = {
            "risk": {"risk": {"effect_level": "local_read", "egress_level": "none"}},
            "script": {"script": "goods-v2.js"},
            "entry-url": {"entry_url": "https://agentseller.temu.com/goods-v2"},
            "browser-workspace": {"browser_workspace": False},
            "browser-concurrency": {"browser_concurrency": {"mode": "exclusive", "site_scope": "temu-seller"}},
        }

        for label, change in mutations.items():
            with self.subTest(label=label):
                changed_task = {**base_task, **change}
                changed_adapter = {**base_adapter, "tasks": [changed_task]}
                self.assertNotEqual(
                    scripts_module.task_execution_fingerprint(changed_adapter, changed_task),
                    base_fingerprint,
                )
                self.assertNotEqual(scripts_module._catalog_revision([changed_adapter]), base_revision)

        changed_adapter = {
            **base_adapter,
            "tab_match_prefixes": ["https://agentseller.temu.com/orders"],
        }
        self.assertNotEqual(
            scripts_module.task_execution_fingerprint(changed_adapter, base_task),
            base_fingerprint,
        )
        self.assertNotEqual(scripts_module._catalog_revision([changed_adapter]), base_revision)

    def test_installed_execution_snapshot_freezes_manifest_task_probe_and_auth_bytes(self):
        adapter_root = self.root / "installed-temu"
        adapter_root.mkdir()
        manifest = {
            "id": "temu",
            "name": "Temu",
            "version": "1.0.0",
            "entry_url": "https://agentseller.temu.com",
            "auth": {"check_script": "auth.js", "login_url": "https://agentseller.temu.com/login"},
            "tasks": [{
                "id": "goods_data",
                "name": "商品数据",
                "script": "goods.js",
                "param_probe_script": "probe.js",
                "browser_workspace": True,
                "risk": {"effect_level": "remote_mutate", "egress_level": "business_detail"},
                "params": [],
                "output": [],
            }],
        }
        manifest_path = adapter_root / "manifest.yaml"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        sources = {
            "goods.js": b"window.__taskVersion = 'a';",
            "probe.js": b"window.__probeVersion = 'a';",
            "auth.js": b"window.__authVersion = 'a';",
        }
        for relative_path, content in sources.items():
            (adapter_root / relative_path).write_bytes(content)

        capture = getattr(scripts_module, "capture_installed_task_execution_snapshot", None)
        self.assertIsNotNone(capture)
        with patch("core.agent.capabilities.scripts.adapter_loader.get_adapter_dir", return_value=adapter_root):
            original = capture(self.adapter, self.adapter.tasks[0])
            self.assertEqual(original.executable_bytes("goods.js"), sources["goods.js"])

            for relative_path in ("goods.js", "probe.js", "auth.js"):
                with self.subTest(relative_path=relative_path):
                    path = adapter_root / relative_path
                    path.write_bytes(sources[relative_path] + b"// replacement")
                    changed = capture(self.adapter, self.adapter.tasks[0])
                    self.assertNotEqual(changed.fingerprint, original.fingerprint)
                    path.write_bytes(sources[relative_path])

            changed_manifest = json.loads(json.dumps(manifest))
            changed_manifest["tasks"][0]["risk"] = {
                "effect_level": "irreversible",
                "egress_level": "business_detail",
            }
            manifest_path.write_text(json.dumps(changed_manifest), encoding="utf-8")
            changed = capture(self.adapter, self.adapter.tasks[0])
            self.assertNotEqual(changed.fingerprint, original.fingerprint)

        (adapter_root / "goods.js").write_bytes(b"window.__taskVersion = 'after';")
        self.assertEqual(original.executable_bytes("goods.js"), sources["goods.js"])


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

    def test_idempotency_key_reuse_with_different_request_returns_retryable_409(self):
        with patch("core.agent.capabilities.chrome.get_bridge") as get_bridge:
            get_bridge.return_value.is_available.return_value = True
            first_status, _first_body = self._api_request(
                "POST",
                "/agent/tools/execute",
                {
                    "turn_id": self.turn["turn_id"],
                    "tool_call_id": "call-health-a",
                    "name": "chrome_health",
                    "args": {},
                    "idempotency_key": "idem-conflict",
                },
            )
            second_status, second_body = self._api_request(
                "POST",
                "/agent/tools/execute",
                {
                    "turn_id": self.turn["turn_id"],
                    "tool_call_id": "call-tabs-b",
                    "name": "chrome_list_tabs",
                    "args": {"unexpected": True},
                    "idempotency_key": "idem-conflict",
                },
            )

        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 409)
        self.assertEqual(second_body["detail"]["code"], "idempotency_conflict")
        self.assertFalse(second_body["detail"]["retryable"])
        self.assertIn("different request", second_body["detail"]["message"])

    def test_pending_idempotency_replay_returns_retryable_409_not_empty_success(self):
        call, should_dispatch = self.store.begin_tool_call(
            turn_id=self.turn["turn_id"],
            tool_call_id="call-pending",
            tool_name="chrome.health",
            args={},
            idempotency_key="idem-pending",
        )
        self.assertTrue(should_dispatch)
        self.assertEqual(call["status"], "pending")

        status, body = self._api_request(
            "POST",
            "/agent/tools/execute",
            {
                "turn_id": self.turn["turn_id"],
                "tool_call_id": "call-pending",
                "name": "chrome_health",
                "args": {},
                "idempotency_key": "idem-pending",
            },
        )

        self.assertEqual(status, 409)
        self.assertEqual(body["detail"]["code"], "tool_call_in_progress")
        self.assertTrue(body["detail"]["retryable"])

    def test_failed_idempotent_replay_returns_persisted_error_without_dispatch(self):
        async def fail_once():
            with self.assertRaises(RuntimeError):
                await self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-failed-replay",
                    "scripts_get_run",
                    {"run_ref": "runref-missing"},
                    "idem-failed-replay",
                )

        asyncio.run(fail_once())
        replay = asyncio.run(
            self.service.execute_tool(
                self.turn["turn_id"],
                "call-failed-replay",
                "scripts_get_run",
                {"run_ref": "runref-missing"},
                "idem-failed-replay",
            )
        )

        self.assertEqual(replay["status"], "failed")
        self.assertIn("runtime bridge", replay["error"])

    def test_data_preview_tool_rejects_raw_path_argument(self):
        raw_path = str(self.root / "output.csv")

        async def run_tool():
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-raw-path-preview",
                "data_preview_table",
                {"path": raw_path, "provider_id": "1xm"},
                "idem-raw-path-preview",
            )

        with self.assertRaises(PermissionError):
            asyncio.run(run_tool())


class FakeRuntimeBridge:
    def __init__(self):
        self.started = []
        self.controls = []
        self.fail_start = False
        self.status_by_run = {}
        self.terminal_by_run = {}
        self.prepared = []
        self.evidence = []
        self.dispatched = []
        self.cancelled = []
        self.expected_task_fingerprints = []

    async def prepare_run(
        self,
        adapter_id: str,
        task_id: str,
        params: dict,
        expected_task_execution_fingerprint: str = "",
    ) -> dict:
        self.expected_task_fingerprints.append(str(expected_task_execution_fingerprint or ""))
        descriptor = {
            "prepared_id": f"prepared-{len(self.prepared) + 1}",
            "run_uid": f"{adapter_id}::{task_id}",
            "task_run_id": len(self.prepared) + 1,
            "browser_binding_id": "binding-1",
            "runtime_generation": "runtime-gen-1",
            "target_generation": 1,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "adapter_label": adapter_id,
            "task_label": task_id,
            "task_execution_fingerprint": str(expected_task_execution_fingerprint or ""),
        }
        self.prepared.append((adapter_id, task_id, dict(params or {}), descriptor))
        return descriptor

    async def capture_approval_evidence(self, prepared_id: str) -> dict:
        payload = {
            "evidence_hash": f"sha256:{prepared_id}",
            "evidence_url": f"/agent/evidence/{prepared_id}.png",
            "url": "https://agentseller.temu.com/goods",
            "captured_at": "2026-07-13T00:00:00+00:00",
        }
        self.evidence.append((prepared_id, payload))
        return payload

    async def dispatch_prepared_run(self, prepared_id: str) -> dict:
        prepared = next(item for item in self.prepared if item[3]["prepared_id"] == prepared_id)
        adapter_id, task_id, params, _descriptor = prepared
        self.started.append((adapter_id, task_id, dict(params or {})))
        self.dispatched.append(prepared_id)
        if self.fail_start:
            raise RuntimeError("runner exploded")
        return {"ok": True, "run_id": f"{adapter_id}::{task_id}", "adapter_id": adapter_id, "task_id": task_id}

    async def wait_run_terminal(self, runtime_handle: dict, signal=None) -> dict:
        run_id = str((runtime_handle or {}).get("run_id") or "")
        terminal = self.terminal_by_run.get(run_id)
        if terminal is not None:
            return {"run_id": run_id, **dict(terminal)}
        status = self.status_by_run.get(run_id, "completed")
        return {"run_id": run_id, "status": status, "terminal": status in {"completed", "failed"}, "success": status == "completed"}

    async def cancel_prepared_run(self, prepared_id: str, status: str = "cancelled", error: str = "cancelled") -> dict:
        self.cancelled.append((prepared_id, status, error))
        return {"ok": True}

    def get_run(self, run_id: str) -> dict:
        status = self.status_by_run.get(run_id, "running")
        return {"run_id": run_id, "status": status, "live": {"status": status}, "logs": ["line 1"]}

    def control(self, run_id: str, action: str) -> dict:
        self.controls.append((run_id, action))
        return {"ok": True, "run_id": run_id, "status": f"{action}ed"}


class AgentC1RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.bridge = FakeRuntimeBridge()
        self.service = AgentService(self.store, runtime_bridge=self.bridge)
        self.service.script_execution_snapshot_provider = (
            lambda adapter, task: scripts_module.build_task_execution_snapshot(adapter, task)
        )
        self.session = self.service.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(self.session["session_id"], "run temu", "执行", self.session["model_ref"])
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

    async def _capability_ref(self, suffix: str = "") -> str:
        tag = f"-{suffix}" if suffix else ""
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            search = await self.service.execute_tool(
                self.turn["turn_id"],
                f"call-search{tag}",
                "scripts_search",
                {"query": "temu"},
                f"idem-search{tag}",
            )
            inspect = await self.service.execute_tool(
                self.turn["turn_id"],
                f"call-inspect{tag}",
                "scripts_inspect",
                {
                    "search_token": search["output"]["search_token"],
                    "adapter_id": "temu",
                    "task_id": "goods_data",
                },
                f"idem-inspect{tag}",
            )
        return inspect["output"]["capability_ref"]

    async def _wait_for_approval(self, turn_id: str | None = None):
        target_turn_id = turn_id or self.turn["turn_id"]
        for _ in range(50):
            approvals = [
                approval
                for approval in self.store.list_approvals_for_turn(target_turn_id)
                if approval["state"] == "pending"
            ]
            if approvals:
                return approvals[-1]
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for prepared approval")

    async def _approved_script_run(self, tool_call_id: str, idem: str, ref: str, params: dict):
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    tool_call_id,
                    "scripts_run",
                    {"capability_ref": ref, "params": params},
                    idem,
                )
            )
            approval = await self._wait_for_approval()
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        return await asyncio.wait_for(pending, timeout=1)

    async def _script_run_with_dispatch_failure(self, tool_call_id: str, idem: str, ref: str, params: dict):
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    tool_call_id,
                    "scripts_run",
                    {"capability_ref": ref, "params": params},
                    idem,
                )
            )
            approval = await self._wait_for_approval()
        with self.assertRaises(RuntimeError):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        with self.assertRaises(RuntimeError):
            await asyncio.wait_for(pending, timeout=1)

    async def test_scripts_run_uses_runtime_bridge_once_and_idempotent_replay_reuses_result(self):
        ref = await self._capability_ref()

        first = await self._approved_script_run("call-run", "idem-run", ref, {"time_range": "近7日"})
        second = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-run",
            "scripts_run",
            {"capability_ref": ref, "params": {"time_range": "近7日"}},
            "idem-run",
        )

        self.assertEqual(first, second)
        self.assertIn("run_ref", first["output"])
        self.assertEqual(first["output"]["status"], "completed")
        self.assertTrue(first["output"]["terminal"])
        self.assertTrue(first["output"]["success"])
        self.assertNotIn("run", first["output"])
        self.assertNotIn("run_id", first["output"])
        self.assertEqual(self.bridge.started, [("temu", "goods_data", {"time_range": "近7日", "limit": 20})])

    async def test_scripts_get_run_and_control_use_runtime_bridge_and_validate_action(self):
        ref = await self._capability_ref()
        submitted = await self._approved_script_run("call-submit-for-control", "idem-submit-for-control", ref, {"time_range": "近7日"})
        run_ref = submitted["output"]["run_ref"]
        self.bridge.status_by_run["temu::goods_data"] = "running"
        status = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-status",
            "scripts_get_run",
            {"run_ref": run_ref},
            "idem-status",
        )
        paused = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-pause",
            "scripts_control",
            {"run_ref": run_ref, "action": "pause"},
            "idem-pause",
        )

        self.assertEqual(status["output"]["status"], "running")
        self.assertFalse(status["output"]["terminal"])
        self.assertFalse(status["output"]["success"])
        self.assertEqual(status["output"]["live"]["status"], "running")
        self.assertEqual(paused["output"]["status"], "pauseed")
        self.assertEqual(self.bridge.controls, [("temu::goods_data", "pause")])
        with self.assertRaises(ValueError):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-invalid-control",
                "scripts_control",
                {"run_ref": run_ref, "action": "delete"},
                "idem-invalid-control",
            )

    async def test_completed_turn_is_rejected_until_script_run_ref_is_terminal_success(self):
        ref = await self._capability_ref()
        submitted = await self._approved_script_run("call-terminal-gate", "idem-terminal-gate", ref, {"time_range": "近7日"})
        self.bridge.status_by_run["temu::goods_data"] = "running"

        with self.assertRaises(AgentStateConflict):
            await self.service.settle_turn(self.turn["turn_id"], "completed", {})
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "running")

        self.bridge.status_by_run["temu::goods_data"] = "failed"
        with self.assertRaises(AgentStateConflict):
            await self.service.settle_turn(self.turn["turn_id"], "completed", {})
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "running")

        self.bridge.status_by_run["temu::goods_data"] = "completed"
        settled = await self.service.settle_turn(self.turn["turn_id"], "completed", {})

        self.assertEqual(submitted["output"]["status"], "completed")
        self.assertEqual(settled["status"], "completed")

    async def test_scripts_run_failure_marks_tool_call_failed_and_allows_fresh_retry(self):
        ref = await self._capability_ref()
        self.bridge.fail_start = True

        await self._script_run_with_dispatch_failure(
            "call-run-fail",
            "idem-run-fail",
            ref,
            {"time_range": "近7日"},
        )

        persisted = self.store.get_tool_call("call-run-fail")
        self.assertEqual(persisted["status"], "failed")
        self.assertIn("runner exploded", persisted["error"])

        self.bridge.fail_start = False
        self.turn = self.service.create_turn(self.session["session_id"], "retry run temu", "执行", self.session["model_ref"])
        retry_ref = await self._capability_ref("retry-after-fail")
        retried = await self._approved_script_run("call-run-after-fail", "idem-run-after-fail", retry_ref, {"time_range": "近7日"})
        self.assertEqual(retried["status"], "completed")

    async def test_scripts_run_target_not_ready_emits_redacted_public_failure(self):
        ref = await self._capability_ref("target-not-ready")
        self.bridge.terminal_by_run["temu::goods_data"] = {
            "status": "error",
            "terminal": True,
            "success": False,
            "error": "页面未加载或未登录，请先打开 Temu 商品数据页面 ws://127.0.0.1:9222/private /Users/example/secret",
            "phase": "ensure_target",
            "browser_binding_id": "binding-1",
        }

        with self.assertRaisesRegex(RuntimeError, "未登录") as raised:
            await self._approved_script_run(
                "call-run-target-not-ready",
                "idem-run-target-not-ready",
                ref,
                {"time_range": "近7日"},
            )

        self.assertNotIn("ws://", str(raised.exception))
        self.assertNotIn("/Users/", str(raised.exception))
        event = next(
            item for item in self.service.list_events(self.turn["turn_id"])
            if item["type"] == "run_failed"
        )
        self.assertTrue(event["payload"]["run_ref"])
        self.assertEqual({key: value for key, value in event["payload"].items() if key != "run_ref"}, {
            "browser_binding_id": "binding-1",
            "code": "target_not_ready",
            "message": "页面未加载或未登录，请在抓虾内完成登录后重试。",
            "can_request_control": True,
        })
        self.assertNotIn("phase", event["payload"])
        self.assertNotIn("error", event["payload"])
        persisted = self.store.get_tool_call("call-run-target-not-ready")
        self.assertNotIn("ws://", persisted["error"])
        self.assertNotIn("/Users/", persisted["error"])

    async def test_scripts_run_captcha_emits_allowlisted_takeover_reason(self):
        ref = await self._capability_ref("captcha")
        self.bridge.terminal_by_run["temu::goods_data"] = {
            "status": "error",
            "terminal": True,
            "success": False,
            "error": "captcha at ws://127.0.0.1:9222/private /Users/example/secret",
            "phase": "captcha",
            "browser_binding_id": "binding-captcha",
            "takeover_reason": "arbitrary-private-value",
        }

        with self.assertRaisesRegex(RuntimeError, "人工验证"):
            await self._approved_script_run(
                "call-run-captcha",
                "idem-run-captcha",
                ref,
                {"time_range": "近7日"},
            )

        event = next(
            item for item in self.service.list_events(self.turn["turn_id"])
            if item["type"] == "run_failed"
        )
        self.assertEqual(event["payload"]["takeover_reason"], "captcha")
        self.assertEqual(event["payload"]["can_request_control"], True)
        self.assertNotIn("arbitrary-private-value", json.dumps(event, ensure_ascii=False))

    async def test_runtime_bridge_terminal_error_maps_known_phase_without_raw_details(self):
        bridge = api_server.AgentRuntimeBridge()
        raw_error = "页面未加载或未登录，请先打开 Temu 商品数据页面 ws://127.0.0.1:9222/private /Users/example/secret"
        with patch.object(api_server.data_sink, "get_run", return_value={
            "status": "error",
            "phase": "ensure_target",
            "error": raw_error,
            "run_uid": "run-private",
            "browser_binding_id": "binding-1",
        }):
            terminal = await bridge.wait_run_terminal({"task_run_id": 1, "run_id": "run-private"})

        self.assertEqual(terminal["failure_code"], "target_not_ready")
        self.assertEqual(terminal["error"], "页面未加载或未登录，请在抓虾内完成登录后重试。")
        self.assertNotIn("ws://", json.dumps(terminal))
        self.assertNotIn("/Users/", json.dumps(terminal))

        with patch.object(api_server.data_sink, "get_run", return_value={
            "status": "error",
            "phase": "private_internal_phase",
            "error": "ws://127.0.0.1:9222/private /Users/example/secret",
        }):
            unknown_terminal = await bridge.wait_run_terminal({"task_run_id": 2, "run_id": "run-private"})

        self.assertEqual(unknown_terminal["failure_code"], "script_failed")
        self.assertEqual(unknown_terminal["error"], "脚本未能完成，请检查页面状态后重试。")
        self.assertNotIn("ws://", json.dumps(unknown_terminal))
        self.assertNotIn("/Users/", json.dumps(unknown_terminal))

    async def test_scripts_run_compensates_started_runtime_when_run_ref_attach_fails(self):
        ref = await self._capability_ref()

        with patch.object(
            self.store,
            "attach_reserved_run_ref",
            side_effect=sqlite3.OperationalError("disk full after start"),
            create=True,
        ):
            with self.assertRaises(sqlite3.OperationalError):
                await self._approved_script_run(
                    "call-run-attach-fail",
                    "idem-run-attach-fail",
                    ref,
                    {"time_range": "近7日"},
                )

        self.assertEqual(self.bridge.started, [("temu", "goods_data", {"time_range": "近7日", "limit": 20})])
        intent = self.store.get_run_ref_by_tool_call("call-run-attach-fail")
        self.assertEqual(intent["state"], "failed")

        self.turn = self.service.create_turn(self.session["session_id"], "retry run temu", "执行", self.session["model_ref"])
        retry_ref = await self._capability_ref("retry-after-attach-fail")
        retried = await self._approved_script_run("call-run-after-attach-fail", "idem-run-after-attach-fail", retry_ref, {"time_range": "近7日"})
        self.assertEqual(retried["status"], "completed")

    async def test_scripts_run_rejects_unknown_internal_params_before_dispatch(self):
        ref = await self._capability_ref()

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[self.adapter]):
            with self.assertRaises(ValueError):
                await self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-run-schema-bypass",
                    "scripts_run",
                    {
                        "capability_ref": ref,
                        "params": {"time_range": "近7日", "__task_instance_uid": "task-instance-1"},
                    },
                    "idem-run-schema-bypass",
                )

        self.assertEqual(self.bridge.started, [])

    async def test_reopened_service_marks_previous_generation_pending_tool_call_failed(self):
        self.store.begin_tool_call(
            turn_id=self.turn["turn_id"],
            tool_call_id="call-stale-pending",
            tool_name="chrome.health",
            args={},
            idempotency_key="idem-stale-pending",
        )
        self.service.close()

        reopened_store = AgentStore(self.root / "agent-runtime.db")
        reopened_service = AgentService(reopened_store, runtime_bridge=self.bridge)
        try:
            replay = await reopened_service.execute_tool(
                self.turn["turn_id"],
                "call-stale-pending",
                "chrome_health",
                {},
                "idem-stale-pending",
            )
        finally:
            reopened_service.close()

        self.assertEqual(replay["status"], "failed")
        self.assertEqual(replay["error"], "gateway_restarted_before_tool_completion")

    async def test_run_ref_is_session_bound_and_raw_runtime_id_is_rejected(self):
        ref = await self._capability_ref()
        other_session = self.service.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        other_turn = self.service.create_turn(other_session["session_id"], "other", "执行", other_session["model_ref"])

        submitted = await self._approved_script_run("call-run-owned", "idem-run-owned", ref, {"time_range": "近7日"})
        run_ref = submitted["output"]["run_ref"]

        with self.assertRaises(CapabilityBindingError):
            await self.service.execute_tool(
                other_turn["turn_id"],
                "call-cross-session-status",
                "scripts_get_run",
                {"run_ref": run_ref},
                "idem-cross-session-status",
            )
        with self.assertRaises(CapabilityBindingError):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-raw-jid-status",
                "scripts_get_run",
                {"run_ref": "temu::goods_data"},
                "idem-raw-jid-status",
            )


class RecordingPolicy:
    def __init__(self, allowed: bool):
        self.allowed = allowed
        self.calls = []

    def authorize_egress(self, turn_id, provider_id, level, row_count=0, fields=None):
        self.calls.append(
            {
                "turn_id": turn_id,
                "provider_id": provider_id,
                "level": level,
                "row_count": row_count,
                "fields": list(fields or []),
            }
        )
        return type("Decision", (), {"allowed": self.allowed, "requires_approval": not self.allowed, "reason": "approval required"})()


class AgentC1DataTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.session = self.store.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "preview", "执行", self.session["model_ref"])

    def tearDown(self):
        self.temp_dir.cleanup()

    def _workbook_path(self) -> Path:
        wb = Workbook()
        ws = wb.active
        ws.title = "Rows"
        ws.append(["sku", "sales"])
        ws.append(["A", 10])
        ws.append(["B", 20])
        ws.append(["C", 30])
        path = self.root / "output.xlsx"
        wb.save(path)
        return path

    def _csv_path(self) -> Path:
        path = self.root / "output.csv"
        path.write_text("sku,sales\nA,10\nB,20\n", encoding="utf-8")
        return path

    def test_excel_reader_helper_supports_headers_rows_and_limit_for_registered_output(self):
        path = self._workbook_path()
        data = DataCapabilities(
            self.store,
            table_reader=_read_local_excel,
            output_path_checker=lambda candidate: Path(candidate) == path,
        )

        rows = data._read_rows(str(path), max_rows=2)

        self.assertEqual(rows, [{"sku": "A", "sales": "10"}, {"sku": "B", "sales": "20"}])

    def test_preview_table_uses_business_detail_and_does_not_return_rows_before_approval(self):
        path = self._workbook_path()
        policy = RecordingPolicy(allowed=False)
        data = DataCapabilities(
            self.store,
            table_reader=_read_local_excel,
            output_path_checker=lambda candidate: Path(candidate) == path.resolve(),
            policy=policy,
        )
        output_ref = self.store.save_output_ref(
            self.session["session_id"],
            str(path.resolve()),
            {"kind": "excel", "label": "xlsx output"},
        )["output_ref"]

        result = data.preview_table(
            self.session["session_id"],
            self.turn["turn_id"],
            output_ref,
            provider_id="1xm",
            max_rows=2,
        )

        self.assertEqual(result, {"requires_approval": True, "reason": "approval required"})
        self.assertEqual(policy.calls[0]["level"], "business_detail")
        self.assertEqual(policy.calls[0]["fields"], ["sales", "sku"])
        self.assertEqual(policy.calls[0]["row_count"], 2)

    def test_summarize_output_uses_business_summary_and_rejects_unregistered_path(self):
        path = self._workbook_path()
        policy = RecordingPolicy(allowed=True)
        data = DataCapabilities(
            self.store,
            table_reader=_read_local_excel,
            output_path_checker=lambda candidate: Path(candidate) == path.resolve(),
            policy=policy,
        )
        output_ref = self.store.save_output_ref(
            self.session["session_id"],
            str(path.resolve()),
            {"kind": "excel", "label": "xlsx output"},
        )["output_ref"]

        summary = data.summarize_output(self.session["session_id"], self.turn["turn_id"], output_ref, provider_id="1xm")

        self.assertEqual(summary["fields"], ["sales", "sku"])
        self.assertEqual(summary["row_count"], 3)
        self.assertEqual(policy.calls[0]["level"], "business_summary")
        self.assertEqual(policy.calls[0]["row_count"], 3)

        unregistered = self.root / "unregistered.xlsx"
        unregistered.write_bytes(path.read_bytes())
        with self.assertRaises(PermissionError):
            data.summarize_output(self.session["session_id"], self.turn["turn_id"], str(unregistered), provider_id="1xm")

    def test_task_instance_artifact_paths_listed_by_c1_are_registered_for_preview_and_summary(self):
        xlsx_path = self._workbook_path()
        csv_path = self._csv_path()
        runtime_root = self.root / "runtime"
        with patch("core.runtime_paths.data_root", return_value=runtime_root):
            data_sink.init_db()
            instance = data_sink.create_task_instance("temu", "goods_data", "artifact-only", {})
            data_sink.add_task_instance_artifact(instance["instance_uid"], "excel", "xlsx output", str(xlsx_path))
            data_sink.add_task_instance_artifact(instance["instance_uid"], "csv", "csv output", str(csv_path))

            self.assertFalse(data_sink.is_output_file_path(str(xlsx_path)))
            self.assertFalse(data_sink.is_output_file_path(str(csv_path)))

            policy = RecordingPolicy(allowed=True)
            opened_paths = []

            def recording_reader(path, sheet_name=None, header_row=1):
                opened_paths.append(path)
                return _read_local_excel(path, sheet_name, header_row)

            data = DataCapabilities(
                self.store,
                table_reader=recording_reader,
                output_path_checker=api_server._is_agent_data_output_path,
                policy=policy,
            )

            listed_outputs = data.list_outputs(self.session["session_id"])["outputs"]
            self.assertTrue(all("output_ref" in item for item in listed_outputs))
            self.assertTrue(all("path" not in item for item in listed_outputs))
            refs_by_label = {item["label"]: item["output_ref"] for item in listed_outputs}
            preview = data.preview_table(
                self.session["session_id"],
                self.turn["turn_id"],
                refs_by_label["xlsx output"],
                provider_id="1xm",
                max_rows=1,
            )
            summary = data.summarize_output(
                self.session["session_id"],
                self.turn["turn_id"],
                refs_by_label["csv output"],
                provider_id="1xm",
            )

            unregistered = self.root / "unregistered.csv"
            unregistered.write_text("sku,sales\nZ,99\n", encoding="utf-8")
            with self.assertRaises(PermissionError):
                data.summarize_output(self.session["session_id"], self.turn["turn_id"], str(unregistered), provider_id="1xm")

        self.assertEqual({item["label"] for item in listed_outputs}, {"xlsx output", "csv output"})
        self.assertEqual(preview["rows"], [{"sku": "A", "sales": "10"}])
        self.assertEqual(summary["fields"], ["sales", "sku"])
        self.assertEqual(opened_paths, [str(xlsx_path.resolve()), str(csv_path.resolve())])

    def test_output_refs_are_session_bound_expiring_and_revalidated_before_read(self):
        xlsx_path = self._workbook_path()
        runtime_root = self.root / "runtime"
        with patch("core.runtime_paths.data_root", return_value=runtime_root):
            data_sink.init_db()
            instance = data_sink.create_task_instance("temu", "goods_data", "artifact-only", {})
            data_sink.add_task_instance_artifact(instance["instance_uid"], "excel", "xlsx output", str(xlsx_path))
            data = DataCapabilities(
                self.store,
                table_reader=_read_local_excel,
                output_path_checker=api_server._is_agent_data_output_path,
                policy=RecordingPolicy(allowed=True),
            )
            output_ref = data.list_outputs(self.session["session_id"])["outputs"][0]["output_ref"]
            other_session = self.store.create_session("执行", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            other_turn = self.store.create_turn(other_session["session_id"], "other", "执行", other_session["model_ref"])

            with self.assertRaises(PermissionError):
                data.summarize_output(other_session["session_id"], other_turn["turn_id"], output_ref, provider_id="1xm")

            expired_ref = self.store.save_output_ref(
                self.session["session_id"],
                str(xlsx_path.resolve()),
                {"kind": "excel", "label": "expired"},
                expires_in=-1,
            )["output_ref"]
            with self.assertRaises(TimeoutError):
                data.summarize_output(self.session["session_id"], self.turn["turn_id"], expired_ref, provider_id="1xm")

            xlsx_path.unlink()
            with self.assertRaises(FileNotFoundError):
                data.summarize_output(self.session["session_id"], self.turn["turn_id"], output_ref, provider_id="1xm")

    def test_output_ref_read_rejects_replaced_or_unregistered_canonical_file(self):
        csv_path = self._csv_path()
        output_ref = self.store.save_output_ref(
            self.session["session_id"],
            str(csv_path.resolve()),
            {"kind": "csv", "label": "csv output"},
        )["output_ref"]
        data = DataCapabilities(
            self.store,
            table_reader=_read_local_excel,
            output_path_checker=lambda candidate: False,
            policy=RecordingPolicy(allowed=True),
        )

        with self.assertRaises(PermissionError):
            data.summarize_output(self.session["session_id"], self.turn["turn_id"], output_ref, provider_id="1xm")

        data = DataCapabilities(
            self.store,
            table_reader=_read_local_excel,
            output_path_checker=lambda candidate: Path(candidate) == csv_path.resolve(),
            policy=RecordingPolicy(allowed=True),
        )
        csv_path.unlink()
        csv_path.mkdir()
        with self.assertRaises(PermissionError):
            data.summarize_output(self.session["session_id"], self.turn["turn_id"], output_ref, provider_id="1xm")

    def test_output_ref_read_rejects_unlink_recreate_same_path_regular_file(self):
        csv_path = self._csv_path()
        data = DataCapabilities(
            self.store,
            table_reader=_read_local_excel,
            output_path_checker=lambda candidate: Path(candidate) == csv_path.resolve(),
            policy=RecordingPolicy(allowed=True),
        )
        output_ref = data.store.save_output_ref(
            self.session["session_id"],
            str(csv_path.resolve()),
            {"kind": "csv", "label": "csv output"},
        )["output_ref"]

        csv_path.unlink()
        csv_path.write_text("secret,value\nleaked,99\n", encoding="utf-8")

        with self.assertRaises(PermissionError):
            data.summarize_output(self.session["session_id"], self.turn["turn_id"], output_ref, provider_id="1xm")

    def test_list_outputs_rejects_symlink_artifact_when_minting_ref(self):
        real_path = self._csv_path()
        symlink_path = self.root / "linked.csv"
        symlink_path.symlink_to(real_path)
        runtime_root = self.root / "runtime"
        with patch("core.runtime_paths.data_root", return_value=runtime_root):
            data_sink.init_db()
            instance = data_sink.create_task_instance("temu", "goods_data", "artifact-only", {})
            data_sink.add_task_instance_artifact(instance["instance_uid"], "csv", "csv output", str(symlink_path))
            data = DataCapabilities(
                self.store,
                table_reader=_read_local_excel,
                output_path_checker=api_server._is_agent_data_output_path,
            )

            with self.assertRaises(PermissionError):
                data.list_outputs(self.session["session_id"])


if __name__ == "__main__":
    unittest.main()
