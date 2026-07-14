import tempfile
import unittest
from pathlib import Path

from core.agent.models import Risk
from core.agent.policy import (
    AgentPolicy,
    allows_session_grant,
    canonical_args_hash,
    effect_requires_approval,
    normalize_approval_preference,
    task_risk,
)
from core.agent.store import AgentStore
from core.agent.tool_registry import build_tool_specs, normalize_session_mode
from core.models import AdapterManifest, TaskDefinition


class AgentPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.policy = AgentPolicy(self.store, max_detail_rows=100)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_canonical_args_hash_is_stable_and_schema_bound(self):
        first = canonical_args_hash("browser.observe", 1, {"b": 2, "a": {"z": 1}})
        reordered = canonical_args_hash("browser.observe", 1, {"a": {"z": 1}, "b": 2})
        different_schema = canonical_args_hash("browser.observe", 2, {"b": 2, "a": {"z": 1}})

        self.assertEqual(first, reordered)
        self.assertNotEqual(first, different_schema)

    def test_missing_risk_defaults_to_most_conservative_dual_axis(self):
        risk = task_risk({})

        self.assertEqual(risk.effect_level, "remote_mutate")
        self.assertEqual(risk.egress_level, "business_detail")

    def test_declared_risk_is_validated(self):
        risk = task_risk({"risk": {"effect_level": "local_read", "egress_level": "metadata"}})

        self.assertEqual(risk, Risk(effect_level="local_read", egress_level="metadata"))

    def test_manifest_task_model_preserves_declared_risk_for_policy(self):
        manifest = AdapterManifest(
            id="orders",
            name="订单",
            entry_url="https://seller.example.com",
            tasks=[{
                "id": "submit_order",
                "name": "提交订单",
                "script": "submit-order.js",
                "risk": {"effect_level": "irreversible", "egress_level": "business_detail"},
            }],
        )
        task = manifest.tasks[0]

        self.assertEqual(task.model_dump()["risk"], {
            "effect_level": "irreversible",
            "egress_level": "business_detail",
        })
        self.assertEqual(task_risk(task), Risk(
            effect_level="irreversible",
            egress_level="business_detail",
        ))

    def test_manifest_task_model_rejects_unknown_risk_axis(self):
        with self.assertRaisesRegex(ValueError, "unsupported task risk effect_level"):
            TaskDefinition(
                id="submit_order",
                name="提交订单",
                script="submit-order.js",
                risk={"effect_level": "delete_everything", "egress_level": "business_detail"},
            )

    def test_business_detail_requires_approval_and_provider_switch_rechecks_egress(self):
        detail = self.policy.authorize_egress("turn-1", "1xm", "business_detail", row_count=50)
        self.assertFalse(detail.allowed)
        self.assertTrue(detail.requires_approval)
        self.assertIsNone(self.store.last_egress_provider("turn-1"))

        metadata = self.policy.authorize_egress("turn-1", "1xm", "metadata", row_count=50)
        self.assertTrue(metadata.allowed)
        self.assertFalse(metadata.requires_approval)
        self.assertEqual(self.store.last_egress_provider("turn-1"), "1xm")
        switched = self.policy.authorize_egress("turn-1", "custom_proxy", "business_detail", row_count=50)

        self.assertFalse(switched.allowed)
        self.assertTrue(switched.requires_approval)
        self.assertNotEqual(metadata.provider_id, switched.provider_id)

    def test_sensitive_and_oversized_business_detail_are_blocked(self):
        sensitive = self.policy.authorize_egress("turn-1", "1xm", "sensitive_forbidden", row_count=1)
        oversized = self.policy.authorize_egress("turn-1", "1xm", "business_detail", row_count=101)

        self.assertFalse(sensitive.allowed)
        self.assertFalse(sensitive.requires_approval)
        self.assertIn("sensitive", sensitive.reason)
        self.assertFalse(oversized.allowed)
        self.assertIn("row limit", oversized.reason)

    def test_authorize_egress_accepts_selected_fields_for_data_capabilities(self):
        decision = self.policy.authorize_egress(
            "turn-1",
            "1xm",
            "business_summary",
            row_count=2,
            fields=["sku", "sales"],
        )

        self.assertTrue(decision.allowed)
        self.assertEqual(decision.provider_id, "1xm")
        record = self.store.get_egress_provider("turn-1")
        self.assertEqual(record["fields"], ["sales", "sku"])

    def test_approval_preference_does_not_change_tool_surface(self):
        auto_ids = {tool.canonical_id for tool in build_tool_specs("auto")}
        ask_ids = {tool.canonical_id for tool in build_tool_specs("ask")}
        manual_ids = {tool.canonical_id for tool in build_tool_specs("manual")}
        legacy_ids = {tool.canonical_id for tool in build_tool_specs("执行")}
        unknown_ids = {tool.canonical_id for tool in build_tool_specs("totally-unknown")}

        self.assertEqual(auto_ids, ask_ids)
        self.assertEqual(auto_ids, manual_ids)
        self.assertEqual(auto_ids, legacy_ids)
        self.assertEqual(auto_ids, unknown_ids)
        self.assertIn("scripts.search", auto_ids)
        self.assertIn("browser.observe", auto_ids)
        self.assertNotIn("author.install_adapter", auto_ids)

    def test_approval_preference_tightens_effect_and_egress_rules(self):
        self.assertEqual(normalize_approval_preference("ask"), "ask")
        self.assertEqual(normalize_approval_preference("执行"), "auto")
        self.assertEqual(normalize_session_mode("garbage"), "auto")

        self.assertFalse(effect_requires_approval("local_read", "manual"))
        self.assertTrue(effect_requires_approval("local_write", "ask"))
        self.assertFalse(effect_requires_approval("local_write", "auto"))
        self.assertTrue(effect_requires_approval("remote_mutate", "auto"))
        self.assertTrue(allows_session_grant("auto"))
        self.assertFalse(allows_session_grant("manual"))

        summary_ask = self.policy.authorize_egress(
            "turn-ask",
            "1xm",
            "business_summary",
            row_count=2,
            approval_preference="ask",
        )
        self.assertFalse(summary_ask.allowed)
        self.assertTrue(summary_ask.requires_approval)

        metadata_manual = self.policy.authorize_egress(
            "turn-manual",
            "1xm",
            "metadata",
            row_count=1,
            approval_preference="manual",
        )
        self.assertFalse(metadata_manual.allowed)
        self.assertTrue(metadata_manual.requires_approval)


if __name__ == "__main__":
    unittest.main()
