import asyncio
import tempfile
import unittest
from pathlib import Path

from core.agent.capabilities.author import AuthorCapabilities
from core.agent.models import AgentStateConflict, ModelRef
from core.agent.service import AgentService
from core.agent.store import AgentStore
from core.agent.turn_lifecycle import FinishTurnCommand


class FinishTurnCommandTests(unittest.TestCase):
    def test_rejects_nonterminal_status(self):
        with self.assertRaisesRegex(ValueError, "terminal"):
            FinishTurnCommand(turn_id="turn-1", status="running")

    def test_normalizes_reason_and_copies_checkpoint(self):
        source = {"toolRounds": 2}

        command = FinishTurnCommand(
            turn_id=" turn-1 ",
            status="failed",
            reason=" provider failed ",
            checkpoint=source,
        )
        source["toolRounds"] = 99

        self.assertEqual(command.turn_id, "turn-1")
        self.assertEqual(command.reason, "provider failed")
        self.assertEqual(dict(command.checkpoint), {"toolRounds": 2})

    def test_rejects_missing_turn_id(self):
        with self.assertRaisesRegex(ValueError, "turn id"):
            FinishTurnCommand(turn_id=" ", status="failed")

    def test_accepts_internal_expired_terminal_status(self):
        command = FinishTurnCommand(turn_id="turn-expired", status="expired", reason="approval_expired")

        self.assertEqual(command.status, "expired")


class AgentTurnLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.root = Path(self.tmpdir.name)
        self.store = AgentStore(self.root / "agent-runtime.db")
        self.service = AgentService(self.store, data_root=self.root)
        self.addCleanup(self.service.close)
        self.session = self.service.create_session(
            "auto",
            ModelRef(provider_id="1xm", model_id="gpt-5.6-terra"),
        )
        self.sequence = 0

    def _manifest(self, adapter_id: str) -> str:
        return "\n".join([
            f"id: {adapter_id}",
            "name: Terminal Cleanup",
            "version: 1.0.0",
            "entry_url: https://example.com/app",
            "tasks:",
            "  - id: export",
            "    name: Export",
            "    script: scripts/export.js",
            "    trigger:",
            "      type: manual",
        ])

    def _create_turn(self, *, with_attachment: bool = False) -> tuple[dict, dict | None]:
        self.sequence += 1
        attachment = None
        attachment_ids = None
        if with_attachment:
            source = self.root / f"terminal-{self.sequence}.txt"
            source.write_text("terminal cleanup evidence", encoding="utf-8")
            attachment = self.service.stage_attachments(self.session["session_id"], [source])[0]
            attachment_ids = [attachment["attachment_id"]]
        turn = self.service.create_turn(
            self.session["session_id"],
            f"turn {self.sequence}",
            "auto",
            self.session["model_ref"],
            attachment_ids=attachment_ids,
        )
        return turn, attachment

    def _create_approval(self, turn: dict, tool_call_id: str, canonical_tool: str = "scripts.run") -> dict:
        return self.store.create_approval({
            "session_id": turn["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": tool_call_id,
            "tool_name": canonical_tool,
            "canonical_tool": canonical_tool,
            "schema_version": 1,
            "args_hash": f"args-{tool_call_id}",
            "artifact_hash": f"artifact-{tool_call_id}",
            "evidence_hash": f"artifact-{tool_call_id}",
            "risk_effect_level": "local_write",
            "risk_egress_level": "local_only",
            "scope": "tool_call",
            "nonce": f"nonce-{tool_call_id}",
            "browser_generation": 0,
            "browser_binding_id": "",
            "runtime_generation": "runtime-test",
            "target_generation": 0,
            "task_execution_fingerprint": f"fingerprint-{tool_call_id}",
            "state": "pending",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "created_at": "2026-07-16T00:00:00+00:00",
            "updated_at": "2026-07-16T00:00:00+00:00",
            "consumed_at": None,
        })

    def _seed_prepared_intent(self, turn: dict, state: str = "awaiting_approval") -> dict:
        suffix = f"{self.sequence}-{state}"
        tool_call_id = f"call-{suffix}"
        capability_ref = f"cap-{suffix}"
        self.store.begin_tool_call(
            turn_id=turn["turn_id"],
            tool_call_id=tool_call_id,
            tool_name="scripts.run",
            args={"capability_ref": capability_ref, "params": {}},
            idempotency_key=f"idem-{suffix}",
            process_generation=self.service.process_generation,
            owner=self.service.owner,
        )
        self.store.save_capability_ref(
            capability_ref,
            session_id=turn["session_id"],
            kind="script_run",
            catalog_revision="test",
            payload={"adapter_id": "test", "task_id": "cleanup"},
        )
        self.store.claim_capability_ref(
            capability_ref,
            turn["session_id"],
            "script_run",
            tool_call_id,
        )
        run_ref = self.store.reserve_run_ref(
            session_id=turn["session_id"],
            turn_id=turn["turn_id"],
            tool_call_id=tool_call_id,
            capability_ref=capability_ref,
        )["run_ref"]
        approval = self._create_approval(turn, tool_call_id)
        intent = self.store.create_prepared_intent({
            "process_generation": self.service.process_generation,
            "session_id": turn["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": tool_call_id,
            "run_ref": run_ref,
            "capability_ref": capability_ref,
            "adapter_id": "test",
            "task_id": "cleanup",
            "task_execution_fingerprint": f"fingerprint-{suffix}",
            "canonical_args": {"capability_ref": capability_ref, "params": {}},
            "input_schema": [],
            "input_schema_hash": "schema-test",
            "permitted_attachment_ids": [],
            "args_hash": f"args-{tool_call_id}",
            "prepared_id": "",
            "run_uid": "",
            "task_run_id": "",
            "browser_binding_id": "",
            "runtime_generation": "runtime-test",
            "target_generation": 0,
            "approval_id": approval["approval_id"],
            "evidence_hash": f"artifact-{tool_call_id}",
            "evidence_url": "",
            "runtime_handle": {},
            "state": state,
            "expires_at": "2099-01-01T00:00:00+00:00",
            "created_at": "2026-07-16T00:00:00+00:00",
            "updated_at": "2026-07-16T00:00:00+00:00",
        })
        self.store.transition_turn(
            turn["turn_id"],
            {"queued"},
            "awaiting_approval",
            {"approval_id": approval["approval_id"]},
        )
        return {"approval": approval, "intent": intent, "run_ref": run_ref, "tool_call_id": tool_call_id}

    async def test_concurrent_finish_commands_write_one_terminal_event(self):
        turn, _ = self._create_turn()
        command = FinishTurnCommand(turn["turn_id"], "failed", "provider_failed")

        first, second = await asyncio.gather(
            self.service.finish_turn(command),
            self.service.finish_turn(command),
        )

        self.assertEqual(first["status"], "failed")
        self.assertEqual(second["status"], "failed")
        terminal_events = [
            event for event in self.store.list_events(turn["turn_id"], 0)
            if event["type"] == "turn_status" and event["payload"].get("status") == "failed"
        ]
        self.assertEqual(len(terminal_events), 1)

    async def test_prepared_cleanup_and_turn_finish_do_not_invert_locks(self):
        turn, _ = self._create_turn()
        prepared = self._seed_prepared_intent(turn)
        cleanup_entered = asyncio.Event()
        release_cleanup = asyncio.Event()
        turn_lock_entered = asyncio.Event()
        original_cleanup = self.service._finish_claimed_terminal_cleanup
        original_finish_locked = self.service._finish_turn_locked

        async def paused_cleanup(intent, target, reason):
            cleanup_entered.set()
            await release_cleanup.wait()
            return await original_cleanup(intent, target, reason)

        async def observed_finish_locked(command):
            turn_lock_entered.set()
            return await original_finish_locked(command)

        self.service._finish_claimed_terminal_cleanup = paused_cleanup
        self.service._finish_turn_locked = observed_finish_locked
        cleanup_task = asyncio.create_task(self.service._terminalize_prepared_intent(
            prepared["intent"],
            "failed",
            "provider_failed",
        ))
        finish_task = None
        try:
            await cleanup_entered.wait()
            finish_task = asyncio.create_task(self.service.finish_turn(FinishTurnCommand(
                turn["turn_id"],
                "failed",
                "provider_failed",
            )))
            await turn_lock_entered.wait()
            release_cleanup.set()

            cleanup_result, finish_result = await asyncio.wait_for(
                asyncio.gather(cleanup_task, finish_task),
                timeout=0.5,
            )

            self.assertEqual(cleanup_result["state"], "failed")
            self.assertEqual(finish_result["status"], "failed")
        finally:
            self.service._finish_claimed_terminal_cleanup = original_cleanup
            self.service._finish_turn_locked = original_finish_locked
            release_cleanup.set()
            pending = [task for task in (cleanup_task, finish_task) if task is not None and not task.done()]
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def test_completed_fails_closed_for_every_nonterminal_prepared_state(self):
        for state in ("awaiting_input", "awaiting_approval", "dispatching", "dispatched", "terminal_cleanup"):
            with self.subTest(state=state):
                turn, _ = self._create_turn()
                self._seed_prepared_intent(turn, state)

                with self.assertRaises(AgentStateConflict):
                    await self.service.finish_turn(FinishTurnCommand(turn["turn_id"], "completed"))

                self.assertEqual(self.store.get_turn(turn["turn_id"])["status"], "awaiting_approval")

    async def test_failed_cleans_prepared_resources_tokens_waiter_and_attachment(self):
        turn, attachment = self._create_turn(with_attachment=True)
        prepared = self._seed_prepared_intent(turn)
        worker_token = self.store.save_worker_token(
            "worker-secret",
            turn["session_id"],
            turn["turn_id"],
            "worker-test",
        )["token"]
        waiter = asyncio.get_running_loop().create_future()
        self.service._approval_waiters[prepared["approval"]["approval_id"]] = waiter

        result = await self.service.finish_turn(FinishTurnCommand(
            turn["turn_id"],
            "failed",
            "provider_failed",
            {"toolRounds": 2},
        ))

        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["checkpoint"]["error"], "provider_failed")
        self.assertEqual(result["checkpoint"]["toolRounds"], 2)
        self.assertEqual(self.store.get_prepared_intent(prepared["intent"]["intent_id"])["state"], "failed")
        self.assertEqual(self.store.get_approval(prepared["approval"]["approval_id"])["state"], "failed")
        self.assertEqual(self.store.get_run_ref(prepared["run_ref"])["state"], "failed")
        self.assertEqual(self.store.get_tool_call(prepared["tool_call_id"])["status"], "failed")
        self.assertEqual(self.store.get_attachment(attachment["attachment_id"])["state"], "deleted")
        with self.assertRaisesRegex(RuntimeError, "provider_failed"):
            await waiter
        with self.assertRaisesRegex(PermissionError, "revoked"):
            self.store.validate_worker_token(worker_token, turn["turn_id"])

    async def test_terminal_cleanup_discards_uninstalled_author_artifacts(self):
        turn, _ = self._create_turn()
        author = AuthorCapabilities(self.store, self.root)
        review = self.store.create_explore_review({
            "review_id": f"review-{turn['turn_id']}",
            "session_id": turn["session_id"],
            "turn_id": turn["turn_id"],
            "tool_call_id": "call-search-ready",
            "state": "reviewing_adapter",
            "choice": "solidify",
            "findings": {"_allowed_choices": ["solidify"]},
        })
        draft = author.draft_adapter(
            turn["session_id"],
            {
                "manifest.yaml": self._manifest("terminal-discard-agent"),
                "scripts/export.js": "ok",
            },
            turn_id=turn["turn_id"],
            review_id=review["review_id"],
        )
        artifact_dir = self.root / "agent-artifacts" / turn["session_id"] / draft["artifact_id"]
        self.store.begin_tool_call(
            turn["turn_id"],
            "call-author-draft",
            "author.draft_adapter",
            {"files": {}},
            "idem-author-draft",
        )
        self.store.complete_tool_call("call-author-draft", draft)

        await self.service.finish_turn(FinishTurnCommand(turn["turn_id"], "failed", "provider_failed"))

        self.assertFalse(artifact_dir.exists())

    async def test_already_terminal_turn_repairs_resources_and_backfills_review(self):
        turn, attachment = self._create_turn(with_attachment=True)
        self.store.transition_turn(turn["turn_id"], {"queued"}, "completed", {"legacy": True})
        approval = self._create_approval(turn, "call-legacy", "author.install_adapter")
        worker_token = self.store.save_worker_token(
            "legacy-worker-secret",
            turn["session_id"],
            turn["turn_id"],
            "worker-legacy",
        )["token"]
        waiter = asyncio.get_running_loop().create_future()
        self.service._approval_waiters[approval["approval_id"]] = waiter
        events_before = len(self.store.list_events(turn["turn_id"], 0))

        result = await self.service.finish_turn(FinishTurnCommand(
            turn["turn_id"],
            "failed",
            "legacy_cleanup",
        ))

        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(self.store.list_events(turn["turn_id"], 0)), events_before + 2)
        self.assertIsNotNone(self.store.get_latest_event(turn["turn_id"], "ops_review"))
        self.assertIsNotNone(self.store.get_latest_event(turn["turn_id"], "evidence_chain"))
        self.assertEqual(self.store.get_approval(approval["approval_id"])["state"], "failed")
        self.assertEqual(self.store.get_attachment(attachment["attachment_id"])["state"], "deleted")
        with self.assertRaisesRegex(RuntimeError, "legacy_cleanup"):
            await waiter
        with self.assertRaisesRegex(PermissionError, "revoked"):
            self.store.validate_worker_token(worker_token, turn["turn_id"])

    async def test_startup_recovery_uses_finalizer_checkpoint_contract(self):
        turn, _ = self._create_turn()
        self.store.transition_turn(
            turn["turn_id"],
            {"queued"},
            "running",
            {"worker_process_id": "old-worker"},
        )

        recovered = await self.service.recover_interrupted_turns()

        self.assertEqual([item["turn_id"] for item in recovered], [turn["turn_id"]])
        terminal = self.store.get_turn(turn["turn_id"])
        self.assertEqual(terminal["status"], "interrupted")
        self.assertEqual(terminal["checkpoint"]["recovered_from_status"], "running")
        self.assertEqual(terminal["checkpoint"]["recovery_reason"], "backend_restarted")
        review = self.store.get_latest_event(turn["turn_id"], "ops_review")
        self.assertIsNotNone(review)
        self.assertEqual(review["payload"]["outcome"], "interrupted")
        self.assertIn("backend_restarted", " ".join(review["payload"]["findings"]))


if __name__ == "__main__":
    unittest.main()
