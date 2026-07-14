import unittest

from core.agent.tool_harness import (
    build_script_catalog_skill,
    orchestration_system_prompt,
    public_tool_definitions,
)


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

    def test_orchestration_prompt_includes_catalog_and_forbids_fake_shell(self):
        prompt = orchestration_system_prompt("auto", include_catalog=True)
        self.assertIn("scripts_search", prompt)
        self.assertIn("temu", prompt.lower())
        self.assertIn("禁止", prompt)
        skill = build_script_catalog_skill()
        self.assertIn("goods_data", skill)


if __name__ == "__main__":
    unittest.main()
