import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import data_sink
from core.agent.service import AgentService
from core.browser_workspace.models import BrowserBindingRequest, ManagedRuntimeIdentity
from core.browser_workspace.service import (
    ApprovalEvidenceCaptureError,
    BrowserRuntimeService,
    BindingStaleGeneration,
)
from core.browser_workspace.store import BrowserBindingStore


class FakeCdp:
    def __init__(self, screenshot=b"png-bytes", url="https://seller.example.test/item"):
        self.screenshot = screenshot
        self.url = url
        self.captured_targets = []

    async def capture_screenshot(self, target_id):
        self.captured_targets.append(target_id)
        if isinstance(self.screenshot, Exception):
            raise self.screenshot
        return self.screenshot

    async def target_url(self, target_id):
        if isinstance(self.url, Exception):
            raise self.url
        return self.url


class SlowSyncScreenshotCdp:
    def __init__(self, delay_seconds=0.15):
        self.delay_seconds = delay_seconds

    def capture_screenshot(self, _target_id):
        time.sleep(self.delay_seconds)
        return b"png-bytes"

    def target_url(self, _target_id):
        return "https://seller.example.test/item"


class DelayedEmbeddedSurfaceCdp:
    """Models Electron before the renderer has attached its WebContentsView."""

    def __init__(self, empty_captures=2):
        self.empty_captures = empty_captures
        self.capture_calls = 0

    async def capture_screenshot(self, _target_id):
        self.capture_calls += 1
        if self.capture_calls <= self.empty_captures:
            raise RuntimeError("embedded browser screenshot payload is empty")
        return b"mounted-png-bytes"

    async def target_url(self, _target_id):
        return "https://seller.example.test/item"


class DelayedUnknownVizSurfaceCdp:
    """Models Electron capturePage while the native surface is not drawable yet."""

    def __init__(self, failing_captures=2):
        self.failing_captures = failing_captures
        self.capture_calls = 0

    async def capture_screenshot(self, _target_id):
        self.capture_calls += 1
        if self.capture_calls <= self.failing_captures:
            raise RuntimeError("UnknownVizError")
        return b"drawable-png-bytes"

    async def target_url(self, _target_id):
        return "https://seller.example.test/item"


