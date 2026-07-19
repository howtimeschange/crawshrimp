import asyncio
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from core import adapter_loader, runtime_paths
from core.agent.capabilities import browser as browser_module
from core.agent.capabilities.browser import BrowserBindingRequired, BrowserCapabilities
from core.agent.capabilities.author import (
    AgentInstallPolicyError,
    ArtifactHashMismatch,
    ArtifactPathError,
    AuthorCapabilities,
)
from core.models import JSResult
from core.agent.capabilities.knowledge import KnowledgeCapabilities
from core.agent.models import ApprovalStateConflict, ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs
from core.agent.trust import default_trust_profile
from core.agent.turn_lifecycle import FinishTurnCommand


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


def _authorize_solidify(service: AgentService, store: AgentStore, session: dict, turn: dict, root: Path) -> dict:
    store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", root))
    suffix = turn["turn_id"]
    store.append_event_once(
        turn["turn_id"],
        "explore_binding_acquired",
        {"browser_binding_id": f"bb-{suffix}", "run_uid": f"explore:{suffix}", "state": "active"},
        f"explore-binding-acquired:{suffix}:author-test",
    )
    search_call_id = f"call-author-ready-3-{suffix}"
    for index, tool_name in enumerate(("browser.observe", "knowledge.search", "scripts.search"), start=1):
        tool_call_id = f"call-author-ready-{index}-{suffix}"
        args = {
            "browser_binding_id": f"bb-{suffix}",
            "run_uid": f"explore:{suffix}",
        } if tool_name == "browser.observe" else {}
        store.begin_tool_call(turn["turn_id"], tool_call_id, tool_name, args, f"idem-author-ready-{index}-{suffix}")
        store.complete_tool_call(tool_call_id, {"ok": True, "result_count": 0})
    store.append_event_once(
        turn["turn_id"],
        "capability_match_summary",
        {
            "fit": "no_match",
            "matches": [],
            "summary": "author test no match",
            "confirmed_after_tool_call_id": search_call_id,
        },
        f"capability-match:{suffix}:author-test",
    )
    service.record_onboarding_progress(turn["turn_id"])
    review = store.get_explore_review_for_turn(turn["turn_id"])
    service.choose_explore_review(turn["turn_id"], session["session_id"], review["review_id"], "solidify")
    return review


