import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import adapter_loader
from core.agent.capability_graph import CapabilityGraph
from core.agent.goals import classify_goal
from core.agent.capabilities.script_profiles import build_script_capability_profile, profile_hash
from core.agent.capabilities.scripts import build_task_execution_snapshot
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.tool_harness import harness_for_tool
from core.agent.models import ModelRef
from core.models import AdapterManifest, TaskDefinition


def _adapter_with_tasks(*task_ids: str) -> AdapterManifest:
    return AdapterManifest(
        id="catalog-test",
        name="Catalog Test",
        version="1.0.0",
        entry_url="https://seller.example.test/",
        tasks=[
            TaskDefinition(
                id=task_id,
                name=f"Task {task_id}",
                description=f"Export {task_id} data",
                script=f"{task_id}.js",
                entry_url=f"https://seller.example.test/{task_id}",
                browser_workspace=True,
                risk={"effect_level": "local_write", "egress_level": "business_detail"},
            )
            for task_id in task_ids
        ],
    )


def _catalog_node(
    capability_id: str,
    *,
    platform: str = "semir-cloud-drive",
    platform_aliases: list[str] | None = None,
    actions: list[str] | None = None,
    object_types: list[str] | None = None,
    outputs: list[str] | None = None,
    reliability_score: float = 0.5,
) -> dict:
    return {
        "capability_id": capability_id,
        "source": "adapter_task",
        "adapter_id": platform,
        "task_id": capability_id.rsplit("/", 1)[-1],
        "title": capability_id,
        "platform": platform,
        "platform_aliases": platform_aliases or [platform],
        "domains": ["data_export"],
        "object_types": object_types or [],
        "actions": actions or [],
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
        "output_schema": {"outputs": [{"type": item} for item in (outputs or [])]},
        "browser_required": True,
        "risk_profile": {"level": "L2", "effect_level": "local_write", "egress_level": "business_detail"},
        "prerequisites": [],
        "evidence_examples": [],
        "profile_hash": f"profile-{capability_id}",
        "node_hash": f"node-{capability_id}",
        "execution_fingerprint": "",
        "available": True,
        "availability_reason": "",
        "reliability_score": reliability_score,
        "updated_at": "",
    }


class AgentCapabilityGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = AgentStore(Path(self.temp_dir.name) / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=Path(self.temp_dir.name))

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_refresh_covers_live_script_catalog_and_platform_tools(self):
        adapters = list(adapter_loader.scan_all())
        graph = CapabilityGraph(self.store, adapters=adapters)

        nodes = graph.refresh()

        script_nodes = [node for node in nodes if node["source"] == "adapter_task"]
        expected_tasks = sum(len(adapter.tasks or []) for adapter in adapters)
        self.assertEqual(len(script_nodes), expected_tasks)
        capability_ids = {node["capability_id"] for node in nodes}
        self.assertIn("tool:browser.observe", capability_ids)
        self.assertIn("tool:data.preview_table", capability_ids)
        self.assertIn("tool:workspace.apply_patch", capability_ids)
        self.assertTrue(all(node["profile_hash"] for node in nodes))
        self.assertTrue(all(node["node_hash"] for node in nodes))
        self.assertEqual(nodes, graph.list_nodes(limit=len(nodes)))

        public_payload = json.dumps(nodes, ensure_ascii=False)
        for private_key in ("manifest_path", "script_source", "target_id", "websocket_url"):
            self.assertNotIn(private_key, public_payload)

    def test_refresh_is_stable_and_replaces_removed_rows(self):
        graph = CapabilityGraph(self.store, adapters=[_adapter_with_tasks("alpha", "beta")])

        first = graph.refresh()
        second = graph.refresh()

        self.assertEqual(
            [(row["capability_id"], row["profile_hash"]) for row in first],
            [(row["capability_id"], row["profile_hash"]) for row in second],
        )

        graph.adapters = [_adapter_with_tasks("alpha")]
        replaced = graph.refresh()
        replaced_ids = {row["capability_id"] for row in replaced}
        self.assertIn("script:catalog-test/alpha", replaced_ids)
        self.assertNotIn("script:catalog-test/beta", replaced_ids)

    def test_refresh_preserves_learned_reliability_and_real_tool_schema(self):
        graph = CapabilityGraph(self.store, adapters=[_adapter_with_tasks("alpha")])
        first = graph.refresh()
        alpha = next(row for row in first if row["capability_id"] == "script:catalog-test/alpha")
        first_revision = graph.catalog_revision()
        self.assertEqual(alpha["reliability_score"], 0.5)
        self.assertEqual(graph.get_node(alpha["capability_id"]), alpha)
        self.store.update_capability_reliability(alpha["capability_id"], 0.42)
        self.assertNotEqual(graph.catalog_revision(), first_revision)

        refreshed = graph.refresh()

        refreshed_alpha = next(row for row in refreshed if row["capability_id"] == alpha["capability_id"])
        self.assertEqual(refreshed_alpha["reliability_score"], 0.42)
        self.assertEqual(refreshed_alpha["updated_at"], alpha["updated_at"])
        patch_tool = next(row for row in refreshed if row["capability_id"] == "tool:workspace.apply_patch")
        self.assertEqual(
            patch_tool["input_schema"],
            harness_for_tool("workspace.apply_patch")["parameters"],
        )
        rollback_tool = next(row for row in refreshed if row["capability_id"] == "tool:workspace.rollback")
        self.assertEqual(rollback_tool["risk_profile"]["effect_level"], "local_write")
        self.assertEqual(rollback_tool["risk_profile"]["egress_level"], "sensitive_forbidden")
        self.assertTrue(rollback_tool["risk_profile"]["requires_approval"])
        self.assertEqual(
            rollback_tool["input_schema"],
            harness_for_tool("workspace.rollback")["parameters"],
        )

    def test_script_input_schema_preserves_param_constraints(self):
        adapter = AdapterManifest(
            id="catalog-params",
            name="Catalog Params",
            entry_url="https://seller.example.test/",
            tasks=[
                TaskDefinition(
                    id="export",
                    name="Export",
                    script="export.js",
                    params=[
                        {"id": "limit", "type": "number", "label": "Limit", "required": True, "min": 1, "max": 10, "step": 1},
                        {"id": "range", "type": "date_range", "label": "Range", "required": True},
                        {"id": "week_span", "type": "week_range", "label": "Week span"},
                        {"id": "month_span", "type": "month_range", "label": "Month span"},
                        {"id": "mode", "type": "select", "label": "Mode", "options": [{"value": "all", "label": "All"}]},
                        {"id": "lines", "type": "line_list", "label": "Lines"},
                        {"id": "checks", "type": "checkbox", "label": "Checks"},
                        {"id": "input_file", "type": "file_excel", "label": "Input file"},
                        {"id": "images", "type": "file_images", "label": "Images"},
                        {"id": "pdfs", "type": "file_pdf", "label": "PDFs"},
                    ],
                )
            ],
        )

        node = next(
            row
            for row in CapabilityGraph(self.store, adapters=[adapter], tool_specs=[]).refresh()
            if row["capability_id"] == "script:catalog-params/export"
        )
        properties = node["input_schema"]["properties"]
        snapshot = build_task_execution_snapshot(adapter, adapter.tasks[0])
        inspect_profile = build_script_capability_profile(
            adapter,
            adapter.tasks[0],
            manifest_sha256=snapshot.manifest_sha256,
        )

        self.assertEqual(node["profile_hash"], profile_hash(inspect_profile))
        self.assertEqual(node["execution_fingerprint"], snapshot.fingerprint)
        self.assertEqual(properties["limit"]["type"], "number")
        self.assertEqual(properties["limit"]["minimum"], 1)
        self.assertEqual(properties["limit"]["maximum"], 10)
        self.assertEqual(properties["range"]["type"], "object")
        self.assertEqual(properties["range"]["required"], ["start", "end"])
        self.assertEqual(properties["week_span"]["type"], "string")
        self.assertEqual(properties["month_span"]["type"], "string")
        self.assertEqual(properties["mode"]["enum"], ["all"])
        self.assertEqual(properties["lines"]["type"], "string")
        self.assertEqual(properties["checks"], {
            "type": "array",
            "title": "Checks",
            "x-crawshrimp-param-type": "checkbox",
            "items": {"type": "string"},
        })
        self.assertEqual(properties["input_file"]["type"], "string")
        self.assertEqual(properties["input_file"]["x-crawshrimp-gateway-value"], "attachment_id")
        self.assertEqual(properties["images"]["type"], "object")
        self.assertEqual(properties["images"]["properties"]["paths"]["type"], "array")
        self.assertEqual(properties["pdfs"]["type"], "object")
        self.assertEqual(node["platform_aliases"], ["catalog-params", "Catalog Params"])
        self.assertEqual(node["domains"], ["web_automation", "data_export"])

    def test_undeclared_script_risk_is_conservative_and_consistent(self):
        adapter = AdapterManifest(
            id="catalog-risk",
            name="Catalog Risk",
            entry_url="https://seller.example.test/",
            tasks=[TaskDefinition(id="unknown", name="Unknown", script="unknown.js")],
        )

        node = CapabilityGraph(self.store, adapters=[adapter], tool_specs=[]).refresh()[0]

        self.assertEqual(node["risk_profile"], {
            "level": "L3",
            "effect_level": "remote_mutate",
            "egress_level": "business_detail",
        })

    def test_disabled_adapter_is_catalogued_but_unavailable(self):
        adapter = _adapter_with_tasks("alpha")
        snapshot = build_task_execution_snapshot(adapter, adapter.tasks[0])
        with (
            patch("core.agent.capability_graph.adapter_loader.get_adapter_dir", return_value=Path("/virtual/adapter")),
            patch("core.agent.capability_graph.adapter_loader.is_enabled", return_value=False),
            patch("core.agent.capability_graph.capture_installed_task_execution_snapshot", return_value=snapshot),
        ):
            node = CapabilityGraph(self.store, adapters=[adapter], tool_specs=[]).refresh()[0]

        self.assertFalse(node["available"])
        self.assertEqual(node["availability_reason"], "adapter_disabled")
        self.assertIn("adapter_disabled", node["prerequisites"])

    def test_catalog_survives_store_reopen(self):
        graph = CapabilityGraph(self.store, adapters=[_adapter_with_tasks("alpha")])
        expected = graph.refresh()
        self.store.close()

        reopened = AgentStore(Path(self.temp_dir.name) / "agent-runtime.db")
        self.store = reopened

        self.assertEqual(expected, CapabilityGraph(reopened).list_nodes(limit=len(expected)))

    def test_match_uses_platform_action_object_output_then_reliability(self):
        adapter = AdapterManifest(
            id="semir-cloud-drive",
            name="森马云盘",
            version="1.0.0",
            entry_url="https://semir.example.test/",
            tasks=[
                TaskDefinition(
                    id="batch_image_download",
                    name="批量下载商品图",
                    description="按款号搜索并下载商品图片文件夹",
                    script="download.js",
                    browser_workspace=True,
                    risk={"effect_level": "local_write", "egress_level": "business_detail"},
                )
            ],
        )
        graph = CapabilityGraph(self.store, adapters=[adapter], tool_specs=[])
        graph.refresh()

        match = graph.match({
            "target_platforms": ["森马云盘"],
            "target_objects": ["image_folder"],
            "desired_outcome": "下载款号 208326102205 的模拍原图",
            "success_criteria": ["输出图片文件夹"],
        })

        self.assertEqual(match["fit"], "fully_satisfies")
        self.assertGreater(match["confidence"], 0)
        self.assertEqual(match["matches"][0]["capability_id"], "script:semir-cloud-drive/batch_image_download")
        self.assertEqual(match["matches"][0]["label"], "批量下载商品图")
        self.assertIn("download", match["matches"][0]["matched_actions"])
        self.assertEqual(match["matches"][0]["risk_summary"]["level"], "L2")
        self.assertFalse(match["requires_approval"])
        self.assertEqual(match["missing_capabilities"], [])

    def test_match_never_lets_keyword_score_override_platform_mismatch(self):
        graph = CapabilityGraph(self.store, adapters=[_adapter_with_tasks("alpha")], tool_specs=[])
        graph.refresh()

        match = graph.match({
            "target_platforms": ["temu"],
            "target_objects": ["product"],
            "desired_outcome": "导出 Temu 商品数据，alpha 关键词很多也不能越过平台不匹配",
            "success_criteria": ["导出表格"],
        })

        self.assertEqual(match["fit"], "no_match")
        self.assertEqual(match["matches"], [])
        self.assertIn("temu", match["missing_capabilities"])

    def test_match_routes_temu_goods_traffic_export_to_temu_capability(self):
        self.store.replace_capability_catalog([
            _catalog_node(
                "script:aliexpress-ops-assistant/deal_analysis",
                platform="aliexpress-ops-assistant",
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
            ),
            _catalog_node(
                "script:temu/goods_traffic_list",
                platform="temu",
                platform_aliases=["temu", "Temu 运营助手"],
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
            ),
        ])

        match = CapabilityGraph(self.store).match(classify_goal("导出 Temu 近7天商品流量"))

        self.assertEqual(match["matches"][0]["capability_id"], "script:temu/goods_traffic_list")
        self.assertEqual(match["matches"][0]["matched_platforms"], ["temu"])

    def test_match_ignores_export_and_spreadsheet_signals_inside_an_explicit_prohibition(self):
        self.store.replace_capability_catalog([
            _catalog_node(
                "script:temu/goods_data",
                platform="temu",
                platform_aliases=["temu", "Temu 运营助手"],
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
            ),
        ])

        match = CapabilityGraph(self.store).match(classify_goal(
            "打开 Temu 商家中心登录页，只等待我操作，不要执行数据导出。",
        ))

        self.assertEqual(match["matches"][0]["matched_platforms"], ["temu"])
        self.assertEqual(match["matches"][0]["matched_actions"], [])
        self.assertEqual(match["matches"][0]["matched_outputs"], [])
        self.assertNotIn("export", match["summary"])
        self.assertNotIn("spreadsheet", match["summary"])

    def test_match_prefers_goods_traffic_list_over_other_temu_exports(self):
        self.store.replace_capability_catalog([
            _catalog_node(
                "script:temu/activity_data",
                platform="temu",
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
            ),
            _catalog_node(
                "script:temu/goods_traffic_detail",
                platform="temu",
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
            ),
            _catalog_node(
                "script:temu/goods_traffic_list",
                platform="temu",
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
            ),
        ])

        match = CapabilityGraph(self.store).match(classify_goal("导出 Temu 近7天商品流量"))

        self.assertEqual(match["matches"][0]["capability_id"], "script:temu/goods_traffic_list")
        self.assertIn("任务匹配", match["matches"][0]["reason"])

    def test_match_is_partial_when_requested_object_or_output_is_missing(self):
        self.store.replace_capability_catalog([
            _catalog_node(
                "script:semir-cloud-drive/export_products",
                platform_aliases=["森马云盘"],
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
                reliability_score=0.99,
            )
        ])

        match = CapabilityGraph(self.store).match({
            "target_platforms": ["森马云盘"],
            "actions": ["export"],
            "target_objects": ["image_folder"],
            "desired_outcome": "导出图片文件夹",
            "success_criteria": ["输出 file_folder"],
        })

        self.assertEqual(match["fit"], "partially_satisfies")
        self.assertEqual(match["matches"][0]["capability_id"], "script:semir-cloud-drive/export_products")
        self.assertIn("image_folder", match["missing_capabilities"])
        self.assertIn("file_folder", match["missing_capabilities"])

    def test_match_with_no_requested_dimension_does_not_select_by_reliability(self):
        self.store.replace_capability_catalog([
            _catalog_node(
                "script:semir-cloud-drive/export_products",
                platform_aliases=["森马云盘"],
                actions=["export"],
                object_types=["product"],
                outputs=["spreadsheet"],
                reliability_score=0.99,
            )
        ])

        match = CapabilityGraph(self.store).match({"desired_outcome": "帮我处理一下"})

        self.assertEqual(match["fit"], "no_match")
        self.assertEqual(match["matches"], [])

    def test_unknown_page_onboarding_cannot_fully_match_a_cross_platform_export(self):
        self.store.replace_capability_catalog([
            _catalog_node(
                "script:amazon-ops-assistant/amazon_label_batch_process",
                platform="amazon-ops-assistant",
                actions=["export"],
                object_types=["page", "table"],
                outputs=["spreadsheet"],
                reliability_score=0.99,
            )
        ])

        match = CapabilityGraph(self.store).match(classify_goal("这个页面以后要能自动导出"))

        self.assertNotEqual(match["fit"], "fully_satisfies")
        self.assertEqual(match["matches"], [])
        self.assertIn("页面", match["summary"])

    def test_match_is_persisted_as_public_gateway_summary(self):
        turn = self.service.create_turn(
            self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"),
        )

        event = self.service.ensure_capability_match(turn["turn_id"])
        second = self.service.ensure_capability_match(turn["turn_id"])
        rendered = json.dumps(event["payload"], ensure_ascii=False)

        self.assertEqual(event["event_id"], second["event_id"])
        self.assertEqual(event["type"], "capability_match_summary")
        self.assertEqual(event["payload"]["kind"], "capability_match_summary")
        self.assertEqual(event["payload"]["trace_id"], f"trace:capability:{turn['turn_id']}")
        self.assertIn(event["payload"]["fit"], {"fully_satisfies", "partially_satisfies", "no_match"})
        self.assertNotIn("target_id", rendered)
        self.assertNotIn("input_schema", rendered)
        self.assertNotIn("prerequisites", rendered)
        self.assertNotIn("execution_fingerprint", rendered)
        self.assertNotIn("node_hash", rendered)

    def test_worker_cannot_forge_gateway_owned_lifecycle_events(self):
        turn = self.service.create_turn(
            self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))["session_id"],
            "导出 Temu 数据",
            "auto",
            ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"),
        )
        token = self.service.issue_worker_token(turn["turn_id"], "test-worker")["token"]

        for event_type in (
            "goal_identified",
            "plan_created",
            "skill_selected",
            "reasoning_summary",
            "toolchain_trace",
            "capability_match_summary",
            "evidence_chain",
            "ops_review",
            "explore_started",
            "explore_findings",
            "explore_choice_required",
            "explore_choice_resolved",
            "explore_one_off_completed",
            "explore_adapter_drafted",
            "explore_adapter_validated",
            "explore_installed",
            "explore_binding_acquired",
            "explore_binding_released",
            "explore_binding_release_blocked",
        ):
            with self.subTest(event_type=event_type):
                with self.assertRaises(PermissionError):
                    self.service.append_worker_event(turn["turn_id"], token, {
                        "event_id": f"forged-{event_type}",
                        "type": event_type,
                        "payload": {"kind": event_type, "target_id": "private-target"},
                    })
                persisted_ids = {
                    event["event_id"] for event in self.store.list_events(turn["turn_id"])
                }
                public_ids = {
                    event["event_id"] for event in self.service.list_events(turn["turn_id"])
                }
                self.assertNotIn(f"forged-{event_type}", persisted_ids)
                self.assertNotIn(f"forged-{event_type}", public_ids)

        legacy = self.service.append_worker_event(turn["turn_id"], token, {
            "event_id": "legacy-capability-match-progress",
            "type": "capability_match",
            "payload": {"status": "running"},
        })
        self.assertEqual(legacy["type"], "capability_match")


if __name__ == "__main__":
    unittest.main()
