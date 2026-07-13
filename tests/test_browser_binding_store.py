import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.service import (
    BrowserRuntimeService,
    BindingNotOwned,
    RunAlreadyBound,
    TargetAlreadyBound,
)
from core.browser_workspace.store import BrowserBindingStore, BrowserChildTargetConflict


class BrowserBindingStoreTests(unittest.TestCase):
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
        self.service.ensure_runtime(self.identity())

    def tearDown(self):
        self.runtime_patcher.stop()
        self.tmp.cleanup()

    def identity(self, runtime_id="managed-chrome-9222", runtime_generation="g1", pid=4321, profile_path=None, cdp_base_url="http://127.0.0.1:9222"):
        return ManagedRuntimeIdentity(
            runtime_id=runtime_id,
            profile_id="default",
            runtime_generation=runtime_generation,
            pid=pid,
            profile_path=str(profile_path or self.profile),
            port=9222,
            cdp_base_url=cdp_base_url,
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
            managed=True,
        )

    def request(self, run_uid="run-1", target_id="target-1", runtime_id="managed-chrome-9222", runtime_generation="g1", main=True, owner="owner-1"):
        return BrowserBindingRequest(
            runtime_id=runtime_id,
            runtime_generation=runtime_generation,
            target_id=target_id,
            run_uid=run_uid,
            instance_uid="instance-1",
            adapter_id="adapter-1",
            task_id="task-1",
            site_scope="https://example.test",
            url="https://example.test/page",
            title="Example",
            main=main,
            owner=owner,
        )

    def test_same_target_cannot_bind_two_runs(self):
        self.service.allocate_binding(self.request(run_uid="r1", target_id="t1"))

        with self.assertRaises(TargetAlreadyBound):
            self.service.allocate_binding(self.request(run_uid="r2", target_id="t1"))

    def test_active_primary_target_is_unique_across_runtime_and_generation(self):
        self.service.ensure_runtime(self.identity(runtime_id="managed-chrome-other", runtime_generation="g2"))
        self.service.allocate_binding(self.request(run_uid="r1", target_id="shared-target"))

        with self.assertRaises(TargetAlreadyBound):
            self.service.allocate_binding(self.request(
                run_uid="r2",
                target_id="shared-target",
                runtime_id="managed-chrome-other",
                runtime_generation="g2",
            ))

    def test_released_primary_target_can_be_reused_by_new_runtime_generation(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="shared-target", owner="r1"))
        self.service.release_binding(first.binding_id, "r1")
        self.service.ensure_runtime(self.identity(runtime_id="managed-chrome-other", runtime_generation="g2"))

        second = self.service.allocate_binding(self.request(
            run_uid="r2",
            target_id="shared-target",
            runtime_id="managed-chrome-other",
            runtime_generation="g2",
        ))

        self.assertEqual(second.target_id, "shared-target")

    def test_invalidated_primary_target_can_be_reused_by_new_generation(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="shared-target"))

        self.service.ensure_runtime(self.identity(runtime_generation="g2"))
        second = self.service.allocate_binding(self.request(
            run_uid="r2",
            target_id="shared-target",
            runtime_generation="g2",
        ))

        self.assertEqual(self.service.get(first.binding_id).state, "invalid")
        self.assertEqual(second.target_id, "shared-target")

    def test_run_uid_can_have_only_one_active_main_binding(self):
        self.service.allocate_binding(self.request(run_uid="r1", target_id="t1", main=True))

        with self.assertRaises(RunAlreadyBound):
            self.service.allocate_binding(self.request(run_uid="r1", target_id="t2", main=True))

    def test_db_run_uid_unique_race_maps_to_run_already_bound(self):
        request = self.request(run_uid="r1", target_id="t1", main=True)
        with patch.object(self.store, "active_main_for_run", return_value=None):
            self.service.allocate_binding(request)
            with self.assertRaises(RunAlreadyBound):
                self.service.allocate_binding(self.request(run_uid="r1", target_id="t2", main=True))

    def test_db_target_unique_conflict_maps_to_target_already_bound(self):
        request = self.request(run_uid="r1", target_id="t1", main=True)
        with patch.object(self.store, "active_main_for_run", return_value=None):
            self.service.allocate_binding(request)
            with self.assertRaises(TargetAlreadyBound):
                self.service.allocate_binding(self.request(run_uid="r2", target_id="t1", main=True))

    def test_release_requires_owner_and_transitions_once(self):
        binding = self.service.allocate_binding(self.request(owner="owner-a"))

        with self.assertRaises(BindingNotOwned):
            self.service.release_binding(binding.binding_id, owner="owner-b")

        released = self.service.release_binding(binding.binding_id, owner="owner-a")
        self.assertEqual(released.state, "released")
        self.assertEqual(released.lease_epoch, binding.lease_epoch + 1)

    def test_live_child_target_cannot_be_registered_to_two_bindings(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="main-1"))
        second = self.service.allocate_binding(self.request(run_uid="r2", target_id="main-2"))

        self.store.register_child_target(first.binding_id, "popup-1", "popup")

        with self.assertRaises(BrowserChildTargetConflict):
            self.store.register_child_target(second.binding_id, "popup-1", "popup")

    def test_child_target_cannot_reuse_active_primary_target(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="main-1"))
        second = self.service.allocate_binding(self.request(run_uid="r2", target_id="main-2"))

        with self.assertRaises(BrowserChildTargetConflict):
            self.store.register_child_target(second.binding_id, first.target_id, "popup")

    def test_primary_target_cannot_reuse_active_child_target(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="main-1"))
        self.store.register_child_target(first.binding_id, "popup-1", "popup")

        with self.assertRaises(TargetAlreadyBound):
            self.service.allocate_binding(self.request(run_uid="r2", target_id="popup-1"))

    def test_closed_child_target_can_be_registered_to_new_owner(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="main-1"))
        second = self.service.allocate_binding(self.request(run_uid="r2", target_id="main-2"))

        self.store.register_child_target(first.binding_id, "popup-1", "popup")
        self.store.mark_closed(first.binding_id, "popup-1")
        row = self.store.register_child_target(second.binding_id, "popup-1", "popup")

        self.assertEqual(row["binding_id"], second.binding_id)
        self.assertEqual(row["state"], "open")

    def test_child_target_claim_is_scoped_and_single_winner(self):
        first = self.service.allocate_binding(self.request(run_uid="r1", target_id="main-1"))
        second = self.service.allocate_binding(self.request(run_uid="r2", target_id="main-2"))
        self.store.register_child_target(first.binding_id, "popup-1", "popup")

        self.assertTrue(self.store.claim_for_close(first.binding_id, "popup-1"))
        self.assertFalse(self.store.claim_for_close(first.binding_id, "popup-1"))
        self.assertFalse(self.store.claim_for_close(second.binding_id, "popup-1"))


if __name__ == "__main__":
    unittest.main()
