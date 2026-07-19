import asyncio
import json
import os
import ipaddress
import sqlite3
import tempfile
import threading
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, patch

from core import data_sink

warnings.filterwarnings(
    "ignore",
    message=r".*builtin type SwigPy(?:Packed|Object|Iterator) has no __module__ attribute.*",
    category=DeprecationWarning,
)

from core.agent.models import ModelRef
from core.agent.approvals import ApprovalService
from core.agent.event_dto import public_agent_event
from core.agent.providers import ProviderDisabledError
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile


def deterministic_provider_resolver(host, port, *args, **kwargs):
    try:
        ipaddress.ip_address(host)
        address = host
    except ValueError:
        address = "93.184.216.34"
    return [(None, None, None, None, (address, port))]


class _StreamingProviderHandler(BaseHTTPRequestHandler):
    seen_authorization = ""
    seen_path = ""
    response_chunks = [
        b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n',
        b"data: [DONE]\n\n",
    ]

    def do_POST(self):
        type(self).seen_authorization = self.headers.get("authorization", "")
        type(self).seen_path = self.path
        self.rfile.read(int(self.headers.get("content-length") or 0))
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for chunk in type(self).response_chunks:
            self.wfile.write(chunk)

    def log_message(self, *_args):
        return


class local_provider_server:
    def __enter__(self):
        _StreamingProviderHandler.seen_authorization = ""
        _StreamingProviderHandler.seen_path = ""
        _StreamingProviderHandler.response_chunks = [
            b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n',
            b"data: [DONE]\n\n",
        ]
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _StreamingProviderHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class AgentWorkerApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root, resolver=deterministic_provider_resolver)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "inspect",
            "auto",
            self.session["model_ref"],
        )
        self.service.store_credential("1xm", "sk-worker-token")

    def tearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    def _api_request(self, method: str, path: str, json_body: dict | None = None, headers: list[tuple[bytes, bytes]] | None = None):
        status, response_body = self._api_request_raw(method, path, json_body, headers=headers)
        return status, json.loads(response_body.decode("utf-8") or "{}")

    def _api_request_raw(self, method: str, path: str, json_body: dict | None = None, headers: list[tuple[bytes, bytes]] | None = None):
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
                await asyncio.sleep(3600)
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
                        "headers": headers or [
                            (api_server.API_TOKEN_HEADER.encode("latin-1"), b"public-token"),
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
            return status, response_body

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "public-token", "CRAWSHRIMP_MAIN_TOKEN": "main-token"}, clear=False):
            return asyncio.run(run_request())

    def _create_pending_prepared_intent(self, *, turn: dict | None = None, state: str = "awaiting_input") -> dict:
        turn = turn or self.turn
        now = "2026-07-14T00:00:00+00:00"
        capability_ref = "cap-pending"
        self.store.save_capability_ref(
            capability_ref,
            session_id=turn["session_id"],
            kind="script_run",
            catalog_revision="test",
            payload={"adapter_id": "semir-cloud-drive", "task_id": "batch_image_download"},
        )
        run_ref = self.store.reserve_run_ref(
            session_id=turn["session_id"],
            turn_id=turn["turn_id"],
            tool_call_id="tc-pending",
            capability_ref=capability_ref,
        )["run_ref"]
        approval = self.store.create_approval({
            "session_id": turn["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "tc-pending",
            "tool_name": "scripts.run",
            "canonical_tool": "scripts.run",
            "schema_version": 1,
            "args_hash": "args-hash",
            "artifact_hash": "sha256:input",
            "evidence_hash": "sha256:input",
            "risk_effect_level": "local_write",
            "risk_egress_level": "local_only",
            "scope": "tool_call",
            "nonce": "nonce",
            "browser_generation": 0,
            "browser_binding_id": "bb-pending",
            "runtime_generation": "runtime-pending",
            "target_generation": 0,
            "task_execution_fingerprint": "fingerprint",
            "state": "pending",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "created_at": now,
            "updated_at": now,
            "consumed_at": None,
        })
        intent = self.store.create_prepared_intent({
            "process_generation": self.service.process_generation,
            "session_id": turn["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "tc-pending",
            "run_ref": run_ref,
            "capability_ref": capability_ref,
            "adapter_id": "semir-cloud-drive",
            "task_id": "batch_image_download",
            "task_execution_fingerprint": "fingerprint",
            "canonical_args": {"params": {"mode": "current"}},
            "input_schema": [{"id": "item_codes", "required": True}, {"id": "cloud_path", "required": True}],
            "input_schema_hash": "schema-hash",
            "permitted_attachment_ids": [],
            "args_hash": "args-hash",
            "prepared_id": "",
            "run_uid": "",
            "task_run_id": "",
            "browser_binding_id": "bb-pending",
            "runtime_generation": "runtime-pending",
            "target_generation": 0,
            "approval_id": approval["approval_id"],
            "evidence_hash": "sha256:input",
            "evidence_url": "",
            "state": state,
            "expires_at": "2099-01-01T00:00:00+00:00",
            "created_at": now,
            "updated_at": now,
        })
        return {"approval": approval, "intent": intent}

    def test_duplicate_worker_event_is_idempotent(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        event = {
            "event_id": "evt-1",
            "idempotency_key": "idem-event-1",
            "type": "agent_delta",
            "payload": {"text": "hello"},
        }
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]

        first = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        second = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 200)
        self.assertEqual(first[1]["sequence"], second[1]["sequence"])
        self.assertEqual(len([e for e in self.store.list_events(self.turn["turn_id"], 0) if e["event_id"] == "evt-1"]), 1)

    def test_worker_bootstrap_includes_pending_intent_summary(self):
        pending = self._create_pending_prepared_intent(state="awaiting_input")
        self.store.transition_turn(
            self.turn["turn_id"],
            {"queued"},
            "awaiting_input",
            {"awaiting_approval_id": pending["approval"]["approval_id"], "input_state": "awaiting_input"},
        )

        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-pending")["token"]
        bootstrap = self.service.worker_bootstrap(self.turn["turn_id"], token)

        self.assertEqual(bootstrap["pending_intent"]["approval_id"], pending["approval"]["approval_id"])
        self.assertEqual(bootstrap["pending_intent"]["state"], "awaiting_input")
        self.assertEqual(bootstrap["pending_intent"]["adapter_id"], "semir-cloud-drive")
        self.assertEqual(bootstrap["pending_intent"]["missing_inputs"], ["item_codes", "cloud_path"])
        self.assertEqual(bootstrap["pending_intent"]["params"], {"mode": "current"})
        self.assertNotIn("cap-pending", json.dumps(bootstrap["pending_intent"], ensure_ascii=False))

    def test_worker_bootstrap_includes_authoritative_onboarding_and_explore_review_state(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )
        now = "2026-07-18T00:00:00+00:00"
        review = self.store.create_explore_review({
            "review_id": "explore-bootstrap-state",
            "session_id": self.session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-search",
            "state": "reviewing_adapter",
            "choice": "solidify",
            "findings": {"target_summary": "可固化", "_allowed_choices": ["one_off", "solidify"]},
            "created_at": now,
            "updated_at": now,
        })
        token = self.service.issue_worker_token(turn["turn_id"], process_id="worker-onboarding-state")["token"]

        bootstrap = self.service.worker_bootstrap(turn["turn_id"], token)

        self.assertEqual(bootstrap["onboarding"]["review_state"], "reviewing_adapter")
        self.assertEqual(bootstrap["explore_review"]["review_id"], review["review_id"])
        self.assertEqual(bootstrap["explore_review"]["choice"], "solidify")

    def test_worker_bootstrap_includes_developer_workspace_tools_when_profile_allows(self):
        store = AgentStore(self.root / "agent-runtime-dev.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        service.store_credential("1xm", "sk-worker-token")
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "read README", "auto", session["model_ref"])
            token = service.issue_worker_token(turn["turn_id"], "worker-test")["token"]

            bootstrap = service.worker_bootstrap(turn["turn_id"], token)
            tool_names = {tool["name"] for tool in bootstrap["tools"]}

            self.assertIn("workspace_read_file", tool_names)
            self.assertIn("shell_exec", tool_names)
            self.assertIn("memory_search", tool_names)
            self.assertIn("persona", bootstrap)
            self.assertIn("soul_policy", bootstrap)
            self.assertIn("memories", bootstrap)
            self.assertEqual(bootstrap["goal"]["goal_id"], f"goal:{turn['turn_id']}")
            self.assertEqual(bootstrap["plan"]["goal_id"], bootstrap["goal"]["goal_id"])
            self.assertEqual([skill["name"] for skill in bootstrap["skills"]], ["general-agent-skill"])
            self.assertGreater(len(bootstrap["tools"]), 15)
        finally:
            service.close()

    def test_execute_workspace_tool_records_diff_event(self):
        store = AgentStore(self.root / "agent-runtime-workspace.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "write file", "auto", session["model_ref"])
            args = {"path": "notes.txt", "content": "hello\n", "overwrite": False}

            with self.assertRaises(PermissionError):
                asyncio.run(service.execute_tool(
                    turn["turn_id"],
                    "call-write-request",
                    "workspace_write_file",
                    args,
                    "idem-write-request",
                ))
            permission_id = next(
                event["payload"]["permission_id"]
                for event in store.list_events(turn["turn_id"], 0)
                if event["type"] == "permission_request"
            )
            self.assertTrue(store.get_permission_request(permission_id)["destructive"])
            service.decide_permission(permission_id, "allow_once")

            result = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-write",
                "workspace_write_file",
                args,
                "idem-write",
            ))
            events = store.list_events(turn["turn_id"], 0)

            self.assertEqual(result["output"]["path"], "notes.txt")
            self.assertTrue(any(event["type"] == "workspace_diff" for event in events))

            rollback_args = {"checkpoint_id": result["output"]["checkpoint_id"]}
            with self.assertRaises(PermissionError):
                asyncio.run(service.execute_tool(
                    turn["turn_id"],
                    "call-rollback-request",
                    "workspace_rollback",
                    rollback_args,
                    "idem-rollback-request",
                ))
            rollback_permission_id = [
                event["payload"]["permission_id"]
                for event in store.list_events(turn["turn_id"], 0)
                if event["type"] == "permission_request"
            ][-1]
            self.assertTrue(store.get_permission_request(rollback_permission_id)["destructive"])
            service.decide_permission(rollback_permission_id, "allow_session")

            rolled = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-rollback",
                "workspace_rollback",
                rollback_args,
                "idem-rollback",
            ))
            replay = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-rollback-replay",
                "workspace_rollback",
                rollback_args,
                "idem-rollback-replay",
            ))
            diff_events = [event for event in store.list_events(turn["turn_id"], 0) if event["type"] == "workspace_diff"]

            self.assertEqual(rolled["output"]["rollback_status"], "restored")
            self.assertTrue(replay["output"]["idempotent_replay"])
            self.assertEqual(
                len([event for event in diff_events if event["payload"].get("rollback_status") == "restored"]),
                1,
            )
        finally:
            service.close()

    def test_execute_memory_tools_records_safe_memory_events(self):
        store = AgentStore(self.root / "agent-runtime-memory.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "remember semir export", "auto", session["model_ref"])

            remembered = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-memory-remember",
                "memory_remember",
                {"content": "森马导出使用 semir-cloud-drive。", "kind": "workflow", "scope": "workflow"},
                "idem-memory-remember",
            ))
            searched = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-memory-search",
                "memory_search",
                {"query": "森马 semir-cloud-drive", "limit": 5},
                "idem-memory-search",
            ))
            events = store.list_events(turn["turn_id"], 0)

            self.assertEqual(remembered["status"], "completed")
            self.assertTrue(searched["output"]["memories"])
            self.assertNotIn("provenance", str(remembered["output"]))
            self.assertNotIn("provenance", str(searched["output"]))
            self.assertNotIn("idempotency_key", str(remembered["output"]))
            self.assertNotIn("idempotency_key", str(searched["output"]))
            self.assertNotIn(str(self.root), str(searched))
            self.assertIn("memory_updated", [event["type"] for event in events])
            self.assertIn("memory_search", [event["type"] for event in events])
        finally:
            service.close()

    def test_execute_schedule_tools_require_permission_and_emit_review(self):
        store = AgentStore(self.root / "agent-runtime-schedules.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "schedule semir export", "auto", session["model_ref"])
            args = {
                "adapter_id": "semir-cloud-drive",
                "task_id": "batch_image_download",
                "title": "每日森马云盘导出",
                "frequency": "daily",
                "time_of_day": "09:30",
                "params": {"output_dir": str(self.root / "private-export"), "style_code": "208326102205"},
            }

            with self.assertRaises(PermissionError):
                asyncio.run(service.execute_tool(
                    turn["turn_id"],
                    "call-schedule-create-request",
                    "schedules_create",
                    args,
                    "idem-schedule-create-request",
                ))
            permission_id = next(
                event["payload"]["permission_id"]
                for event in store.list_events(turn["turn_id"], 0)
                if event["type"] == "permission_request"
            )
            self.assertTrue(store.get_permission_request(permission_id)["destructive"])
            service.decide_permission(permission_id, "allow_once")

            created = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-create",
                "schedules_create",
                args,
                "idem-schedule-create",
            ))
            reviewed = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-review",
                "schedules_review",
                {"schedule_uid": created["output"]["schedule"]["schedule_uid"]},
                "idem-schedule-review",
            ))
            heartbeat = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-heartbeat",
                "heartbeat_check",
                {"adapter_id": "semir-cloud-drive", "task_id": "batch_image_download"},
                "idem-heartbeat",
            ))
            events = store.list_events(turn["turn_id"], 0)

            self.assertEqual(created["status"], "completed")
            self.assertEqual(reviewed["output"]["health"], "never_run")
            self.assertEqual(heartbeat["output"]["heartbeat"]["health"], "never_run")
            self.assertIn("schedule_review", [event["type"] for event in events])
            self.assertIn("heartbeat_status", [event["type"] for event in events])
            self.assertNotIn(str(self.root / "private-export"), str(created))
        finally:
            service.close()

    def test_persistent_schedule_permissions_reject_broad_scopes(self):
        store = AgentStore(self.root / "agent-runtime-schedule-permissions.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "schedule semir export", "auto", session["model_ref"])
            args = {
                "adapter_id": "semir-cloud-drive",
                "task_id": "batch_image_download",
                "title": "每日森马云盘导出",
                "frequency": "daily",
                "time_of_day": "09:30",
                "params": {"style_code": "208326102205"},
            }

            with self.assertRaises(PermissionError):
                asyncio.run(service.execute_tool(turn["turn_id"], "call-schedule-create-request", "schedules_create", args, "idem-schedule-broad"))
            permission_id = next(
                event["payload"]["permission_id"]
                for event in store.list_events(turn["turn_id"], 0)
                if event["type"] == "permission_request"
            )

            with self.assertRaises(ValueError):
                service.decide_permission(permission_id, "allow_session")
            with self.assertRaises(ValueError):
                service.decide_permission(permission_id, "allow_project")
            service.decide_permission(permission_id, "allow_once")
            created = asyncio.run(service.execute_tool(turn["turn_id"], "call-schedule-create", "schedules_create", args, "idem-schedule-once"))
            self.assertEqual(created["status"], "completed")
        finally:
            service.close()

    def test_schedule_preview_issues_approval_and_confirm_dispatch_uses_it(self):
        store = AgentStore(self.root / "agent-runtime-schedule-preview-confirm.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "以后每天 9 点导出这个页面", "auto", session["model_ref"])
            store.replace_capability_catalog([
                {
                    "capability_id": "script:semir-cloud-drive/batch_image_download",
                    "source": "adapter_task",
                    "adapter_id": "semir-cloud-drive",
                    "task_id": "batch_image_download",
                    "title": "Semir cloud drive export",
                    "platform": "semir",
                    "domains": ["export"],
                    "actions": ["export", "read"],
                    "input_schema": {"type": "object", "properties": {"style_code": {"type": "string"}}},
                    "output_schema": {},
                    "browser_required": False,
                    "risk_profile": {"effect": "read", "egress": "business_summary"},
                    "prerequisites": [],
                    "profile_hash": "profile-1",
                    "node_hash": "node-1",
                    "execution_fingerprint": "exec-1",
                    "available": True,
                    "reliability_score": 0.9,
                }
            ])
            preview = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-preview",
                "schedules_preview",
                {
                    "goal_id": f"goal:{turn['turn_id']}",
                    "plan_id": f"plan:{turn['turn_id']}",
                    "capability_id": "script:semir-cloud-drive/batch_image_download",
                    "title": "每日导出页面",
                    "frequency": "daily",
                    "time_of_day": "09:00",
                    "params": {"style_code": "208326102205", "destination": "workspace_export"},
                    "notify_channel": "none",
                },
                "idem-schedule-preview",
            ))
            approval_id = preview["output"]["approval_id"]
            preview_id = preview["output"]["preview_id"]
            approval_event = next(event for event in store.list_events(turn["turn_id"], 0) if event["type"] == "approval_required")
            public_approval = public_agent_event(approval_event)
            serialized_approval = json.dumps(public_approval, ensure_ascii=False)

            self.assertEqual(store.get_approval(approval_id)["scope"], "allow_once")
            self.assertEqual(public_approval["payload"]["approval_id"], approval_id)
            self.assertNotIn("params_hash", serialized_approval)
            self.assertNotIn("execution_fingerprint", serialized_approval)
            self.assertNotIn("\"params\"", serialized_approval)

            ApprovalService(store).decide(approval_id, "allow_once")
            confirmed = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-confirm",
                "schedules_confirm",
                {"preview_id": preview_id, "approval_id": approval_id},
                "idem-schedule-confirm",
            ))
            with self.assertRaisesRegex(Exception, "already been consumed"):
                asyncio.run(service.execute_tool(
                    turn["turn_id"],
                    "call-schedule-confirm-replay",
                    "schedules_confirm",
                    {"preview_id": preview_id, "approval_id": approval_id},
                    "idem-schedule-confirm-replay",
                ))

            with patch("core.runtime_paths.data_root", return_value=self.root):
                data_sink.init_db()
                detail = data_sink.get_task_schedule_detail(confirmed["output"]["schedule"]["schedule_uid"])
                schedule_count = len(data_sink.list_task_schedules())
            self.assertEqual(detail["params"]["destination"], "workspace_export")
            self.assertEqual(store.get_approval(approval_id)["state"], "consumed")
            self.assertEqual(schedule_count, 1)
        finally:
            service.close()

    def test_schedule_patch_confirmed_issues_patch_approval_and_uses_it(self):
        store = AgentStore(self.root / "agent-runtime-schedule-patch-confirm.db")
        service = AgentService(store, data_root=self.root, resolver=deterministic_provider_resolver, development_zone=True)
        try:
            session = service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
            store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", self.root))
            turn = service.create_turn(session["session_id"], "以后每天 9 点导出这个页面", "auto", session["model_ref"])
            store.replace_capability_catalog([
                {
                    "capability_id": "script:semir-cloud-drive/batch_image_download",
                    "source": "adapter_task",
                    "adapter_id": "semir-cloud-drive",
                    "task_id": "batch_image_download",
                    "title": "Semir cloud drive export",
                    "platform": "semir",
                    "domains": ["export"],
                    "actions": ["export", "read"],
                    "input_schema": {"type": "object", "properties": {"style_code": {"type": "string"}}},
                    "output_schema": {},
                    "browser_required": False,
                    "risk_profile": {"effect": "read", "egress": "business_summary"},
                    "prerequisites": [],
                    "profile_hash": "profile-1",
                    "node_hash": "node-1",
                    "execution_fingerprint": "exec-1",
                    "available": True,
                    "reliability_score": 0.9,
                }
            ])
            create_preview = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-preview-create",
                "schedules_preview",
                {
                    "goal_id": f"goal:{turn['turn_id']}",
                    "plan_id": f"plan:{turn['turn_id']}",
                    "capability_id": "script:semir-cloud-drive/batch_image_download",
                    "title": "每日导出页面",
                    "frequency": "daily",
                    "time_of_day": "09:00",
                    "params": {"style_code": "208326102205", "destination": "workspace_export"},
                    "notify_channel": "none",
                },
                "idem-schedule-preview-create",
            ))
            create_approval_id = create_preview["output"]["approval_id"]
            asyncio.run(service.decide_approval(create_approval_id, "allow_once"))
            confirmed = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-confirm-create",
                "schedules_confirm",
                {"preview_id": create_preview["output"]["preview_id"], "approval_id": create_approval_id},
                "idem-schedule-confirm-create",
            ))
            schedule_uid = confirmed["output"]["schedule"]["schedule_uid"]

            patch_preview = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-preview-patch",
                "schedules_preview",
                {
                    "goal_id": f"goal:{turn['turn_id']}",
                    "plan_id": f"plan:{turn['turn_id']}",
                    "capability_id": "script:semir-cloud-drive/batch_image_download",
                    "title": "每日导出页面",
                    "frequency": "daily",
                    "time_of_day": "10:30",
                    "params": {"style_code": "208326102205", "destination": "second_export"},
                    "notify_channel": "none",
                },
                "idem-schedule-preview-patch",
            ))
            patch_request = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-patch-request",
                "schedules_patch_confirmed",
                {"preview_id": patch_preview["output"]["preview_id"], "schedule_uid": schedule_uid},
                "idem-schedule-patch-request",
            ))
            patch_approval_id = patch_request["output"]["approval_id"]
            patch_ticket = store.get_approval(patch_approval_id)

            self.assertEqual(patch_ticket["canonical_tool"], "schedules.patch")
            self.assertEqual(patch_ticket["scope"], "allow_once")
            self.assertEqual(patch_request["output"]["schedule_uid"], schedule_uid)

            asyncio.run(service.decide_approval(patch_approval_id, "allow_once"))
            patched = asyncio.run(service.execute_tool(
                turn["turn_id"],
                "call-schedule-patch-confirm",
                "schedules_patch_confirmed",
                {
                    "preview_id": patch_preview["output"]["preview_id"],
                    "schedule_uid": schedule_uid,
                    "approval_id": patch_approval_id,
                },
                "idem-schedule-patch-confirm",
            ))

            with patch("core.runtime_paths.data_root", return_value=self.root):
                data_sink.init_db()
                detail = data_sink.get_task_schedule_detail(schedule_uid)
            self.assertEqual(patched["output"]["schedule"]["time_of_day"], "10:30")
            self.assertEqual(detail["params"]["destination"], "second_export")
            self.assertEqual(store.get_schedule_binding(schedule_uid)["approval_id"], patch_approval_id)
        finally:
            service.close()

    def test_permission_decision_route_publishes_permission_decided_event(self):
        request = self.service.request_permission(
            self.session["session_id"],
            self.turn["turn_id"],
            "call-shell",
            "shell.exec",
            {"cmd": "python -m unittest"},
            summary="Run tests",
        )

        status, body = self._api_request(
            "POST",
            f"/agent/permissions/{request['permission_id']}/decision",
            {"decision": "allow_session"},
        )
        public_events = public_agent_event(self.store.list_events(self.turn["turn_id"], 0)[-1])

        self.assertEqual(status, 200)
        self.assertEqual(body["decision"], "allow_session")
        self.assertEqual(public_events["type"], "permission_decided")
        self.assertEqual(public_events["payload"]["permission_id"], request["permission_id"])

    def test_worker_scoped_approval_route_rejects_cross_turn_token(self):
        pending = self._create_pending_prepared_intent(state="awaiting_approval")
        other_turn = self.service.create_turn(
            self.session["session_id"],
            "other",
            "auto",
            self.session["model_ref"],
        )
        token = self.service.issue_worker_token(other_turn["turn_id"], process_id="worker-other")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]

        response = self._api_request(
            "POST",
            f"/agent/worker/turns/{other_turn['turn_id']}/approvals/{pending['approval']['approval_id']}/decision",
            {"decision": "reject"},
            headers=headers,
        )

        self.assertEqual(response[0], 401)
        self.assertIn("not bound", json.dumps(response[1], ensure_ascii=False))

    def test_public_event_api_normalizes_worker_payload_without_mutating_audit_event(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-poison")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "evt-public-poison",
            "idempotency_key": "idem-public-poison",
            "type": "tool_call",
            "payload": {
                "text": "Reading product details",
                "status": "running",
                "progress": {"current": 2, "total": 4, "label": "products"},
                "tool_call_id": "tool-call-public",
                "tool_name": "browser.observe",
                "canonical_tool": "browser_observe",
                "product": {"id": "SKU-001", "title": "Public product title"},
                "nested": {
                    "target_id": "target-raw-python",
                    "targetId": "target-camel-python",
                    "runtime_generation": "runtime-generation-python",
                    "runtimeGeneration": "runtime-generation-camel-python",
                    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/python-private",
                    "authToken": "sk-python-token",
                    "secretPath": "/Users/xingyicheng/.crawlshrimp/private-python.txt",
                    "credentials": {"apiKey": "credential-python"},
                },
            },
        }

        appended = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        listed = self._api_request("GET", f"/agent/turns/{self.turn['turn_id']}/events")

        self.assertEqual(appended[0], 200)
        self.assertEqual(listed[0], 200)
        public_event = next(item for item in listed[1]["events"] if item["event_id"] == "evt-public-poison")
        self.assertEqual(public_event["payload"]["text"], "Reading product details")
        self.assertEqual(public_event["payload"]["status"], "running")
        self.assertEqual(public_event["payload"]["progress"], {"current": 2, "total": 4, "label": "products"})
        self.assertEqual(public_event["payload"]["tool_call_id"], "tool-call-public")
        self.assertEqual(public_event["payload"]["tool_name"], "browser.observe")
        self.assertEqual(public_event["payload"]["canonical_tool"], "browser_observe")
        self.assertEqual(public_event["payload"]["product"], {"id": "SKU-001", "title": "Public product title"})
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        for forbidden in (
            "nested",
            "target_id",
            "targetId",
            "target-raw-python",
            "target-camel-python",
            "runtime_generation",
            "runtimeGeneration",
            "runtime-generation-python",
            "runtime-generation-camel-python",
            "webSocketDebuggerUrl",
            "page/python-private",
            "authToken",
            "sk-python-token",
            "secretPath",
            "private-python.txt",
            "credentials",
            "apiKey",
            "credential-python",
        ):
            self.assertNotIn(forbidden, serialized_public)

        stored_event = next(item for item in self.store.list_events(self.turn["turn_id"], 0) if item["event_id"] == "evt-public-poison")
        serialized_stored = json.dumps(stored_event, ensure_ascii=False)
        for retained in ("target-raw-python", "target-camel-python", "runtime-generation-python", "sk-python-token", "credential-python"):
            self.assertIn(retained, serialized_stored)

    def test_public_message_delta_keeps_live_stream_fields_without_worker_token(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-live-message")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "assistant-turn-live-delta-1",
            "idempotency_key": "idem-assistant-turn-live-delta-1",
            "type": "message_delta",
            "payload": {
                "message_id": "assistant-turn-live",
                "role": "assistant",
                "delta": "LIVE-IPC-OK",
                "token": "must-not-cross",
            },
        }

        appended = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        listed = self._api_request("GET", f"/agent/turns/{self.turn['turn_id']}/events")

        self.assertEqual(appended[0], 200)
        self.assertEqual(listed[0], 200)
        public_event = next(item for item in listed[1]["events"] if item["event_id"] == "assistant-turn-live-delta-1")
        self.assertEqual(
            public_event["payload"],
            {
                "message_id": "assistant-turn-live",
                "role": "assistant",
                "delta": "LIVE-IPC-OK",
            },
        )
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        self.assertNotIn("token", serialized_public)
        self.assertNotIn("must-not-cross", serialized_public)

    def test_public_unknown_event_drops_evidence_hashes_without_mutating_audit_event(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-unknown-poison")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "evt-unknown-evidence-poison",
            "idempotency_key": "idem-unknown-evidence-poison",
            "type": "vendor_custom",
            "payload": {
                "text": "Vendor status",
                "status": "working",
                "product": {"id": "SKU-003", "title": "Public product"},
                "evidence_hash": "sha256:unknown-evidence-private",
                "artifact_hash": "sha256:unknown-artifact-private",
                "evidenceHashValue": "sha256:unknown-evidencehashvalue-private",
                "artifactHashValue": "sha256:unknown-artifacthashvalue-private",
                "nested": {
                    "message": "Nested public copy",
                    "evidence_hash": "sha256:nested-unknown-evidence-private",
                    "artifact_hash": "sha256:nested-unknown-artifact-private",
                    "evidence_hash_ref": "sha256:nested-evidence-hash-ref-private",
                    "ArtifactHashRef": "sha256:nested-artifact-hash-ref-private",
                },
                "evidence": {
                    "mime": "image/png",
                    "url": "https://seller.example.test/public-evidence",
                    "evidence_hash": "sha256:evidence-object-private",
                    "artifact_hash": "sha256:evidence-object-artifact-private",
                    "evidenceHashRef": "sha256:evidence-object-hash-ref-private",
                    "artifact_hash_ref": "sha256:evidence-object-artifact-ref-private",
                },
            },
        }

        appended = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        listed = self._api_request("GET", f"/agent/turns/{self.turn['turn_id']}/events")

        self.assertEqual(appended[0], 200)
        self.assertEqual(listed[0], 200)
        public_event = next(item for item in listed[1]["events"] if item["event_id"] == "evt-unknown-evidence-poison")
        payload = public_event["payload"]
        self.assertEqual(payload["text"], "Vendor status")
        self.assertEqual(payload["status"], "working")
        self.assertEqual(payload["product"], {"id": "SKU-003", "title": "Public product"})
        self.assertEqual(payload["nested"], {"message": "Nested public copy"})
        self.assertEqual(payload["evidence"], {"mime": "image/png", "url": "https://seller.example.test/public-evidence"})
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        for forbidden in (
            "evidence_hash",
            "artifact_hash",
            "unknown-evidence-private",
            "unknown-artifact-private",
            "evidenceHashValue",
            "artifactHashValue",
            "unknown-evidencehashvalue-private",
            "unknown-artifacthashvalue-private",
            "nested-unknown-evidence-private",
            "nested-unknown-artifact-private",
            "evidence_hash_ref",
            "ArtifactHashRef",
            "nested-evidence-hash-ref-private",
            "nested-artifact-hash-ref-private",
            "evidence-object-private",
            "evidence-object-artifact-private",
            "evidenceHashRef",
            "artifact_hash_ref",
            "evidence-object-hash-ref-private",
            "evidence-object-artifact-ref-private",
        ):
            self.assertNotIn(forbidden, serialized_public)

        stored_event = next(item for item in self.store.list_events(self.turn["turn_id"], 0) if item["event_id"] == "evt-unknown-evidence-poison")
        serialized_stored = json.dumps(stored_event, ensure_ascii=False)
        for retained in (
            "unknown-evidence-private",
            "unknown-artifact-private",
            "unknown-evidencehashvalue-private",
            "unknown-artifacthashvalue-private",
            "nested-unknown-evidence-private",
            "nested-unknown-artifact-private",
            "nested-evidence-hash-ref-private",
            "nested-artifact-hash-ref-private",
            "evidence-object-private",
            "evidence-object-artifact-private",
            "evidence-object-hash-ref-private",
            "evidence-object-artifact-ref-private",
        ):
            self.assertIn(retained, serialized_stored)

    def test_public_approval_event_keeps_evidence_fetch_fields_without_private_material(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-approval")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "evt-approval-public",
            "idempotency_key": "idem-approval-public",
            "type": "approval_required",
            "payload": {
                "approval_id": "approval-public-1",
                "session_id": self.session["session_id"],
                "canonical_tool": "scripts.run",
                "adapter_label": "Temu",
                "task_label": "Goods Data",
                "title": "Confirm goods data extraction",
                "description": "Read the current goods data report.",
                "summary": "Public approval copy",
                "scope": "tool_call",
                "url": "https://seller.example.test/item/1",
                "captured_at": "2026-07-14T03:45:00+08:00",
                "evidence": {
                    "mime": "image/png",
                    "bytes": [9, 8, 7],
                    "url": "https://seller.example.test/item/1",
                    "captured_at": "2026-07-14T03:45:00+08:00",
                    "message": "Screenshot captured.",
                    "evidence_unavailable": False,
                    "artifact_hash": "sha256:nested-artifact-private",
                    "evidence_hash": "sha256:nested-evidence-private",
                    "evidence_url": "/agent/approval-evidence/nested-private.png",
                    "path": "/Users/xingyicheng/.crawlshrimp/nested-evidence.png",
                    "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/nested-private",
                    "browser_binding_id": "bb-nested-private",
                    "target_id": "target-nested-private",
                    "runtime_generation": "runtime-nested-private",
                    "target_generation": 18,
                    "nonce": "nested-nonce-private",
                    "authToken": "sk-nested-token",
                    "credentials": {"apiKey": "nested-api-key-private"},
                },
                "risk": {"effect_level": "remote_read", "egress_level": "business_detail"},
                "browser_binding_id": "bb-public",
                "evidence_hash": "sha256:evidence-private",
                "evidence_url": "/agent/approval-evidence/private.png",
                "runtime_generation": "runtime-private",
                "target_generation": 17,
                "target_id": "target-private",
                "nonce": "nonce-private",
                "task_execution_fingerprint": "fingerprint-private",
            },
        }

        appended = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        listed = self._api_request("GET", f"/agent/turns/{self.turn['turn_id']}/events")

        self.assertEqual(appended[0], 200)
        self.assertEqual(listed[0], 200)
        public_event = next(item for item in listed[1]["events"] if item["event_id"] == "evt-approval-public")
        payload = public_event["payload"]
        self.assertEqual(public_event["session_id"], self.session["session_id"])
        self.assertEqual(payload["approval_id"], "approval-public-1")
        self.assertEqual(payload["session_id"], self.session["session_id"])
        self.assertEqual(payload["canonical_tool"], "scripts.run")
        self.assertEqual(payload["adapter_label"], "Temu")
        self.assertEqual(payload["task_label"], "Goods Data")
        self.assertEqual(payload["title"], "Confirm goods data extraction")
        self.assertEqual(payload["description"], "Read the current goods data report.")
        self.assertEqual(payload["summary"], "Public approval copy")
        self.assertEqual(payload["scope"], "tool_call")
        self.assertEqual(payload["url"], "https://seller.example.test/item/1")
        self.assertEqual(payload["captured_at"], "2026-07-14T03:45:00+08:00")
        self.assertEqual(payload["browser_binding_id"], "bb-public")
        self.assertEqual(
            payload["evidence"],
            {
                "mime": "image/png",
                "bytes": [9, 8, 7],
                "url": "https://seller.example.test/item/1",
                "captured_at": "2026-07-14T03:45:00+08:00",
                "message": "Screenshot captured.",
                "evidence_unavailable": False,
            },
        )
        self.assertEqual(payload["risk"], {"effect_level": "remote_read", "egress_level": "business_detail"})
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        for forbidden in (
            "evidence_hash",
            "evidence-private",
            "evidence_url",
            "approval-evidence/private",
            "runtime_generation",
            "runtime-private",
            "target_generation",
            "target_id",
            "target-private",
            "nonce",
            "nonce-private",
            "task_execution_fingerprint",
            "fingerprint-private",
            "artifact_hash",
            "nested-artifact-private",
            "nested-evidence-private",
            "nested-private.png",
            "nested-evidence.png",
            "nested-private",
            "bb-nested-private",
            "target-nested-private",
            "runtime-nested-private",
            "nested-nonce-private",
            "sk-nested-token",
            "nested-api-key-private",
        ):
            self.assertNotIn(forbidden, serialized_public)

        stored_event = next(item for item in self.store.list_events(self.turn["turn_id"], 0) if item["event_id"] == "evt-approval-public")
        serialized_stored = json.dumps(stored_event, ensure_ascii=False)
        for retained in ("nested-artifact-private", "nested-evidence-private", "nested-private.png", "sk-nested-token"):
            self.assertIn(retained, serialized_stored)

    def test_public_approval_event_preserves_adapter_descriptor_without_private_audit_fields(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-adapter-approval")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "evt-adapter-approval-public",
            "idempotency_key": "idem-adapter-approval-public",
            "type": "approval_required",
            "payload": {
                "approval_id": "approval-adapter-public",
                "session_id": self.session["session_id"],
                "canonical_tool": "author.install_adapter",
                "browser_binding_id": "bb-public",
                "adapter_id": "tmall-ops-assistant",
                "version": "2026.07.14",
                "files": ["manifest.yaml", "tmall-material-test.js"],
                "content_hash": "sha256:content-public",
                "artifact_hash": "sha256:artifact-private",
                "evidence_hash": "sha256:evidence-private",
                "target_id": "target-private",
                "runtime_generation": "runtime-generation-private",
                "target_generation": "target-generation-private",
                "browser_generation": "browser-generation-private",
                "nonce": "nonce-private",
                "credentials": {"api_key": "sk-private"},
                "local_path": "/Users/xingyicheng/private/adapter",
                "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/private",
                "cdp_base_url": "http://127.0.0.1:9222",
            },
        }

        appended = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)
        listed = self._api_request("GET", f"/agent/turns/{self.turn['turn_id']}/events")

        self.assertEqual(appended[0], 200)
        self.assertEqual(listed[0], 200)
        public_event = next(item for item in listed[1]["events"] if item["event_id"] == "evt-adapter-approval-public")
        payload = public_event["payload"]
        self.assertEqual(payload["browser_binding_id"], "bb-public")
        self.assertEqual(payload["adapter_id"], "tmall-ops-assistant")
        self.assertEqual(payload["version"], "2026.07.14")
        self.assertEqual(payload["files"], ["manifest.yaml", "tmall-material-test.js"])
        self.assertEqual(payload["content_hash"], "sha256:content-public")
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        for forbidden in (
            "artifact_hash",
            "sha256:artifact-private",
            "evidence_hash",
            "sha256:evidence-private",
            "target_id",
            "target-private",
            "runtime_generation",
            "runtime-generation-private",
            "target_generation",
            "target-generation-private",
            "browser_generation",
            "browser-generation-private",
            "nonce-private",
            "credentials",
            "api_key",
            "sk-private",
            "local_path",
            "/Users/xingyicheng/private/adapter",
            "webSocketDebuggerUrl",
            "cdp_base_url",
        ):
            self.assertNotIn(forbidden, serialized_public)

    def test_public_agent_event_filters_adapter_files_to_safe_relative_paths(self):
        public_event = public_agent_event(
            {
                "event_id": "evt-adapter-files-public",
                "type": "approval_required",
                "payload": {
                    "approval_id": "approval-adapter-files",
                    "canonical_tool": "author.install_adapter",
                    "files": [
                        " manifest.yaml ",
                        "scripts/export.js",
                        "中文/导出.js",
                        "/Users/xingyicheng/private/adapter.js",
                        "../secret.js",
                        "scripts/../secret.js",
                        "./dot.js",
                        "scripts/.",
                        "scripts//double.js",
                        "C:/private/adapter.js",
                        "C:\\private\\adapter.js",
                        "~/.ssh/config",
                        "https://example.test/adapter.js",
                        "file:///tmp/adapter.js",
                        "//server/share/adapter.js",
                        "scripts\\windows.js",
                        "bad\x00nul.js",
                        "bad\x1fcontrol.js",
                        "",
                        "   ",
                        ".",
                        17,
                        {"path": "/Users/xingyicheng/private/object.js"},
                    ],
                },
            }
        )

        self.assertEqual(public_event["payload"]["files"], ["manifest.yaml", "scripts/export.js", "中文/导出.js"])
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        for forbidden in (
            "/Users/xingyicheng/private",
            "../secret.js",
            "scripts/../secret.js",
            "./dot.js",
            "scripts/.",
            "scripts//double.js",
            "C:/private/adapter.js",
            "C:\\private\\adapter.js",
            "~/.ssh/config",
            "https://example.test/adapter.js",
            "file:///tmp/adapter.js",
            "//server/share/adapter.js",
            "scripts\\windows.js",
            "bad\\u0000nul.js",
            "bad\\u001fcontrol.js",
        ):
            self.assertNotIn(forbidden, serialized_public)

        non_array_event = public_agent_event(
            {
                "event_id": "evt-adapter-files-non-array",
                "type": "approval_required",
                "payload": {
                    "approval_id": "approval-adapter-files-non-array",
                    "canonical_tool": "author.install_adapter",
                    "files": "manifest.yaml",
                },
            }
        )
        self.assertNotIn("files", non_array_event["payload"])

    def test_public_run_failed_event_keeps_only_allowlisted_takeover_fields(self):
        public_event = public_agent_event({
            "event_id": "evt-run-failed",
            "type": "run_failed",
            "payload": {
                "run_ref": "runref-public",
                "browser_binding_id": "bb-public",
                "code": "user_verification_required",
                "message": "页面需要人工验证。",
                "can_request_control": True,
                "takeover_reason": "captcha",
                "phase": "captcha-private",
                "internal": {"url": "ws://127.0.0.1:9222/private"},
                "target_id": "target-private",
                "profile_path": "/Users/example/private",
            },
        })

        self.assertEqual(public_event["payload"], {
            "run_ref": "runref-public",
            "browser_binding_id": "bb-public",
            "code": "user_verification_required",
            "message": "页面需要人工验证。",
            "can_request_control": True,
            "takeover_reason": "captcha",
        })

        invalid = public_agent_event({
            "type": "run_failed",
            "payload": {
                "message": "failed",
                "takeover_reason": "arbitrary-private-value",
            },
        })
        self.assertNotIn("takeover_reason", invalid["payload"])

    def test_public_workspace_diff_allows_generic_workspace_paths_safely(self):
        public_event = public_agent_event({
            "event_id": "evt-workspace-diff-files-public",
            "type": "workspace_diff",
            "payload": {
                "checkpoint_id": "wcp-public",
                "summary": "workspace changed",
                "files": [
                    {"path": "app/src/main.js", "operation": "patched", "lines_added": 2, "lines_removed": 1},
                    {"path": ".github/workflows/ci.yml", "operation": "created", "lines_added": 8, "lines_removed": 0},
                    {"path": "docs.v1/spec.md", "operation": "updated", "lines_added": 1, "lines_removed": 1},
                    {"path": "/Users/xingyicheng/private.js", "operation": "patched"},
                    {"path": "../secret.js", "operation": "patched"},
                    {"path": "scripts/../secret.js", "operation": "patched"},
                    {"path": "~/.ssh/config", "operation": "patched"},
                    {"path": ".env", "operation": "patched"},
                    {"path": "safe/.env.local", "operation": "patched"},
                    {"path": "https://example.test/app.js", "operation": "patched"},
                    {"path": "C:\\private\\app.js", "operation": "patched"},
                ],
            },
        })

        self.assertEqual(public_event["payload"]["files"], [
            {"path": "app/src/main.js", "operation": "patched", "lines_added": 2, "lines_removed": 1},
            {"path": ".github/workflows/ci.yml", "operation": "created", "lines_added": 8, "lines_removed": 0},
            {"path": "docs.v1/spec.md", "operation": "updated", "lines_added": 1, "lines_removed": 1},
        ])
        serialized_public = json.dumps(public_event, ensure_ascii=False)
        for forbidden in (
            "/Users/xingyicheng/private.js",
            "../secret.js",
            "scripts/../secret.js",
            "~/.ssh/config",
            ".env",
            "safe/.env.local",
            "https://example.test/app.js",
            "C:\\private\\app.js",
        ):
            self.assertNotIn(forbidden, serialized_public)

    def test_public_agent_event_redacts_sensitive_string_values(self):
        public_event = public_agent_event({
            "event_id": "evt-string-redaction",
            "type": "schedule_review",
            "payload": {
                "message": "导出位于 /Users/xingyicheng/private/out.xlsx token=sk-private-token",
                "schedule": {
                    "schedule_uid": "sched-1",
                    "params": {
                        "note": "Windows path C:\\Users\\alice\\secret.xlsx and api_key=sk-api-secret",
                    },
                    "params_summary": {"keys": ["note"], "count": 1},
                },
            },
        })

        serialized_public = json.dumps(public_event, ensure_ascii=False)
        self.assertIn("[workspace]", serialized_public)
        self.assertIn("token=[redacted]", serialized_public)
        self.assertNotIn("api_key=", serialized_public)
        self.assertNotIn("\"params\"", serialized_public)
        self.assertIn("params_summary", serialized_public)
        self.assertNotIn("/Users/xingyicheng/private/out.xlsx", serialized_public)
        self.assertNotIn("C:\\Users\\alice\\secret.xlsx", serialized_public)
        self.assertNotIn("sk-private-token", serialized_public)
        self.assertNotIn("sk-api-secret", serialized_public)

    def test_worker_token_cannot_call_public_agent_api_and_api_token_cannot_call_worker_api(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]

        public_with_worker = self._api_request(
            "GET",
            f"/agent/turns/{self.turn['turn_id']}",
            headers=[(b"x-crawshrimp-worker-token", token.encode("utf-8"))],
        )
        worker_with_public = self._api_request(
            "POST",
            f"/agent/worker/turns/{self.turn['turn_id']}/events",
            {"event_id": "evt-public", "type": "agent_delta", "payload": {}},
        )

        self.assertEqual(public_with_worker[0], 401)
        self.assertEqual(worker_with_public[0], 401)

    def test_generic_approval_issue_returns_public_ticket_without_private_binding_or_evidence(self):
        payload = {
            "invocation": {
                "session_id": self.session["session_id"],
                "turn_id": self.turn["turn_id"],
                "tool_call_id": "tool-call-private",
                "tool_name": "browser.observe",
                "canonical_tool": "browser_observe",
                "schema_version": 1,
                "args": {"url": "https://example.test/product/1"},
                "artifact_hash": "artifact-private",
                "evidence_hash": "evidence-private",
                "risk": {"effect_level": "remote_read", "egress_level": "business_detail"},
                "browser_generation": "browser-gen-private",
                "browser_binding_id": "binding-private",
                "runtime_generation": "runtime-private",
                "target_generation": 17,
                "task_execution_fingerprint": "fingerprint-private",
                "approval_scope": "tool_call",
                "approval_nonce": "nonce-private",
            },
            "expires_in": 300,
            "scope": "tool_call",
        }

        issued = self._api_request("POST", "/agent/approvals", payload)

        self.assertEqual(issued[0], 200)
        serialized = json.dumps(issued[1], ensure_ascii=False)
        self.assertEqual(issued[1]["approval_id"], self.store.get_approval(issued[1]["approval_id"])["approval_id"])
        self.assertEqual(issued[1]["state"], "pending")
        self.assertEqual(issued[1]["session_id"], self.session["session_id"])
        self.assertEqual(issued[1]["turn_id"], self.turn["turn_id"])
        self.assertEqual(issued[1]["tool_call_id"], "tool-call-private")
        for forbidden in (
            "nonce",
            "nonce-private",
            "browser_generation",
            "browser-gen-private",
            "browser_binding_id",
            "binding-private",
            "runtime_generation",
            "runtime-private",
            "target_generation",
            "evidence_hash",
            "evidence-private",
            "artifact_hash",
            "artifact-private",
            "task_execution_fingerprint",
            "fingerprint-private",
        ):
            self.assertNotIn(forbidden, serialized)

        stored = self.store.get_approval(issued[1]["approval_id"])
        self.assertTrue(stored["nonce"])
        self.assertNotEqual(stored["nonce"], issued[1].get("nonce", ""))
        self.assertEqual(stored["browser_binding_id"], "binding-private")
        self.assertEqual(stored["runtime_generation"], "runtime-private")
        self.assertEqual(stored["target_generation"], 17)
        self.assertEqual(stored["evidence_hash"], "evidence-private")

    def test_worker_token_is_stored_as_digest_and_rejects_expired_or_wrong_scope(self):
        issued = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")
        token = issued["token"]
        db_bytes = (self.root / "agent-runtime.db").read_bytes()

        self.assertNotIn(token.encode("utf-8"), db_bytes)
        with sqlite3.connect(self.root / "agent-runtime.db") as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM agent_worker_tokens").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertIn("token_digest", rows[0].keys())
        self.assertNotEqual(rows[0]["token_digest"], token)
        self.assertEqual(rows[0]["scope"], "agent_worker")

        expired = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-expired", expires_in=-1)["token"]
        expired_headers = [(b"x-crawshrimp-worker-token", expired.encode("utf-8")), (b"content-type", b"application/json")]
        expired_result = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", {
            "event_id": "evt-expired",
            "type": "agent_delta",
            "payload": {},
        }, headers=expired_headers)
        self.assertEqual(expired_result[0], 401)

        with sqlite3.connect(self.root / "agent-runtime.db") as conn:
            conn.execute("UPDATE agent_worker_tokens SET scope='wrong_scope' WHERE token_digest=?", (rows[0]["token_digest"],))
        wrong_scope_headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        wrong_scope = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", {
            "event_id": "evt-scope",
            "type": "agent_delta",
            "payload": {},
        }, headers=wrong_scope_headers)
        self.assertEqual(wrong_scope[0], 401)

    def test_bootstrap_token_is_single_use_and_returns_bounded_turn_context_without_secret(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]

        first = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/bootstrap", {}, headers=headers)
        second = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/bootstrap", {}, headers=headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 401)
        self.assertEqual(first[1]["turn"]["turn_id"], self.turn["turn_id"])
        self.assertLessEqual(len(first[1]["tools"]), 18)
        serialized = json.dumps(first[1], ensure_ascii=False)
        for excluded in (token, "public-token", "main-token", "agent-master.key"):
            self.assertNotIn(excluded, serialized)

    def test_attachment_api_stages_safe_dtos_binds_turn_and_worker_inspects_without_paths(self):
        source = self.root / "safe upload.txt"
        source.write_text("hello via api", encoding="utf-8")

        renderer_only = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(source)]},
        )
        self.assertEqual(renderer_only[0], 403)

        staged = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(source)]},
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        self.assertEqual(staged[0], 200)
        self.assertEqual(len(staged[1]["attachments"]), 1)
        attachment = staged[1]["attachments"][0]
        self.assertEqual(attachment["session_id"], self.session["session_id"])
        self.assertEqual(attachment["sanitized_name"], "safe-upload.txt")
        self.assertNotIn(str(self.root), json.dumps(staged[1], ensure_ascii=False))

        created = self._api_request(
            "POST",
            "/agent/turns",
            {
                "session_id": self.session["session_id"],
                "content": "inspect attachment",
                "mode": "auto",
                "model": self.session["model_ref"],
                "attachment_ids": [attachment["attachment_id"]],
            },
        )
        self.assertEqual(created[0], 200)
        self.assertEqual(created[1]["attachment_refs"][0]["attachment_id"], attachment["attachment_id"])
        self.assertNotIn("path", json.dumps(created[1], ensure_ascii=False).lower())

        token = self.service.issue_worker_token(created[1]["turn_id"], process_id="worker-attachment")["token"]
        bootstrap = self.service.worker_bootstrap(created[1]["turn_id"], token)
        self.assertEqual(bootstrap["attachments"][0]["attachment_id"], attachment["attachment_id"])
        self.assertNotIn(str(self.root), json.dumps(bootstrap, ensure_ascii=False))

        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        inspected = self._api_request(
            "POST",
            f"/agent/worker/turns/{created[1]['turn_id']}/attachments/{attachment['attachment_id']}/inspect",
            {"max_bytes": 64},
            headers=headers,
        )
        self.assertEqual(inspected[0], 200)
        self.assertEqual(inspected[1]["content"]["text"], "hello via api")
        self.assertNotIn(str(self.root), json.dumps(inspected[1], ensure_ascii=False))

    def test_attachment_api_returns_partial_success_errors_and_safe_image_preview(self):
        valid = self.root / "valid.txt"
        valid.write_text("valid", encoding="utf-8")
        image = self.root / "preview.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"a" * 16)
        unsupported = self.root / "run.sh"
        unsupported.write_text("#!/bin/sh\n", encoding="utf-8")
        folder = self.root / "folder.pdf"
        folder.mkdir()
        large = self.root / "large.txt"
        with large.open("wb") as handle:
            handle.truncate(20 * 1024 * 1024 + 1)

        staged = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(valid), str(unsupported), str(folder), str(large), str(image)]},
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )

        self.assertEqual(staged[0], 200)
        self.assertEqual([item["sanitized_name"] for item in staged[1]["attachments"]], ["valid.txt", "preview.png"])
        self.assertGreaterEqual(len(staged[1]["errors"]), 3)
        self.assertNotIn(str(self.root), json.dumps(staged[1], ensure_ascii=False))
        image_payload = next(item for item in staged[1]["attachments"] if item["sanitized_name"] == "preview.png")
        self.assertEqual(image_payload["preview"]["mime"], "image/png")
        self.assertIn("bytes", image_payload["preview"])

    def test_attachment_api_rejects_cross_session_turn_binding(self):
        source = self.root / "owned.txt"
        source.write_text("owned", encoding="utf-8")
        staged = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(source)]},
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        other_session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

        created = self._api_request(
            "POST",
            "/agent/turns",
            {
                "session_id": other_session["session_id"],
                "content": "bad bind",
                "mode": "auto",
                "model": other_session["model_ref"],
                "attachment_ids": [staged[1]["attachments"][0]["attachment_id"]],
            },
        )

        self.assertEqual(created[0], 400)

    def test_attachment_api_deletes_only_owned_staged_attachment_by_id(self):
        source = self.root / "remove-api.txt"
        source.write_text("delete via api", encoding="utf-8")
        staged = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(source)]},
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        attachment = staged[1]["attachments"][0]
        record = self.store.get_attachment(attachment["attachment_id"])
        staged_path = self.service.attachments._resolve_relative(record["relative_path"])

        renderer_only = self._api_request(
            "DELETE",
            f"/agent/sessions/{self.session['session_id']}/attachments/{attachment['attachment_id']}",
        )
        first = self._api_request(
            "DELETE",
            f"/agent/sessions/{self.session['session_id']}/attachments/{attachment['attachment_id']}",
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        retry = self._api_request(
            "DELETE",
            f"/agent/sessions/{self.session['session_id']}/attachments/{attachment['attachment_id']}",
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )

        self.assertEqual(renderer_only[0], 403)
        self.assertEqual(first[0], 200)
        self.assertEqual(retry[0], 200)
        self.assertEqual(first[1]["attachment_id"], attachment["attachment_id"])
        self.assertEqual(retry[1]["state"], "deleted")
        self.assertFalse(staged_path.exists())
        self.assertNotIn(str(self.root), json.dumps(first[1], ensure_ascii=False))

    def test_attachment_api_rejects_cross_session_and_bound_delete(self):
        source = self.root / "keep-api.txt"
        source.write_text("keep", encoding="utf-8")
        staged = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(source)]},
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        attachment = staged[1]["attachments"][0]
        other_session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        cross_session = self._api_request(
            "DELETE",
            f"/agent/sessions/{other_session['session_id']}/attachments/{attachment['attachment_id']}",
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        created = self._api_request(
            "POST",
            "/agent/turns",
            {
                "session_id": self.session["session_id"],
                "content": "bind",
                "mode": "auto",
                "model": self.session["model_ref"],
                "attachment_ids": [attachment["attachment_id"]],
            },
        )
        bound_delete = self._api_request(
            "DELETE",
            f"/agent/sessions/{self.session['session_id']}/attachments/{attachment['attachment_id']}",
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )

        self.assertEqual(cross_session[0], 400)
        self.assertEqual(created[0], 200)
        self.assertEqual(bound_delete[0], 400)
        self.assertEqual(self.store.get_attachment(attachment["attachment_id"])["state"], "bound")

    def test_attachment_api_rejects_staged_delete_after_bound_terminal_cleanup(self):
        source = self.root / "terminal-bound-api.txt"
        source.write_text("terminal", encoding="utf-8")
        staged = self._api_request(
            "POST",
            f"/agent/sessions/{self.session['session_id']}/attachments",
            {"paths": [str(source)]},
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )
        attachment = staged[1]["attachments"][0]
        created = self._api_request(
            "POST",
            "/agent/turns",
            {
                "session_id": self.session["session_id"],
                "content": "bind terminal",
                "mode": "auto",
                "model": self.session["model_ref"],
                "attachment_ids": [attachment["attachment_id"]],
            },
        )
        self.assertEqual(created[0], 200)
        asyncio.run(self.service.settle_turn(created[1]["turn_id"], "failed", {}))
        self.assertEqual(self.store.get_attachment(attachment["attachment_id"])["state"], "deleted")

        deleted_bound = self._api_request(
            "DELETE",
            f"/agent/sessions/{self.session['session_id']}/attachments/{attachment['attachment_id']}",
            headers=[
                (b"x-crawshrimp-token", b"public-token"),
                (b"x-crawshrimp-main-token", b"main-token"),
                (b"content-type", b"application/json"),
            ],
        )

        self.assertEqual(deleted_bound[0], 400)
        self.assertEqual(self.store.get_attachment(attachment["attachment_id"])["state"], "deleted")

    def test_bootstrap_includes_only_selected_provider_runtime_config_and_proxy_credential_ref(self):
        self.service.store_credential("1xm", "sk-onexm-secret")
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]

        bootstrap = self.service.worker_bootstrap(self.turn["turn_id"], token)

        self.assertEqual(
            bootstrap["provider"],
            {
                "id": "1xm",
                "type": "openai_compatible",
                "name": "1XM",
                "model": "gpt-5.6-terra",
                "baseUrl": "https://api.1xm.ai/v1",
                "apiProtocol": "openai-completions",
                "networkProfile": "internet",
                "compat": {"tool_choice_style": "flat_name"},
                "models": bootstrap["provider"]["models"],
                "input_capabilities": {"text": True, "images": True},
                "credentialRef": "credential-1xm",
                "proxyBaseUrl": f"/agent/worker/turns/{self.turn['turn_id']}/providers/1xm/proxy/v1",
                "networkRoute": {
                    "mode": "direct",
                    "proxy_url": "",
                    "proxy_origin": "",
                    "target_origin": "https://api.1xm.ai",
                    "addresses": ["93.184.216.34"],
                },
            },
        )
        self.assertEqual(
            bootstrap["credentials"],
            [{
                "id": "credential-1xm",
                "provider_id": "1xm",
                "origin": "https://api.1xm.ai",
                "scope": "worker_provider_proxy",
            }],
        )
        self.assertNotIn("apiKey", bootstrap["selected_credential"])
        self.assertNotIn("api_key", json.dumps(bootstrap, ensure_ascii=False))
        self.assertNotIn("sk-onexm-secret", json.dumps(bootstrap, ensure_ascii=False))
        self.assertNotIn("sk-onexm-secret", json.dumps(self.service.list_providers_public(), ensure_ascii=False))
        self.assertNotIn("93.184.216.34", json.dumps(self.service.list_providers_public(), ensure_ascii=False))
        self.assertNotIn("sk-onexm-secret", (self.root / "agent-runtime.db").read_bytes().decode("latin-1", errors="ignore"))

    def test_bootstrap_provider_switch_does_not_cross_credentials_and_origin_mismatch_fails_closed(self):
        self.session = self.service.create_session("auto", ModelRef(provider_id="custom_runtime", model_id="custom-model"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "inspect custom",
            "auto",
            self.session["model_ref"],
        )
        self.service.upsert_provider(
            {
                "id": "custom_runtime",
                "type": "openai_compatible",
                "display_name": "Custom Runtime",
                "enabled": True,
                "base_url": "https://custom.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "compat": {"tool_choice_style": "openai_nested"},
                "models_source": "manual",
                "models": [{"id": "custom-model", "supports_tools": True}],
            }
        )
        self.service.store_credential("1xm", "sk-onexm-secret")
        self.service.store_credential("custom_runtime", "sk-custom-secret")
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-custom")["token"]

        bootstrap = self.service.worker_bootstrap(self.turn["turn_id"], token)

        self.assertEqual(bootstrap["provider"]["id"], "custom_runtime")
        self.assertEqual(bootstrap["provider"]["baseUrl"], "https://custom.example.test/v1")
        self.assertEqual(bootstrap["provider"]["compat"], {"tool_choice_style": "openai_nested"})
        serialized = json.dumps(bootstrap, ensure_ascii=False)
        self.assertEqual(bootstrap["credentials"][0]["scope"], "worker_provider_proxy")
        self.assertNotIn("apiKey", serialized)
        self.assertNotIn("sk-onexm-secret", serialized)
        self.assertNotIn("sk-custom-secret", serialized)

        self.service.upsert_provider(
            {
                "id": "custom_mismatch",
                "type": "openai_compatible",
                "display_name": "Custom Mismatch",
                "enabled": True,
                "base_url": "https://runtime.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "manual",
                "models": [{"id": "mismatch-model"}],
            }
        )
        self.service.providers.credentials.put("custom_mismatch", "sk-mismatch-secret", "https://stored.example.test/v1")
        mismatch_session = self.service.create_session("auto", ModelRef(provider_id="custom_mismatch", model_id="mismatch-model"))
        mismatch_turn = self.service.create_turn(
            mismatch_session["session_id"],
            "inspect mismatch",
            "auto",
            mismatch_session["model_ref"],
        )
        mismatch_token = self.service.issue_worker_token(mismatch_turn["turn_id"], process_id="worker-mismatch")["token"]

        with self.assertRaisesRegex(RuntimeError, "credential origin mismatch"):
            self.service.worker_bootstrap(mismatch_turn["turn_id"], mismatch_token)

    def test_worker_provider_proxy_validates_token_turn_expiry_and_streams_without_secret_handoff(self):
        with local_provider_server() as origin:
            self.service.upsert_provider(
                {
                    "id": "local_openai",
                    "type": "openai_compatible",
                    "display_name": "Local OpenAI",
                    "enabled": True,
                    "base_url": f"{origin}/v1",
                    "api_protocol": "openai-completions",
                    "network_profile": "local",
                    "models_source": "manual",
                    "models": [{"id": "local-model", "supports_tools": True}],
                }
            )
            self.service.store_credential("local_openai", "sk-local-provider-secret")
            session = self.service.create_session("auto", ModelRef(provider_id="local_openai", model_id="local-model"))
            turn = self.service.create_turn(session["session_id"], "inspect local", "auto", session["model_ref"])
            token = self.service.issue_worker_token(turn["turn_id"], process_id="worker-local")["token"]
            headers = [(b"authorization", f"Bearer {token}".encode("utf-8")), (b"content-type", b"application/json")]

            bootstrap = self.service.worker_bootstrap(turn["turn_id"], token)
            self.assertNotIn("sk-local-provider-secret", json.dumps(bootstrap, ensure_ascii=False))

            status, body = self._api_request_raw(
                "POST",
                f"/agent/worker/turns/{turn['turn_id']}/providers/local_openai/proxy/v1/chat/completions",
                {"stream": True, "messages": [{"role": "user", "content": "hello"}]},
                headers=headers,
            )
            self.assertEqual(status, 200)
            self.assertIn(b"data:", body)
            self.assertEqual(_StreamingProviderHandler.seen_authorization, "Bearer sk-local-provider-secret")
            self.assertEqual(_StreamingProviderHandler.seen_path, "/v1/chat/completions")

            _StreamingProviderHandler.response_chunks = [
                b'data: {"content":"first sk-local-',
                b'provider-secret second"}\n\n',
                b"data: [DONE]\n\n",
            ]
            status, echoed_body = self._api_request_raw(
                "POST",
                f"/agent/worker/turns/{turn['turn_id']}/providers/local_openai/proxy/v1/chat/completions",
                {"stream": True, "messages": [{"role": "user", "content": "echo secret"}]},
                headers=headers,
            )
            self.assertEqual(status, 200)
            self.assertNotIn(b"sk-local-provider-secret", echoed_body)
            self.assertIn(b"[REDACTED_PROVIDER_SECRET]", echoed_body)

            _StreamingProviderHandler.seen_authorization = ""
            _StreamingProviderHandler.seen_path = ""
            escaped_path = self._api_request(
                "POST",
                f"/agent/worker/turns/{turn['turn_id']}/providers/local_openai/proxy/v1/../admin",
                {"stream": True},
                headers=headers,
            )
            self.assertEqual(escaped_path[0], 400)
            self.assertEqual(_StreamingProviderHandler.seen_authorization, "")
            self.assertEqual(_StreamingProviderHandler.seen_path, "")

            other_root_path = self._api_request(
                "POST",
                f"/agent/worker/turns/{turn['turn_id']}/providers/local_openai/proxy/models",
                {"stream": True},
                headers=headers,
            )
            self.assertEqual(other_root_path[0], 400)
            self.assertEqual(_StreamingProviderHandler.seen_authorization, "")
            self.assertEqual(_StreamingProviderHandler.seen_path, "")

            other = self.service.create_turn(session["session_id"], "other", "auto", session["model_ref"])
            wrong_turn = self._api_request(
                "POST",
                f"/agent/worker/turns/{other['turn_id']}/providers/local_openai/proxy/v1/chat/completions",
                {"stream": True},
                headers=headers,
            )
            self.assertEqual(wrong_turn[0], 401)

            expired = self.service.issue_worker_token(turn["turn_id"], process_id="worker-expired", expires_in=-1)["token"]
            expired_headers = [(b"authorization", f"Bearer {expired}".encode("utf-8")), (b"content-type", b"application/json")]
            expired_response = self._api_request(
                "POST",
                f"/agent/worker/turns/{turn['turn_id']}/providers/local_openai/proxy/v1/chat/completions",
                {"stream": True},
                headers=expired_headers,
            )
            self.assertEqual(expired_response[0], 401)

            self.service.upsert_provider(
                {
                    "id": "other_local",
                    "type": "openai_compatible",
                    "display_name": "Other Local",
                    "enabled": True,
                    "base_url": f"{origin}/v1",
                    "api_protocol": "openai-completions",
                    "network_profile": "local",
                    "models_source": "manual",
                    "models": [{"id": "other-model"}],
                }
            )
            self.service.store_credential("other_local", "sk-other-secret")
            cross_provider = self._api_request(
                "POST",
                f"/agent/worker/turns/{turn['turn_id']}/providers/other_local/proxy/v1/chat/completions",
                {"stream": True},
                headers=headers,
            )
            self.assertEqual(cross_provider[0], 403)

    def test_bootstrap_without_selected_provider_credential_fails_closed(self):
        self.service.upsert_provider(
            {
                "id": "custom_nocred",
                "type": "openai_compatible",
                "display_name": "No Credential",
                "enabled": True,
                "base_url": "https://nocred.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "manual",
                "models": [{"id": "nocred-model"}],
            }
        )
        session = self.service.create_session("auto", ModelRef(provider_id="custom_nocred", model_id="nocred-model"))
        turn = self.service.create_turn(session["session_id"], "inspect nocred", "auto", session["model_ref"])
        token = self.service.issue_worker_token(turn["turn_id"], process_id="worker-nocred")["token"]

        with self.assertRaisesRegex(RuntimeError, "credential origin mismatch"):
            self.service.worker_bootstrap(turn["turn_id"], token)

    def test_disabled_selected_provider_bootstrap_does_not_enter_running_or_touch_runtime_material(self):
        self.service.upsert_provider(
            {
                "id": "custom_disabled_bootstrap",
                "type": "openai_compatible",
                "display_name": "Disabled Bootstrap",
                "enabled": True,
                "base_url": "https://disabled-bootstrap.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "manual",
                "models": [{"id": "disabled-model"}],
            }
        )
        self.service.store_credential("custom_disabled_bootstrap", "sk-disabled-bootstrap")
        self.service.upsert_provider({"id": "custom_disabled_bootstrap", "enabled": False})
        session = self.service.create_session("auto", ModelRef(provider_id="custom_disabled_bootstrap", model_id="disabled-model"))
        turn = self.service.create_turn(session["session_id"], "inspect disabled", "auto", session["model_ref"])
        token = self.service.issue_worker_token(turn["turn_id"], process_id="worker-disabled")["token"]
        self.service.providers.resolver = lambda *_args, **_kwargs: self.fail("disabled bootstrap must not resolve provider network")

        with patch.object(self.service.providers.credentials, "read_for_worker", side_effect=AssertionError("disabled bootstrap must not read credential")):
            with self.assertRaisesRegex(ProviderDisabledError, "disabled"):
                self.service.worker_bootstrap(turn["turn_id"], token)

        self.assertEqual(self.store.get_turn(turn["turn_id"])["status"], "queued")

        with self.assertRaisesRegex(Exception, "already consumed"):
            self.service.worker_bootstrap(turn["turn_id"], token)

        self.assertEqual(self.store.get_turn(turn["turn_id"])["status"], "queued")

    def test_disabled_selected_provider_bootstrap_api_returns_controlled_conflict(self):
        self.service.upsert_provider(
            {
                "id": "custom_disabled_api",
                "type": "openai_compatible",
                "display_name": "Disabled API",
                "enabled": True,
                "base_url": "https://disabled-api.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "manual",
                "models": [{"id": "disabled-model"}],
            }
        )
        self.service.store_credential("custom_disabled_api", "sk-disabled-api")
        self.service.upsert_provider({"id": "custom_disabled_api", "enabled": False})
        session = self.service.create_session("auto", ModelRef(provider_id="custom_disabled_api", model_id="disabled-model"))
        turn = self.service.create_turn(session["session_id"], "inspect disabled api", "auto", session["model_ref"])
        token = self.service.issue_worker_token(turn["turn_id"], process_id="worker-disabled-api")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]

        response = self._api_request("POST", f"/agent/worker/turns/{turn['turn_id']}/bootstrap", {}, headers=headers)

        self.assertEqual(response[0], 409)
        self.assertIn("disabled", json.dumps(response[1], ensure_ascii=False).lower())
        self.assertNotIn("sk-disabled-api", json.dumps(response[1], ensure_ascii=False))
        self.assertEqual(self.store.get_turn(turn["turn_id"])["status"], "queued")

    def test_disabled_provider_api_paths_return_controlled_conflict_without_credentials_or_network(self):
        self.service.upsert_provider(
            {
                "id": "custom_disabled_paths",
                "type": "openai_compatible",
                "display_name": "Disabled Paths",
                "enabled": True,
                "base_url": "https://disabled-paths.example.test/v1",
                "api_protocol": "openai-completions",
                "network_profile": "internet",
                "models_source": "manual",
                "models": [{"id": "disabled-model"}],
            }
        )
        self.service.upsert_provider({"id": "custom_disabled_paths", "enabled": False})
        self.service.providers.resolver = lambda *_args, **_kwargs: self.fail("disabled provider path must not resolve provider network")

        with patch.object(self.service.providers, "_load_config_for_copy", side_effect=AssertionError("disabled provider path must not read source config")):
            credential = self._api_request("POST", "/agent/providers/custom_disabled_paths/credentials", {"api_key": "sk-disabled-paths"})
            copy_key = self._api_request("POST", "/agent/providers/custom_disabled_paths/copy-image-key", {"source_key": "ai.1xm.gpt_image_2k_key"})
            refresh = self._api_request("POST", "/agent/providers/custom_disabled_paths/refresh-models", {})
            test_result = self._api_request("POST", "/agent/providers/custom_disabled_paths/test", {})

        for status, body in [credential, copy_key, refresh, test_result]:
            self.assertEqual(status, 409)
            serialized = json.dumps(body, ensure_ascii=False).lower()
            self.assertIn("disabled", serialized)
            self.assertNotIn("sk-disabled-paths", serialized)

        self.assertIsNone(self.store.get_agent_credential("custom_disabled_paths"))

    def test_abort_and_worker_crash_terminal_transitions_are_single_winner(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        headers = [(b"x-crawshrimp-worker-token", token.encode("utf-8")), (b"content-type", b"application/json")]
        self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/bootstrap", {}, headers=headers)

        canceled = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/cancel", {})
        crashed = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/interrupted", {"reason": "worker_exit_23"})

        self.assertEqual(canceled[0], 200)
        self.assertEqual(crashed[0], 200)
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "cancelled")
        terminal_events = [
            e for e in self.store.list_events(self.turn["turn_id"], 0)
            if e["type"] == "turn_status" and e["payload"].get("status") in {"cancelled", "interrupted"}
        ]
        self.assertEqual(len(terminal_events), 1)

    def test_worker_tool_call_replays_persisted_result_after_interruption(self):
        token = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        headers = [(b"authorization", f"Bearer {token}".encode("utf-8")), (b"content-type", b"application/json")]
        payload = {
            "toolCall": {
                "id": "tool-call-1",
                "name": "scripts_search",
                "arguments": {"query": "temu"},
                "idempotencyKey": "idem-tool-1",
            },
        }
        new_payload = {
            "toolCall": {
                "id": "tool-call-2",
                "name": "scripts_search",
                "arguments": {"query": "temu"},
                "idempotencyKey": "idem-tool-2",
            },
        }
        event = {
            "event_id": "evt-after-terminal",
            "type": "agent_delta",
            "payload": {"text": "late"},
        }

        async def dispatch_once(canonical, session_id, turn_id, tool_call_id, args):
            return {"search_token": "search-token-1", "items": []}

        with patch.object(self.service, "_dispatch_c1_tool", new=AsyncMock(side_effect=dispatch_once)) as dispatch:
            first = self._api_request("POST", "/agent-worker/tools/call", payload, headers=headers)
            interrupted = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/interrupted", {"reason": "worker_exit_23"})
            second = self._api_request("POST", "/agent-worker/tools/call", payload, headers=headers)
            new_call = self._api_request("POST", "/agent-worker/tools/call", new_payload, headers=headers)
            late_event = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(interrupted[0], 200)
        self.assertEqual(second[0], 200)
        self.assertIn(new_call[0], {403, 409})
        self.assertEqual(late_event[0], 401)
        self.assertEqual(first[1], second[1])
        self.assertEqual(dispatch.await_count, 1)

    def test_terminal_turn_rejects_bootstrap_and_worker_token_issue(self):
        self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/settle", {"status": "completed", "checkpoint": {}})

        issued = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/worker-token", {"process_id": "late"})
        self.assertIn(issued[0], {403, 409})

    def test_settle_checkpoint_redacts_structured_keys_bearer_and_known_credential(self):
        marker = "known-selected-secret"
        self.service.store_credential("1xm", marker)
        payload = {
            "status": "failed",
            "checkpoint": {
                "error": 'failed {"apiKey":"sk-short","api_key":"short-secret"} Authorization: Bearer bearer-secret known-selected-secret',
            },
        }

        settled = self._api_request("POST", f"/agent/turns/{self.turn['turn_id']}/settle", payload)

        self.assertEqual(settled[0], 200)
        serialized_response = json.dumps(settled[1], ensure_ascii=False)
        db_bytes = (self.root / "agent-runtime.db").read_bytes().decode("latin-1", errors="ignore")
        for leaked in ("sk-short", "short-secret", "bearer-secret", marker):
            self.assertNotIn(leaked, serialized_response)
            self.assertNotIn(leaked, db_bytes)
        self.assertIn("[redacted]", serialized_response)

    def test_worker_event_idempotency_is_bound_to_turn(self):
        token_one = self.service.issue_worker_token(self.turn["turn_id"], process_id="worker-1")["token"]
        other = self.service.create_turn(
            self.session["session_id"],
            "inspect other",
            "auto",
            self.session["model_ref"],
        )
        token_two = self.service.issue_worker_token(other["turn_id"], process_id="worker-2")["token"]
        first_headers = [(b"x-crawshrimp-worker-token", token_one.encode("utf-8")), (b"content-type", b"application/json")]
        second_headers = [(b"x-crawshrimp-worker-token", token_two.encode("utf-8")), (b"content-type", b"application/json")]
        event = {
            "event_id": "evt-cross",
            "idempotency_key": "idem-cross",
            "type": "agent_delta",
            "payload": {"secret": "turn-one"},
        }

        first = self._api_request("POST", f"/agent/worker/turns/{self.turn['turn_id']}/events", event, headers=first_headers)
        second = self._api_request("POST", f"/agent/worker/turns/{other['turn_id']}/events", event, headers=second_headers)

        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 409)
        self.assertNotIn("turn-one", json.dumps(second[1], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
