import tempfile
import unittest
from pathlib import Path

from core.agent.store import AgentStore
from core.agent.models import ModelRef
from core.agent.trust import default_trust_profile
from core.agent.workspace import WorkspaceService, WorkspaceDeniedPath


class AgentWorkspaceToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db = self.root / "agent-runtime.db"
        self.store = AgentStore(self.db)
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "workspace", "auto", self.session["model_ref"])
        self.profile = default_trust_profile("developer_workspace", self.root)
        self.store.upsert_trust_profile(self.session["session_id"], self.profile)
        (self.root / "adapters" / "demo").mkdir(parents=True)
        (self.root / "adapters" / "demo" / "task.py").write_text("def run():\n    return 1\n", encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def service(self):
        return WorkspaceService(self.store, self.session["session_id"], self.root, data_root=self.root / ".runtime")

    def test_read_list_and_grep_stay_inside_workspace(self):
        service = self.service()

        listing = service.list_dir("adapters")
        read = service.read_file("adapters/demo/task.py")
        grep = service.grep("return", "adapters")

        self.assertEqual(listing["entries"][0]["name"], "demo")
        self.assertIn("def run", read["text"])
        self.assertEqual(grep["matches"][0]["path"], "adapters/demo/task.py")

    def test_denied_paths_are_blocked(self):
        (self.root / ".env").write_text("SECRET=1", encoding="utf-8")

        with self.assertRaises(WorkspaceDeniedPath):
            self.service().read_file(".env")

    def test_write_file_creates_checkpoint_and_change(self):
        result = self.service().write_file("adapters/demo/new_task.py", "print('ok')\n", overwrite=False)
        checkpoints = self.store.list_workspace_checkpoints(self.session["session_id"])

        self.assertTrue((self.root / "adapters" / "demo" / "new_task.py").exists())
        self.assertEqual(result["operation"], "created")
        self.assertEqual(result["path"], "adapters/demo/new_task.py")
        self.assertTrue(result["checkpoint_id"].startswith("wcp-"))
        self.assertTrue(result["rollback_available"])
        self.assertEqual(result["rollback_status"], "available")
        self.assertEqual(result["files"][0]["path"], "adapters/demo/new_task.py")
        self.assertEqual(len(checkpoints), 1)
        self.assertEqual(checkpoints[0]["diff_stat"]["files_changed"], 1)

    def test_operator_safe_denies_write_even_when_service_is_constructed_directly(self):
        session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.store.upsert_trust_profile(session["session_id"], default_trust_profile("operator_safe", self.root))

        with self.assertRaises(WorkspaceDeniedPath):
            WorkspaceService(self.store, session["session_id"], self.root).write_file(
                "adapters/demo/operator.txt",
                "nope\n",
                overwrite=False,
            )

    def test_write_must_stay_under_writable_roots(self):
        profile = default_trust_profile("developer_workspace", self.root)
        profile["writable_roots"] = [str((self.root / "adapters" / "demo").resolve())]
        self.store.upsert_trust_profile(self.session["session_id"], profile)
        service = self.service()

        service.write_file("adapters/demo/allowed.txt", "ok\n", overwrite=False)
        with self.assertRaises(WorkspaceDeniedPath):
            service.write_file("outside.txt", "blocked\n", overwrite=False)

    def test_write_file_refuses_overwrite_without_flag(self):
        with self.assertRaises(FileExistsError):
            self.service().write_file("adapters/demo/task.py", "x\n", overwrite=False)

    def test_apply_patch_requires_old_string_match(self):
        result = self.service().apply_patch([
            {"path": "adapters/demo/task.py", "old": "return 1", "new": "return 2"},
        ])
        text = (self.root / "adapters" / "demo" / "task.py").read_text(encoding="utf-8")

        self.assertIn("return 2", text)
        self.assertEqual(result["edits_applied"], 1)
        self.assertTrue(result["rollback_available"])

        with self.assertRaises(ValueError):
            self.service().apply_patch([
                {"path": "adapters/demo/task.py", "old": "return 9", "new": "return 3"},
            ])

    def test_rollback_tool_dispatch_uses_data_root(self):
        from core.agent.workspace_tools import WorkspaceTools

        data_root = self.root / ".gateway-runtime"
        tools = WorkspaceTools(self.store, self.root, data_root=data_root)
        changed = tools.dispatch(
            "workspace.write_file",
            self.session["session_id"],
            self.turn["turn_id"],
            "call-write",
            {"path": "adapters/demo/rollback.txt", "content": "new\n", "overwrite": False},
        )
        rolled = tools.dispatch(
            "workspace.rollback",
            self.session["session_id"],
            self.turn["turn_id"],
            "call-rollback",
            {"checkpoint_id": changed["checkpoint_id"]},
        )

        self.assertEqual(rolled["rollback_status"], "restored")
        self.assertFalse((self.root / "adapters" / "demo" / "rollback.txt").exists())
        self.assertTrue((data_root / "agent-workspace-checkpoints").exists())

    def test_diff_redacts_absolute_paths(self):
        self.service().apply_patch([
            {"path": "adapters/demo/task.py", "old": "return 1", "new": "return 2"},
        ])
        diff = self.service().diff()

        self.assertIn("adapters/demo/task.py", diff["summary"])
        self.assertNotIn(str(self.root), str(diff))


if __name__ == "__main__":
    unittest.main()
