import json
import unittest

from core.agent.event_dto import public_agent_event


class AgentLifecycleEventDtoTests(unittest.TestCase):
    def test_product_lifecycle_events_use_dedicated_public_allowlist(self):
        event = public_agent_event({
            "event_id": "event-1",
            "turn_id": "turn-1",
            "sequence": 1,
            "type": "toolchain_trace",
            "payload": {
                "trace_id": "trace-1",
                "goal_id": "goal-1",
                "kind": "toolchain_trace",
                "title": "工具执行轨迹",
                "summary": "读取 /Users/alice/.env token=private",
                "items": [{
                    "item_id": "call-1",
                    "canonical_tool": "knowledge.search",
                    "status": "completed",
                    "safe_args_summary": {"query": "cookie=private"},
                    "provider_payload": {"hidden": True},
                }],
                "system_prompt": "hidden",
            },
        })
        rendered = json.dumps(event, ensure_ascii=False)
        self.assertEqual(event["payload"]["trace_id"], "trace-1")
        self.assertEqual(event["payload"]["items"][0]["canonical_tool"], "knowledge.search")
        self.assertEqual(event["payload"]["items"][0]["safe_args_summary"]["query"], "cookie=[redacted]")
        self.assertIn("toolchain_trace", rendered)
        self.assertNotIn("/Users/alice", rendered)
        self.assertNotIn("private", rendered)
        self.assertNotIn("provider_payload", rendered)
        self.assertNotIn("system_prompt", rendered)


if __name__ == "__main__":
    unittest.main()
