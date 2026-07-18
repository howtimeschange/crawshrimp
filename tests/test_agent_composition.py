from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore


class AgentCompositionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = AgentStore(self.root / "agent.db")
        self.addCleanup(self.store.close)
        self.service = AgentService(
            self.store,
            data_root=self.root,
            output_path_checker=lambda path: Path(path).resolve().is_relative_to(self.root.resolve()),
            development_zone=True,
        )
        self.addCleanup(self.service.close)
        self.session = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))

    def _make_output(self, session_id: str | None = None) -> dict:
        target = self.root / f"export-{session_id or self.session['session_id']}.json"
        target.write_text('[{"sku":"A","sales":8}]', encoding="utf-8")
        return self.store.save_output_ref(
            session_id or self.session["session_id"],
            str(target),
            {"kind": "json", "label": target.name, "adapter_id": "temu", "task_id": "goods_data"},
        )

    def test_continuation_requires_explicit_parent_goal_id(self):
        parent = self.service.create_turn(
            self.session["session_id"],
            "导出商品数据并分析结果",
            "auto",
            self.session["model_ref"],
        )
        parent_goal = self.store.get_latest_event(parent["turn_id"], "goal_identified")["payload"]["goal_id"]

        implicit = self.service.create_turn(
            self.session["session_id"],
            "继续分析刚才的结果",
            "auto",
            self.session["model_ref"],
        )
        implicit_goal = self.store.get_latest_event(implicit["turn_id"], "goal_identified")["payload"]
        self.assertEqual(implicit_goal.get("parent_goal_id", ""), "")

        explicit = self.service.create_turn(
            self.session["session_id"],
            "继续分析刚才的结果",
            "auto",
            self.session["model_ref"],
            parent_goal_id=parent_goal,
        )
        explicit_goal = self.store.get_latest_event(explicit["turn_id"], "goal_identified")["payload"]
        self.assertEqual(explicit_goal["parent_goal_id"], parent_goal)

    def test_plan_step_updated_reducer_replays_terminal_step_state(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "导出商品数据",
            "auto",
            self.session["model_ref"],
        )
        self.service.record_plan_step_update(
            turn["turn_id"],
            "scripts.run",
            "scripts.run",
            "running",
            tool_call_id="call-run",
        )
        self.service.record_plan_step_update(
            turn["turn_id"],
            "scripts.run",
            "scripts.run",
            "completed",
            tool_call_id="call-run",
            output_refs=["outref-safe"],
        )
        self.service.record_plan_step_update(
            turn["turn_id"],
            "scripts.run",
            "scripts.run",
            "running",
            tool_call_id="call-run-replay",
        )

        reduced = self.store.reduce_plan_steps(turn["turn_id"])

        self.assertEqual(reduced["scripts.run"]["status"], "completed")
        self.assertEqual(reduced["scripts.run"]["output_refs"], ["outref-safe"])

    def test_export_then_analysis_is_one_goal_with_evidence(self):
        turn = self.service.create_turn(
            self.session["session_id"],
            "导出商品数据并分析结果",
            "auto",
            self.session["model_ref"],
        )
        output_ref = self._make_output()["output_ref"]
        self.service.record_plan_step_update(
            turn["turn_id"],
            "scripts.run",
            "scripts.run",
            "completed",
            tool_call_id="call-run",
            output_refs=[output_ref],
        )
        self.store.begin_tool_call(turn["turn_id"], "call-run", "scripts.run", {}, "idem-run")
        self.store.complete_tool_call("call-run", {"result_files": [{"output_ref": output_ref}]})
        self.store.append_event_once(
            turn["turn_id"],
            "result_files",
            {"files": [{"output_ref": output_ref, "filename": "export.json", "kind": "json"}]},
            f"result-files:{turn['turn_id']}",
        )

        with patch(
            "core.agent.capabilities.data.DataCapabilities._authorize_egress",
            return_value=SimpleNamespace(allowed=True, requires_approval=False, reason=""),
        ):
            preview = asyncio.run(self.service.execute_tool(
                turn["turn_id"],
                "call-preview",
                "data_preview_table",
                {"output_ref": output_ref, "max_rows": 20},
                "idem-preview",
            ))
        self.assertEqual(preview["output"]["rows"], [{"sku": "A", "sales": 8}])
        self.service.record_plan_step_update(
            turn["turn_id"],
            "report",
            "",
            "completed",
            evidence_refs=[self.store.get_latest_event(turn["turn_id"], "toolchain_trace")["event_id"]],
            output_refs=[output_ref],
        )

        asyncio.run(self.service.settle_turn(turn["turn_id"], "completed"))

        steps = [
            item["step_id"]
            for item in self.store.reduce_plan_steps(turn["turn_id"]).values()
            if item["status"] == "completed"
        ]
        self.assertEqual(steps, ["scripts.run", "data.preview_table", "report"])
        review = self.store.get_latest_event(turn["turn_id"], "ops_review")
        self.assertTrue(review["payload"]["output_refs"])
        self.assertTrue(review["payload"]["evidence_refs"])

    def test_output_ref_cross_session_rejected_on_continuation(self):
        ref = self._make_output()["output_ref"]
        other = self.service.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = self.service.create_turn(other["session_id"], "继续分析 outref", "auto", other["model_ref"])

        with self.assertRaises(PermissionError):
            asyncio.run(self.service.execute_tool(
                turn["turn_id"],
                "call-cross-session",
                "data_preview_table",
                {"output_ref": ref},
                "idem-cross-session",
            ))

    def test_blocked_resume_does_not_repeat_completed_script(self):
        parent = self.service.create_turn(
            self.session["session_id"],
            "导出商品数据，后续继续分析",
            "auto",
            self.session["model_ref"],
        )
        parent_goal = self.store.get_latest_event(parent["turn_id"], "goal_identified")["payload"]["goal_id"]
        output_ref = self._make_output()["output_ref"]
        self.store.begin_tool_call(parent["turn_id"], "call-run-parent", "scripts.run", {}, "idem-run-parent")
        self.store.complete_tool_call("call-run-parent", {"result_files": [{"output_ref": output_ref}]})
        self.service.record_plan_step_update(
            parent["turn_id"],
            "scripts.run",
            "scripts.run",
            "completed",
            tool_call_id="call-run-parent",
            output_refs=[output_ref],
        )
        self.store.append_event_once(
            parent["turn_id"],
            "ops_review",
            {"outcome": "blocked", "output_refs": [output_ref]},
            f"blocked-review:{parent['turn_id']}",
        )

        child = self.service.create_turn(
            self.session["session_id"],
            "继续",
            "auto",
            self.session["model_ref"],
            parent_goal_id=parent_goal,
        )
        self.assertEqual(child["continuation_state"]["output_refs"], [output_ref])
        self.assertIn("scripts.run", child["continuation_state"]["completed_steps"])
        with patch(
            "core.agent.capabilities.data.DataCapabilities._authorize_egress",
            return_value=SimpleNamespace(allowed=True, requires_approval=False, reason=""),
        ):
            result = asyncio.run(self.service.execute_tool(
                child["turn_id"],
                "call-preview-child",
                "data_preview_table",
                {"output_ref": output_ref, "max_rows": 20},
                "idem-preview-child",
            ))

        run_calls = [
            *self.store.list_tool_calls_for_turn(parent["turn_id"]),
            *self.store.list_tool_calls_for_turn(child["turn_id"]),
        ]
        self.assertEqual(sum(call["tool_name"] == "scripts.run" for call in run_calls), 1)
        self.assertEqual(result["status"], "completed")


if __name__ == "__main__":
    unittest.main()
