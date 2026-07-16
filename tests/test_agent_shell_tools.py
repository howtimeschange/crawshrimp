import tempfile
import unittest
from pathlib import Path

from core.agent.models import ModelRef
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile
from core.agent.shell import ShellService, ShellDeniedCommand


class AgentShellToolsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "shell", "auto", self.session["model_ref"])
        profile = default_trust_profile("developer_workspace", self.root)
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


if __name__ == "__main__":
    unittest.main()
