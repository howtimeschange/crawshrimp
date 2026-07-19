"""Full-repo agent experiment: every installed script via search → inspect → run (mocked runtime).

Also solidifies dual capabilities:
  A) Script orchestration (catalog, params, browser expand, result files, analysis)
  B) Explore/author (packaged skills + C3 tools under development_zone)
"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator

from core import adapter_loader
from core.agent.capabilities.capability_atoms import task_to_capability_atom
from core.agent.capabilities import scripts as scripts_module
from core.agent.capabilities.script_profiles import build_script_capability_profile
from core.agent.capabilities.scripts import ScriptCapabilities, list_catalog_task_keys
from core.agent.catalog_matrix import default_params_from_schema, format_matrix_row, required_param_ids
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_harness import (
    build_explore_author_skill,
    build_script_catalog_skill,
    orchestration_system_prompt,
    public_tool_definitions,
)
from core.agent.tool_registry import build_tool_specs
from core.agent.trust import default_trust_profile


REPORT_PATH = Path(os.environ.get(
    "CRAWSHRIMP_AGENT_CATALOG_MATRIX_REPORT",
    str(Path(tempfile.gettempdir()) / "crawshrimp-agent-verification" / "2026-07-14-agent-full-catalog-matrix.json"),
))
L2_RUNNER_PATH = Path("scripts/agent-l2-experience-smoke.py")
L2_REPORT_SCHEMA_PATH = Path("docs/superpowers/verification/agent-l2-experience-report.schema.json")


def load_l2_runner():
    """Load the opt-in smoke runner without making the scripts directory a package."""
    if not L2_RUNNER_PATH.is_file():
        return None
    spec = importlib.util.spec_from_file_location("agent_l2_experience_smoke", L2_RUNNER_PATH)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manifest_get(obj: object, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _authorize_solidify_choice(service: AgentService, store: AgentStore, session: dict, turn: dict, root: Path) -> dict:
    store.upsert_trust_profile(session["session_id"], default_trust_profile("developer_workspace", root))
    suffix = turn["turn_id"]
    store.append_event_once(
        turn["turn_id"],
        "explore_binding_acquired",
        {"browser_binding_id": f"bb-{suffix}", "run_uid": f"explore:{suffix}", "state": "active"},
        f"explore-binding-acquired:{suffix}:catalog-matrix",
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
            "summary": "catalog matrix author test no match",
            "confirmed_after_tool_call_id": search_call_id,
        },
        f"capability-match:{suffix}:catalog-matrix",
    )
    service.record_onboarding_progress(turn["turn_id"])
    review = store.get_explore_review_for_turn(turn["turn_id"])
    service.choose_explore_review(turn["turn_id"], session["session_id"], review["review_id"], "solidify")
    return review


class FakeRuntimeBridge:
    def __init__(self):
        self.prepared = []
        self.dispatched = []
        self.status_by_run = {}
        self._seq = 0

    async def prepare_run(self, adapter_id, task_id, params, task_execution_fingerprint):
        self._seq += 1
        prepared_id = f"prepared-{self._seq}"
        payload = {
            "prepared_id": prepared_id,
            "adapter_id": adapter_id,
            "task_id": task_id,
            "params": params,
            "task_execution_fingerprint": task_execution_fingerprint,
            "task_run_id": self._seq,
            "run_uid": f"uid-{self._seq}",
            "browser_binding_id": f"bind-{self._seq}",
            "adapter_label": adapter_id,
            "task_label": task_id,
        }
        self.prepared.append(payload)
        return payload

    async def capture_approval_evidence(self, prepared_id):
        return {
            "evidence_hash": f"sha256:evidence-{prepared_id}",
            "artifact_hash": f"sha256:evidence-{prepared_id}",
            "url": "https://example.test/matrix",
            "captured_at": "2026-07-14T00:00:00+00:00",
        }

    async def dispatch_prepared_run(self, prepared_id):
        self.dispatched.append(prepared_id)
        run_id = f"instance::{prepared_id}"
        self.status_by_run[run_id] = "completed"
        return {
            "run_id": run_id,
            "run_uid": f"uid-{prepared_id}",
            "task_run_id": self._seq,
            "browser_binding_id": "bind-matrix",
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    async def wait_run_terminal(self, runtime_handle, timeout=None):
        return {
            "run_id": (runtime_handle or {}).get("run_id") or "run",
            "run_uid": (runtime_handle or {}).get("run_uid") or "",
            "task_run_id": (runtime_handle or {}).get("task_run_id") or self._seq,
            "status": "completed",
            "terminal": True,
            "success": True,
        }

    def get_run(self, run_id: str) -> dict:
        status = self.status_by_run.get(run_id, "completed")
        return {
            "run_id": run_id,
            "status": status,
            "terminal": True,
            "success": True,
            "live": {"status": status},
            "logs": ["matrix"],
        }

    async def cancel_prepared_run(self, prepared_id, status="cancelled", error=""):
        return {"ok": True}


class DualCapabilitySolidificationTests(unittest.TestCase):
    def test_script_orchestration_surface_and_prompt_closed_loop(self):
        tools = {t.canonical_id for t in build_tool_specs("auto", development_zone=False)}
        for needed in (
            "scripts.search",
            "scripts.inspect",
            "scripts.run",
            "scripts.get_run",
            "chrome.ensure_open",
            "data.list_outputs",
            "data.preview_table",
            "browser.observe",
            "knowledge.search",
        ):
            self.assertIn(needed, tools)
        prompt = orchestration_system_prompt("auto", include_catalog=True, include_explore_skills=True)
        self.assertIn("硬性工具闭环", prompt)
        self.assertIn("scripts_inspect", prompt)
        self.assertIn("capability_profile", prompt)
        self.assertIn("manifest", prompt.lower())
        self.assertIn("脚本文件", prompt)
        self.assertIn("不要只按脚本名称关键词", prompt)
        self.assertIn("流程1", prompt)
        self.assertIn("流程2", prompt)
        self.assertIn("流程3", prompt)
        catalog = build_script_catalog_skill()
        self.assertIn("temu", catalog.lower())
        self.assertIn("goods_data", catalog)

    def test_explore_author_skills_packaged_and_c3_tools_available(self):
        skill = build_explore_author_skill()
        self.assertIn("探查/编写", skill)
        self.assertTrue(
            "crawshrimp-probe-skill" in skill
            or "web-automation-skill" in skill
            or "crawshrimp-adapter-skill" in skill
        )
        tools = {t.canonical_id for t in build_tool_specs("auto", development_zone=True)}
        self.assertIn("author.draft_adapter", tools)
        self.assertIn("author.validate_adapter", tools)
        self.assertIn("author.install_adapter", tools)
        self.assertLessEqual(len(tools), 18)
        defs = public_tool_definitions("auto", development_zone=True)
        self.assertEqual(len(defs), len(tools))


class FullCatalogMatrixTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.bridge = FakeRuntimeBridge()
        self.out_dir = self.root / "outputs"
        self.out_dir.mkdir()
        self.service = AgentService(
            self.store,
            data_root=self.root,
            runtime_bridge=self.bridge,
            development_zone=True,
            output_path_checker=lambda path: str(Path(path).resolve()).startswith(str(self.out_dir.resolve())),
        )
        self.service.script_execution_snapshot_provider = (
            lambda adapter, task: scripts_module.build_task_execution_snapshot(adapter, task)
        )
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.service.create_turn(
            self.session["session_id"],
            "full catalog matrix",
            "auto",
            self.session["model_ref"],
        )
        self.adapters = list(adapter_loader.scan_all() or [])
        self.adapters_by_id = {
            str(_manifest_get(adapter, "id") or ""): adapter
            for adapter in self.adapters
        }
        self.catalog = list_catalog_task_keys()

    async def asyncTearDown(self):
        self.service.close()
        self.temp_dir.cleanup()

    async def _wait_for_approval(self, turn_id: str):
        for _ in range(100):
            approvals = [
                a for a in self.store.list_approvals_for_turn(turn_id) if a["state"] == "pending"
            ]
            if approvals:
                return approvals[-1]
            await asyncio.sleep(0.01)
        self.fail("timed out waiting for approval")

    async def test_full_catalog_l0_l1_matrix_and_write_report(self):
        """Exercise every catalog task: NL search hit + inspect + mocked run with default params."""
        self.assertGreaterEqual(len(self.catalog), 60)
        rows = []
        failures = []

        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=self.adapters):
            for index, row in enumerate(self.catalog):
                adapter_id = row["adapter_id"]
                task_id = row["task_id"]
                query = f"{adapter_id} {task_id} {row.get('task_name') or ''} {row.get('adapter_name') or ''}".strip()
                record = format_matrix_row(
                    adapter_id=adapter_id,
                    task_id=task_id,
                    adapter_name=row.get("adapter_name") or adapter_id,
                    task_name=row.get("task_name") or task_id,
                    phase="search",
                )
                adapter = self.adapters_by_id.get(adapter_id)
                task = next(
                    (
                        item
                        for item in (_manifest_get(adapter, "tasks", []) or [])
                        if str(_manifest_get(item, "id") or "") == task_id
                    ),
                    None,
                )
                if adapter is not None and task is not None:
                    atom = task_to_capability_atom(adapter, task)
                    profile = build_script_capability_profile(adapter, task)
                    record["capability_atom_ok"] = bool(
                        atom["platform_atoms"] and atom["action_atoms"] and atom["object_atoms"]
                    )
                    record["capability_id"] = atom["capability_id"]
                    record["capability_profile_ok"] = bool(
                        profile.get("purpose_summary")
                        and profile.get("supported_actions")
                        and profile.get("outputs")
                    )
                    self.assertNotIn("/Users/", json.dumps(profile, ensure_ascii=False))
                else:
                    record["capability_atom_ok"] = False
                    record["capability_profile_ok"] = False
                    record["capability_id"] = ""
                try:
                    search = await self.service.execute_tool(
                        self.turn["turn_id"],
                        f"call-search-{index}",
                        "scripts_search",
                        {"query": query, "limit": 12},
                        f"idem-search-{adapter_id}-{task_id}-{index}",
                    )
                    results = search["output"].get("results") or []
                    hit = any(
                        item.get("adapter_id") == adapter_id and item.get("task_id") == task_id
                        for item in results
                    )
                    # Truncated top list may omit lower-score exact matches when query is noisy;
                    # re-search with precise key if needed.
                    if not hit:
                        search = await self.service.execute_tool(
                            self.turn["turn_id"],
                            f"call-search-precise-{index}",
                            "scripts_search",
                            {"query": f"{adapter_id} {task_id}", "limit": 12},
                            f"idem-search-precise-{adapter_id}-{task_id}-{index}",
                        )
                        results = search["output"].get("results") or []
                        hit = any(
                            item.get("adapter_id") == adapter_id and item.get("task_id") == task_id
                            for item in results
                        )
                    if not hit:
                        raise AssertionError(
                            f"search miss for {adapter_id}/{task_id}; "
                            f"got={[ (r.get('adapter_id'), r.get('task_id')) for r in results[:8] ]}"
                        )
                    record["search_ok"] = True
                    record["phase"] = "inspect"

                    inspect = await self.service.execute_tool(
                        self.turn["turn_id"],
                        f"call-inspect-{index}",
                        "scripts_inspect",
                        {
                            "search_token": search["output"]["search_token"],
                            "adapter_id": adapter_id,
                            "task_id": task_id,
                        },
                        f"idem-inspect-{adapter_id}-{task_id}-{index}",
                    )
                    ref = inspect["output"].get("capability_ref")
                    if not ref:
                        raise AssertionError("missing capability_ref")
                    params_schema = inspect["output"].get("params") or []
                    inspected_profile = inspect["output"].get("capability_profile") or {}
                    record["capability_profile_ok"] = bool(
                        inspected_profile.get("purpose_summary")
                        and inspected_profile.get("supported_actions")
                        and inspected_profile.get("outputs")
                    )
                    record["capability_profile_hash"] = inspect["output"].get("profile_hash") or ""
                    record["required_params"] = required_param_ids(params_schema)
                    record["inspect_ok"] = True
                    record["phase"] = "run"

                    params = default_params_from_schema(params_schema)
                    pending = asyncio.create_task(
                        self.service.execute_tool(
                            self.turn["turn_id"],
                            f"call-run-{index}",
                            "scripts_run",
                            {"capability_ref": ref, "params": params},
                            f"idem-run-{adapter_id}-{task_id}-{index}",
                        )
                    )
                    approval = await self._wait_for_approval(self.turn["turn_id"])
                    # scripts.run should expand built-in browser panel
                    events = self.store.list_events(self.turn["turn_id"], 0)
                    expand_events = [
                        e for e in events
                        if (e.get("type") or e.get("event_type")) == "browser_workspace_request"
                    ]
                    self.assertTrue(expand_events, "scripts.run must request browser panel expand")

                    await self.service.decide_approval(approval["approval_id"], "allow_once")
                    result = await asyncio.wait_for(pending, timeout=5)
                    out = result.get("output") or {}
                    if not out.get("success") and not out.get("terminal"):
                        raise AssertionError(f"run not terminal success: {out}")
                    if not out.get("run_ref"):
                        raise AssertionError("missing run_ref")
                    record["run_ok"] = True
                    record["phase"] = "done"
                except Exception as exc:  # noqa: BLE001 - collect matrix
                    record["error"] = str(exc)
                    record["run_ok"] = False if record.get("inspect_ok") else None
                    failures.append(f"{adapter_id}:{task_id}: {exc}")
                rows.append(record)

        browser_workspace_request_count = sum(
            1
            for event in self.store.list_events(self.turn["turn_id"], 0)
            if (event.get("type") or event.get("event_type")) == "browser_workspace_request"
        )
        report = {
            "execution_kind": "fake_runtime",
            "catalog_size": len(self.catalog),
            "adapter_count": len({r["adapter_id"] for r in self.catalog}),
            "parameter_fixture_source": {
                "source": "declared_schema_matrix_fixture",
                "helper": "core.agent.catalog_matrix.default_params_from_schema",
                "synthetic_placeholder_prefix": "__agent_matrix__",
                "represents_user_experience": False,
            },
            "browser_workspace_request_count": browser_workspace_request_count,
            "l0_search_ok": sum(1 for r in rows if r["search_ok"]),
            "l0_inspect_ok": sum(1 for r in rows if r["inspect_ok"]),
            "l1_run_ok": sum(1 for r in rows if r.get("run_ok")),
            "failures": failures,
            "rows": rows,
            "capabilities": {
                "script_orchestration": True,
                "explore_author_skills": bool(build_explore_author_skill()),
                "development_zone_tools": [t.canonical_id for t in build_tool_specs("auto", True)],
            },
        }
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        fixture_source = report.get("parameter_fixture_source") or {}
        self.assertEqual(report.get("execution_kind"), "fake_runtime")
        self.assertEqual(fixture_source.get("source"), "declared_schema_matrix_fixture")
        self.assertFalse(fixture_source.get("represents_user_experience"))
        self.assertGreaterEqual(int(report.get("browser_workspace_request_count") or 0), len(self.catalog))
        self.assertEqual(report["l0_search_ok"], len(self.catalog), "L0 search incomplete:\n" + "\n".join(failures[:15]))
        self.assertEqual(report["l0_inspect_ok"], len(self.catalog), "L0 inspect incomplete:\n" + "\n".join(failures[:15]))
        self.assertEqual(report["l1_run_ok"], len(self.catalog), "L1 run incomplete:\n" + "\n".join(failures[:15]))
        self.assertFalse([row for row in rows if not row.get("capability_atom_ok")])
        self.assertFalse([row for row in rows if not row.get("capability_profile_ok")])
        self.assertEqual(failures, [], "matrix failures:\n" + "\n".join(failures[:25]))

    async def test_semir_cloud_drive_gold_path_with_required_params(self):
        with patch("core.agent.capabilities.scripts.adapter_loader.scan_all", return_value=self.adapters):
            search = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-semir-search",
                "scripts_search",
                {"query": "森马 云盘 图片下载 batch_image_download"},
                "idem-semir-search",
            )
            self.assertTrue(
                any(
                    r.get("adapter_id") == "semir-cloud-drive" and r.get("task_id") == "batch_image_download"
                    for r in search["output"]["results"]
                )
            )
            inspect = await self.service.execute_tool(
                self.turn["turn_id"],
                "call-semir-inspect",
                "scripts_inspect",
                {
                    "search_token": search["output"]["search_token"],
                    "adapter_id": "semir-cloud-drive",
                    "task_id": "batch_image_download",
                },
                "idem-semir-inspect",
            )
            params = default_params_from_schema(inspect["output"].get("params") or [])
            self.assertIn("cloud_path", params)
            self.assertIn("item_codes", params)
            pending = asyncio.create_task(
                self.service.execute_tool(
                    self.turn["turn_id"],
                    "call-semir-run",
                    "scripts_run",
                    {"capability_ref": inspect["output"]["capability_ref"], "params": params},
                    "idem-semir-run",
                )
            )
            approval = await self._wait_for_approval(self.turn["turn_id"])
            await self.service.decide_approval(approval["approval_id"], "allow_once")
            result = await asyncio.wait_for(pending, timeout=5)
            self.assertTrue(result["output"].get("success"))

    async def test_analysis_tools_available_after_output_registration(self):
        # Use JSON so summarize works without an Excel table_reader.
        sheet = self.out_dir / "matrix.json"
        sheet.write_text(
            json.dumps({"rows": [{"sku": "A1", "gmv": 10}, {"sku": "B2", "gmv": 20}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        with patch("core.data_sink.get_run", return_value={
            "id": 1,
            "adapter_id": "temu",
            "task_id": "goods_data",
            "run_uid": "uid-x",
            "output_files": json.dumps([str(sheet.resolve())]),
        }):
            collected = self.service._data_capabilities().collect_run_outputs(
                self.session["session_id"],
                task_run_id=1,
                adapter_id="temu",
                task_id="goods_data",
            )
        self.assertGreaterEqual(collected["count"], 1)
        output_ref = collected["outputs"][0]["output_ref"]
        listed = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-list-out",
            "data_list_outputs",
            {"limit": 20},
            "idem-list-out",
        )
        self.assertIn("outputs", listed["output"])
        summary = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-sum-out",
            "data_summarize_output",
            {"output_ref": output_ref},
            "idem-sum-out",
        )
        out = summary["output"]
        self.assertTrue(
            "fields" in out or "row_count" in out or out.get("requires_approval"),
            msg=str(out),
        )

    async def test_author_draft_validate_in_development_zone(self):
        _authorize_solidify_choice(self.service, self.store, self.session, self.turn, self.root)
        manifest = """
