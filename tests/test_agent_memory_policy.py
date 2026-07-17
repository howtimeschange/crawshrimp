from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from core.agent.memory import OpsMemoryService, SensitiveMemoryRejected
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentIdempotencyConflict, AgentStore
from core.agent.trust import default_trust_profile


class AgentMemoryPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.memory = OpsMemoryService(self.store, self.session["session_id"])

    def test_remember_requires_fixed_scope_and_type(self):
        with self.assertRaises(ValueError):
            self.memory.remember("导出前先确认款号", scope="project", kind="workflow")
        with self.assertRaises(ValueError):
            self.memory.remember("导出前先确认款号", scope="workflow", kind="note")

    def test_remember_rejects_secret_path_runtime_and_redaction_material_before_store(self):
        for content in (
            "authorization: Bearer abc",
            "Bearer abc.def",
            "/Users/alice/export.xlsx",
            "C:\\Users\\alice\\private.pdf",
            "ws://127.0.0.1/devtools/page/target",
            "http://localhost:9222/json",
            "cookie=session",
            "已经是 [redacted] 的内容",
        ):
            with self.subTest(content=content):
                with self.assertRaises(SensitiveMemoryRejected):
                    self.memory.remember(content, scope="workflow", kind="workflow")

        self.assertEqual(self.store.list_memories(self.session["session_id"], include_deleted=True), [])

    def test_remember_allows_public_operational_knowledge(self):
        rows = [
            self.memory.remember("森马云盘导出要优先复用 batch_image_download。", scope="workflow", kind="workflow"),
            self.memory.remember("导出入口在页面右上角工具栏。", scope="page", kind="page_pattern"),
            self.memory.remember("款号字段含义是商品主款号。", scope="field", kind="field_knowledge"),
            self.memory.remember("adapter_id=semir-cloud-drive", scope="adapter", kind="workflow"),
        ]

        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row["trusted_for_side_effects"] for row in rows))

    def test_provenance_idempotency_and_confidence_trust_flag(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "森马云盘导出",
            "auto",
            self.session["model_ref"],
        )
        source_goal_id = f"goal:{turn['turn_id']}"
        source_review_id = f"review:{turn['turn_id']}"
        created = self.memory.remember(
            "森马云盘导出优先搜索 semir-cloud-drive adapter。",
            scope="workflow",
            kind="workflow",
            confidence=0.79,
            source_goal_id=source_goal_id,
            source_review_id=source_review_id,
            provenance={"source": "ops_review", "key": "semir-cloud-drive"},
            idempotency_key=f"memory:{source_review_id}:workflow:semir-cloud-drive",
        )
        repeated = self.memory.remember(
            "森马云盘导出优先搜索 semir-cloud-drive adapter。",
            scope="workflow",
            kind="workflow",
            confidence=0.79,
            source_goal_id=source_goal_id,
            source_review_id=source_review_id,
            provenance={"source": "ops_review", "key": "semir-cloud-drive"},
            idempotency_key=f"memory:{source_review_id}:workflow:semir-cloud-drive",
        )

        matches = self.memory.search("森马 semir-cloud-drive", limit=5)
        stored = self.store.get_memory(created["memory_id"])

        self.assertEqual(repeated["memory_id"], created["memory_id"])
        self.assertEqual(len(self.store.list_memories(self.session["session_id"], include_deleted=True)), 1)
        self.assertEqual(matches[0]["source_goal_id"], source_goal_id)
        self.assertEqual(matches[0]["source_review_id"], source_review_id)
        self.assertEqual(stored["provenance"], {"source": "ops_review", "key": "semir-cloud-drive"})
        self.assertNotIn("provenance", created)
        self.assertNotIn("provenance", repeated)
        self.assertNotIn("provenance", matches[0])
        self.assertNotIn("idempotency_key", matches[0])
        self.assertFalse(matches[0]["trusted_for_side_effects"])

        with self.assertRaises(AgentIdempotencyConflict):
            self.memory.remember(
                "森马云盘导出改用另一个 adapter。",
                scope="workflow",
                kind="workflow",
                confidence=0.79,
                source_goal_id=source_goal_id,
                source_review_id=source_review_id,
                provenance={"source": "ops_review", "key": "semir-cloud-drive"},
                idempotency_key=f"memory:{source_review_id}:workflow:semir-cloud-drive",
            )

    def test_review_created_memories_require_goal_and_review_ids(self):
        with self.assertRaises(ValueError):
            self.memory.remember(
                "森马云盘导出优先搜索 semir-cloud-drive adapter。",
                scope="workflow",
                kind="workflow",
                provenance={"source": "ops_review", "key": "semir-cloud-drive"},
                source_goal_id="goal-1",
            )

    def test_review_source_id_must_belong_to_session(self):
        other = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        other_turn = self.service.create_turn(other["session_id"], "其他任务", "auto", other["model_ref"])

        with self.assertRaises(ValueError):
            self.memory.remember(
                "森马云盘导出优先搜索 semir-cloud-drive adapter。",
                scope="workflow",
                kind="workflow",
                source_goal_id=f"goal:{other_turn['turn_id']}",
                source_review_id=f"review:{other_turn['turn_id']}",
                provenance={"source": "ops_review", "key": "semir-cloud-drive"},
            )

    def test_public_memory_tool_cannot_spoof_review_provenance(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "记住森马云盘导出规则",
            "auto",
            self.session["model_ref"],
        )
        self.store.upsert_trust_profile(self.session["session_id"], default_trust_profile("developer_workspace", self.root))

        with self.assertRaises(PermissionError):
            asyncio.run(self.service.execute_tool(
                turn["turn_id"],
                "call-spoof-memory",
                "memory_remember",
                {
                    "content": "森马云盘导出要优先复用 batch_image_download。",
                    "scope": "workflow",
                    "kind": "workflow",
                    "source_review_id": "review:other-turn",
                },
                "idem-spoof-memory",
            ))

    def test_remember_allows_public_runtime_and_binding_words(self):
        rows = [
            self.memory.remember("Agent Runtime Gateway 使用 SQLite 作为权威状态。", scope="workflow", kind="workflow"),
            self.memory.remember("adapter binding model 只描述适配器绑定关系。", scope="workflow", kind="workflow"),
            self.memory.remember("运行时策略说明可以公开沉淀。", scope="workflow", kind="workflow"),
        ]

        self.assertEqual(len(rows), 3)

    def test_remember_rejects_concrete_runtime_handles(self):
        for content in (
            "target_id=page-123",
            "runtime_generation=gen-456",
            "browser_binding_id=bb-private",
            "run_uid=explore-private",
            "output_ref=out-private",
            "raw target handle target:CDP-123",
        ):
            with self.subTest(content=content):
                with self.assertRaises(SensitiveMemoryRejected):
                    self.memory.remember(content, scope="workflow", kind="workflow")


if __name__ == "__main__":
    unittest.main()
