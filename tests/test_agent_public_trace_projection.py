from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from core.agent.models import ModelRef
from core.agent.public_trace import project_toolchain_trace
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.trust import default_trust_profile


class AgentPublicTraceProjectionTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.addCleanup(self.store.close)
        self.session = self.store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        self.turn = self.store.create_turn(self.session["session_id"], "trace", "auto", self.session["model_ref"])

    def test_projection_status_can_only_follow_persisted_tool_call(self):
        self.store.begin_tool_call(
            self.turn["turn_id"], "call-trace", "knowledge.search",
            {"query": "token=secret /Users/alice/private"}, "idem-trace",
        )
        running = project_toolchain_trace(self.store, "call-trace")
        self.assertEqual(running["items"][0]["status"], "running")
        self.assertNotIn("secret", str(running))
        self.assertNotIn("/Users/alice", str(running))

        self.store.complete_tool_call("call-trace", {"status": "completed", "result_count": 1})
        completed = project_toolchain_trace(self.store, "call-trace")
        self.assertEqual(completed["items"][0]["status"], "completed")

    def test_failed_projection_uses_persisted_error(self):
        self.store.begin_tool_call(
            self.turn["turn_id"], "call-failed", "scripts.search", {"query": "missing"}, "idem-failed",
        )
        self.store.fail_tool_call("call-failed", "token=private /tmp/catalog")
        trace = project_toolchain_trace(self.store, "call-failed")
        self.assertEqual(trace["items"][0]["status"], "failed")
        self.assertNotIn("private", str(trace))
        self.assertNotIn("/tmp/catalog", str(trace))

    def test_execute_tool_persists_one_trace_per_gateway_status_and_replay_is_idempotent(self):
        service = AgentService(self.store, data_root=self.root, development_zone=True)
        self.addCleanup(service.close)
        self.store.upsert_trust_profile(
            self.session["session_id"],
            default_trust_profile("developer_workspace", self.root),
        )
        turn = service.create_turn(
            self.session["session_id"],
            "搜索历史知识",
            "auto",
            self.session["model_ref"],
        )

        first = asyncio.run(service.execute_tool(
            turn["turn_id"],
            "call-memory-search",
            "memory_search",
            {"query": "missing"},
            "idem-memory-search",
        ))
        replay = asyncio.run(service.execute_tool(
            turn["turn_id"],
            "call-memory-search",
            "memory_search",
            {"query": "missing"},
            "idem-memory-search",
        ))

        traces = [
            event for event in self.store.list_events(turn["turn_id"])
            if event["type"] == "toolchain_trace"
        ]
        self.assertEqual(first["status"], "completed")
        self.assertEqual(replay["status"], "completed")
        self.assertEqual([event["payload"]["items"][0]["status"] for event in traces], ["running", "completed"])
