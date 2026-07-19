import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.agent import tool_harness
from core.agent.tool_harness import (
    build_explore_author_skill,
    build_script_catalog_skill,
    orchestration_system_prompt,
    packaged_skill_catalog,
    public_tool_definitions,
)
from core.agent.tool_registry import build_tool_specs, canonical_id_for_wire


class AgentToolHarnessTests(unittest.TestCase):
    PRODUCT_SKILL_NAMES = {
        "general-agent-skill",
        "crawshrimp-probe-skill",
        "web-automation-skill",
        "crawshrimp-adapter-skill",
    }

    def test_public_tools_have_rich_schemas_not_empty_objects(self):
        tools = public_tool_definitions("auto", development_zone=False)
        by_name = {tool["name"]: tool for tool in tools}
        self.assertIn("scripts_search", by_name)
        search = by_name["scripts_search"]
        self.assertIn("ALWAYS call this first", search["description"])
        self.assertEqual(search["parameters"]["type"], "object")
        self.assertIn("query", search["parameters"]["properties"])
        self.assertIn("query", search["parameters"]["required"])

        run = by_name["scripts_run"]
        self.assertIn("capability_ref", run["parameters"]["properties"])
        self.assertIn("params", run["parameters"]["properties"])
        self.assertNotEqual(run["description"], "scripts.run")
        self.assertIn("built-in browser", run["description"])


    def test_orchestration_prompt_includes_catalog_and_forbids_fake_shell(self):
        prompt = orchestration_system_prompt("auto", include_catalog=True)
        self.assertIn("scripts_search", prompt)
        self.assertIn("temu", prompt.lower())
        self.assertIn("禁止", prompt)
        self.assertIn("流程1", prompt)
        self.assertIn("流程2", prompt)
        self.assertIn("流程3", prompt)
        self.assertIn("内置浏览器", prompt)
        self.assertIn("硬性工具闭环", prompt)
        self.assertIn("scripts_inspect", prompt)
        skill = build_script_catalog_skill()
        self.assertIn("goods_data", skill)

    def test_explore_author_skills_are_packaged(self):
        skill = build_explore_author_skill()
        self.assertIn("探查/编写", skill)
        self.assertIn("author_draft_adapter", skill)
        # At least one in-repo skill excerpt should load.
        self.assertTrue(
            "crawshrimp-probe-skill" in skill
            or "web-automation-skill" in skill
            or "crawshrimp-adapter-skill" in skill
        )

    def test_packaged_skill_catalog_is_bounded_and_preferred_over_source_tree(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            resource_root = Path(tmpdir) / "python-scripts"
            skills_root = resource_root / "skills"
            for name in self.PRODUCT_SKILL_NAMES:
                skill_dir = skills_root / name
                skill_dir.mkdir(parents=True, exist_ok=True)
                (skill_dir / "SKILL.md").write_text(f"# {name}\n", encoding="utf-8")

            catalog = packaged_skill_catalog(resource_root)
            self.assertEqual(set(catalog), self.PRODUCT_SKILL_NAMES)
            self.assertEqual(
                packaged_skill_catalog(resource_root / "../escape"),
                {},
            )

            with patch.dict(os.environ, {"CRAWSHRIMP_PYTHON_SCRIPTS_ROOT": str(resource_root)}):
                roots = tool_harness._skill_search_roots()
            self.assertEqual(roots, [skills_root.resolve()])

    def test_development_zone_exposes_author_under_cap(self):
        tools = public_tool_definitions("auto", development_zone=True)
        names = {tool["name"] for tool in tools}
        self.assertIn("author_draft_adapter", names)
        self.assertIn("author_install_adapter", names)
        self.assertGreaterEqual(len(tools), 15)
        self.assertEqual(len(build_tool_specs("auto", development_zone=True)), len(tools))

    def test_developer_workspace_exposes_workspace_and_shell_tools(self):
        profile = {"mode": "developer_workspace", "shell_policy": "allow_once"}
        tools = public_tool_definitions("auto", development_zone=True, trust_profile=profile)
        names = {tool["name"] for tool in tools}

        self.assertIn("workspace_read_file", names)
        self.assertIn("workspace_apply_patch", names)
        self.assertIn("workspace_write_file", names)
        self.assertIn("workspace_rollback", names)
        self.assertIn("shell_exec", names)
        self.assertIn("memory_remember", names)
        self.assertIn("memory_search", names)
        self.assertIn("schedules_create", names)
        self.assertIn("schedules_review", names)
        self.assertIn("heartbeat_check", names)
        self.assertGreater(len(tools), 15)
        by_name = {tool["name"]: tool for tool in tools}
        rollback = by_name["workspace_rollback"]
        self.assertEqual(rollback["parameters"]["required"], ["checkpoint_id"])
        self.assertFalse(rollback["parameters"]["additionalProperties"])
        self.assertEqual(canonical_id_for_wire("workspace_rollback"), "workspace.rollback")

    def test_schedule_patch_confirmed_schema_allows_first_phase_without_approval(self):
        profile = {"mode": "developer_workspace", "shell_policy": "allow_once"}
        tools = public_tool_definitions("auto", development_zone=True, trust_profile=profile)
        patch_tool = {tool["name"]: tool for tool in tools}["schedules_patch_confirmed"]

        self.assertEqual(patch_tool["parameters"]["required"], ["preview_id", "schedule_uid"])
        self.assertIn("approval_id", patch_tool["parameters"]["properties"])
        self.assertFalse(patch_tool["parameters"]["additionalProperties"])

    def test_developer_workspace_tool_wire_names_round_trip_to_canonical_ids(self):
        profile = {"mode": "developer_workspace", "shell_policy": "allow_once"}
        tools = build_tool_specs("auto", development_zone=True, trust_profile=profile)

        for tool in tools:
            with self.subTest(wire_name=tool.wire_name):
                self.assertEqual(canonical_id_for_wire(tool.wire_name), tool.canonical_id)

    def test_operator_safe_hides_shell_and_write_tools(self):
        profile = {"mode": "operator_safe", "shell_policy": "deny"}
        tools = public_tool_definitions("auto", development_zone=False, trust_profile=profile)
        names = {tool["name"] for tool in tools}

        self.assertNotIn("shell_exec", names)
        self.assertNotIn("workspace_write_file", names)
        self.assertIn("scripts_search", names)
        self.assertIn("memory_remember", names)
        self.assertIn("memory_search", names)
        self.assertIn("memory_forget", names)

    def test_orchestration_prompt_allows_gateway_shell_not_fake_shell(self):
        profile = {"mode": "developer_workspace", "shell_policy": "allow_once"}
        prompt = orchestration_system_prompt("auto", include_catalog=True, trust_profile=profile)

        self.assertIn("workspace_read_file", prompt)
        self.assertIn("shell_exec", prompt)
        self.assertIn("memory_search", prompt)
        self.assertIn("schedules_create", prompt)
        self.assertIn("shell_exec(background=true)", prompt)
        self.assertIn("只能通过 Gateway workspace/shell tools", prompt)
        self.assertNotIn("禁止：假装会用 shell/读写文件", prompt)


if __name__ == "__main__":
    unittest.main()