class AgentApprovalScreenshotTests(unittest.TestCase):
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
        self.cdp = FakeCdp()
        self.service = BrowserRuntimeService(self.store, process_verifier=lambda _identity: None, cdp_client=self.cdp)
        self.service.ensure_runtime(self.identity("g1"))
        self.binding = self.service.allocate_binding(BrowserBindingRequest(
            runtime_id="managed-chrome-9222",
            runtime_generation="g1",
            target_id="target-a",
            run_uid="run-a",
            instance_uid="instance-a",
            adapter_id="tmall",
            task_id="write-task",
            site_scope="https://seller.example.test",
            url="https://seller.example.test/page",
            title="Seller",
            main=True,
            owner="run-a",
        ))

    def tearDown(self):
        self.runtime_patcher.stop()
        self.tmp.cleanup()

    def identity(self, runtime_generation):
        return ManagedRuntimeIdentity(
            runtime_id="managed-chrome-9222",
            profile_id="default",
            runtime_generation=runtime_generation,
            pid=4321,
            profile_path=str(self.profile),
            port=9222,
            cdp_base_url="http://127.0.0.1:9222",
            browser_ws_url="ws://127.0.0.1:9222/devtools/browser/browser-1",
            managed=True,
        )

    def test_capture_approval_evidence_uses_exact_target_and_safe_artifact_reference(self):
        evidence = asyncio.run(self.service.capture_approval_evidence(self.binding.binding_id))

        self.assertEqual(self.cdp.captured_targets, ["target-a"])
        self.assertEqual(evidence["url"], "https://seller.example.test/item")
        self.assertEqual(evidence["runtime_generation"], "g1")
        self.assertEqual(evidence["target_generation"], 1)
        self.assertRegex(evidence["artifact_hash"], r"^sha256:[a-f0-9]{64}$")
        self.assertTrue(evidence["artifact_path"].startswith("agent-approval-evidence/"))
        self.assertNotIn(str(self.root), evidence["artifact_path"])
        self.assertTrue(evidence["artifact_url"].startswith("/agent/approval-evidence/"))
        self.assertTrue((self.root / evidence["artifact_path"]).exists())

    def test_public_approval_payload_excludes_runtime_and_target_identifiers(self):
        payload = AgentService.__new__(AgentService)._public_approval_payload(
            "approval-a",
            "session-a",
            {
                "adapter_id": "tmall",
                "task_id": "write-task",
                "adapter_label": "天猫",
                "task_label": "写入商品",
                "browser_binding_id": self.binding.binding_id,
                "runtime_generation": "g1",
                "target_generation": 1,
                "target_id": "target-a",
            },
            {
                "evidence_hash": "sha256:abc123",
                "safe_evidence_url": "/agent/approval-evidence/sha256-abc123.png",
                "url": "https://seller.example.test/item",
                "captured_at": "2026-07-13T12:00:00Z",
            },
        )
        serialized = repr(payload)

        self.assertEqual(payload["browser_binding_id"], self.binding.binding_id)
        self.assertEqual(payload["evidence_hash"], "sha256:abc123")
        self.assertEqual(payload["evidence_url"], "/agent/approval-evidence/sha256-abc123.png")
        self.assertEqual(payload["task_label"], "写入商品")
        self.assertEqual(payload["risk"], {"effect_level": "remote_mutate", "egress_level": "business_detail"})
        self.assertNotIn("runtime_generation", payload)
        self.assertNotIn("target_generation", payload)
        self.assertNotIn("target_id", payload)
        self.assertNotIn("g1", serialized)
        self.assertNotIn("target-a", serialized)

    def test_capture_fails_closed_when_runtime_or_target_is_stale(self):
        self.service.invalidate_generation("managed-chrome-9222", "g1")

        with self.assertRaises(BindingStaleGeneration):
            asyncio.run(self.service.capture_approval_evidence(self.binding.binding_id))

    def test_capture_fails_closed_without_persisting_when_screenshot_or_url_fails(self):
        for failing_cdp in [FakeCdp(screenshot=RuntimeError("shot failed")), FakeCdp(url=RuntimeError("url failed"))]:
            service = BrowserRuntimeService(self.store, process_verifier=lambda _identity: None, cdp_client=failing_cdp)
            before = list((self.root / "agent-approval-evidence").glob("**/*")) if (self.root / "agent-approval-evidence").exists() else []

            with self.assertRaises(ApprovalEvidenceCaptureError):
                asyncio.run(service.capture_approval_evidence(self.binding.binding_id))

            after = list((self.root / "agent-approval-evidence").glob("**/*")) if (self.root / "agent-approval-evidence").exists() else []
            self.assertEqual(before, after)

    def test_capture_times_out_sync_screenshot_without_blocking_event_loop(self):
        service = BrowserRuntimeService(
            self.store,
            process_verifier=lambda _identity: None,
            cdp_client=SlowSyncScreenshotCdp(),
        )
        service.approval_evidence_timeout_seconds = 0.02

        async def capture_with_probe():
            probe_ran = asyncio.Event()

            async def probe():
                await asyncio.sleep(0.005)
                probe_ran.set()

            probe_task = asyncio.create_task(probe())
            started = time.monotonic()
            with self.assertRaisesRegex(ApprovalEvidenceCaptureError, "timed out"):
                await service.capture_approval_evidence(self.binding.binding_id)
            elapsed = time.monotonic() - started
            await probe_task
            return elapsed, probe_ran.is_set()

        elapsed, probe_ran = asyncio.run(capture_with_probe())

        self.assertLess(elapsed, 0.10)
        self.assertTrue(probe_ran)

    def test_capture_retries_empty_embedded_surface_until_renderer_mounts(self):
        cdp = DelayedEmbeddedSurfaceCdp(empty_captures=2)
        service = BrowserRuntimeService(
            self.store,
            process_verifier=lambda _identity: None,
            cdp_client=cdp,
        )
        service.approval_evidence_timeout_seconds = 0.10
        service.approval_evidence_retry_interval_seconds = 0.001

        evidence = asyncio.run(service.capture_approval_evidence(self.binding.binding_id))

        self.assertEqual(cdp.capture_calls, 3)
        self.assertRegex(evidence["artifact_hash"], r"^sha256:[a-f0-9]{64}$")

    def test_capture_retries_unknown_viz_error_until_embedded_surface_is_drawable(self):
        cdp = DelayedUnknownVizSurfaceCdp(failing_captures=2)
        service = BrowserRuntimeService(
            self.store,
            process_verifier=lambda _identity: None,
            cdp_client=cdp,
        )
        service.approval_evidence_timeout_seconds = 0.10
        service.approval_evidence_retry_interval_seconds = 0.001

        evidence = asyncio.run(service.capture_approval_evidence(self.binding.binding_id))

        self.assertEqual(cdp.capture_calls, 3)
        self.assertRegex(evidence["artifact_hash"], r"^sha256:[a-f0-9]{64}$")


if __name__ == "__main__":
    unittest.main()
