import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import adapter_loader
from core.agent.capability_graph import CapabilityGraph
from core.agent.capabilities.script_profiles import build_script_capability_profile, profile_hash
from core.agent.capabilities.scripts import build_task_execution_snapshot
from core.agent.store import AgentStore
from core.agent.tool_harness import harness_for_tool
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


class AgentCapabilityGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = AgentStore(Path(self.temp_dir.name) / "agent-runtime.db")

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


if __name__ == "__main__":
    unittest.main()
