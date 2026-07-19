import unittest

from core.agent.goals import classify_goal
from core.agent.skills import select_skills
from core.agent.public_trace import public_reasoning_summary, redact_public


class AgentGoalsSkillsTraceTests(unittest.TestCase):
    def test_platform_export_goal_keeps_the_named_platform_for_capability_matching(self):
        goal = classify_goal("导出 Temu 近7天商品流量")

        self.assertEqual(goal["target_platforms"], ["temu"])
        self.assertEqual(goal["target_topics"], ["goods_traffic_list"])

    def test_onboarding_goal_selects_general_and_web_skills(self):
        goal = classify_goal("这个页面以后要能自动导出")
        skills = select_skills(goal)
        names = [skill["name"] for skill in skills]

        self.assertEqual(goal["domain"], "onboarding")
        self.assertEqual(goal["desired_outcome"], "solidify_export_capability")
        self.assertIn("general-agent-skill", names)
        self.assertIn("web-onboarding-skill", names)
        self.assertIn("crawshrimp-adapter-skill", names)

    def test_shell_goal_selects_general_agent_skill(self):
        goal = classify_goal("帮我跑一下测试并修复失败")
        skills = select_skills(goal)

        self.assertEqual(goal["domain"], "workspace")
        self.assertIn("general-agent-skill", [skill["name"] for skill in skills])

    def test_public_reasoning_summary_is_safe(self):
        summary = public_reasoning_summary(
            {"domain": "onboarding", "user_text": "这个页面以后要能自动导出"},
            [{"name": "general-agent-skill"}, {"name": "web-onboarding-skill"}],
            {"steps": ["observe", "search", "review"]},
        )

        self.assertEqual(summary["kind"], "reasoning_summary")
        self.assertIn("onboarding", summary["summary"])
        self.assertNotIn("system prompt", str(summary).lower())

    def test_public_trace_redacts_paths_and_tokens(self):
        trace = redact_public({
            "tool_call_id": "call-1",
            "tool_name": "shell.exec",
            "input": {"cwd": "/Users/xingyicheng/project", "token": "secret"},
            "output": "/Users/xingyicheng/project ok",
        })

        self.assertEqual(trace["tool_name"], "shell.exec")
        self.assertNotIn("/Users/xingyicheng", str(trace))
        self.assertNotIn("secret", str(trace))


if __name__ == "__main__":
    unittest.main()
