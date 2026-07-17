import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent.models import ModelRef
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile
from core.agent.workspace import WorkspaceDeniedPath, WorkspaceService


class AgentWorkspaceRollbackTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.data_root = self.root / ".runtime"
        self.data_root.mkdir()
        self.store = AgentStore(self.data_root / "agent-runtime.db")
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "workspace", "auto", self.session["model_ref"])
        self.store.upsert_trust_profile(
            self.session["session_id"],
            default_trust_profile("developer_workspace", self.root),
        )
        (self.root / "a.txt").write_text("A\n", encoding="utf-8")
        (self.root / "b.txt").write_text("B\n", encoding="utf-8")

    def tearDown(self):
        self.temp_dir.cleanup()

    def service(self, session_id=None, root=None, data_root=None):
        return WorkspaceService(
            self.store,
            session_id or self.session["session_id"],
            root or self.root,
            data_root=data_root or self.data_root,
        )

    def read_all(self):
        return {
            "a": (self.root / "a.txt").read_bytes(),
            "b": (self.root / "b.txt").read_bytes(),
            "dirs": sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_dir()),
        }

    def test_multi_file_patch_is_atomic_when_later_edit_is_invalid(self):
        before = self.read_all()

        with self.assertRaises(ValueError):
            self.service().apply_patch([
                {"path": "a.txt", "old": "A", "new": "A2"},
                {"path": "b.txt", "old": "missing", "new": "B2"},
            ])

        self.assertEqual(self.read_all(), before)
        self.assertEqual(self.store.list_workspace_checkpoints(self.session["session_id"]), [])
        self.assertFalse((self.data_root / "agent-workspace-checkpoints").exists())

    def test_repeated_edits_to_one_file_snapshot_one_preimage_and_roll_back_once(self):
        result = self.service().apply_patch([
            {"path": "a.txt", "old": "A", "new": "A2"},
            {"path": "a.txt", "old": "A2", "new": "A3"},
        ])

        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "A3\n")
        self.assertEqual(len(result["files"]), 1)
        restored = self.service().rollback(result["checkpoint_id"], tool_call_id="rollback-1")

        self.assertEqual(restored["rollback_status"], "restored")
        self.assertEqual((self.root / "a.txt").read_bytes(), b"A\n")
        manifest = self.data_root / "agent-workspace-checkpoints" / self.session["session_id"] / result["checkpoint_id"] / "manifest.json"
        self.assertTrue(manifest.exists())
        self.assertNotIn(str(self.data_root), str(result))

    def test_preflight_rejects_invalid_utf8_symlink_special_denied_private_and_escape_paths(self):
        (self.root / "bad.bin").write_bytes(b"\xff\xfe")
        (self.root / ".env").write_text("SECRET=1\n", encoding="utf-8")
        os.symlink(self.root / "a.txt", self.root / "link.txt")
        (self.root / "adir").mkdir()
        private = self.data_root / "agent-workspace-checkpoints" / self.session["session_id"] / "manual"
        private.mkdir(parents=True)
        (private / "manifest.json").write_text("{}", encoding="utf-8")

        cases = [
            ("bad.bin", ValueError),
            ("link.txt", WorkspaceDeniedPath),
            ("adir", WorkspaceDeniedPath),
            (".env", WorkspaceDeniedPath),
            (f".runtime/agent-workspace-checkpoints/{self.session['session_id']}/manual/manifest.json", WorkspaceDeniedPath),
            ("../escape.txt", WorkspaceDeniedPath),
        ]
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "fifo")
            cases.append(("fifo", WorkspaceDeniedPath))

        for rel, error_type in cases:
            with self.subTest(rel=rel):
                with self.assertRaises(error_type):
                    self.service(data_root=self.root).apply_patch([
                        {"path": rel, "old": "x", "new": "y"},
                    ])

        self.assertEqual((self.root / "a.txt").read_bytes(), b"A\n")

    def test_write_file_snapshots_before_replace_and_rollback_restores_bytes_mode_and_created_dirs(self):
        mode_before = stat.S_IMODE((self.root / "a.txt").stat().st_mode)
        replace_calls = []
        real_replace = os.replace

        def observing_replace(src, dst):
            replace_calls.append(Path(dst).name)
            if Path(dst).name == "a.txt":
                snapshots = list((self.data_root / "agent-workspace-checkpoints" / self.session["session_id"]).glob("wcp-*"))
                self.assertTrue(snapshots, "snapshot must exist before final replace")
            return real_replace(src, dst)

        with patch("core.agent.workspace.os.replace", side_effect=observing_replace):
            updated = self.service().write_file("a.txt", "A2\n", overwrite=True)
        created = self.service().write_file("new/nested/c.txt", "C\n", overwrite=False)

        self.assertIn("a.txt", replace_calls)
        self.assertTrue(updated["rollback_available"])
        self.assertTrue(created["rollback_available"])
        self.service().rollback(updated["checkpoint_id"])
        self.service().rollback(created["checkpoint_id"])

        self.assertEqual((self.root / "a.txt").read_bytes(), b"A\n")
        self.assertEqual(stat.S_IMODE((self.root / "a.txt").stat().st_mode), mode_before)
        self.assertFalse((self.root / "new").exists())

    def test_replace_and_db_failures_compensate_visible_workspace(self):
        before = self.read_all()
        real_replace = os.replace
        calls = []

        def fail_second_replace(src, dst):
            calls.append(Path(dst).name)
            if len([name for name in calls if name in {"a.txt", "b.txt"}]) == 2:
                raise OSError("replace failed")
            return real_replace(src, dst)

        with patch("core.agent.workspace.os.replace", side_effect=fail_second_replace):
            with self.assertRaises(OSError):
                self.service().apply_patch([
                    {"path": "a.txt", "old": "A", "new": "A2"},
                    {"path": "b.txt", "old": "B", "new": "B2"},
                ])
        self.assertEqual(self.read_all(), before)

        with patch.object(self.store, "create_workspace_checkpoint", side_effect=RuntimeError("db down")):
            with self.assertRaises(RuntimeError):
                self.service().apply_patch([
                    {"path": "a.txt", "old": "A", "new": "A2"},
                    {"path": "b.txt", "old": "B", "new": "B2"},
                ])
        self.assertEqual(self.read_all(), before)

    def test_preflight_race_refuses_to_overwrite_concurrent_change(self):
        real_write_temp = WorkspaceService._write_temp

        def mutate_before_commit(service, target, data, mode):
            if target.name == "a.txt":
                (self.root / "a.txt").write_text("CONCURRENT\n", encoding="utf-8")
            return real_write_temp(service, target, data, mode)

        with patch.object(WorkspaceService, "_write_temp", new=mutate_before_commit):
            with self.assertRaises(RuntimeError):
                self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])

        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "CONCURRENT\n")

    def test_rollback_refuses_diverged_files_and_persists_idempotent_result(self):
        result = self.service().apply_patch([
            {"path": "a.txt", "old": "A", "new": "A2"},
            {"path": "b.txt", "old": "B", "new": "B2"},
        ])
        (self.root / "b.txt").write_text("USER\n", encoding="utf-8")

        first = self.service().rollback(result["checkpoint_id"], tool_call_id="rb-1")
        self.assertEqual(first["rollback_status"], "partial_refused")
        self.assertEqual(first["restored_count"], 1)
        self.assertEqual(first["refused_count"], 1)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "A\n")
        self.assertEqual((self.root / "b.txt").read_text(encoding="utf-8"), "USER\n")

        (self.root / "a.txt").write_text("AFTER\n", encoding="utf-8")
        with patch.object(Path, "write_bytes", side_effect=AssertionError("no replay write")):
            second = self.service().rollback(result["checkpoint_id"], tool_call_id="rb-2")
        self.assertEqual(second["rollback_status"], first["rollback_status"])
        self.assertTrue(second["idempotent_replay"])
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "AFTER\n")

    def test_all_diverged_is_partial_refused_without_writes(self):
        result = self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])
        (self.root / "a.txt").write_text("USER\n", encoding="utf-8")

        rolled = self.service().rollback(result["checkpoint_id"])

        self.assertEqual(rolled["rollback_status"], "partial_refused")
        self.assertEqual(rolled["restored_count"], 0)
        self.assertEqual(rolled["refused_count"], 1)
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "USER\n")

    def test_session_root_manifest_blob_and_legacy_gates_block_rollback(self):
        result = self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])
        other = self.store.create_session("auto", self.session["model_ref"])
        self.store.upsert_trust_profile(other["session_id"], default_trust_profile("developer_workspace", self.root))

        with self.assertRaises(WorkspaceDeniedPath):
            self.service(session_id=other["session_id"]).rollback(result["checkpoint_id"])
        with self.assertRaises(WorkspaceDeniedPath):
            self.service(root=self.root / "other").rollback(result["checkpoint_id"])

        manifest = self.data_root / "agent-workspace-checkpoints" / self.session["session_id"] / result["checkpoint_id"] / "manifest.json"
        original = manifest.read_text(encoding="utf-8")
        manifest.write_text(original.replace(self.session["session_id"], "wrong-session", 1), encoding="utf-8")
        blocked = self.service().rollback(result["checkpoint_id"])
        self.assertEqual(blocked["rollback_status"], "blocked")
        self.assertEqual(blocked["restored_count"], 0)

        legacy = self.store.create_workspace_checkpoint(
            self.session["session_id"],
            str(self.root.resolve()),
            [{"path": "b.txt", "operation": "patched", "old_hash": "", "new_hash": "", "lines_added": 0, "lines_removed": 0}],
            {"files_changed": 1},
            "legacy",
        )
        self.assertEqual(legacy["rollback_status"], "unavailable")
        self.assertEqual(self.service().rollback(legacy["checkpoint_id"])["rollback_status"], "unavailable")

    def test_read_list_and_grep_exclude_private_checkpoint_tree_when_data_root_is_workspace(self):
        service = self.service(data_root=self.root)
        result = service.write_file("a.txt", "A2\n", overwrite=True)

        self.assertIn("checkpoint_id", result)
        with self.assertRaises(WorkspaceDeniedPath):
            service.read_file(f"agent-workspace-checkpoints/{self.session['session_id']}/{result['checkpoint_id']}/manifest.json")
        listing = service.list_dir(".")
        grep = service.grep("A", ".")
        self.assertNotIn("agent-workspace-checkpoints", str(listing))
        self.assertNotIn("agent-workspace-checkpoints", str(grep))

    def test_preseeded_private_root_symlink_blocks_snapshot_before_workspace_mutation(self):
        outside = self.root / "outside-private"
        outside.mkdir()
        private_root = self.data_root / "agent-workspace-checkpoints"
        os.symlink(outside, private_root)
        before = self.read_all()

        with self.assertRaises(WorkspaceDeniedPath):
            self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])

        self.assertEqual(self.read_all(), before)
        self.assertEqual(list(outside.rglob("*")), [])
        self.assertEqual(self.store.list_workspace_checkpoints(self.session["session_id"]), [])

    def test_preseeded_private_session_symlink_blocks_snapshot_before_blob_write(self):
        outside = self.root / "outside-session"
        outside.mkdir()
        private_root = self.data_root / "agent-workspace-checkpoints"
        private_root.mkdir()
        os.symlink(outside, private_root / self.session["session_id"])
        before = self.read_all()

        with self.assertRaises(WorkspaceDeniedPath):
            self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])

        self.assertEqual(self.read_all(), before)
        self.assertEqual(list(outside.rglob("*")), [])
        self.assertEqual(self.store.list_workspace_checkpoints(self.session["session_id"]), [])

    def test_rollback_blocks_when_private_root_or_session_component_is_symlink(self):
        result = self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])
        checkpoint_root = self.data_root / "agent-workspace-checkpoints"
        outside = self.root / "outside-checkpoints"
        checkpoint_root.rename(outside)
        os.symlink(outside, checkpoint_root)

        blocked = self.service().rollback(result["checkpoint_id"], tool_call_id="rb-private-root")

        self.assertEqual(blocked["rollback_status"], "blocked")
        self.assertEqual((self.root / "a.txt").read_text(encoding="utf-8"), "A2\n")

        self.store.create_workspace_checkpoint(
            self.session["session_id"],
            str(self.root.resolve()),
            [{"path": "b.txt", "operation": "patched", "old_hash": "", "new_hash": "", "lines_added": 0, "lines_removed": 0}],
            {"files_changed": 1},
            "separator",
        )
        checkpoint_root.unlink()
        outside.rename(checkpoint_root)
        result_2 = self.service().apply_patch([{"path": "b.txt", "old": "B", "new": "B2"}])
        session_dir = checkpoint_root / self.session["session_id"]
        outside_session = self.root / "outside-session-checkpoints"
        session_dir.rename(outside_session)
        os.symlink(outside_session, session_dir)

        blocked_2 = self.service().rollback(result_2["checkpoint_id"], tool_call_id="rb-private-session")

        self.assertEqual(blocked_2["rollback_status"], "blocked")
        self.assertEqual((self.root / "b.txt").read_text(encoding="utf-8"), "B2\n")

    def test_concurrent_rollback_claim_reports_in_progress_then_replays_terminal_result(self):
        result = self.service().apply_patch([{"path": "a.txt", "old": "A", "new": "A2"}])
        first = self.store.claim_workspace_rollback(result["checkpoint_id"], self.session["session_id"], "rb-1")

        self.assertTrue(first["should_execute"])
        second = self.store.claim_workspace_rollback(result["checkpoint_id"], self.session["session_id"], "rb-2")

        self.assertFalse(second["should_execute"])
        self.assertEqual(second["result"]["checkpoint_id"], result["checkpoint_id"])
        self.assertEqual(second["result"]["rollback_status"], "rolling_back")
        self.assertNotEqual(second["result"], {})

        terminal = {
            "checkpoint_id": result["checkpoint_id"],
            "summary": "Rollback restored all unchanged files.",
            "files": [],
            "diff_stat": {"files_changed": 0, "lines_added": 0, "lines_removed": 0},
            "rollback_available": False,
            "rollback_status": "restored",
            "restored_count": 1,
            "refused_count": 0,
        }
        self.store.finish_workspace_rollback(
            result["checkpoint_id"],
            self.session["session_id"],
            "rb-1",
            "restored",
            terminal,
        )
        replay = self.store.claim_workspace_rollback(result["checkpoint_id"], self.session["session_id"], "rb-3")

        self.assertFalse(replay["should_execute"])
        self.assertEqual(replay["result"], terminal)


if __name__ == "__main__":
    unittest.main()