class FakeBrowserWorkspace:
    def __init__(self, target_id="tab-1"):
        self.binding = SimpleNamespace(
            binding_id="bb-bound",
            run_uid="run-bound",
            target_id=target_id,
            runtime_generation="g1",
            target_generation=1,
        )

    def get_current(self, binding_id):
        if binding_id != self.binding.binding_id:
            raise KeyError(binding_id)
        return self.binding

    def get_current_for_run(self, run_uid):
        if run_uid != self.binding.run_uid:
            raise KeyError(run_uid)
        return self.binding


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
        self.addCleanup(self._clear_loader_state)
        self._clear_loader_state()
        self.session = self.store.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.author = AuthorCapabilities(self.store, data_root=self.root)
        self.turn_id = "turn-direct-author"
        self.review_id = "review-direct-author"

    def _clear_loader_state(self):
        adapter_loader._adapters.clear()
        adapter_loader._adapter_dirs.clear()
        adapter_loader._enabled.clear()
        adapter_loader._install_meta.clear()
        runtime_paths.reset_runtime_data_root_cache()

    def _draft_valid_adapter(self, adapter_id: str = "agent-demo") -> dict:
        return self._draft_adapter({
                "manifest.yaml": _manifest(adapter_id),
                "scripts/export.js": ";(async () => ({ success: true, data: [], meta: { has_more: false } }))()",
        })

    def _draft_adapter(self, files: dict[str, str]) -> dict:
        return self.author.draft_adapter(
            self.session["session_id"],
            files,
            turn_id=self.turn_id,
            review_id=self.review_id,
        )

    def _validate_adapter(self, artifact_ref: str, *, session_id: str = "") -> dict:
        return self.author.validate_adapter(
            session_id or self.session["session_id"],
            artifact_ref,
            turn_id=self.turn_id,
            review_id=self.review_id,
        )

    def _install_adapter(self, artifact_ref: str, approved_hash: str, install_mode: str = "copy") -> dict:
        return self.author.install_adapter(
            self.session["session_id"],
            artifact_ref,
            approved_hash=approved_hash,
            turn_id=self.turn_id,
            review_id=self.review_id,
            install_mode=install_mode,
        )

    def _discard_artifact(self, artifact_ref: str, *, session_id: str = "", installed: bool = False) -> bool:
        return self.author.discard_artifact(
            session_id or self.session["session_id"],
            artifact_ref,
            turn_id=self.turn_id,
            review_id=self.review_id,
            installed_artifact_refs={artifact_ref} if installed else set(),
        )

    def test_author_tools_exist_only_in_development_zone(self):
        # C1+C2 orchestration surface (incl. chrome.ensure_open) plus the
        # low-risk memory pack, without author.
        self.assertEqual(len(build_tool_specs("执行", development_zone=False)), 16)
        self.assertEqual(len(build_tool_specs("auto", development_zone=False)), 16)
        self.assertNotIn("author.install_adapter", [t.canonical_id for t in build_tool_specs("auto", development_zone=False)])
        # Development zone enables C3 on any approval preference and still
        # keeps memory available; chrome.health remains redundant and omitted.
        auto_dz = build_tool_specs("auto", development_zone=True)
        self.assertEqual(len(auto_dz), 18)
        self.assertIn("author.install_adapter", [t.canonical_id for t in auto_dz])
        self.assertNotIn("chrome.health", [t.canonical_id for t in auto_dz])
        self.assertEqual(len(build_tool_specs("编写", development_zone=True)), 18)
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
            self._validate_adapter(result["artifact_ref"], session_id=other_session["session_id"])

    def test_draft_adapter_rejects_absolute_traversal_and_disallowed_files(self):
        for bad_path in ("/tmp/manifest.yaml", "../manifest.yaml", "scripts/../../evil.js", "README.txt"):
            with self.subTest(bad_path=bad_path):
                with self.assertRaises(ArtifactPathError):
                    self._draft_adapter({bad_path: "bad"})

    def test_validate_adapter_is_static_and_rejects_forbidden_apis(self):
        result = self._draft_adapter({
                "manifest.yaml": _manifest("bad-agent"),
                "scripts/export.js": "const cp = require('child_process'); module.exports = cp.execSync('date')",
        })

        self.assertIsNotNone(subprocess.run)
        with patch("importlib.import_module", side_effect=AssertionError("validation must not import generated code")):
            with patch.object(subprocess, "run", side_effect=AssertionError("validation must not spawn child processes")):
                report = self._validate_adapter(result["artifact_ref"])

        self.assertFalse(report["valid"])
        self.assertTrue(any("child_process" in error for error in report["errors"]))
        self.assertEqual(report["files"], sorted(report["files"]))
        self.assertRegex(report["content_hash"], r"^[0-9a-f]{64}$")

    def test_validate_adapter_rejects_obfuscated_node_and_dynamic_execution_tokens(self):
        samples = {
            "require_bracket_fs": "const fs = require['fs'];",
            "computed_fs": "const fs = require('f'+'s');",
            "dynamic_import_child": "const cp = await import('child_process');",
            "process_bracket_env": "const x = process['env'].HOME;",
            "node_prefix_fs": "const fs = require('node:fs');",
            "static_import_fs": "import { readFileSync } from 'fs';",
            "dynamic_eval": "const value = eval('1 + 1');",
            "function_constructor": "const f = new Function('return 1');",
        }
        for name, source in samples.items():
            with self.subTest(name=name):
                draft = self._draft_adapter({
                        "manifest.yaml": _manifest(f"bad-{name.replace('_', '-')}"),
                        "scripts/export.js": source,
                })

                report = self._validate_adapter(draft["artifact_ref"])

                self.assertFalse(report["valid"])
                self.assertTrue(any("scripts/export.js" in error for error in report["errors"]))

    def test_validate_adapter_hash_is_deterministic_and_file_order_is_canonical(self):
        first = self._draft_valid_adapter("stable-agent")
        first_report = self._validate_adapter(first["artifact_ref"])
        second_report = self._validate_adapter(first["artifact_ref"])

        self.assertTrue(first_report["valid"])
        self.assertEqual(first_report["content_hash"], second_report["content_hash"])
        self.assertEqual(first_report["files"], ["manifest.yaml", "scripts/export.js"])

    def test_agent_install_requires_exact_hash_and_copy_mode(self):
        draft = self._draft_valid_adapter("install-agent")
        report = self._validate_adapter(draft["artifact_ref"])

        with self.assertRaises(AgentInstallPolicyError):
            self._install_adapter(draft["artifact_ref"], report["content_hash"], install_mode="link")
        with self.assertRaises(ArtifactHashMismatch):
            self._install_adapter(draft["artifact_ref"], "0" * 64)

        installed = self._install_adapter(draft["artifact_ref"], report["content_hash"])
        runtime_dir = self.root / "adapters" / "install-agent"
        artifact_dir = self.root / "agent-artifacts" / self.session["session_id"] / draft["artifact_id"]

        self.assertEqual(installed["adapter_id"], "install-agent")
        self.assertEqual(installed["content_hash"], report["content_hash"])
        self.assertFalse(runtime_dir.is_symlink())
        self.assertNotEqual(runtime_dir.resolve(), artifact_dir.resolve())
        (artifact_dir / "scripts" / "export.js").write_text("mutated", encoding="utf-8")
        self.assertNotEqual((runtime_dir / "scripts" / "export.js").read_text(encoding="utf-8"), "mutated")

    def test_agent_install_rejects_existing_runtime_adapter_id_without_clobbering(self):
        src_root = self.root / "src"
        old_dir = src_root / "existing-agent"
        old_dir.mkdir(parents=True)
        (old_dir / "manifest.yaml").write_text(_manifest("existing-agent"), encoding="utf-8")
        (old_dir / "scripts").mkdir()
        (old_dir / "scripts" / "export.js").write_text("old", encoding="utf-8")
        adapter_loader.install_from_dir(str(old_dir), install_mode="copy")
        runtime_script = self.root / "adapters" / "existing-agent" / "scripts" / "export.js"
        self.assertEqual(runtime_script.read_text(encoding="utf-8"), "old")
        draft = self._draft_adapter({"manifest.yaml": _manifest("existing-agent"), "scripts/export.js": "new"})
        report = self._validate_adapter(draft["artifact_ref"])

        with self.assertRaises(AgentInstallPolicyError):
            self._install_adapter(draft["artifact_ref"], report["content_hash"])

        self.assertEqual(runtime_script.read_text(encoding="utf-8"), "old")

    def test_discard_artifact_removes_only_session_owned_uninstalled_artifact(self):
        draft = self._draft_valid_adapter("discard-agent")
        artifact_dir = self.root / "agent-artifacts" / self.session["session_id"] / draft["artifact_id"]
        other_session = self.store.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

        with self.assertRaises(PermissionError):
            self._discard_artifact(draft["artifact_ref"], session_id=other_session["session_id"])

        self.assertTrue(self._discard_artifact(draft["artifact_ref"]))
        self.assertFalse(artifact_dir.exists())
        self.assertFalse(self._discard_artifact(draft["artifact_ref"]))

    def test_discard_artifact_never_deletes_installed_adapter(self):
        draft = self._draft_valid_adapter("discard-installed-agent")
        report = self._validate_adapter(draft["artifact_ref"])
        installed = self._install_adapter(draft["artifact_ref"], report["content_hash"])
        runtime_dir = self.root / "adapters" / installed["adapter_id"]

        self.assertFalse(self._discard_artifact(draft["artifact_ref"], installed=True))
        self.assertTrue((runtime_dir / "manifest.yaml").exists())

    def test_discard_artifact_removes_new_hash_when_older_same_id_is_installed(self):
        installed = self._draft_valid_adapter("shared-adapter-id")
        installed_report = self._validate_adapter(installed["artifact_ref"])
        self._install_adapter(installed["artifact_ref"], installed_report["content_hash"])
        newer = self._draft_adapter({
                "manifest.yaml": _manifest("shared-adapter-id"),
                "scripts/export.js": "newer artifact content",
        })
        newer_root = self.root / "agent-artifacts" / self.session["session_id"] / newer["artifact_id"]

        self.assertTrue(self._discard_artifact(newer["artifact_ref"]))
        self.assertFalse(newer_root.exists())
        self.assertTrue((self.root / "adapters" / "shared-adapter-id").exists())

    def test_browser_observe_uses_restricted_snapshot_runner_without_eval_args(self):
        runner = Mock()
        runner.observe.return_value = {"ok": True, "title": "Demo", "url": "https://example.com"}
        browser = BrowserCapabilities(observe_runner=runner, browser_workspace=FakeBrowserWorkspace())

        result = browser.observe("session-1", browser_binding_id="bb-bound")

        self.assertEqual(result["page"]["title"], "Demo")
        runner.observe.assert_called_once_with(
            session_id="session-1",
            browser_binding_id="bb-bound",
            target_id="tab-1",
            runtime_generation="g1",
            target_generation=1,
        )

    def test_browser_observe_requires_existing_tab_and_uses_only_fixed_snapshot_expression(self):
        bridge = Mock()
        bridge.get_tabs.return_value = [
            {
                "id": "tab-1",
                "type": "page",
                "title": "Demo",
                "url": "https://example.com/app",
                "webSocketDebuggerUrl": "ws://tab-1",
            }
        ]
        bridge.get_tab_ws_url.return_value = "ws://tab-1"
        runner = Mock()
        runner.evaluate = AsyncMock(return_value=JSResult(success=True, data=[{"title": "Demo", "url": "https://example.com/app"}]))
        runner.evaluate_with_reconnect = AsyncMock(side_effect=AssertionError("observe must not reconnect"))
        runner._refresh_ws_url = AsyncMock(side_effect=AssertionError("observe must not refresh websocket"))
        with patch.object(browser_module, "open_browser_session", side_effect=AssertionError("observe must not open browser sessions")):
            with patch.object(browser_module, "get_bridge", return_value=bridge):
                with patch.object(browser_module, "JSRunner", return_value=runner):
                    result = asyncio.run(BrowserCapabilities(browser_workspace=FakeBrowserWorkspace()).observe_async("session-1", browser_binding_id="bb-bound"))

        self.assertTrue(result["ok"])
        self.assertEqual(result["page"]["url"], "https://example.com/app")
        self.assertEqual(result["dom"]["title"], "Demo")
        runner.evaluate.assert_called_once_with(browser_module.DOM_SNAPSHOT_EXPR)
        runner.evaluate_with_reconnect.assert_not_called()
        runner._refresh_ws_url.assert_not_called()
        bridge.new_tab.assert_not_called()

        with self.assertRaises(TypeError):
            BrowserCapabilities(browser_workspace=FakeBrowserWorkspace()).observe_async("session-1", browser_binding_id="bb-bound", entry_url="https://evil.test")

    def test_browser_observe_one_shot_error_fails_without_retry_or_reconnect(self):
        bridge = Mock()
        bridge.get_tabs.return_value = [
            {
                "id": "tab-1",
                "type": "page",
                "url": "https://example.com/app",
                "webSocketDebuggerUrl": "ws://tab-1",
            }
        ]
        bridge.get_tab_ws_url.return_value = "ws://tab-1"
        runner = Mock()
        runner.evaluate = AsyncMock(return_value=JSResult(success=False, error="target closed"))
        runner.evaluate_with_reconnect = AsyncMock(side_effect=AssertionError("observe must not reconnect"))
        runner._refresh_ws_url = AsyncMock(side_effect=AssertionError("observe must not refresh websocket"))
        with patch.object(browser_module, "get_bridge", return_value=bridge):
            with patch.object(browser_module, "JSRunner", return_value=runner):
                with self.assertRaises(RuntimeError):
                    asyncio.run(BrowserCapabilities(browser_workspace=FakeBrowserWorkspace()).observe_async("session-1", browser_binding_id="bb-bound"))

        runner.evaluate.assert_called_once_with(browser_module.DOM_SNAPSHOT_EXPR)
        runner.evaluate_with_reconnect.assert_not_called()
        runner._refresh_ws_url.assert_not_called()
        bridge.new_tab.assert_not_called()

    def test_browser_observe_fails_without_explicit_binding_or_run_uid(self):
        with self.assertRaises(BrowserBindingRequired):
            asyncio.run(BrowserCapabilities().observe_async("session-1"))

    def test_browser_observe_fails_when_bound_target_is_not_found(self):
        bridge = Mock()
        bridge.get_tabs.return_value = [{"id": "other", "type": "page", "webSocketDebuggerUrl": "ws://other"}]
        with patch.object(browser_module, "get_bridge", return_value=bridge):
            with self.assertRaises(RuntimeError):
                asyncio.run(BrowserCapabilities(browser_workspace=FakeBrowserWorkspace(target_id="missing")).observe_async("session-1", browser_binding_id="bb-bound"))

    def test_knowledge_search_reuses_existing_search_without_rebuild_arg(self):
        searcher = Mock(return_value={"ok": True, "cards": [{"title": "Known"}]})
        knowledge = KnowledgeCapabilities(searcher=searcher)

        result = knowledge.search("drawer", adapter_id="demo", task_id="export", url="https://example.com", limit=3)

        self.assertEqual(result["cards"][0]["title"], "Known")
        searcher.assert_called_once_with("drawer", adapter_id="demo", task_id="export", url="https://example.com", limit=3)


class AgentAuthorInstallApprovalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.env = patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(self.root)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.addCleanup(self._clear_loader_state)
        self._clear_loader_state()
        from core import api_server

        self.api_server = api_server
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.session = self.service.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "install adapter",
            "编写",
            self.session["model_ref"],
        )
        _authorize_solidify(self.service, self.store, self.session, self.turn, self.root)

    def _start_fresh_author_turn(self, content: str) -> None:
        self.turn = self.service.create_turn(
            self.session["session_id"], content, "编写", self.session["model_ref"],
        )
        _authorize_solidify(self.service, self.store, self.session, self.turn, self.root)

    def _clear_loader_state(self):
        adapter_loader._adapters.clear()
        adapter_loader._adapter_dirs.clear()
        adapter_loader._enabled.clear()
        adapter_loader._install_meta.clear()
        runtime_paths.reset_runtime_data_root_cache()

    async def _draft_valid_adapter(
        self,
        adapter_id: str = "approved-agent",
        *,
        validate: bool = True,
        call_suffix: str = "",
    ) -> dict:
        suffix = call_suffix or adapter_id
        drafted = await self.service.execute_tool(
            self.turn["turn_id"],
            f"call-draft-{suffix}",
            "author_draft_adapter",
            {
                "files": {
                    "manifest.yaml": _manifest(adapter_id),
                    "scripts/export.js": ";(async () => ({ success: true, data: [], meta: { has_more: false } }))()",
                }
            },
            f"idem-draft-{suffix}",
        )
        if validate:
            await self.service.execute_tool(
                self.turn["turn_id"],
                f"call-validate-{suffix}",
                "author_validate_adapter",
                {"artifact_ref": drafted["output"]["artifact_ref"]},
                f"idem-validate-{suffix}",
            )
        return drafted["output"]

    async def _assert_install_rejected_before_approval(
        self,
        draft: dict,
        *,
        call_id: str,
        idem: str,
    ) -> None:
        task = asyncio.create_task(self.service.execute_tool(
            self.turn["turn_id"],
            call_id,
            "author_install_adapter",
            {"artifact_ref": draft["artifact_ref"]},
            idem,
        ))
        await asyncio.sleep(0.05)
        rejected = task.done()
        if not rejected:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        self.assertTrue(rejected, "install without matching author evidence must fail before approval")
        with self.assertRaisesRegex(PermissionError, "completed author draft and validate evidence"):
            await task
        self.assertEqual(self.store.list_approvals_for_turn(self.turn["turn_id"]), [])

    async def _wait_for_pending_approval(self) -> dict:
        for _ in range(50):
            approvals = [
                approval
                for approval in self.store.list_approvals_for_turn(self.turn["turn_id"])
                if approval["state"] == "pending"
            ]
            if approvals:
                return approvals[-1]
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for adapter install approval")

    async def _start_install(self, draft: dict, *, call_id: str = "call-install", idem: str = "idem-install", **args):
        payload = {"artifact_ref": draft["artifact_ref"], **args}
        task = asyncio.create_task(self.service.execute_tool(
            self.turn["turn_id"],
            call_id,
            "author_install_adapter",
            payload,
            idem,
        ))
        approval = await self._wait_for_pending_approval()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        return task, approval

    async def _decide_through_product_route(self, approval_id: str, decision: str):
        original = self.api_server.agent_service
        self.api_server.agent_service = self.service
        try:
            return await self.api_server.decide_agent_approval(
                approval_id,
                self.api_server.AgentApprovalDecisionRequest(decision=decision),
            )
        finally:
            self.api_server.agent_service = original

    def _runtime_adapter_dir(self, adapter_id: str) -> Path:
        return self.root / "adapters" / adapter_id

    def _artifact_dir(self, draft: dict) -> Path:
        return self.root / "agent-artifacts" / self.session["session_id"] / draft["artifact_id"]

    async def test_install_adapter_waits_for_human_approval_and_publishes_bound_hash_summary(self):
        draft = await self._draft_valid_adapter("approval-agent")
        task, approval = await self._start_install(draft)

        self.assertEqual(approval["canonical_tool"], "author.install_adapter")
        self.assertFalse(self._runtime_adapter_dir("approval-agent").exists())
        self.assertRegex(approval["artifact_hash"], r"^[0-9a-f]{64}$")
        events = self.service.list_events(self.turn["turn_id"])
        public_event = next(event for event in events if event["type"] == "approval_required")
        self.assertEqual(public_event["payload"]["approval_id"], approval["approval_id"])
        self.assertEqual(public_event["payload"]["artifact_hash"], approval["artifact_hash"])
        self.assertEqual(public_event["payload"]["files"], ["manifest.yaml", "scripts/export.js"])

        decided = await self.service.decide_approval(approval["approval_id"], "allow_once")
        result = await asyncio.wait_for(task, timeout=1)

        self.assertEqual(decided["decision"], "allow_once")
        self.assertEqual(result["output"]["adapter_id"], "approval-agent")
        self.assertEqual(result["output"]["content_hash"], approval["artifact_hash"])
        self.assertTrue(self._runtime_adapter_dir("approval-agent").exists())

    async def test_install_requires_completed_validate_for_same_artifact(self):
        draft = await self._draft_valid_adapter("missing-validate-agent", validate=False)

        await self._assert_install_rejected_before_approval(
            draft,
            call_id="call-install-missing-validate",
            idem="idem-install-missing-validate",
        )

    async def test_install_rejects_validate_evidence_for_different_artifact(self):
        unvalidated = await self._draft_valid_adapter(
            "unvalidated-agent",
            validate=False,
            call_suffix="unvalidated",
        )
        await self._draft_valid_adapter(
            "validated-other-agent",
            validate=True,
            call_suffix="validated-other",
        )

        await self._assert_install_rejected_before_approval(
            unvalidated,
            call_id="call-install-mismatched-validate",
            idem="idem-install-mismatched-validate",
        )

    async def test_install_rejects_out_of_order_draft_and_validate_evidence(self):
        draft = await self._draft_valid_adapter(
            "out-of-order-agent",
            call_suffix="out-of-order",
        )
        drafted_call = self.store.get_tool_call("call-draft-out-of-order")
        validated_call = self.store.get_tool_call("call-validate-out-of-order")
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE agent_tool_calls SET sequence=-1 WHERE tool_call_id=?",
                (drafted_call["tool_call_id"],),
            )
            conn.execute(
                "UPDATE agent_tool_calls SET sequence=? WHERE tool_call_id=?",
                (drafted_call["sequence"], validated_call["tool_call_id"]),
            )
            conn.execute(
                "UPDATE agent_tool_calls SET sequence=? WHERE tool_call_id=?",
                (validated_call["sequence"], drafted_call["tool_call_id"]),
            )

        await self._assert_install_rejected_before_approval(
            draft,
            call_id="call-install-out-of-order",
            idem="idem-install-out-of-order",
        )

    async def test_terminal_cleanup_preserves_only_exact_installed_artifact_ref(self):
        installed_draft = await self._draft_valid_adapter(
            "identical-provenance-agent",
            call_suffix="identical-a",
        )
        duplicate_draft = await self._draft_valid_adapter(
            "identical-provenance-agent",
            validate=False,
            call_suffix="identical-b",
        )
        installed_root = self._artifact_dir(installed_draft)
        duplicate_root = self._artifact_dir(duplicate_draft)

        task, approval = await self._start_install(
            installed_draft,
            call_id="call-install-identical-a",
            idem="idem-install-identical-a",
        )
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        await asyncio.wait_for(task, timeout=1)

        await self.service.finish_turn(
            FinishTurnCommand(self.turn["turn_id"], "failed", "cleanup_after_install")
        )

        self.assertTrue(installed_root.exists())
        self.assertFalse(duplicate_root.exists())
        self.assertTrue(self._runtime_adapter_dir("identical-provenance-agent").exists())

    async def test_install_revalidates_trust_after_pending_approval(self):
        draft = await self._draft_valid_adapter("trust-race-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-trust-race",
            idem="idem-install-trust-race",
        )
        self.store.upsert_trust_profile(
            self.session["session_id"], default_trust_profile("operator_safe", self.root)
        )

        await self.service.decide_approval(approval["approval_id"], "allow_once")

        with self.assertRaisesRegex(PermissionError, "developer workspace trust"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("trust-race-agent").exists())

    async def test_model_supplied_approved_hash_is_ignored_and_exact_artifact_hash_is_revalidated(self):
        draft = await self._draft_valid_adapter("fake-hash-agent")
        task, approval = await self._start_install(draft, approved_hash="0" * 64)
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        result = await asyncio.wait_for(task, timeout=1)

        self.assertEqual(result["output"]["content_hash"], approval["artifact_hash"])
        self.assertTrue(self._runtime_adapter_dir("fake-hash-agent").exists())

        self._start_fresh_author_turn("install mutated adapter")
        draft = await self._draft_valid_adapter("mutated-agent")
        task, approval = await self._start_install(draft, call_id="call-install-mutated", idem="idem-install-mutated")
        (self._artifact_dir(draft) / "scripts" / "export.js").write_text("mutated", encoding="utf-8")
        await self.service.decide_approval(approval["approval_id"], "allow_once")

        with self.assertRaises(ArtifactHashMismatch):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("mutated-agent").exists())

    async def test_reject_expiry_and_cancel_leave_adapter_uninstalled(self):
        draft = await self._draft_valid_adapter("reject-agent")
        task, approval = await self._start_install(draft, call_id="call-install-reject", idem="idem-install-reject")
        decided = await self.service.decide_approval(approval["approval_id"], "reject")
        with self.assertRaisesRegex(RuntimeError, "approval_rejected"):
            await asyncio.wait_for(task, timeout=1)
        self.assertEqual(decided["decision"], "reject")
        self.assertFalse(self._runtime_adapter_dir("reject-agent").exists())

        draft = await self._draft_valid_adapter("expired-agent")
        self.service.adapter_install_approval_ttl_seconds = 1
        task, _approval = await self._start_install(draft, call_id="call-install-expire", idem="idem-install-expire")
        with self.assertRaisesRegex(RuntimeError, "approval_expired"):
            await asyncio.wait_for(task, timeout=2)
        self.assertFalse(self._runtime_adapter_dir("expired-agent").exists())

        draft = await self._draft_valid_adapter("cancel-agent")
        self.service.adapter_install_approval_ttl_seconds = 30
        task, _approval = await self._start_install(draft, call_id="call-install-cancel", idem="idem-install-cancel")
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self._runtime_adapter_dir("cancel-agent").exists())

    async def test_install_adapter_idempotency_does_not_install_twice(self):
        draft = await self._draft_valid_adapter("idempotent-agent")
        task, approval = await self._start_install(draft)
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        first = await asyncio.wait_for(task, timeout=1)

        second = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-install",
            "author_install_adapter",
            {"artifact_ref": draft["artifact_ref"]},
            "idem-install",
        )

        self.assertEqual(second, first)
        self.assertEqual(len(list(self._runtime_adapter_dir("idempotent-agent").glob("manifest.yaml"))), 1)

    async def test_post_copy_completion_failure_reconciles_exact_replay_and_cleanup(self):
        draft = await self._draft_valid_adapter("completion-reconcile-agent")
        original_complete = self.store.complete_tool_call
        failed_once = False

        def fail_install_completion_once(tool_call_id: str, output: dict):
            nonlocal failed_once
            if tool_call_id == "call-install-completion-reconcile" and not failed_once:
                failed_once = True
                raise RuntimeError("injected tool completion failure")
            return original_complete(tool_call_id, output)

        with patch.object(
            adapter_loader,
            "install_from_dir",
            wraps=adapter_loader.install_from_dir,
        ) as copy_adapter, patch.object(
            self.store,
            "complete_tool_call",
            side_effect=fail_install_completion_once,
        ):
            task, approval = await self._start_install(
                draft,
                call_id="call-install-completion-reconcile",
                idem="idem-install-completion-reconcile",
            )
            await self.service.decide_approval(approval["approval_id"], "allow_once")
            with self.assertRaisesRegex(RuntimeError, "injected tool completion failure"):
                await asyncio.wait_for(task, timeout=1)

        self.assertTrue(self._runtime_adapter_dir("completion-reconcile-agent").exists())
        self.assertEqual(
            self.store.get_tool_call("call-install-completion-reconcile")["status"],
            "failed",
        )

        await self.service.finish_turn(
            FinishTurnCommand(self.turn["turn_id"], "failed", "completion_persistence_failed")
        )
        self.assertTrue(self._artifact_dir(draft).exists())

        replay = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-install-completion-reconcile",
            "author_install_adapter",
            {"artifact_ref": draft["artifact_ref"]},
            "idem-install-completion-reconcile",
        )
        provenance = self.store.get_author_install_provenance(draft["artifact_ref"])

        self.assertEqual(replay["status"], "completed")
        self.assertEqual(replay["output"]["adapter_id"], "completion-reconcile-agent")
        self.assertEqual(provenance["state"], "installed")
        self.assertEqual(provenance["tool_call_id"], "call-install-completion-reconcile")
        self.assertEqual(provenance["approval_id"], approval["approval_id"])
        self.assertEqual(copy_adapter.call_count, 1)

    async def test_progress_failure_keeps_completed_install_and_replay_repairs_review_event(self):
        draft = await self._draft_valid_adapter("progress-reconcile-agent")

        with patch.object(
            adapter_loader,
            "install_from_dir",
            wraps=adapter_loader.install_from_dir,
        ) as copy_adapter, patch.object(
            self.service,
            "_record_explore_author_progress",
            side_effect=RuntimeError("injected progress failure"),
        ):
            task, approval = await self._start_install(
                draft,
                call_id="call-install-progress-reconcile",
                idem="idem-install-progress-reconcile",
            )
            await self.service.decide_approval(approval["approval_id"], "allow_once")
            try:
                result = await asyncio.wait_for(task, timeout=1)
            except RuntimeError as exc:
                self.fail(f"durably completed install was downgraded by progress projection: {exc}")

        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            self.store.get_tool_call("call-install-progress-reconcile")["status"],
            "completed",
        )
        self.assertEqual(
            self.store.get_explore_review_for_turn(self.turn["turn_id"])["state"],
            "reviewing_adapter",
        )
        self.assertEqual(
            [
                event for event in self.store.list_events(self.turn["turn_id"])
                if event["type"] == "explore_installed"
            ],
            [],
        )

        first_replay = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-install-progress-reconcile",
            "author_install_adapter",
            {"artifact_ref": draft["artifact_ref"]},
            "idem-install-progress-reconcile",
        )
        second_replay = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-install-progress-reconcile",
            "author_install_adapter",
            {"artifact_ref": draft["artifact_ref"]},
            "idem-install-progress-reconcile",
        )
        installed_events = [
            event for event in self.store.list_events(self.turn["turn_id"])
            if event["type"] == "explore_installed"
        ]

        self.assertEqual(first_replay, result)
        self.assertEqual(second_replay, result)
        self.assertEqual(
            self.store.get_explore_review_for_turn(self.turn["turn_id"])["state"],
            "installed",
        )
        self.assertEqual(len(installed_events), 1)
        self.assertEqual(copy_adapter.call_count, 1)

    async def test_exact_replay_rejects_installed_destination_hash_mismatch(self):
        draft = await self._draft_valid_adapter("destination-mismatch-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-destination-mismatch",
            idem="idem-install-destination-mismatch",
        )
        await self.service.decide_approval(approval["approval_id"], "allow_once")
        await asyncio.wait_for(task, timeout=1)
        installed_script = self._runtime_adapter_dir("destination-mismatch-agent") / "scripts" / "export.js"
        installed_script.write_text("tampered", encoding="utf-8")

        with self.assertRaises(ArtifactHashMismatch):
            await self.service.execute_tool(
                self.turn["turn_id"],
                "call-install-destination-mismatch",
                "author_install_adapter",
                {"artifact_ref": draft["artifact_ref"]},
                "idem-install-destination-mismatch",
            )

        provenance = self.store.get_author_install_provenance(draft["artifact_ref"])
        self.assertEqual(provenance["state"], "conflict")
        self.assertEqual(installed_script.read_text(encoding="utf-8"), "tampered")

    async def test_install_adapter_rejects_allow_session_policy(self):
        draft = await self._draft_valid_adapter("session-policy-agent")
        task, approval = await self._start_install(draft)

        with self.assertRaisesRegex(ValueError, "allowed once"):
            await self.service.decide_approval(approval["approval_id"], "allow_session")
        self.assertFalse(task.done())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self._runtime_adapter_dir("session-policy-agent").exists())

    async def test_product_route_allow_once_wakes_install_waiter(self):
        draft = await self._draft_valid_adapter("product-allow-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-product-allow",
            idem="idem-install-product-allow",
        )

        decided = await self._decide_through_product_route(approval["approval_id"], "allow_once")
        result = await asyncio.wait_for(task, timeout=1)

        self.assertEqual(decided["decision"], "allow_once")
        self.assertEqual(result["output"]["adapter_id"], "product-allow-agent")
        self.assertEqual(result["output"]["content_hash"], approval["artifact_hash"])
        self.assertTrue(self._runtime_adapter_dir("product-allow-agent").exists())

    async def test_product_route_reject_fails_install_waiter(self):
        draft = await self._draft_valid_adapter("product-reject-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-product-reject",
            idem="idem-install-product-reject",
        )

        decided = await self._decide_through_product_route(approval["approval_id"], "reject")

        self.assertEqual(decided["decision"], "reject")
        with self.assertRaisesRegex(RuntimeError, "approval_rejected"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("product-reject-agent").exists())

    async def test_product_route_rejects_allow_session(self):
        draft = await self._draft_valid_adapter("product-session-policy-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-product-session-policy",
            idem="idem-install-product-session-policy",
        )

        with self.assertRaises(HTTPException) as ctx:
            await self._decide_through_product_route(approval["approval_id"], "allow_session")

        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("allowed once", str(ctx.exception.detail))
        self.assertFalse(task.done())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self._runtime_adapter_dir("product-session-policy-agent").exists())

    async def test_product_route_expired_install_approval_fails_waiter_without_installing(self):
        draft = await self._draft_valid_adapter("product-expired-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-product-expired",
            idem="idem-install-product-expired",
        )
        expired_at = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE agent_approvals SET expires_at=? WHERE approval_id=?",
                (expired_at, approval["approval_id"]),
            )
            conn.commit()

        with self.assertRaises(HTTPException) as raised:
            await self._decide_through_product_route(approval["approval_id"], "allow_once")

        self.assertEqual(raised.exception.status_code, 410)
        self.assertEqual(raised.exception.detail, "agent approval expired")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "expired")
        self.assertNotIn(approval["approval_id"], self.service._approval_waiters)
        with self.assertRaisesRegex(RuntimeError, "approval_expired"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("product-expired-agent").exists())

    async def test_cancel_turn_terminalizes_pending_install_approval_before_late_allow(self):
        draft = await self._draft_valid_adapter("product-cancel-agent")
        task, approval = await self._start_install(draft, call_id="call-install-product-cancel", idem="idem-install-product-cancel")

        cancelled = await self.service.cancel_turn(self.turn["turn_id"])

        self.assertEqual(cancelled["status"], "cancelled")
        self.assertNotIn(approval["approval_id"], self.service._approval_waiters)
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "cancelled")
        with self.assertRaises(ApprovalStateConflict):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        with self.assertRaisesRegex(RuntimeError, "user_cancelled"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("product-cancel-agent").exists())

    async def test_interrupt_turn_terminalizes_pending_install_approval_before_late_allow(self):
        draft = await self._draft_valid_adapter("product-interrupt-agent")
        task, approval = await self._start_install(draft, call_id="call-install-product-interrupt", idem="idem-install-product-interrupt")

        interrupted = await self.service.interrupt_turn(self.turn["turn_id"], "operator_stop")

        self.assertEqual(interrupted["status"], "interrupted")
        self.assertNotIn(approval["approval_id"], self.service._approval_waiters)
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "interrupted")
        with self.assertRaises(ApprovalStateConflict):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        with self.assertRaisesRegex(RuntimeError, "operator_stop"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("product-interrupt-agent").exists())

    async def test_startup_recovery_terminalizes_pending_install_approval_before_late_allow(self):
        draft = await self._draft_valid_adapter("product-recovered-agent")
        task, approval = await self._start_install(draft, call_id="call-install-product-recovered", idem="idem-install-product-recovered")

        recovered = await self.service.recover_interrupted_turns()

        self.assertEqual([item["turn_id"] for item in recovered], [self.turn["turn_id"]])
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "interrupted")
        self.assertNotIn(approval["approval_id"], self.service._approval_waiters)
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "interrupted")
        with self.assertRaises(ApprovalStateConflict):
            await self.service.decide_approval(approval["approval_id"], "allow_once")
        with self.assertRaisesRegex(RuntimeError, "backend_restarted"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("product-recovered-agent").exists())

    async def test_startup_recovery_retries_install_approval_cleanup_before_terminalizing_turn(self):
        draft = await self._draft_valid_adapter("product-recovery-retry-agent")
        task, approval = await self._start_install(
            draft,
            call_id="call-install-product-recovery-retry",
            idem="idem-install-product-recovery-retry",
        )

        with patch.object(
            self.service,
            "_terminalize_pending_adapter_install_approvals_for_turn",
            side_effect=RuntimeError("approval recovery persistence failed"),
        ):
            with self.assertRaisesRegex(RuntimeError, "approval recovery persistence failed"):
                await self.service.recover_interrupted_turns()

        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "awaiting_approval")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "pending")

        recovered = await self.service.recover_interrupted_turns()

        self.assertEqual([item["turn_id"] for item in recovered], [self.turn["turn_id"]])
        self.assertEqual(self.store.get_turn(self.turn["turn_id"])["status"], "interrupted")
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "interrupted")
        with self.assertRaisesRegex(RuntimeError, "backend_restarted"):
            await asyncio.wait_for(task, timeout=1)
        self.assertFalse(self._runtime_adapter_dir("product-recovery-retry-agent").exists())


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
        _authorize_solidify(self.service, self.store, self.session, self.turn, self.root)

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

    def _draft_from_current_turn(self, suffix: str) -> dict:
        return asyncio.run(
            self.service.execute_tool(
                self.turn["turn_id"],
                f"call-draft-{suffix}",
                "author_draft_adapter",
                {"files": {"manifest.yaml": _manifest(f"{suffix}-agent"), "scripts/export.js": "ok"}},
                f"idem-draft-{suffix}",
            )
        )["output"]

    def _new_authorized_turn(self, content: str) -> dict:
        turn = self.service.create_turn(
            self.session["session_id"], content, "编写", self.session["model_ref"],
        )
        _authorize_solidify(self.service, self.store, self.session, turn, self.root)
        return turn

    def test_draft_ref_persists_turn_and_review_provenance(self):
        draft = self._draft_from_current_turn("provenance")
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])

        ref = self.store.resolve_capability_ref(
            draft["artifact_ref"], self.session["session_id"], kind="author_artifact",
        )

        self.assertEqual(ref["payload"].get("turn_id"), self.turn["turn_id"])
        self.assertEqual(ref["payload"].get("review_id"), review["review_id"])

    def test_later_turn_in_same_session_cannot_validate_prior_turn_draft(self):
        draft = self._draft_from_current_turn("cross-turn-validate")
        later = self._new_authorized_turn("later validate")

        with self.assertRaisesRegex(PermissionError, "turn and review"):
            asyncio.run(
                self.service.execute_tool(
                    later["turn_id"],
                    "call-cross-turn-validate",
                    "author_validate_adapter",
                    {"artifact_ref": draft["artifact_ref"]},
                    "idem-cross-turn-validate",
                )
            )

    def test_later_turn_in_same_session_cannot_install_prior_turn_draft(self):
        draft = self._draft_from_current_turn("cross-turn-install")
        later = self._new_authorized_turn("later install")

        async def attempt_install():
            task = asyncio.create_task(self.service.execute_tool(
                later["turn_id"],
                "call-cross-turn-install",
                "author_install_adapter",
                {"artifact_ref": draft["artifact_ref"]},
                "idem-cross-turn-install",
            ))
            await asyncio.sleep(0.05)
            rejected = task.done()
            if not rejected:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            self.assertTrue(rejected, "cross-turn install must fail before approval")
            with self.assertRaisesRegex(PermissionError, "turn and review"):
                await task

        asyncio.run(attempt_install())

    def test_terminal_cleanup_uses_artifact_journal_when_draft_output_persistence_fails(self):
        original_complete = self.store.complete_tool_call

        def fail_draft_persistence(tool_call_id: str, output):
            if tool_call_id == "call-draft-persistence-failure":
                raise RuntimeError("draft output persistence failed")
            return original_complete(tool_call_id, output)

        with patch.object(self.store, "complete_tool_call", side_effect=fail_draft_persistence):
            with self.assertRaisesRegex(RuntimeError, "draft output persistence failed"):
                asyncio.run(
                    self.service.execute_tool(
                        self.turn["turn_id"],
                        "call-draft-persistence-failure",
                        "author_draft_adapter",
                        {"files": {"manifest.yaml": _manifest("journal-agent"), "scripts/export.js": "ok"}},
                        "idem-draft-persistence-failure",
                    )
                )

        artifact_parent = self.root / "agent-artifacts" / self.session["session_id"]
        self.assertTrue(any(artifact_parent.iterdir()))

        asyncio.run(self.service.finish_turn(
            FinishTurnCommand(self.turn["turn_id"], "failed", "draft_persistence_failed")
        ))

        self.assertFalse(any(artifact_parent.iterdir()))

    def test_terminal_cleanup_removes_owned_artifact_after_public_ref_expiry(self):
        draft = self._draft_from_current_turn("expired-ref")
        artifact_root = self.root / "agent-artifacts" / self.session["session_id"] / draft["artifact_id"]
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE agent_capability_refs SET expires_at=? WHERE capability_ref=?",
                ("2000-01-01T00:00:00+00:00", draft["artifact_ref"]),
            )

        asyncio.run(self.service.finish_turn(
            FinishTurnCommand(self.turn["turn_id"], "failed", "expired_ref_cleanup")
        ))

        self.assertFalse(artifact_root.exists())

    def test_service_passes_explicit_data_root_to_author_capabilities(self):
        global_root = self.root / "global-root"
        explicit_root = self.root / "explicit-root"
        store = AgentStore(explicit_root / "agent-runtime.db")
        self.addCleanup(store.close)
        service = AgentService(store, data_root=explicit_root, development_zone=True)
        self.addCleanup(service.close)
        session = service.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = service.create_turn(session["session_id"], "draft", "编写", session["model_ref"])
        _authorize_solidify(service, store, session, turn, explicit_root)
        with patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(global_root)}, clear=False):
            result = asyncio.run(
                service.execute_tool(
                    turn["turn_id"],
                    "call-explicit-root-draft",
                    "author_draft_adapter",
                    {"files": {"manifest.yaml": _manifest("explicit-root-agent"), "scripts/export.js": "ok"}},
                    "idem-explicit-root-draft",
                )
            )

        artifact_id = result["output"]["artifact_id"]
        self.assertTrue((explicit_root / "agent-artifacts" / session["session_id"] / artifact_id / "manifest.yaml").exists())
        self.assertFalse((global_root / "agent-artifacts" / session["session_id"] / artifact_id / "manifest.yaml").exists())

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


class AgentExploreChoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.env = patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(self.root)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.store.upsert_trust_profile(self.session["session_id"], default_trust_profile("developer_workspace", self.root))
        self.turn = self.service.create_turn(self.session["session_id"], "找不到现有脚本，探查页面", "编写", self.session["model_ref"])

    def _start_review(self, findings: dict | None = None):
        self.store.append_event_once(
            self.turn["turn_id"],
            "explore_binding_acquired",
            {"browser_binding_id": "bb-choice", "run_uid": f"explore:{self.turn['turn_id']}", "state": "active"},
            f"explore-binding-acquired:{self.turn['turn_id']}:bb-choice",
        )
        for index, tool_name in enumerate(("browser.observe", "knowledge.search", "scripts.search"), start=1):
            tool_call_id = f"call-explore-{index}"
            args = {
                "browser_binding_id": "bb-choice",
                "run_uid": f"explore:{self.turn['turn_id']}",
            } if tool_name == "browser.observe" else {}
            self.store.begin_tool_call(
                self.turn["turn_id"],
                tool_call_id,
                tool_name,
                args,
                f"idem-explore-{index}",
            )
            self.store.complete_tool_call(tool_call_id, {"ok": True, "result_count": 0})
        self.store.append_event_once(
            self.turn["turn_id"],
            "capability_match_summary",
            {
                "fit": "no_match",
                "matches": [],
                "summary": "未找到可复用脚本",
                "confirmed_after_tool_call_id": "call-explore-3",
            },
            f"capability-match:{self.turn['turn_id']}:no-match",
        )
        self.service.start_explore_review(
            self.turn["turn_id"],
            "call-explore-3",
            findings or {
                "target_summary": "未找到可复用脚本",
                "test_evidence": ["browser.observe", "knowledge.search", "scripts.search"],
            },
        )
        return self.store.get_explore_review_for_turn(self.turn["turn_id"])

    def test_no_match_emits_durable_review_then_one_off_completion_without_writing_files(self):
        review = self._start_review()
        event_types = [
            event["type"]
            for event in self.store.list_events(self.turn["turn_id"])
            if event["type"].startswith("explore_")
        ]
        self.assertIn("explore_binding_acquired", event_types)
        self.assertEqual(event_types[-3:], ["explore_started", "explore_findings", "explore_choice_required"])
        self.assertEqual(review["state"], "exploring")

        choice = self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "one_off"
        )

        self.assertEqual(choice["state"], "one_off_completed")
        self.assertFalse((self.root / "agent-artifacts").exists())
        self.assertFalse((self.root / "adapters").exists())

    def test_author_draft_is_rejected_after_one_off_choice(self):
        review = self._start_review()
        self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "one_off"
        )

        with self.assertRaisesRegex(PermissionError, "solidify"):
            asyncio.run(self.service.execute_tool(
                self.turn["turn_id"],
                "call-draft-after-one-off",
                "author_draft_adapter",
                {"files": {"manifest.yaml": _manifest("forbidden-one-off"), "scripts/export.js": "ok"}},
                "idem-draft-after-one-off",
            ))

        self.assertFalse((self.root / "agent-artifacts").exists())

    def test_author_draft_is_rejected_when_trust_downgrades_to_operator_safe(self):
        review = self._start_review()
        self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "solidify"
        )
        self.store.upsert_trust_profile(
            self.session["session_id"], default_trust_profile("operator_safe", self.root)
        )

        with self.assertRaisesRegex(PermissionError, "developer workspace trust"):
            asyncio.run(self.service.execute_tool(
                self.turn["turn_id"],
                "call-operator-safe-draft",
                "author_draft_adapter",
                {"files": {"manifest.yaml": _manifest("operator-safe"), "scripts/export.js": "ok"}},
                "idem-operator-safe-draft",
            ))

        self.assertFalse((self.root / "agent-artifacts").exists())

    def test_author_install_is_rejected_under_operator_safe_before_dispatch(self):
        review = self._start_review()
        self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "solidify"
        )
        self.store.upsert_trust_profile(
            self.session["session_id"], default_trust_profile("operator_safe", self.root)
        )

        with patch.object(
            self.service,
            "_install_adapter_with_approval",
            new=AsyncMock(return_value={"adapter_id": "must-not-install"}),
        ) as install:
            with self.assertRaisesRegex(PermissionError, "developer workspace trust"):
                asyncio.run(self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-operator-safe-install",
                    "author_install_adapter",
                    {"artifact_ref": "forbidden"},
                    "idem-operator-safe-install",
                ))
            install.assert_not_awaited()

    def test_solidify_choice_only_enters_draft_trajectory_inside_development_zone(self):
        review = self._start_review()
        choice = self.service.choose_explore_review(
            self.turn["turn_id"], self.session["session_id"], review["review_id"], "solidify"
        )

        self.assertEqual(choice["state"], "reviewing_adapter")
        self.assertEqual(choice["next_tool"], "author.draft_adapter")
        self.assertFalse((self.root / "agent-artifacts").exists())
        self.assertFalse((self.root / "adapters").exists())

        locked = AgentService(self.store, data_root=self.root, development_zone=False)
        self.addCleanup(locked.close)
        locked_session = locked.create_session("编写", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        locked_turn = locked.create_turn(locked_session["session_id"], "探查", "编写", locked_session["model_ref"])
        with self.assertRaises(PermissionError):
            locked.start_explore_review(locked_turn["turn_id"], "call-locked-explore", {})

    def test_explore_findings_redact_websocket_and_local_file_locations(self):
        review = self._start_review({
                "target_summary": "调试 ws://127.0.0.1:9222/devtools/page/a",
                "observed_constraints": [
                    "macOS 缓存位于 /tmp/crawshrimp-export.csv",
                    r"Windows 缓存位于 C:\Users\alice\export.csv",
                    "配置位于 /Users/alice/.crawshrimp-dev/chrome-profile",
                ],
            })

        rendered = json.dumps(review, ensure_ascii=False)
        self.assertNotIn("ws://", rendered)
        self.assertNotIn("/tmp/crawshrimp-export.csv", rendered)
        self.assertNotIn(r"C:\Users\alice\export.csv", rendered)
        self.assertNotIn("/Users/alice/.crawshrimp-dev/chrome-profile", rendered)


class AgentExploreNoMatchToolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.env = patch.dict(os.environ, {"CRAWSHRIMP_DATA": str(self.root)}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "找一个当前没有脚本的网页自动化任务",
            "auto",
            self.session["model_ref"],
        )

    async def test_scripts_search_no_match_waits_for_authoritative_ordered_evidence(self):
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=[]):
            result = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-search-no-match",
                "scripts_search",
                {"query": "一个完全不存在的站点自动化任务", "limit": 5},
                "idem-search-no-match",
            )

        self.assertEqual(result["output"]["result_count"], 0)
        review = self.store.get_explore_review_for_turn(self.turn["turn_id"])
        snapshot = self.service.onboarding_snapshot(self.turn["turn_id"])

        self.assertIsNone(review)
        self.assertFalse(snapshot["ready_for_review"])
        self.assertIn("explore_binding", snapshot["missing_steps"])
        self.assertIn("browser.observe", snapshot["missing_steps"])
        self.assertIn("knowledge.search", snapshot["missing_steps"])


if __name__ == "__main__":
    unittest.main()
