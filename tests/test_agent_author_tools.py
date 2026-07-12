import asyncio
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.agent.capabilities.browser import BrowserCapabilities
from core.agent.capabilities.author import (
    AgentInstallPolicyError,
    ArtifactHashMismatch,
    ArtifactPathError,
    AuthorCapabilities,
)
from core.agent.capabilities.knowledge import KnowledgeCapabilities
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs


def _manifest(adapter_id: str = "agent-demo") -> str:
    return "\n".join(
        [
            f"id: {adapter_id}",
            "name: Agent Demo",
            "version: 1.0.0",
            "entry_url: https://example.com/app",
            "tasks:",
            "  - id: export",
            "    name: Export",
            "    script: scripts/export.js",
            "    trigger:",
            "      type: manual",
        ]
    )


class AgentAuthorToolTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.env = patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(self.root)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.session = self.store.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.author = AuthorCapabilities(self.store, data_root=self.root)

    def _draft_valid_adapter(self, adapter_id: str = "agent-demo") -> dict:
        return self.author.draft_adapter(
            self.session["session_id"],
            files={
                "manifest.yaml": _manifest(adapter_id),
                "scripts/export.js": ";(async () => ({ success: true, data: [], meta: { has_more: false } }))()",
            },
        )

    def test_author_tools_exist_only_in_development_zone(self):
        self.assertEqual(len(build_tool_specs("执行", development_zone=False)), 10)
        self.assertEqual(len(build_tool_specs("auto", development_zone=False)), 12)
        self.assertEqual(len(build_tool_specs("编写", development_zone=True)), 15)
        self.assertNotIn("author_install_adapter", [t.wire_name for t in build_tool_specs("编写", development_zone=False)])

    def test_draft_adapter_writes_only_session_bound_artifact_refs(self):
        result = self._draft_valid_adapter()

        self.assertRegex(result["artifact_ref"], r"^[A-Za-z0-9_-]{32,}$")
        artifact_dir = self.root / "agent-artifacts" / self.session["session_id"] / result["artifact_id"]
        self.assertEqual((artifact_dir / "manifest.yaml").read_text(encoding="utf-8"), _manifest())
        self.assertTrue((artifact_dir / "scripts" / "export.js").exists())
        self.assertNotIn(str(artifact_dir), result["artifact_ref"])

        other_session = self.store.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        with self.assertRaises(PermissionError):
            self.author.validate_adapter(other_session["session_id"], result["artifact_ref"])

    def test_draft_adapter_rejects_absolute_traversal_and_disallowed_files(self):
        for bad_path in ("/tmp/manifest.yaml", "../manifest.yaml", "scripts/../../evil.js", "README.txt"):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(ArtifactPathError):
                    self.author.draft_adapter(self.session["session_id"], files={bad_path: "bad"})

    def test_validate_adapter_is_static_and_rejects_forbidden_apis(self):
        result = self.author.draft_adapter(
            self.session["session_id"],
            files={
                "manifest.yaml": _manifest("bad-agent"),
                "scripts/export.js": "const cp = require('child_process'); module.exports = cp.execSync('date')",
            },
        )

        self.assertIsNotNone(subprocess.run)
        with patch("importlib.import_module", side_effect=AssertionError("validation must not import generated code")):
            with patch.object(subprocess, "run", side_effect=AssertionError("validation must not spawn child processes")):
                report = self.author.validate_adapter(self.session["session_id"], result["artifact_ref"])

        self.assertFalse(report["valid"])
        self.assertTrue(any("child_process" in error for error in report["errors"]))
        self.assertEqual(report["files"], sorted(report["files"]))
        self.assertRegex(report["content_hash"], r"^[0-9a-f]{64}$")

    def test_validate_adapter_hash_is_deterministic_and_file_order_is_canonical(self):
        first = self._draft_valid_adapter("stable-agent")
        first_report = self.author.validate_adapter(self.session["session_id"], first["artifact_ref"])
        second_report = self.author.validate_adapter(self.session["session_id"], first["artifact_ref"])

        self.assertTrue(first_report["valid"])
        self.assertEqual(first_report["content_hash"], second_report["content_hash"])
        self.assertEqual(first_report["files"], ["manifest.yaml", "scripts/export.js"])

    def test_agent_install_requires_exact_hash_and_copy_mode(self):
        draft = self._draft_valid_adapter("install-agent")
        report = self.author.validate_adapter(self.session["session_id"], draft["artifact_ref"])

        with self.assertRaises(AgentInstallPolicyError):
            self.author.install_adapter(self.session["session_id"], draft["artifact_ref"], approved_hash=report["content_hash"], install_mode="link")
        with self.assertRaises(ArtifactHashMismatch):
            self.author.install_adapter(self.session["session_id"], draft["artifact_ref"], approved_hash="0" * 64)

        installed = self.author.install_adapter(self.session["session_id"], draft["artifact_ref"], approved_hash=report["content_hash"])
        runtime_dir = self.root / "adapters" / "install-agent"
        artifact_dir = self.root / "agent-artifacts" / self.session["session_id"] / draft["artifact_id"]

        self.assertEqual(installed["adapter_id"], "install-agent")
        self.assertEqual(installed["content_hash"], report["content_hash"])
        self.assertFalse(runtime_dir.is_symlink())
        self.assertNotEqual(runtime_dir.resolve(), artifact_dir.resolve())
        (artifact_dir / "scripts" / "export.js").write_text("mutated", encoding="utf-8")
        self.assertNotEqual((runtime_dir / "scripts" / "export.js").read_text(encoding="utf-8"), "mutated")

    def test_browser_observe_uses_restricted_snapshot_runner_without_eval_args(self):
        runner = Mock()
        runner.observe.return_value = {"ok": True, "title": "Demo", "url": "https://example.com"}
        browser = BrowserCapabilities(observe_runner=runner)

        result = browser.observe("session-1", current_tab_id="tab-1")

        self.assertEqual(result["title"], "Demo")
        runner.observe.assert_called_once_with(session_id="session-1", current_tab_id="tab-1")

    def test_knowledge_search_reuses_existing_search_without_rebuild_arg(self):
        searcher = Mock(return_value={"ok": True, "cards": [{"title": "Known"}]})
        knowledge = KnowledgeCapabilities(searcher=searcher)

        result = knowledge.search("drawer", adapter_id="demo", task_id="export", url="https://example.com", limit=3)

        self.assertEqual(result["cards"][0]["title"], "Known")
        searcher.assert_called_once_with("drawer", adapter_id="demo", task_id="export", url="https://example.com", limit=3)


class AgentAuthorToolServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.env = patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(self.root)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(self.session["session_id"], "draft", "编写", self.session["model_ref"])

    def test_service_dispatches_author_tool_in_development_zone(self):
        result = asyncio.run(
            self.service.execute_tool(
                self.turn["turn_id"],
                "call-draft",
                "author_draft_adapter",
                {"files": {"manifest.yaml": _manifest("service-agent"), "scripts/export.js": "ok"}},
                "idem-draft",
            )
        )

        self.assertEqual(result["status"], "completed")
        self.assertIn("artifact_ref", result["output"])

    def test_service_rejects_author_tool_without_development_zone(self):
        locked_service = AgentService(self.store, data_root=self.root)
        self.addCleanup(locked_service.close)
        locked_session = locked_service.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        locked_turn = locked_service.create_turn(locked_session["session_id"], "draft", "编写", locked_session["model_ref"])

        with self.assertRaises(ValueError):
            asyncio.run(
                locked_service.execute_tool(
                    locked_turn["turn_id"],
                    "call-locked-draft",
                    "author_draft_adapter",
                    {"files": {"manifest.yaml": _manifest("locked-agent"), "scripts/export.js": "ok"}},
                    "idem-locked-draft",
                )
            )


if __name__ == "__main__":
    unittest.main()
