import tempfile
import unittest
from pathlib import Path

from core.agent.goals import classify_goal
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile


class AgentGeneralP0ContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.store.upsert_trust_profile(self.session["session_id"], default_trust_profile("developer_workspace", self.root))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )

    async def asyncTearDown(self):
        self.temp_dir.cleanup()

    async def test_general_agent_p0_contract(self):
        goal = classify_goal(self.turn["content"])
        self.assertEqual(goal["domain"], "onboarding")

        shell = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-shell",
            "shell_exec",
            {"cmd": "python -c \"print('p0-shell-ok')\"", "cwd": ".", "timeout_seconds": 5},
            "idem-shell",
        )
        write = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-write",
            "workspace_write_file",
            {"path": "agent-notes.txt", "content": "observe -> search -> review\n", "overwrite": False},
            "idem-write",
        )
        events = self.store.list_events(self.turn["turn_id"], 0)
        event_types = [event["type"] for event in events]

        self.assertEqual(shell["status"], "completed")
        self.assertEqual(shell["output"]["status"], "completed")
        self.assertEqual(write["output"]["path"], "agent-notes.txt")
        self.assertIn("shell_task", event_types)
        self.assertIn("workspace_diff", event_types)
        self.assertNotIn(str(self.root), str(events))


if __name__ == "__main__":
    unittest.main()
