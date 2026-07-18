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
        profile = default_trust_profile("developer_workspace", self.root)
        profile["network_policy"] = "deny"
        self.store.upsert_trust_profile(self.session["session_id"], profile)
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

        shell_args = {"cmd": "python -c \"print('p0-shell-ok')\"", "cwd": ".", "timeout_seconds": 5}
        with self.assertRaises(PermissionError):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-shell-request",
                "shell_exec",
                shell_args,
                "idem-shell-request",
            )
        events = self.store.list_events(self.turn["turn_id"], 0)
        shell_permission = next(event["payload"]["permission_id"] for event in events if event["type"] == "permission_request")
        self.service.decide_permission(shell_permission, "allow_session")

        shell = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-shell",
            "shell_exec",
            shell_args,
            "idem-shell",
        )

        write_args = {"path": "agent-notes.txt", "content": "observe -> search -> review\n", "overwrite": False}
        with self.assertRaises(PermissionError):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-write-request",
                "workspace_write_file",
                write_args,
                "idem-write-request",
            )
        events = self.store.list_events(self.turn["turn_id"], 0)
        write_permission = [
            event["payload"]["permission_id"]
            for event in events
            if event["type"] == "permission_request" and event["payload"]["tool_name"] == "workspace.write_file"
        ][0]
        self.service.decide_permission(write_permission, "allow_session")
        write = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-write",
            "workspace_write_file",
            write_args,
            "idem-write",
        )
        events = self.store.list_events(self.turn["turn_id"], 0)
        event_types = [event["type"] for event in events]

        self.assertEqual(shell["status"], "completed")
        self.assertEqual(shell["output"]["status"], "completed")
        self.assertEqual(write["output"]["path"], "agent-notes.txt")
        self.assertIn("permission_decided", event_types)
        self.assertIn("shell_task", event_types)
        self.assertIn("workspace_diff", event_types)
        self.assertNotIn(str(self.root), str(events))

    async def test_denied_permission_does_not_reopen_same_turn_request(self):
        shell_args = {"cmd": "python -c \"print('should-not-run')\"", "cwd": ".", "timeout_seconds": 5}
        with self.assertRaises(PermissionError):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-shell-request",
                "shell_exec",
                shell_args,
                "idem-shell-deny-request",
            )
        events = self.store.list_events(self.turn["turn_id"], 0)
        shell_permission = next(event["payload"]["permission_id"] for event in events if event["type"] == "permission_request")
        self.service.decide_permission(shell_permission, "deny")

        with self.assertRaisesRegex(PermissionError, "permission denied"):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-shell-retry",
                "shell_exec",
                shell_args,
                "idem-shell-deny-retry",
            )

        events_after_retry = self.store.list_events(self.turn["turn_id"], 0)
        permission_requests = [event for event in events_after_retry if event["type"] == "permission_request"]
        shell_tasks = [event for event in events_after_retry if event["type"] == "shell_task"]
        self.assertEqual(len(permission_requests), 1)
        self.assertEqual(shell_tasks, [])

    async def test_pending_permission_retry_reuses_existing_request(self):
        shell_args = {"cmd": "python -c \"print('pending-retry')\"", "cwd": ".", "timeout_seconds": 5}

        with self.assertRaisesRegex(PermissionError, "permission required"):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-shell-pending-1",
                "shell_exec",
                shell_args,
                "idem-shell-pending-1",
            )
        with self.assertRaisesRegex(PermissionError, "permission required"):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-shell-pending-2",
                "shell_exec",
                shell_args,
                "idem-shell-pending-2",
            )

        permission_requests = [
            event
            for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "permission_request"
        ]
        self.assertEqual(len(permission_requests), 1)

    async def test_allow_once_idempotent_replay_does_not_request_permission_again(self):
        shell_args = {"cmd": "python -c \"print('once-replay')\"", "cwd": ".", "timeout_seconds": 5}
        with self.assertRaises(PermissionError):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-shell-once",
                "shell_exec",
                shell_args,
                "idem-shell-once",
            )
        permission_id = next(
            event["payload"]["permission_id"]
            for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "permission_request"
        )
        self.service.decide_permission(permission_id, "allow_once")

        first = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-shell-once",
            "shell_exec",
            shell_args,
            "idem-shell-once",
        )
        replay = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-shell-once",
            "shell_exec",
            shell_args,
            "idem-shell-once",
        )
        permission_requests = [
            event
            for event in self.store.list_events(self.turn["turn_id"], 0)
            if event["type"] == "permission_request"
        ]

        self.assertEqual(first["status"], "completed")
        self.assertEqual(replay["status"], "completed")
        self.assertEqual(replay["output"], first["output"])
        self.assertEqual(len(permission_requests), 1)


if __name__ == "__main__":
    unittest.main()
