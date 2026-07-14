import unittest

from core.agent.tool_harness import (
    build_explore_author_skill,
    build_script_catalog_skill,
    orchestration_system_prompt,
    public_tool_definitions,
)
from core.agent.tool_registry import build_tool_specs


class AgentToolHarnessTests(unittest.TestCase):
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

    def test_development_zone_exposes_author_under_cap(self):
        tools = public_tool_definitions("auto", development_zone=True)
        names = {tool["name"] for tool in tools}
        self.assertIn("author_draft_adapter", names)
        self.assertIn("author_install_adapter", names)
        self.assertLessEqual(len(tools), 15)
        self.assertEqual(len(build_tool_specs("auto", development_zone=True)), 15)


if __name__ == "__main__":
    unittest.main()
