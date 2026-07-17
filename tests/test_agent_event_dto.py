import json
import unittest

from core.agent.event_dto import public_agent_event


class AgentLifecycleEventDtoTests(unittest.TestCase):
    def test_explore_choices_keep_only_safe_backend_decisions_and_boolean_availability(self):
        event = public_agent_event({
            "event_id": "event-explore-choice",
            "turn_id": "turn-1",
            "type": "explore_choice_required",
            "payload": {
                "review_id": "review-1",
                "choices": ["one_off", "reuse", "solidify", "../private"],
                "solidify_available": True,
                "trust_mode": "developer_workspace",
            },
        })

        self.assertEqual(event["payload"]["choices"], ["one_off", "solidify"])
        self.assertIs(event["payload"]["solidify_available"], True)
        self.assertNotIn("trust_mode", event["payload"])

        malformed = public_agent_event({
            "type": "explore_choice_required",
            "payload": {
                "review_id": "review-malformed",
                "choices": ["solidify"],
                "solidify_available": "true",
            },
        })
        self.assertNotIn("solidify_available", malformed["payload"])

    def test_explore_binding_events_keep_public_ids_and_drop_private_browser_fields(self):
        cases = [
            ("file:///Users/alice/private.html?token=x", ""),
            ("/Users/alice/private.html?token=x", ""),
            ("https://user:pass@example.test/a?token=x#cookie", "https://example.test/a"),
            ("ws://127.0.0.1/private", ""),
            ("wss://example.test/private", ""),
            ("cdp://target/private", ""),
            ("data:text/html,secret", ""),
            ("javascript:alert(1)", ""),
            ("chrome://settings", ""),
            ("about:blank", ""),
            ("https://seller.example.test/page", "https://seller.example.test/page"),
        ]
        for raw_url, expected_url in cases:
            with self.subTest(raw_url=raw_url):
                event = public_agent_event({
                    "event_id": "event-explore-binding",
                    "turn_id": "turn-1",
                    "sequence": 4,
                    "type": "explore_binding_released",
                    "payload": {
                        "browser_binding_id": "bb_public",
                        "run_uid": "explore:turn-1",
                        "state": "released",
                        "url": raw_url,
                        "title": "Seller",
                        "target_id": "target-private",
                        "owner": "turn-1",
                        "runtime_generation": "g1",
                        "webSocketDebuggerUrl": "ws://private",
                        "provider_payload": {"api_key": "sk-private"},
                    },
                })

                self.assertEqual(event["payload"]["browser_binding_id"], "bb_public")
                self.assertEqual(event["payload"]["run_uid"], "explore:turn-1")
                self.assertEqual(event["payload"]["state"], "released")
                self.assertEqual(event["payload"]["title"], "Seller")
                if expected_url:
                    self.assertEqual(event["payload"]["url"], expected_url)
                else:
                    self.assertNotIn("url", event["payload"])
                self.assertNotIn("target_id", event["payload"])
                self.assertNotIn("owner", event["payload"])
                self.assertNotIn("runtime_generation", event["payload"])
                rendered = json.dumps(event)
                self.assertNotIn("target-private", rendered)
                self.assertNotIn("secret", rendered)
                self.assertNotIn("token", rendered)
                self.assertNotIn("cookie", rendered)
                self.assertNotIn("provider_payload", rendered)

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

    def test_capability_match_summary_keeps_only_public_match_fields(self):
        event = public_agent_event({
            "event_id": "event-match",
            "turn_id": "turn-1",
            "sequence": 2,
            "type": "capability_match_summary",
            "payload": {
                "trace_id": "trace:capability:turn-1",
                "session_id": "session-1",
                "turn_id": "turn-1",
                "goal_id": "goal-1",
                "kind": "capability_match_summary",
                "title": "现有能力匹配",
                "summary": "已匹配导出能力",
                "fit": "fully_satisfies",
                "confidence": 0.91,
                "catalog_revision": "rev-public",
                "matches": [{
                    "capability_id": "script:temu/goods_data",
                    "label": "商品数据导出",
                    "reason": "平台和动作匹配",
                    "confidence": 0.91,
                    "matched_actions": ["export"],
                    "matched_objects": ["product"],
                    "risk_summary": {"level": "L2", "requires_approval": False},
                    "target_id": "target-private",
                    "local_path": "/Users/me/private",
                    "provider_payload": {"api_key": "sk-private"},
                    "input_schema": {"private": True},
                    "prerequisites": ["login"],
                    "execution_fingerprint": "private-fingerprint",
                    "node_hash": "private-node-hash",
                }],
                "missing_capabilities": ["analyze"],
                "requires_approval": False,
                "items": [{
                    "item_id": "script:temu/goods_data",
                    "label": "商品数据导出",
                    "purpose": "平台和动作匹配",
                    "source": "capability_graph",
                    "status": "completed",
                    "canonical_tool": "scripts.run",
                    "risk_summary": "L2",
                    "target_id": "target-private",
                }],
                "target_id": "target-private",
                "credentials": {"token": "secret"},
                "system_prompt": "hidden",
            },
        })

        rendered = json.dumps(event, ensure_ascii=False)
        self.assertEqual(event["payload"]["kind"], "capability_match_summary")
        self.assertEqual(event["payload"]["matches"][0]["capability_id"], "script:temu/goods_data")
        self.assertEqual(event["payload"]["matches"][0]["label"], "商品数据导出")
        self.assertEqual(event["payload"]["matches"][0]["risk_summary"]["level"], "L2")
        self.assertEqual(event["payload"]["missing_capabilities"], ["analyze"])
        self.assertNotIn("target-private", rendered)
        self.assertNotIn("/Users/me/private", rendered)
        self.assertNotIn("sk-private", rendered)
        self.assertNotIn("input_schema", rendered)
        self.assertNotIn("prerequisites", rendered)
        self.assertNotIn("execution_fingerprint", rendered)
        self.assertNotIn("node_hash", rendered)


if __name__ == "__main__":
    unittest.main()
