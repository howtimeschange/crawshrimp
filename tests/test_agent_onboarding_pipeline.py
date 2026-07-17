import unittest

from core.agent.tool_harness import harness_for_tool, public_tool_definitions


class AgentOnboardingPipelineTests(unittest.TestCase):
    def test_browser_observe_schema_accepts_only_public_binding_refs(self):
        schema = harness_for_tool("browser.observe")["parameters"]

        self.assertEqual(
            set(schema["properties"]),
            {"browser_binding_id", "run_uid"},
        )
        self.assertFalse(schema.get("required"))

    def test_public_browser_observe_tool_does_not_expose_tab_fallbacks(self):
        tools = public_tool_definitions("auto", development_zone=False)
        observe = next(tool for tool in tools if tool["name"] == "browser_observe")

        properties = observe["parameters"]["properties"]
        self.assertIn("browser_binding_id", properties)
        self.assertIn("run_uid", properties)
        self.assertNotIn("current_tab_id", properties)
        self.assertNotIn("focused_binding_id", properties)


if __name__ == "__main__":
    unittest.main()
