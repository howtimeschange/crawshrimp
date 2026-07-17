import asyncio
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from core.agent.hooks import HookDenied, HookService
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile


class _HookHandler(http.server.BaseHTTPRequestHandler):
    redirect_to = ""
    calls = []

    def do_POST(self):
        type(self).calls.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", type(self).redirect_to)
            self.end_headers()
            return
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args):
        return


class AgentHooksSandboxRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(self.session["session_id"], "hooks", "auto", self.session["model_ref"])

    async def asyncTearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    def _profile(self, mode="trusted_project", **extra):
        profile = default_trust_profile(mode, self.root)
        profile.update(extra)
        self.store.upsert_trust_profile(self.session["session_id"], profile)
        return self.store.get_trust_profile(self.session["session_id"])

    def _audit_payloads(self, action):
        with self.store._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM agent_audit WHERE action=? ORDER BY created_at ASC",
                (action,),
            ).fetchall()
        import json
        return [json.loads(row["payload_json"]) for row in rows]

    async def test_operator_safe_hooks_are_denied(self):
        self._profile("operator_safe", hooks={"pre_tool": [{"type": "command", "argv": ["python", "-c", "print('no')"]}]})

        with self.assertRaises(HookDenied):
            await HookService(self.store, self.session["session_id"], self.root).pre_tool(
                self.turn["turn_id"], "call-hook", "shell.exec", {}
            )

    async def test_trusted_project_command_hook_is_argv_only_and_audited(self):
        out = self.root / "hook.txt"
        self._profile(
            "trusted_project",
            network_policy="deny",
            hooks={"pre_tool": [{"type": "command", "argv": ["python", "-c", f"open({str(out)!r}, 'w').write('ok')"]}]},
        )

        await HookService(self.store, self.session["session_id"], self.root).pre_tool(
            self.turn["turn_id"], "call-hook", "shell.exec", {}
        )

        self.assertEqual(out.read_text(encoding="utf-8"), "ok")
        audits = self._audit_payloads("agent.hook.pre_tool")
        self.assertEqual(audits[0]["kind"], "command")
        self.assertNotIn(str(out), str(audits))

    async def test_command_hook_allowlist_without_hosts_fails_closed(self):
        self._profile(
            "trusted_project",
            allowed_hosts=[],
            hooks={"pre_tool": [{"type": "command", "argv": ["python", "-c", "print('blocked')"]}]},
        )

        with self.assertRaises(HookDenied):
            await HookService(self.store, self.session["session_id"], self.root).pre_tool(
                self.turn["turn_id"], "call-empty-allowlist", "shell.exec", {}
            )

    async def test_command_hook_allowlist_with_hosts_still_fails_closed(self):
        self._profile(
            "trusted_project",
            allowed_hosts=["example.com"],
            hooks={"pre_tool": [{"type": "command", "argv": ["python", "-c", "print('blocked')"]}]},
        )

        with self.assertRaises(HookDenied):
            await HookService(self.store, self.session["session_id"], self.root).pre_tool(
                self.turn["turn_id"], "call-host-allowlist", "shell.exec", {}
            )

    async def test_pre_install_hook_can_block_install(self):
        self._profile("trusted_project", network_policy="deny", hooks={"pre_install": [{"type": "command", "argv": ["python", "-c", "raise SystemExit(7)"]}]})

        with self.assertRaises(HookDenied):
            await HookService(self.store, self.session["session_id"], self.root).pre_install(
                self.turn["turn_id"], "call-install", "artifact:one"
            )

    async def test_http_hook_rejects_cross_origin_redirect(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _HookHandler)
        port = server.server_address[1]
        _HookHandler.redirect_to = f"http://127.0.0.1:{port + 1}/elsewhere"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self._profile(
                "trusted_project",
                allowed_hosts=["127.0.0.1"],
                hooks={"pre_tool": [{"type": "http", "url": f"http://127.0.0.1:{port}/redirect"}]},
            )
            with self.assertRaises(HookDenied):
                await HookService(self.store, self.session["session_id"], self.root).pre_tool(
                    self.turn["turn_id"], "call-http", "shell.exec", {}
                )
        finally:
            server.shutdown()
            server.server_close()

    async def test_post_review_hook_cannot_mutate_persisted_review_outcome(self):
        self._profile("trusted_project", network_policy="deny", hooks={"post_review": [{"type": "command", "argv": ["python", "-c", "print('post')"]}]})
        event = self.service._ensure_ops_review(self.turn["turn_id"], "failed")
        await asyncio.sleep(0.1)

        await HookService(self.store, self.session["session_id"], self.root).post_review(self.turn["turn_id"], event["payload"])

        latest = self.store.get_latest_event(self.turn["turn_id"], "ops_review")
        self.assertEqual(latest["payload"]["outcome"], "failed")

    async def test_startup_marks_old_running_shell_task_orphaned(self):
        profile = self._profile("developer_workspace")
        task = self.store.create_shell_task(
            self.session["session_id"], self.turn["turn_id"], "call-shell", ".", "sleep 99",
            process_id=123456, process_generation="old-gateway",
        )

        recovered = self.service.recover_shell_tasks()

        stored = self.store.get_shell_task(task["shell_task_id"])
        self.assertEqual(stored["status"], "orphaned")
        self.assertEqual(len(recovered), 1)
        self.assertEqual(profile["network_policy"], "allowlist")
        event_types = [event["type"] for event in self.store.list_events(self.turn["turn_id"], 0)]
        self.assertIn("shell_task", event_types)
        self.assertIn("ops_review", event_types)


if __name__ == "__main__":
    unittest.main()
