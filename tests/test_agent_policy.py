import tempfile
import unittest
from pathlib import Path

from core.agent.models import Risk
from core.agent.policy import AgentPolicy, canonical_args_hash, task_risk
from core.agent.store import AgentStore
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


if __name__ == "__main__":
    unittest.main()
