import tempfile
import unittest
from pathlib import Path

from core.agent.models import AgentStateConflict, ModelRef
from core.agent.store import AgentStore


class AgentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agent-runtime.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_transition_and_event_are_atomic_and_reopenable(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = store.create_turn(session["session_id"], "导出 Temu 流量", "auto", session["model_ref"])
        store.transition_turn(turn["turn_id"], {"queued"}, "running", {"worker_generation": "w1"})
        store.close()

        reopened = AgentStore(self.db_path)
        self.assertEqual(reopened.get_turn(turn["turn_id"])["status"], "running")
        self.assertEqual([e["sequence"] for e in reopened.list_events(turn["turn_id"], 0)], [1, 2])

    def test_append_event_sequences_are_monotonic_per_turn_after_reopen(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        first = store.create_turn(session["session_id"], "first", "auto", session["model_ref"])
        second = store.create_turn(session["session_id"], "second", "auto", session["model_ref"])
        store.append_event(first["turn_id"], "agent_delta", {"text": "a"})
        store.close()

        reopened = AgentStore(self.db_path)
        event = reopened.append_event(first["turn_id"], "agent_delta", {"text": "b"})

        self.assertEqual(event["sequence"], 3)
        self.assertEqual([e["sequence"] for e in reopened.list_events(first["turn_id"], 1)], [2, 3])
        self.assertEqual([e["sequence"] for e in reopened.list_events(second["turn_id"], 0)], [1])

    def test_state_conflict_does_not_write_checkpoint_or_event(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"))
        turn = store.create_turn(session["session_id"], "conflict", "auto", session["model_ref"])

        with self.assertRaises(AgentStateConflict):
            store.transition_turn(turn["turn_id"], {"running"}, "completed", {"result": "done"})

        persisted = store.get_turn(turn["turn_id"])
        self.assertEqual(persisted["status"], "queued")
        self.assertEqual(persisted["checkpoint"], {})
        self.assertEqual([e["sequence"] for e in store.list_events(turn["turn_id"], 0)], [1])

    def test_recover_interrupted_turns_marks_active_turns_and_records_events(self):
        store = AgentStore(self.db_path)
        session = store.create_session("auto", ModelRef(provider_id="codex", model_id="gpt-5"))
        queued = store.create_turn(session["session_id"], "queued", "auto", session["model_ref"])
        running = store.create_turn(session["session_id"], "running", "auto", session["model_ref"])
        completed = store.create_turn(session["session_id"], "completed", "auto", session["model_ref"])
        store.transition_turn(running["turn_id"], {"queued"}, "running", {"worker_generation": "w1"})
        store.transition_turn(completed["turn_id"], {"queued"}, "completed", {"ok": True})
        store.close()

        reopened = AgentStore(self.db_path)
        recovered = reopened.recover_interrupted_turns()

        self.assertEqual({item["turn_id"] for item in recovered}, {queued["turn_id"], running["turn_id"]})
        self.assertEqual(reopened.get_turn(queued["turn_id"])["status"], "interrupted")
        self.assertEqual(reopened.get_turn(running["turn_id"])["status"], "interrupted")
        self.assertEqual(reopened.get_turn(completed["turn_id"])["status"], "completed")
        self.assertEqual(reopened.list_events(queued["turn_id"], 1)[-1]["payload"]["status"], "interrupted")
        self.assertEqual(reopened.list_events(running["turn_id"], 2)[-1]["payload"]["status"], "interrupted")


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agent-runtime.db"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_agent_session_and_event_routes_use_store_backed_service(self):
        from core import api_server
        from core.agent.service import AgentService

        original_service = api_server.agent_service
        api_server.agent_service = AgentService(AgentStore(self.db_path))
        try:
            session = api_server.create_agent_session(
                api_server.AgentSessionCreateRequest(
                    mode="auto",
                    model=ModelRef(provider_id="codex", model_id="gpt-5"),
                )
            )
            turn = api_server.create_agent_turn(
                api_server.AgentTurnCreateRequest(
                    session_id=session["session_id"],
                    content="inspect",
                    mode="auto",
                    model=session["model_ref"],
                )
            )
            events = api_server.list_agent_events(turn["turn_id"], after=0)
        finally:
            api_server.agent_service.close()
            api_server.agent_service = original_service

        self.assertEqual(session["model_ref"]["provider_id"], "codex")
        self.assertEqual(events["events"][0]["sequence"], 1)


if __name__ == "__main__":
    unittest.main()
