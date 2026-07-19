import tempfile
import unittest
from pathlib import Path

from core.agent.store import AgentStore
from core.agent.models import ModelRef
from core.agent.service import AgentService
from core.agent.trust import (
    default_trust_profile,
    is_denied_path,
    classify_permission_scope,
    summarize_permission_input,
)


class AgentTrustTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "agent-runtime.db"
        self.store = AgentStore(self.db_path)
        self.session = self.store.create_session(
            "auto",
            ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"),
        )
        self.turn = self.store.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_default_operator_safe_blocks_shell_and_file_write(self):
        profile = default_trust_profile("operator_safe", self.root)
        self.assertEqual(profile["mode"], "operator_safe")
        self.assertEqual(profile["shell_policy"], "deny")
        self.assertEqual(profile["destructive_policy"], "approval_required")
        self.assertIn(".env", profile["denied_paths"])

    def test_developer_workspace_allows_workspace_tools_with_approval(self):
        profile = default_trust_profile("developer_workspace", self.root)
        saved = self.store.upsert_trust_profile(self.session["session_id"], profile)
        loaded = self.store.get_trust_profile(self.session["session_id"])

        self.assertEqual(saved["mode"], "developer_workspace")
        self.assertEqual(loaded["workspace_root"], str(self.root.resolve()))
        self.assertEqual(loaded["shell_policy"], "allow_once")
        self.assertTrue(loaded["writable_roots"][0].startswith(str(self.root.resolve())))

    def test_explicit_onboarding_goal_opens_developer_tool_surface_but_keeps_side_effect_approval(self):
        service = AgentService(self.store, data_root=self.root, development_zone=True)
        service.create_turn(
            self.session["session_id"],
            "这个页面以后要能自动导出",
            "auto",
            self.session["model_ref"],
        )

        profile = self.store.get_trust_profile(self.session["session_id"])

        self.assertEqual(profile["mode"], "developer_workspace")
        self.assertEqual(profile["shell_policy"], "allow_once")
        self.assertEqual(profile["destructive_policy"], "approval_required")

    def test_denied_paths_include_env_keys_and_browser_profile(self):
        profile = default_trust_profile("developer_workspace", self.root)

        self.assertTrue(is_denied_path(self.root / ".env", profile))
        self.assertTrue(is_denied_path(self.root / ".ssh" / "id_rsa", profile))
        self.assertTrue(is_denied_path(self.root / "chrome-profile" / "Cookies", profile))
        self.assertFalse(is_denied_path(self.root / "adapters" / "demo" / "task.py", profile))

    def test_permission_request_decision_round_trips(self):
        request = self.store.create_permission_request({
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "call-shell-1",
            "tool_name": "shell.exec",
            "summary": "Run unit tests",
            "input_hash": "hash-shell-1",
            "input_summary": {"cmd": "python -m unittest tests.test_agent_trust -v"},
            "destructive": False,
        })

        decided = self.store.decide_permission(request["permission_id"], "allow_session", scope="session")
        grant = self.store.find_permission_grant(
            self.session["session_id"],
            "shell.exec",
            "hash-shell-1",
        )

        self.assertEqual(request["decision"], "pending")
        self.assertEqual(decided["decision"], "allow_session")
        self.assertEqual(decided["scope"], "session")
        self.assertEqual(grant["permission_id"], request["permission_id"])

    def test_allow_once_permission_is_consumed_once_across_retry_tool_call_ids(self):
        request = self.store.create_permission_request({
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "call-shell-original",
            "tool_name": "shell.exec",
            "summary": "Run a single command",
            "input_hash": "hash-shell-once",
            "input_summary": {"cmd": "echo once"},
            "destructive": False,
        })
        self.store.decide_permission(request["permission_id"], "allow_once", scope="once")

        first_retry_grant = self.store.find_permission_grant(
            self.session["session_id"],
            "shell.exec",
            "hash-shell-once",
            tool_call_id="call-shell-retry-1",
        )
        second_retry_grant = self.store.find_permission_grant(
            self.session["session_id"],
            "shell.exec",
            "hash-shell-once",
            tool_call_id="call-shell-retry-2",
        )

        self.assertEqual(first_retry_grant["permission_id"], request["permission_id"])
        self.assertEqual(second_retry_grant, None)
        consumed = self.store.get_permission_request(request["permission_id"])
        self.assertTrue(consumed["consumed_at"])

    def test_allow_session_permission_is_not_consumed_by_lookup(self):
        request = self.store.create_permission_request({
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "call-shell-original",
            "tool_name": "shell.exec",
            "summary": "Run repeated command",
            "input_hash": "hash-shell-session",
            "input_summary": {"cmd": "echo session"},
            "destructive": False,
        })
        self.store.decide_permission(request["permission_id"], "allow_session", scope="session")

        first_grant = self.store.find_permission_grant(self.session["session_id"], "shell.exec", "hash-shell-session")
        second_grant = self.store.find_permission_grant(self.session["session_id"], "shell.exec", "hash-shell-session")

        self.assertEqual(first_grant["permission_id"], request["permission_id"])
        self.assertEqual(second_grant["permission_id"], request["permission_id"])
        self.assertEqual(self.store.get_permission_request(request["permission_id"])["consumed_at"], "")

    def test_find_permission_denial_is_turn_scoped(self):
        request = self.store.create_permission_request({
            "session_id": self.session["session_id"],
            "turn_id": self.turn["turn_id"],
            "tool_call_id": "call-shell-denied",
            "tool_name": "shell.exec",
            "summary": "Run denied command",
            "input_hash": "hash-shell-denied",
            "input_summary": {"cmd": "echo denied"},
            "destructive": False,
        })
        self.store.decide_permission(request["permission_id"], "deny", scope="none")
        other_turn = self.store.create_turn(
            self.session["session_id"],
            "next",
            "auto",
            self.session["model_ref"],
        )

        same_turn_denial = self.store.find_permission_denial(
            self.session["session_id"],
            self.turn["turn_id"],
            "shell.exec",
            "hash-shell-denied",
        )
        other_turn_denial = self.store.find_permission_denial(
            self.session["session_id"],
            other_turn["turn_id"],
            "shell.exec",
            "hash-shell-denied",
        )

        self.assertEqual(same_turn_denial["permission_id"], request["permission_id"])
        self.assertEqual(other_turn_denial, None)

    def test_summarize_permission_input_redacts_sensitive_values(self):
        summary = summarize_permission_input({
            "cmd": "echo hello",
            "env": {"OPENAI_API_KEY": "sk-secret", "SAFE": "1"},
            "cwd": str(self.root),
        })

        self.assertEqual(summary["env"]["OPENAI_API_KEY"], "[redacted]")
        self.assertEqual(summary["env"]["SAFE"], "1")
        self.assertNotIn(str(self.root), str(summary))

    def test_classify_permission_scope_rejects_invalid_values(self):
        self.assertEqual(classify_permission_scope("allow_project"), "project")
        self.assertEqual(classify_permission_scope("allow_session"), "session")
        self.assertEqual(classify_permission_scope("allow_once"), "once")
        with self.assertRaises(ValueError):
            classify_permission_scope("yes")


if __name__ == "__main__":
    unittest.main()
