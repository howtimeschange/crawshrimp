import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.service import (
    BrowserRuntimeService,
    BindingNotActive,
    BindingStaleGeneration,
    InvalidRuntimeIdentity,
    ProcessIdentityVerifier,
)
from core.browser_workspace.store import BrowserBindingStore


class BrowserRuntimeServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)
        self.embedded_profile = self.root / "embedded-browser-profile"
        self.embedded_profile.mkdir()
        self.embedded_profile.chmod(0o700)
        self.runtime_patcher = patch("core.runtime_paths.data_root", return_value=self.root)
        self.runtime_patcher.start()
        data_sink.init_db()
        self.store = BrowserBindingStore()
        self.service = BrowserRuntimeService(self.store, process_verifier=lambda identity: None)

    def tearDown(self):
        self.runtime_patcher.stop()
        self.tmp.cleanup()

    def identity(
        self,
        runtime_generation="g1",
        cdp_base_url="http://127.0.0.1:9222",
        pid=4321,
        managed=True,
        profile_path=None,
        browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
    ):
        return ManagedRuntimeIdentity(
            runtime_id="managed-chrome-9222",
            profile_id="default",
            runtime_generation=runtime_generation,
            pid=pid,
            profile_path=str(profile_path or self.profile),
            port=9222,
            cdp_base_url=cdp_base_url,
            browser_ws_url=browser_ws_url,
            managed=managed,
        )

    def request(self, runtime_generation="g1"):
        return BrowserBindingRequest(
            runtime_id="managed-chrome-9222",
            runtime_generation=runtime_generation,
            target_id="target-1",
            run_uid="run-1",
            instance_uid="instance-1",
            adapter_id="adapter-1",
            task_id="task-1",
            site_scope="https://example.test",
            url="https://example.test/page",
            title="Example",
            main=True,
            owner="owner-1",
        )

    def embedded_identity(
        self,
        *,
        pid=None,
        port=43127,
        profile_path=None,
        cdp_base_url=None,
        browser_ws_url=None,
        runtime_kind="embedded_electron",
    ):
        safe_pid = int(pid or os.getpid())
        return ManagedRuntimeIdentity(
            runtime_id="embedded-electron",
            profile_id="embedded",
            runtime_generation=f"pid-{safe_pid}-embedded",
            runtime_kind=runtime_kind,
            pid=safe_pid,
            profile_path=str(profile_path or self.embedded_profile),
            port=port,
            cdp_base_url=cdp_base_url or f"http://127.0.0.1:{port}",
            browser_ws_url=browser_ws_url or f"ws://127.0.0.1:{port}/devtools/browser/browser-one?token=embedded-secret",
            managed=True,
        )

    def embedded_env(self, *, pid=None, port=43127, profile_path=None, token="embedded-secret"):
        safe_pid = int(pid or os.getpid())
        return {
            "CRAWSHRIMP_EMBEDDED_BROWSER_PID": str(safe_pid),
            "CRAWSHRIMP_EMBEDDED_BROWSER_PORT": str(port),
            "CRAWSHRIMP_EMBEDDED_BROWSER_PROFILE": str(profile_path or self.embedded_profile),
            "CRAWSHRIMP_EMBEDDED_BROWSER_CDP_URL": f"http://127.0.0.1:{port}",
            "CRAWSHRIMP_EMBEDDED_BROWSER_TOKEN": token,
        }

    def test_runtime_restart_invalidates_old_bindings(self):
        self.service.ensure_runtime(self.identity(runtime_generation="g1"))
        binding = self.service.allocate_binding(self.request(runtime_generation="g1"))

        self.service.ensure_runtime(self.identity(runtime_generation="g2"))

        self.assertEqual(self.service.get(binding.binding_id).state, "invalid")

    def test_public_binding_redacts_private_runtime_material(self):
        self.service.ensure_runtime(self.identity())
        binding = self.service.allocate_binding(self.request())

        public = self.service.get_public_binding(binding.binding_id)
        serialized = json.dumps(public, ensure_ascii=False)

        self.assertEqual(public["browser_binding_id"], binding.binding_id)
        self.assertNotIn("run_uid", public)
        self.assertNotIn("target_id", public)
        self.assertNotIn("pid", serialized)
        self.assertNotIn("chrome-profile", serialized)
        self.assertNotIn("identity_hash", serialized)
        self.assertNotIn("ws://", serialized)
        self.assertNotIn("127.0.0.1:9222", serialized)

    def test_media_bootstrap_contains_private_material_for_main_only(self):
        self.service.ensure_runtime(self.identity())
        binding = self.service.allocate_binding(self.request())

        bootstrap = self.service.media_bootstrap(binding.binding_id)

        self.assertEqual(bootstrap["browser_binding_id"], binding.binding_id)
        self.assertEqual(bootstrap["target_id"], "target-1")
        self.assertEqual(bootstrap["cdp_base_url"], "http://127.0.0.1:9222")
        self.assertEqual(bootstrap["browser_ws_url"], "ws://127.0.0.1:9222/devtools/browser/browser-1")

    def test_media_bootstrap_rejects_released_binding(self):
        self.service.ensure_runtime(self.identity())
        binding = self.service.allocate_binding(self.request())
        self.service.release_binding(binding.binding_id, "owner-1")

        with self.assertRaises(BindingNotActive):
            self.service.media_bootstrap(binding.binding_id)

    def test_media_bootstrap_rejects_invalidated_old_generation_without_mixing_runtime_material(self):
        self.service.ensure_runtime(self.identity(runtime_generation="g1"))
        binding = self.service.allocate_binding(self.request(runtime_generation="g1"))

        self.service.ensure_runtime(self.identity(
            runtime_generation="g2",
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-g2",
        ))

        with self.assertRaises(BindingStaleGeneration):
            self.service.media_bootstrap(binding.binding_id)

    def test_identity_must_be_managed_dedicated_localhost_9222(self):
        invalid_cases = [
            self.identity(cdp_base_url="http://localhost:9222"),
            self.identity(cdp_base_url="http://127.0.0.1:9333"),
            self.identity(cdp_base_url="http://192.168.1.2:9222"),
            self.identity(browser_ws_url="ws://192.168.1.2:9222/devtools/browser/browser-1"),
            self.identity(pid=0),
            self.identity(managed=False),
        ]

        for identity in invalid_cases:
            with self.subTest(identity=identity):
                with self.assertRaises(InvalidRuntimeIdentity):
                    self.service.ensure_runtime(identity)

    def test_embedded_runtime_identity_accepts_only_main_injected_dynamic_loopback_identity(self):
        env = self.embedded_env()
        with patch.dict(os.environ, env, clear=False), patch("os.kill") as kill:
            runtime = self.service.ensure_runtime(self.embedded_identity())

        self.assertEqual(runtime["runtime_id"], "embedded-electron")
        self.assertEqual(runtime["port"], 43127)
        kill.assert_called_once_with(os.getpid(), 0)

    def test_embedded_runtime_identity_rejects_pid_port_profile_host_and_token_mismatch(self):
        outside = self.root / "outside-embedded"
        outside.mkdir()
        outside.chmod(0o700)
        invalid_cases = [
            self.embedded_identity(pid=os.getpid() + 1),
            self.embedded_identity(port=43128),
            self.embedded_identity(profile_path=outside),
            self.embedded_identity(cdp_base_url="http://localhost:43127"),
            self.embedded_identity(browser_ws_url="ws://127.0.0.1:43127/devtools/browser/browser-one?token=wrong"),
            self.embedded_identity(runtime_kind="unknown_runtime"),
        ]
        with patch.dict(os.environ, self.embedded_env(), clear=False), patch("os.kill"):
            for identity in invalid_cases:
                with self.subTest(identity=identity), self.assertRaises(InvalidRuntimeIdentity):
                    self.service.ensure_runtime(identity)

    def test_identity_profile_must_be_expected_existing_private_directory(self):
        outside = self.root / "outside-profile"
        outside.mkdir()
        outside.chmod(0o700)
        with self.assertRaises(InvalidRuntimeIdentity):
            self.service.ensure_runtime(self.identity(profile_path=outside))

        self.profile.chmod(0o755)
        with self.assertRaises(InvalidRuntimeIdentity):
            self.service.ensure_runtime(self.identity())

    def test_identity_profile_allows_explicit_private_override(self):
        outside = self.root / "outside-profile"
        outside.mkdir()
        outside.chmod(0o700)

        with patch.dict(os.environ, {"CRAWSHRIMP_MANAGED_CHROME_PROFILE_PATH": str(outside)}, clear=False):
            runtime = self.service.ensure_runtime(self.identity(profile_path=outside))

        self.assertEqual(runtime["runtime_id"], "managed-chrome-9222")

    def test_identity_process_verifier_must_accept_pid_and_command_line(self):
        def reject(_identity):
            raise InvalidRuntimeIdentity("bad pid")

        service = BrowserRuntimeService(self.store, process_verifier=reject)

        with self.assertRaises(InvalidRuntimeIdentity):
            service.ensure_runtime(self.identity())

    def test_process_verifier_parses_exact_equals_and_split_flags(self):
        profile = str(self.profile.resolve())
        commands = [
            f'chrome --remote-debugging-port=9222 --user-data-dir="{profile}"',
            f'chrome --remote-debugging-port 9222 --user-data-dir "{profile}"',
        ]

        for command in commands:
            with self.subTest(command=command), patch("os.kill"), patch.object(
                ProcessIdentityVerifier,
                "_read_command_line",
                return_value=command,
            ):
                ProcessIdentityVerifier().verify(self.identity())

    def test_process_verifier_rejects_port_profile_and_argument_substring_collisions(self):
        profile = str(self.profile.resolve())
        commands = [
            f"chrome --remote-debugging-port=92220 --user-data-dir={profile}",
            f"chrome --remote-debugging-port=9222 --user-data-dir={profile}-other",
            f"chrome --remote-debugging-port=9222 --user-data-dir=/tmp/other --log-file=contains-{profile}",
            f"chrome --user-data-dir={profile}",
            "chrome --remote-debugging-port=9222",
        ]

        for command in commands:
            with self.subTest(command=command), patch("os.kill"), patch.object(
                ProcessIdentityVerifier,
                "_read_command_line",
                return_value=command,
            ):
                with self.assertRaises(InvalidRuntimeIdentity):
                    ProcessIdentityVerifier().verify(self.identity())


class BrowserRuntimeApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)

    def tearDown(self):
        self.tmp.cleanup()

    def identity_body(self):
        return {
            "runtime_id": "managed-chrome-9222",
            "profile_id": "default",
            "runtime_generation": "g1",
            "pid": 4321,
            "profile_path": str(self.profile),
            "port": 9222,
            "cdp_base_url": "http://127.0.0.1:9222",
            "browser_ws_url": "ws://127.0.0.1:9222/devtools/browser/browser-1",
            "managed": True,
        }

    def headers(self, *, api=True, main=False, wrong_main=False):
        items = [(b"content-type", b"application/json")]
        if api:
            items.append((b"x-crawshrimp-token", b"unit-api-token"))
        if main:
            items.append((b"x-crawshrimp-main-token", b"unit-main-token"))
        if wrong_main:
            items.append((b"x-crawshrimp-main-token", b"wrong-main-token"))
        return items

    def _api_request(self, method: str, path: str, json_body: dict | None = None, headers: list[tuple[bytes, bytes]] | None = None):
        async def run_request():
            from core import api_server

            body = json.dumps(json_body or {}).encode("utf-8") if json_body is not None else b""
            request_path, _, query = path.partition("?")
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

            await api_server.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0"},
                    "http_version": "1.1",
                    "method": method,
                    "scheme": "http",
                    "path": request_path,
                    "raw_path": request_path.encode("utf-8"),
                    "query_string": query.encode("utf-8"),
                    "headers": headers or [(b"content-type", b"application/json")],
                    "client": ("127.0.0.1", 12345),
                    "server": ("127.0.0.1", 18765),
                },
                receive,
                send,
            )
            status = next(item["status"] for item in messages if item["type"] == "http.response.start")
            response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
            try:
                body = json.loads(response_body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                body = response_body
            return status, body

        return asyncio.run(run_request())

    def _approval_evidence_fixture(self, *, session_id="session-a", state="pending", runtime_generation="g1", target_generation=1):
        from core import api_server

        suffix = session_id.replace("_", "-")
        browser_store = BrowserBindingStore()
        browser_workspace = BrowserRuntimeService(browser_store, process_verifier=lambda _identity: None)
        browser_workspace.ensure_runtime(ManagedRuntimeIdentity(
            runtime_id="managed-chrome-9222",
            profile_id="default",
            runtime_generation="g1",
            pid=4321,
            profile_path=str(self.profile),
            port=9222,
            cdp_base_url="http://127.0.0.1:9222",
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
            managed=True,
        ))
        binding = browser_workspace.allocate_binding(BrowserBindingRequest(
            runtime_id="managed-chrome-9222",
            runtime_generation="g1",
            target_id=f"target-{suffix}",
            run_uid=f"run-{suffix}",
            instance_uid=f"instance-{suffix}",
            adapter_id="tmall",
            task_id="write-task",
            site_scope="https://seller.example.test",
            url="https://seller.example.test/page",
            title="Seller",
            main=True,
            owner=f"run-{suffix}",
        ))
        evidence_dir = self.root / "agent-approval-evidence" / binding.binding_id
        evidence_dir.mkdir(parents=True)
        (evidence_dir / "evidence.png").write_bytes(b"png-bytes")

        agent_store = AgentStore(self.root / "agent.db")
        session = agent_store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = agent_store.create_turn(session["session_id"], "run", "auto", session["model_ref"])
        run_ref = agent_store.reserve_run_ref(session["session_id"], turn["turn_id"], "call-a", "cap-ref-a")
        now = datetime.now(timezone.utc)
        approval = agent_store.create_approval({
            "session_id": session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-a",
            "tool_name": "scripts.run",
            "canonical_tool": "scripts.run",
            "schema_version": 1,
            "args_hash": "sha256:args-a",
            "artifact_hash": "sha256:evidence-a",
            "risk_effect_level": "remote_mutate",
            "risk_egress_level": "business_detail",
            "scope": "tool_call",
            "state": state,
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
            "nonce": "nonce-a",
            "browser_binding_id": binding.binding_id,
            "runtime_generation": runtime_generation,
            "target_generation": target_generation,
            "evidence_hash": "sha256:evidence-a",
            "consumed_at": now.isoformat() if state == "consumed" else None,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        })
        intent = agent_store.create_prepared_intent({
            "process_generation": "process-a",
            "session_id": session["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-a",
            "run_ref": run_ref["run_ref"],
            "capability_ref": "cap-ref-a",
            "adapter_id": "tmall",
            "task_id": "write-task",
            "canonical_args": {"sku": "A1"},
            "args_hash": "sha256:args-a",
            "prepared_id": f"prepared-{suffix}",
            "run_uid": f"run-{suffix}",
            "task_run_id": f"task-run-{suffix}",
            "browser_binding_id": binding.binding_id,
            "runtime_generation": runtime_generation,
            "target_generation": target_generation,
            "approval_id": approval["approval_id"],
            "evidence_hash": "sha256:evidence-a",
            "evidence_url": f"/agent/approval-evidence/{binding.binding_id}/evidence.png",
            "runtime_handle": {},
            "state": "awaiting_approval",
            "terminal_reason": "",
            "expires_at": (now + timedelta(minutes=5)).isoformat(),
        })
        return api_server, browser_workspace, AgentService(agent_store), binding, approval, intent, session

    def test_main_only_routes_reject_missing_or_renderer_api_token(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        with patch("core.runtime_paths.data_root", return_value=self.root), \
                patch("core.browser_workspace.service.ProcessIdentityVerifier.verify", return_value=None), \
                patch.dict(os.environ, env, clear=False):
            data_sink.init_db()

            no_token = self._api_request("POST", "/browser/runtime/ensure", self.identity_body())
            only_api = self._api_request("POST", "/browser/runtime/ensure", self.identity_body(), self.headers(api=True))
            wrong_main = self._api_request(
                "POST",
                "/browser/runtime/ensure",
                self.identity_body(),
                self.headers(api=True, wrong_main=True),
            )

        self.assertEqual(no_token[0], 401)
        self.assertEqual(only_api[0], 403)
        self.assertEqual(wrong_main[0], 403)

    def test_main_only_routes_accept_api_and_main_tokens_together(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        with patch("core.runtime_paths.data_root", return_value=self.root), \
                patch("core.browser_workspace.service.ProcessIdentityVerifier.verify", return_value=None), \
                patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            status, body = self._api_request(
                "POST",
                "/browser/runtime/ensure",
                self.identity_body(),
                self.headers(api=True, main=True),
            )

        self.assertEqual(status, 200)
        self.assertEqual(body["runtime_id"], "managed-chrome-9222")

    def test_binding_allocate_and_release_routes_require_main_token(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        binding_body = {
            "runtime_id": "managed-chrome-9222",
            "runtime_generation": "g1",
            "target_id": "target-1",
            "run_uid": "run-1",
            "instance_uid": "instance-1",
            "adapter_id": "adapter-1",
            "task_id": "task-1",
            "site_scope": "https://example.test",
            "url": "https://example.test/page",
            "title": "Example",
            "main": True,
            "owner": "owner-1",
        }
        with patch("core.runtime_paths.data_root", return_value=self.root), \
                patch("core.browser_workspace.service.ProcessIdentityVerifier.verify", return_value=None), \
                patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            ensure = self._api_request(
                "POST",
                "/browser/runtime/ensure",
                self.identity_body(),
                self.headers(api=True, main=True),
            )
            missing_allocate = self._api_request("POST", "/browser/bindings", binding_body)
            renderer_allocate = self._api_request(
                "POST",
                "/browser/bindings",
                {**binding_body, "target_id": "target-renderer", "run_uid": "run-renderer", "owner": "owner-renderer"},
                self.headers(api=True),
            )
            ok_allocate = self._api_request(
                "POST",
                "/browser/bindings",
                {**binding_body, "target_id": "target-main", "run_uid": "run-main"},
                self.headers(api=True, main=True),
            )
            binding_id = ok_allocate[1]["browser_binding_id"]
            renderer_release = self._api_request(
                "POST",
                f"/browser/bindings/{binding_id}/release",
                {"owner": "owner-1"},
                self.headers(api=True),
            )
            wrong_owner = self._api_request(
                "POST",
                f"/browser/bindings/{binding_id}/release",
                {"owner": "owner-2"},
                self.headers(api=True, main=True),
            )
            ok_release = self._api_request(
                "POST",
                f"/browser/bindings/{binding_id}/release",
                {"owner": "owner-1"},
                self.headers(api=True, main=True),
            )

        self.assertEqual(ensure[0], 200)
        self.assertEqual(missing_allocate[0], 401)
        self.assertEqual(renderer_allocate[0], 403)
        self.assertEqual(ok_allocate[0], 200)
        self.assertNotIn("run_uid", ok_allocate[1])
        self.assertEqual(renderer_release[0], 403)
        self.assertEqual(wrong_owner[0], 409)
        self.assertEqual(ok_release[0], 200)
        self.assertEqual(ok_release[1]["state"], "released")

    def test_media_bootstrap_rejects_renderer_api_token_without_main_token(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        with patch("core.runtime_paths.data_root", return_value=self.root), patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            status, body = self._api_request(
                "POST",
                "/browser/bindings/binding-1/media-bootstrap",
                headers=self.headers(api=True),
            )

        self.assertEqual(status, 403)
        self.assertEqual(body["detail"], "Forbidden")

    def test_real_window_handoff_pauses_binding_owner_and_returns_private_exact_target(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        binding_body = {
            "runtime_id": "managed-chrome-9222",
            "runtime_generation": "g1",
            "target_id": "target-exact",
            "run_uid": "run-owner",
            "instance_uid": "instance-owner",
            "adapter_id": "adapter-owner",
            "task_id": "task-owner",
            "site_scope": "https://example.test",
            "url": "https://example.test/page",
            "title": "Example",
            "main": True,
            "owner": "owner-1",
        }
        paused_jids = []

        def pause_jid(jid):
            paused_jids.append(jid)
            return {"ok": True, "status": "pausing"}

        with patch("core.runtime_paths.data_root", return_value=self.root), \
                patch("core.browser_workspace.service.ProcessIdentityVerifier.verify", return_value=None), \
                patch("core.api_server._pause_run_jid", side_effect=pause_jid), \
                patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            self._api_request("POST", "/browser/runtime/ensure", self.identity_body(), self.headers(api=True, main=True))
            _, allocated = self._api_request("POST", "/browser/bindings", binding_body, self.headers(api=True, main=True))
            status, body = self._api_request(
                "POST",
                f"/browser/bindings/{allocated['browser_binding_id']}/real-window-handoff",
                {"reason": "captcha"},
                headers=self.headers(api=True, main=True),
            )

        self.assertEqual(status, 200)
        self.assertEqual(paused_jids, ["instance::instance-owner"])
        self.assertEqual(body["pause_status"], "pausing")
        self.assertEqual(body["target_id"], "target-exact")
        self.assertEqual(body["browser_ws_url"], "ws://127.0.0.1:9222/devtools/browser/browser-1")
        self.assertEqual(body["cdp_base_url"], "http://127.0.0.1:9222")

    def test_real_window_handoff_rejects_pause_status_that_is_not_paused_or_pausing(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        binding_body = {
            "runtime_id": "managed-chrome-9222",
            "runtime_generation": "g1",
            "target_id": "target-exact",
            "run_uid": "run-owner",
            "instance_uid": "instance-owner",
            "adapter_id": "adapter-owner",
            "task_id": "task-owner",
            "site_scope": "https://example.test",
            "url": "https://example.test/page",
            "title": "Example",
            "main": True,
            "owner": "owner-1",
        }
        with patch("core.runtime_paths.data_root", return_value=self.root), \
                patch("core.browser_workspace.service.ProcessIdentityVerifier.verify", return_value=None), \
                patch("core.api_server._pause_run_jid", return_value={"ok": True, "status": "running"}), \
                patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            self._api_request("POST", "/browser/runtime/ensure", self.identity_body(), self.headers(api=True, main=True))
            _, allocated = self._api_request("POST", "/browser/bindings", binding_body, self.headers(api=True, main=True))
            status, _body = self._api_request(
                "POST",
                f"/browser/bindings/{allocated['browser_binding_id']}/real-window-handoff",
                {"reason": "captcha"},
                headers=self.headers(api=True, main=True),
            )

        self.assertEqual(status, 409)

    def test_approval_evidence_legacy_path_requires_main_token(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        evidence_dir = self.root / "agent-approval-evidence" / "bb_approved"
        evidence_dir.mkdir(parents=True)
        (evidence_dir / "evidence.png").write_bytes(b"png-bytes")

        with patch("core.runtime_paths.data_root", return_value=self.root), patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            missing_token = self._api_request("GET", "/agent/approval-evidence/bb_approved/evidence.png", headers=[])
            valid_token = self._api_request(
                "GET",
                "/agent/approval-evidence/bb_approved/evidence.png",
                headers=self.headers(api=True, main=True),
            )
            renderer_token = self._api_request(
                "GET",
                "/agent/approval-evidence/bb_approved/evidence.png",
                headers=[(b"x-crawshrimp-token", b"unit-api-token")],
            )
            wrong_binding = self._api_request(
                "GET",
                "/agent/approval-evidence/bb_other/evidence.png",
                headers=self.headers(api=True, main=True),
            )
            wrong_file = self._api_request(
                "GET",
                "/agent/approval-evidence/bb_approved/other.png",
                headers=self.headers(api=True, main=True),
            )

        self.assertEqual(missing_token[0], 401)
        self.assertEqual(renderer_token[0], 403)
        self.assertEqual(valid_token[0], 200)
        self.assertEqual(valid_token[1], b"png-bytes")
        self.assertEqual(wrong_binding[0], 404)
        self.assertEqual(wrong_file[0], 404)

    def test_approval_scoped_evidence_allows_only_same_session_current_pending_ticket(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        with patch("core.runtime_paths.data_root", return_value=self.root), patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            api_server, workspace, service, _binding, approval, _intent, session = self._approval_evidence_fixture()
            original_workspace = api_server.browser_workspace
            original_agent_service = api_server.agent_service
            api_server.browser_workspace = workspace
            api_server.agent_service = service
            try:
                ok = self._api_request(
                    "GET",
                    f"/agent/approvals/{approval['approval_id']}/evidence?session_id={session['session_id']}",
                    headers=self.headers(api=True, main=True),
                )
                wrong_session = self._api_request(
                    "GET",
                    f"/agent/approvals/{approval['approval_id']}/evidence?session_id=session-b",
                    headers=self.headers(api=True, main=True),
                )
                renderer_token = self._api_request(
                    "GET",
                    f"/agent/approvals/{approval['approval_id']}/evidence?session_id={session['session_id']}",
                    headers=[(b"x-crawshrimp-token", b"unit-api-token")],
                )
            finally:
                api_server.browser_workspace = original_workspace
                api_server.agent_service = original_agent_service

        self.assertEqual(ok[0], 200)
        self.assertEqual(ok[1], b"png-bytes")
        self.assertEqual(wrong_session[0], 404)
        self.assertEqual(renderer_token[0], 403)

    def test_approval_scoped_evidence_fails_for_terminal_released_or_stale_binding(self):
        env = {"CRAWSHRIMP_API_TOKEN": "unit-api-token", "CRAWSHRIMP_MAIN_TOKEN": "unit-main-token"}
        terminal_statuses = ["consumed", "rejected", "expired"]
        with patch("core.runtime_paths.data_root", return_value=self.root), patch.dict(os.environ, env, clear=False):
            data_sink.init_db()
            for state in terminal_statuses:
                with self.subTest(state=state):
                    api_server, workspace, service, _binding, approval, _intent, session = self._approval_evidence_fixture(
                        session_id=f"session-{state}",
                        state=state,
                    )
                    original_workspace = api_server.browser_workspace
                    original_agent_service = api_server.agent_service
                    api_server.browser_workspace = workspace
                    api_server.agent_service = service
                    try:
                        status, _body = self._api_request(
                            "GET",
                            f"/agent/approvals/{approval['approval_id']}/evidence?session_id={session['session_id']}",
                            headers=self.headers(api=True, main=True),
                        )
                    finally:
                        api_server.browser_workspace = original_workspace
                        api_server.agent_service = original_agent_service
                    self.assertEqual(status, 410)

            api_server, workspace, service, binding, approval, _intent, session = self._approval_evidence_fixture(session_id="session-release")
            workspace.release_binding(binding.binding_id, "run-session-release")
            original_workspace = api_server.browser_workspace
            original_agent_service = api_server.agent_service
            api_server.browser_workspace = workspace
            api_server.agent_service = service
            try:
                released = self._api_request(
                    "GET",
                    f"/agent/approvals/{approval['approval_id']}/evidence?session_id={session['session_id']}",
                    headers=self.headers(api=True, main=True),
                )
            finally:
                api_server.browser_workspace = original_workspace
                api_server.agent_service = original_agent_service
            self.assertEqual(released[0], 409)

            api_server, workspace, service, _binding, approval, _intent, session = self._approval_evidence_fixture(
                session_id="session-stale",
                runtime_generation="g2",
            )
            original_workspace = api_server.browser_workspace
            original_agent_service = api_server.agent_service
            api_server.browser_workspace = workspace
            api_server.agent_service = service
            try:
                stale = self._api_request(
                    "GET",
                    f"/agent/approvals/{approval['approval_id']}/evidence?session_id={session['session_id']}",
                    headers=self.headers(api=True, main=True),
                )
            finally:
                api_server.browser_workspace = original_workspace
                api_server.agent_service = original_agent_service
            self.assertEqual(stale[0], 409)


if __name__ == "__main__":
    unittest.main()