id: matrix-demo-adapter
name: Matrix Demo
version: 1.0.0
entry_url: https://example.test
tasks:
  - id: hello
    name: Hello
    script: scripts/hello.js
""".strip()
        draft = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-draft",
            "author_draft_adapter",
            {
                "files": {
                    "manifest.yaml": manifest,
                    "scripts/hello.js": ";(async () => ({ success: true, data: [] }))()",
                }
            },
            "idem-draft",
        )
        ref = draft["output"]["artifact_ref"]
        validated = await self.service.execute_tool(
            self.turn["turn_id"],
            "call-validate",
            "author_validate_adapter",
            {"artifact_ref": ref},
            "idem-validate",
        )
        self.assertTrue(validated["output"].get("valid") or "content_hash" in validated["output"] or "errors" in validated["output"])


class DefaultParamsHelperTests(unittest.TestCase):
    def test_required_text_gets_placeholder(self):
        schema = [
            {"id": "mode", "type": "radio", "default": "new", "options": [{"value": "new"}]},
            {"id": "cloud_path", "type": "text", "required": True},
            {"id": "item_codes", "type": "textarea", "required": True},
        ]
        params = default_params_from_schema(schema)
        self.assertEqual(params["mode"], "new")
        self.assertTrue(params["cloud_path"].startswith("__agent_matrix__"))
        self.assertTrue(params["item_codes"].startswith("__agent_matrix__"))


class L2ExperienceSmokeTests(unittest.TestCase):
    def test_l2_semir_missing_item_code_blocked_report_matches_schema(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        schema = json.loads(L2_REPORT_SCHEMA_PATH.read_text(encoding="utf-8"))

        result = runner.run_l2(
            profile_ready=True,
            allowlist=[],
            scenario="semir-planner-broker",
            item_code="",
        )

        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "item_code_required")
        Draft202012Validator(schema).validate(result)

    def test_l2_runner_blocks_missing_login_without_private_state_leakage(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(profile_ready=False, allowlist=["temu/goods_data"])
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "login_required")
        self.assertNotIn("chrome-profile", json.dumps(result, ensure_ascii=False))

    def test_local_gateway_client_sends_public_api_token_when_configured(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        seen_headers = {}

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _limit):
                return b'{"status":"ok","chrome":true}'

        def fake_urlopen(request, timeout=0):
            nonlocal seen_headers
            seen_headers = {key.lower(): value for key, value in request.header_items()}
            return FakeResponse()

        with patch.dict(os.environ, {"CRAWSHRIMP_API_TOKEN": "public-token"}, clear=False), \
                patch.object(runner, "urlopen", side_effect=fake_urlopen):
            client = runner.LocalGatewayClient(
                base_url="http://127.0.0.1:18766",
                session_id="session-l2",
                provider_id="1xm",
                model_id="gpt-5.6-terra",
            )
            self.assertEqual(client.health()["chrome"], True)

        self.assertEqual(seen_headers.get("X-crawshrimp-token".lower()), "public-token")

    def test_l2_local_client_uses_bounded_execution_timeout_for_scripts_run_transport(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        seen_timeouts = []

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _limit):
                return b'{"output":{"run_ref":"runref-success"}}'

        def fake_urlopen(_request, timeout=0):
            seen_timeouts.append(timeout)
            return FakeResponse()

        with patch.object(runner, "urlopen", side_effect=fake_urlopen):
            client = runner.LocalGatewayClient(
                base_url="http://127.0.0.1:18766",
                session_id="session-l2",
                provider_id="1xm",
                model_id="gpt-5.6-terra",
            )
            client.turn_id = "turn-l2"
            client.configure_execution_timeout(37.0)
            result = client.run("capability-ref", {"date_range": "7d"})

        self.assertEqual(result["output"]["run_ref"], "runref-success")
        self.assertEqual(seen_timeouts, [37.0])

    def test_l2_local_client_bounds_each_status_poll_by_remaining_terminal_timeout(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        seen_timeouts = []
        response_bodies = [
            b'{"output":{"run_ref":"runref-success","terminal":false}}',
            b'{"output":{"run_ref":"runref-success","terminal":true,"success":true}}',
        ]

        class FakeResponse:
            def __init__(self, body):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, _limit):
                return self.body

        def fake_urlopen(_request, timeout=0):
            seen_timeouts.append(timeout)
            return FakeResponse(response_bodies.pop(0))

        with patch.object(runner, "urlopen", side_effect=fake_urlopen):
            client = runner.LocalGatewayClient(
                base_url="http://127.0.0.1:18766",
                session_id="session-l2",
                provider_id="1xm",
                model_id="gpt-5.6-terra",
            )
            client.turn_id = "turn-l2"
            terminal = client.wait_run_terminal(
                "runref-success",
                timeout_seconds=0.25,
                poll_interval_seconds=0.001,
            )

        self.assertIs(terminal["output"]["terminal"], True)
        self.assertEqual(len(seen_timeouts), 2)
        self.assertTrue(all(0 < timeout <= 0.25 for timeout in seen_timeouts), seen_timeouts)

    def test_l2_runner_preflight_cannot_pass_without_independent_execute_opt_in(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        parameters = inspect.signature(runner.run_l2).parameters
        self.assertTrue(
            {"client", "session_id", "binding_id", "window_id", "execute"} <= set(parameters),
            "L2 runner must require an execute opt-in independent from environment preflight opt-in",
        )
        if not {"client", "session_id", "binding_id", "window_id", "execute"} <= set(parameters):
            return

        class RecordingClient:
            def __init__(self):
                self.calls = []

            def health(self):
                self.calls.append("health")
                return {"chrome": True, "runtime": {"profile_path": "/private/chrome-profile"}}

            def search(self, adapter_id, task_id):
                self.calls.append(f"search:{adapter_id}/{task_id}")
                return {"search_token": "search-private"}

            def inspect(self, search_token, adapter_id, task_id):
                self.calls.append(f"inspect:{adapter_id}/{task_id}")
                return {"capability_ref": "capability-private"}

            def media_bootstrap(self, binding_id):
                self.calls.append("media_bootstrap")
                return {"target_generation": 7, "browser_ws_url": "ws://private-cdp"}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                self.calls.append(f"request_control:{viewport_revision}")
                return {"lease_id": "lease-private", "state": "active"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                self.calls.append("release_control")
                return {"state": "released"}

        client = RecordingClient()
        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(
                profile_ready=True,
                allowlist=["temu/goods_data"],
                client=client,
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                execute=False,
            )
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "execute_opt_in_required")
        self.assertEqual(result["execution_kind"], "local_chrome")
        self.assertEqual(
            client.calls,
            [
                "health",
                "search:temu/goods_data",
                "inspect:temu/goods_data",
                "media_bootstrap",
                "request_control:7",
                "release_control",
            ],
        )
        self.assertNotIn("private", json.dumps(result, ensure_ascii=False))
        self.assertNotIn("ws://", json.dumps(result, ensure_ascii=False))

    def test_l2_runner_execute_opt_in_without_scripts_run_cannot_pass(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)

        class PreflightOnlyClient:
            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(
                profile_ready=True,
                allowlist=["temu/goods_data"],
                client=PreflightOnlyClient(),
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                execute=True,
            )

        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "scripts_run_unavailable")

    def test_l2_runner_rejects_nonterminal_failed_and_timed_out_runs(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)

        class ExecutionClient:
            def __init__(self, terminal=None, wait_error=None):
                self.terminal = terminal
                self.wait_error = wait_error
                self.calls = []

            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                self.calls.append(("scripts.run", capability_ref, params))
                return {"run_ref": "run-ref"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                self.calls.append(("wait", run_ref, timeout_seconds, poll_interval_seconds))
                if self.wait_error:
                    raise self.wait_error
                return self.terminal

        cases = [
            ("nonterminal", {"status": "running", "terminal": False, "success": False}, None, "run_not_terminal"),
            ("failed", {"status": "failed", "terminal": True, "success": False}, None, "run_failed"),
            ("timeout", None, TimeoutError("bounded fake timeout"), "run_timeout"),
        ]
        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            for label, terminal, wait_error, reason in cases:
                with self.subTest(label=label):
                    client = ExecutionClient(terminal=terminal, wait_error=wait_error)
                    result = runner.run_l2(
                        profile_ready=True,
                        allowlist=["temu/goods_data"],
                        client=client,
                        session_id="session-l2",
                        binding_id="bb_l2",
                        window_id="window-l2",
                        execute=True,
                        terminal_timeout_seconds=0.05,
                    )
                    self.assertEqual(result["status"], "blocked")
                    self.assertEqual(result["reason"], reason)
                    self.assertTrue(any(call[0] == "scripts.run" for call in client.calls))

    def test_l2_runner_rejects_terminal_success_without_result_files(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)

        class EmptyResultClient:
            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                return {"run_ref": "run-ref"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                return {
                    "status": "completed",
                    "terminal": True,
                    "success": True,
                    "result_files": [],
                }

        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(
                profile_ready=True,
                allowlist=["temu/goods_data"],
                client=EmptyResultClient(),
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                execute=True,
            )

        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "result_files_missing")

    def test_l2_runner_requires_execution_event_evidence_before_pass(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)

        class MissingEventsClient:
            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                return {"run_ref": "run-ref"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                return {
                    "status": "completed",
                    "terminal": True,
                    "success": True,
                    "result_files": [{"sanitized_name": "result.xlsx", "output_ref": "out-result"}],
                }

            def events(self):
                return {"events": []}

        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(
                profile_ready=True,
                allowlist=["temu/goods_data"],
                client=MissingEventsClient(),
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                execute=True,
            )

        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "missing_required_l2_events")

    def test_l2_runner_pass_requires_run_artifacts_events_and_emits_only_sanitized_evidence(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)
        schema = json.loads(L2_REPORT_SCHEMA_PATH.read_text(encoding="utf-8"))

        class SuccessfulClient:
            def __init__(self):
                self.run_params = None
                self.execution_timeout_seconds = None

            def configure_execution_timeout(self, timeout_seconds):
                self.execution_timeout_seconds = timeout_seconds

            def health(self):
                return {"chrome": True, "profile_path": "/private/chrome-profile"}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7, "browser_ws_url": "ws://private-cdp"}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                self.run_params = params
                return {"run_ref": "runref-success"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                return {
                    "status": "succeeded",
                    "terminal": True,
                    "success": True,
                    "result_files": [{
                        "output_ref": "outref-abcdefgh",
                        "filename": "goods.xlsx",
                        "label": "商品数据",
                        "kind": "spreadsheet",
                        "size_bytes": 128,
                        "path": "/private/results/goods.xlsx",
                        "download_url": "https://private.example/results/goods.xlsx",
                    }],
                }

            def events(self):
                return {"events": [
                    {"type": "approval_required"},
                    {"type": "browser_workspace_request"},
                    {"type": "result_files"},
                ]}

        client = SuccessfulClient()
        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(
                profile_ready=True,
                allowlist=["temu/goods_data"],
                client=client,
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                execute=True,
                task_params={"temu/goods_data": {"date_range": "7d"}},
                terminal_timeout_seconds=37.0,
            )

        self.assertEqual(result["status"], "passed")
        self.assertEqual(client.run_params, {"date_range": "7d"})
        self.assertEqual(client.execution_timeout_seconds, 37.0)
        evidence = result["execution_evidence"]
        self.assertIs(evidence["execute_opt_in"], True)
        self.assertIs(evidence["scripts_run_called"], True)
        self.assertEqual(evidence["runs"][0]["run_ref"], "runref-success")
        self.assertEqual(evidence["runs"][0]["terminal_status"], "completed")
        self.assertEqual(evidence["runs"][0]["result_files"], [{
            "output_ref": "outref-abcdefgh",
            "filename": "goods.xlsx",
            "kind": "spreadsheet",
            "size_bytes": 128,
        }])
        self.assertEqual(
            set(evidence["required_events"]),
            {"approval_required", "browser_workspace", "result_files"},
        )
        serialized = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("/private", serialized)
        self.assertNotIn("ws://", serialized)
        self.assertNotIn("download_url", serialized)
        Draft202012Validator(schema).validate(result)

    def test_l2_runner_rejects_unrecognized_success_status_without_leaking_it(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)

        class InvalidStatusClient:
            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                return {"run_ref": "runref-success"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                return {
                    "status": "completed-/private/secret",
                    "terminal": True,
                    "success": True,
                    "result_files": [{"output_ref": "outref-abcdefgh", "filename": "goods.xlsx"}],
                }

            def events(self):
                return {"events": [
                    {"type": "approval_required"},
                    {"type": "browser_workspace_request"},
                    {"type": "result_files"},
                ]}

        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            result = runner.run_l2(
                profile_ready=True,
                allowlist=["temu/goods_data"],
                client=InvalidStatusClient(),
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                execute=True,
            )

        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["reason"], "run_status_invalid")
        self.assertNotIn("private", json.dumps(result, ensure_ascii=False))
        runner.validate_l2_report(result)

    def test_l2_cli_requires_explicit_execute_and_bounded_json_task_params(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)
        parse_task_params_json = getattr(runner, "parse_task_params_json", None)
        self.assertTrue(callable(parse_task_params_json), "L2 CLI must parse bounded JSON task parameters")
        if not callable(parse_task_params_json):
            return

        payload = '{"temu/goods_data":{"date_range":"7d"}}'
        self.assertEqual(parse_task_params_json(payload), {"temu/goods_data": {"date_range": "7d"}})
        with self.assertRaisesRegex(runner.L2RunnerError, "task_params_invalid"):
            parse_task_params_json('{"temu/goods_data":{"value":"' + ("x" * (runner.MAX_TASK_PARAMS_BYTES + 1)) + '"}}')

        args = runner.parse_args([
            "--allow", "temu/goods_data",
            "--profile-ready",
            "--execute",
            "--task-params-json", payload,
            "--terminal-timeout-seconds", "30",
            "--session-id", "session-l2",
            "--binding-id", "bb_l2",
            "--window-id", "window-l2",
        ])
        self.assertIs(args.execute, True)
        self.assertEqual(args.task_params_json, payload)
        self.assertEqual(args.terminal_timeout_seconds, 30.0)

    def test_l2_local_client_calls_scripts_run_and_polls_scripts_get_run_to_terminal(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)
        client = runner.LocalGatewayClient(
            base_url="http://127.0.0.1:18766",
            session_id="session-l2",
            provider_id="1xm",
            model_id="gpt-5.6-terra",
        )
        calls = []
        statuses = [
            {"output": {"run_ref": "runref-success", "status": "running", "terminal": False}},
            {"output": {
                "run_ref": "runref-success",
                "status": "completed",
                "terminal": True,
                "success": True,
                "result_files": [{"output_ref": "outref-abcdefgh", "filename": "goods.xlsx"}],
            }},
        ]

        def fake_execute_tool(name, args, **_kwargs):
            calls.append((name, args))
            if name == "scripts_run":
                return {"output": {"run_ref": "runref-success"}}
            return statuses.pop(0)

        client._execute_tool = fake_execute_tool
        self.assertEqual(
            client.run("capability-ref", {"date_range": "7d"}),
            {"output": {"run_ref": "runref-success"}},
        )
        terminal = client.wait_run_terminal(
            "runref-success",
            timeout_seconds=1,
            poll_interval_seconds=0.001,
        )

        self.assertIs(terminal["output"]["terminal"], True)
        self.assertEqual(calls, [
            ("scripts_run", {"capability_ref": "capability-ref", "params": {"date_range": "7d"}}),
            ("scripts_get_run", {"run_ref": "runref-success"}),
            ("scripts_get_run", {"run_ref": "runref-success"}),
        ])

    def test_l2_report_writer_validates_schema_before_creating_file(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner)
        invalid_pass = {
            "status": "passed",
            "outcome": "passed",
            "execution_kind": "local_chrome",
            "checks": ["preflight"],
            "checked_tasks": ["temu/goods_data"],
            "resume_required": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "l2-report.json"
            with self.assertRaisesRegex(ValueError, "schema"):
                runner._write_report(report_path, invalid_pass)
            self.assertFalse(report_path.exists())

    def test_l2_runner_semir_planner_broker_requires_named_events(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")

        class ScenarioClient:
            def __init__(self, events):
                self._events = events

            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                return {"run_ref": "runref-semir"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                return {
                    "status": "completed",
                    "terminal": True,
                    "success": True,
                    "result_files": [{"output_ref": "outref-abcdefgh", "filename": "semir.xlsx"}],
                }

            def events(self):
                return {"events": [{"type": item} for item in self._events]}

        required = "intent_plan,capability_match,approval_required,browser_workspace,result_files"
        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            passed = runner.run_l2(
                profile_ready=True,
                allowlist=[],
                client=ScenarioClient(required.split(",")),
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                scenario="semir-planner-broker",
                item_code="208326102205",
                require_events=required,
                execute=True,
                task_params={"semir-cloud-drive/batch_image_download": {"item_codes": "208326102205"}},
            )
            blocked = runner.run_l2(
                profile_ready=True,
                allowlist=[],
                client=ScenarioClient(["intent_plan", "capability_match"]),
                session_id="session-l2",
                binding_id="bb_l2",
                window_id="window-l2",
                scenario="semir-planner-broker",
                item_code="208326102205",
                require_events=required,
                execute=True,
                task_params={"semir-cloud-drive/batch_image_download": {"item_codes": "208326102205"}},
            )

        self.assertEqual(passed["status"], "passed")
        self.assertIn("semir-cloud-drive/batch_image_download", passed["checked_tasks"])
        self.assertIn("required_events", passed["checks"])
        self.assertEqual(blocked["status"], "blocked")
        self.assertIn("missing_required_l2_events", blocked["reason"])
        self.assertNotIn("private", json.dumps(blocked, ensure_ascii=False))

    def test_l2_runner_semir_planner_broker_reports_match_schema(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        schema = json.loads(L2_REPORT_SCHEMA_PATH.read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)

        class ScenarioClient:
            def __init__(self, events):
                self._events = events

            def health(self):
                return {"chrome": True}

            def search(self, adapter_id, task_id):
                return {"search_token": "search-token"}

            def inspect(self, search_token, adapter_id, task_id):
                return {"capability_ref": "capability-ref"}

            def media_bootstrap(self, binding_id):
                return {"target_generation": 7}

            def request_control(self, binding_id, session_id, window_id, viewport_revision):
                return {"lease_id": "lease-id"}

            def release_control(self, lease_id, binding_id, session_id, window_id):
                return {"state": "released"}

            def run(self, capability_ref, params):
                return {"run_ref": "runref-semir"}

            def wait_run_terminal(self, run_ref, *, timeout_seconds, poll_interval_seconds):
                return {
                    "status": "completed",
                    "terminal": True,
                    "success": True,
                    "result_files": [{"output_ref": "outref-abcdefgh", "filename": "semir.xlsx"}],
                }

            def events(self):
                return {"events": [{"type": item} for item in self._events]}

        required = "intent_plan,capability_match,approval_required,browser_workspace,result_files"
        with patch.dict(os.environ, {"CRAWSHRIMP_AGENT_L2": "1"}, clear=False):
            reports = [
                runner.run_l2(
                    profile_ready=True,
                    allowlist=[],
                    client=ScenarioClient(required.split(",")),
                    session_id="session-l2",
                    binding_id="bb_l2",
                    window_id="window-l2",
                    scenario="semir-planner-broker",
                    item_code="208326102205",
                    require_events=required,
                    execute=True,
                    task_params={"semir-cloud-drive/batch_image_download": {"item_codes": "208326102205"}},
                ),
                runner.run_l2(
                    profile_ready=True,
                    allowlist=[],
                    client=ScenarioClient(["intent_plan", "capability_match"]),
                    session_id="session-l2",
                    binding_id="bb_l2",
                    window_id="window-l2",
                    scenario="semir-planner-broker",
                    item_code="208326102205",
                    require_events=required,
                    execute=True,
                    task_params={"semir-cloud-drive/batch_image_download": {"item_codes": "208326102205"}},
                ),
            ]

        for report in reports:
            validator.validate(report)

    def test_l2_local_client_reads_required_events_from_existing_ui_turn(self):
        runner = load_l2_runner()
        self.assertIsNotNone(runner, "Task 8 requires scripts/agent-l2-experience-smoke.py")
        client = runner.LocalGatewayClient(
            base_url="http://127.0.0.1:18766",
            session_id="session-l2",
            provider_id="1xm",
            model_id="gpt-5.6-terra",
            events_turn_id="turn-ui-events",
        )
        calls = []

        def fake_request(method, path, payload=None, *, main_token=False):
            calls.append((method, path, payload, main_token))
            return {"events": [{"type": "intent_plan"}]}

        client._request = fake_request

        self.assertEqual(client.events(), {"events": [{"type": "intent_plan"}]})
        self.assertEqual(calls, [("GET", "/agent/turns/turn-ui-events/events", None, False)])
        self.assertEqual(client.turn_id, "")


if __name__ == "__main__":
    unittest.main()
