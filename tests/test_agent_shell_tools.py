import tempfile
import unittest
import os
from unittest import mock
from pathlib import Path

from core.agent.models import ModelRef
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile
from core.agent.shell import ShellService, ShellDeniedCommand, _BACKGROUND_TASKS


class AgentShellToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "shell", "auto", self.session["model_ref"])
        profile = default_trust_profile("developer_workspace", self.root)
        profile["network_policy"] = "deny"
        self.store.upsert_trust_profile(self.session["session_id"], profile)

    async def asyncTearDown(self):
        self.temp_dir.cleanup()

    def service(self):
        return ShellService(self.store, self.session["session_id"], self.root)

    async def test_shell_exec_records_output_without_absolute_paths(self):
        result = await self.service().exec(
            "python -c \"print('hello-shell')\"",
            cwd=".",
            timeout_seconds=5,
            output_limit=2000,
            tool_call_id="call-shell",
            turn_id=self.turn["turn_id"],
        )
        tasks = self.store.list_shell_tasks(self.session["session_id"])

        self.assertEqual(result["exit_code"], 0)
        self.assertIn("hello-shell", result["output"])
        self.assertNotIn(str(self.root), str(result))
        self.assertEqual(tasks[0]["status"], "completed")

    async def test_shell_exec_redacts_workspace_and_strips_secret_environment(self):
        os.environ["CRAWSHRIMP_TEST_API_TOKEN"] = "secret-token-value"
        try:
            result = await self.service().exec(
                "python -c \"import os, pathlib; print(os.environ.get('CRAWSHRIMP_TEST_API_TOKEN', 'missing')); print(pathlib.Path.cwd())\"",
                cwd=".",
                timeout_seconds=5,
                output_limit=2000,
                tool_call_id="call-shell-redact",
                turn_id=self.turn["turn_id"],
            )
        finally:
            os.environ.pop("CRAWSHRIMP_TEST_API_TOKEN", None)

        self.assertEqual(result["exit_code"], 0)
        self.assertIn("missing", result["output"])
        self.assertNotIn("secret-token-value", result["output"])
        self.assertNotIn(str(self.root), result["output"])
        self.assertIn("[workspace]", result["output"])

    async def test_shell_home_is_workspace_and_command_cannot_escape_workspace(self):
        result = await self.service().exec(
            "python -c \"import os; print(os.environ.get('HOME')); print(os.environ.get('TMPDIR')); print(os.environ.get('TMP')); print(os.environ.get('TEMP'))\"",
            cwd=".",
            timeout_seconds=5,
            output_limit=2000,
            tool_call_id="call-home",
            turn_id=self.turn["turn_id"],
        )
        self.assertIn("[workspace]", result["output"])
        self.assertNotIn(str(Path.home()), result["output"])
        self.assertNotIn(tempfile.gettempdir(), result["output"])

        with self.assertRaises(ShellDeniedCommand):
            await self.service().exec(
                "python -c \"open('../outside.txt', 'w').write('x')\"",
                cwd=".",
                turn_id=self.turn["turn_id"],
            )

        with self.assertRaises(ShellDeniedCommand):
            await self.service().exec(
                f"cat {Path.home() / 'not-real-agent-secret'}",
                cwd=".",
                turn_id=self.turn["turn_id"],
            )

    async def test_shell_env_rejects_sensitive_keys_and_accepts_safe_overrides(self):
        with self.assertRaises(ShellDeniedCommand):
            await self.service().exec(
                "python -c \"print('no')\"",
                env={"OPENAI_API_KEY": "sk-secret"},
                turn_id=self.turn["turn_id"],
            )

        result = await self.service().exec(
            "python -c \"import os; print(os.environ.get('SAFE_FLAG'))\"",
            env={"SAFE_FLAG": "ok"},
            turn_id=self.turn["turn_id"],
        )
        self.assertIn("ok", result["output"])

    async def test_operator_safe_denies_shell(self):
        other = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.store.upsert_trust_profile(other["session_id"], default_trust_profile("operator_safe", self.root))

        with self.assertRaises(ShellDeniedCommand):
            await ShellService(self.store, other["session_id"], self.root).exec("echo denied")

    async def test_shell_command_cannot_reference_denied_env_file(self):
        (self.root / ".env").write_text("SECRET=1", encoding="utf-8")

        with self.assertRaises(ShellDeniedCommand):
            await self.service().exec("cat .env", cwd=".")

    async def test_shell_timeout_records_failed_task(self):
        result = await self.service().exec(
            "python -c \"import time; time.sleep(2)\"",
            cwd=".",
            timeout_seconds=1,
            output_limit=2000,
            tool_call_id="call-timeout",
            turn_id=self.turn["turn_id"],
        )

        self.assertEqual(result["status"], "timeout")
        self.assertNotEqual(result["exit_code"], 0)
        self.assertEqual(self.store.list_shell_tasks(self.session["session_id"])[0]["status"], "timeout")

    async def test_network_deny_launcher_blocks_outbound_probe(self):
        profile = default_trust_profile("developer_workspace", self.root)
        profile["network_policy"] = "deny"
        self.store.upsert_trust_profile(self.session["session_id"], profile)

        result = await self.service().exec(
            "python -c \"import socket; socket.create_connection(('example.com', 80), 1)\"",
            timeout_seconds=5,
        )

        self.assertNotEqual(result["status"], "completed")

    async def test_network_deny_fails_closed_when_sandbox_unavailable(self):
        profile = default_trust_profile("developer_workspace", self.root)
        profile["network_policy"] = "deny"
        self.store.upsert_trust_profile(self.session["session_id"], profile)

        with mock.patch("core.agent.shell.SANDBOX_EXEC", ""):
            with self.assertRaises(ShellDeniedCommand):
                await self.service().exec("python -c \"print('blocked')\"")

    async def test_network_allowlist_fails_closed_for_arbitrary_shell(self):
        profile = default_trust_profile("developer_workspace", self.root)
        profile["network_policy"] = "allowlist"
        profile["allowed_hosts"] = ["example.com"]
        self.store.upsert_trust_profile(self.session["session_id"], profile)

        with self.assertRaises(ShellDeniedCommand):
            await self.service().exec("python -c \"print('no host launcher')\"")

    async def test_network_allowlist_without_hosts_fails_closed_for_arbitrary_shell(self):
        profile = default_trust_profile("developer_workspace", self.root)
        profile["network_policy"] = "allowlist"
        profile["allowed_hosts"] = []
        self.store.upsert_trust_profile(self.session["session_id"], profile)

        with self.assertRaises(ShellDeniedCommand):
            await self.service().exec("python -c \"print('empty allowlist blocked')\"")

    async def test_shell_task_persists_process_metadata(self):
        result = await self.service().exec(
            "python -u -c \"import time; print('meta', flush=True); time.sleep(0.2)\"",
            background=True,
            timeout_seconds=5,
        )

        task = self.store.get_shell_task(result["shell_task_id"])
        self.assertGreater(task["process_id"], 0)
        self.assertTrue(task["process_generation"])
        for _ in range(20):
            latest = await self.service().task_output(result["shell_task_id"])
            if latest["status"] == "completed":
                break
            import asyncio
            await asyncio.sleep(0.05)

    async def test_background_shell_lifecycle_returns_output_after_completion(self):
        result = await self.service().exec(
            "python -u -c \"import time; print('bg-start', flush=True); time.sleep(0.15); print('bg-done', flush=True)\"",
            cwd=".",
            timeout_seconds=5,
            output_limit=2000,
            background=True,
            tool_call_id="call-bg",
            turn_id=self.turn["turn_id"],
        )

        self.assertEqual(result["status"], "running")
        self.assertTrue(result["shell_task_id"])

        running = await self.service().task_output(result["shell_task_id"], output_limit=2000)
        self.assertEqual(running["shell_task_id"], result["shell_task_id"])
        self.assertIn(running["status"], {"running", "completed"})

        for _ in range(20):
            latest = await self.service().task_output(result["shell_task_id"], output_limit=2000)
            if latest["status"] == "completed":
                break
            import asyncio
            await asyncio.sleep(0.05)

        self.assertEqual(latest["status"], "completed")
        self.assertEqual(latest["exit_code"], 0)
        self.assertIn("bg-start", latest["output"])
        self.assertIn("bg-done", latest["output"])

    async def test_background_shell_kill_marks_task_killed(self):
        result = await self.service().exec(
            "python -u -c \"import time; print('kill-start', flush=True); time.sleep(5)\"",
            cwd=".",
            timeout_seconds=30,
            output_limit=2000,
            background=True,
            tool_call_id="call-bg-kill",
            turn_id=self.turn["turn_id"],
        )

        import asyncio
        for _ in range(20):
            before_kill = await self.service().task_output(result["shell_task_id"], output_limit=2000)
            if "kill-start" in before_kill["output"]:
                break
            await asyncio.sleep(0.05)

        killed = await self.service().kill(result["shell_task_id"])

        self.assertEqual(killed["status"], "killed")
        self.assertNotEqual(killed["exit_code"], 0)
        self.assertIn("kill-start", killed["output"])

    async def test_background_shell_timeout_covers_process_after_stdout_closes(self):
        result = await self.service().exec(
            "python -c \"import os, time; os.close(1); os.close(2); time.sleep(2)\"",
            cwd=".",
            timeout_seconds=1,
            output_limit=2000,
            background=True,
            tool_call_id="call-bg-closed-stdout",
            turn_id=self.turn["turn_id"],
        )

        latest = None
        import asyncio
        for _ in range(30):
            latest = await self.service().task_output(result["shell_task_id"], output_limit=2000)
            if latest["status"] == "timeout":
                break
            await asyncio.sleep(0.05)

        self.assertIsNotNone(latest)
        self.assertEqual(latest["status"], "timeout")
        self.assertEqual(latest["exit_code"], -1)

    async def test_background_shell_kill_without_local_process_handle_does_not_fake_killed(self):
        result = await self.service().exec(
            "python -u -c \"import time; print('orphan-start', flush=True); time.sleep(5)\"",
            cwd=".",
            timeout_seconds=30,
            output_limit=2000,
            background=True,
            tool_call_id="call-bg-orphan",
            turn_id=self.turn["turn_id"],
        )
        entry = _BACKGROUND_TASKS.pop(result["shell_task_id"])
        try:
            orphaned = await self.service().kill(result["shell_task_id"])
        finally:
            proc = entry["process"]
            if proc.returncode is None:
                proc.kill()
            import asyncio
            try:
                await asyncio.wait_for(proc.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass
            runner = entry.get("task")
            if runner is not None:
                try:
                    await asyncio.wait_for(runner, timeout=2)
                except asyncio.TimeoutError:
                    runner.cancel()

        self.assertEqual(orphaned["status"], "failed")
        self.assertEqual(orphaned["exit_code"], -1)
        self.assertIn("kill was not confirmed", orphaned["output"])


if __name__ == "__main__":
    unittest.main()
