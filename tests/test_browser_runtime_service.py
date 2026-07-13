import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.service import BrowserRuntimeService, BindingNotActive, BindingStaleGeneration, InvalidRuntimeIdentity
from core.browser_workspace.store import BrowserBindingStore


class BrowserRuntimeServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = self.root / "chrome-profile"
        self.profile.mkdir()
        self.profile.chmod(0o700)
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
        self.assertEqual(public["run_uid"], "run-1")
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

    def test_identity_profile_must_be_expected_existing_private_directory(self):
        outside = self.root / "outside-profile"
        outside.mkdir()
        outside.chmod(0o700)
        with self.assertRaises(InvalidRuntimeIdentity):
            self.service.ensure_runtime(self.identity(profile_path=outside))

        self.profile.chmod(0o755)
        with self.assertRaises(InvalidRuntimeIdentity):
            self.service.ensure_runtime(self.identity())

    def test_identity_process_verifier_must_accept_pid_and_command_line(self):
        def reject(_identity):
            raise InvalidRuntimeIdentity("bad pid")

        service = BrowserRuntimeService(self.store, process_verifier=reject)

        with self.assertRaises(InvalidRuntimeIdentity):
            service.ensure_runtime(self.identity())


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
                    "path": path,
                    "raw_path": path.encode("utf-8"),
                    "query_string": b"",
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

    def test_approval_evidence_requires_renderer_token_and_exact_binding_file(self):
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
                headers=[(b"x-crawshrimp-token", b"unit-api-token")],
            )
            wrong_binding = self._api_request(
                "GET",
                "/agent/approval-evidence/bb_other/evidence.png",
                headers=[(b"x-crawshrimp-token", b"unit-api-token")],
            )
            wrong_file = self._api_request(
                "GET",
                "/agent/approval-evidence/bb_approved/other.png",
                headers=[(b"x-crawshrimp-token", b"unit-api-token")],
            )

        self.assertEqual(missing_token[0], 401)
        self.assertEqual(valid_token[0], 200)
        self.assertEqual(valid_token[1], b"png-bytes")
        self.assertEqual(wrong_binding[0], 404)
        self.assertEqual(wrong_file[0], 404)


if __name__ == "__main__":
    unittest.main()
