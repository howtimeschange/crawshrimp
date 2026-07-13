## Task 6 Implementer Report

Status: complete.

Scope:
- Added strict TDD coverage for post-approval `wait_run_terminal` failures and `attach_reserved_run_ref` failures.
- Added strict `allow_session` grant coverage for exact invocation identity and legacy blank-grant migration behavior.
- Updated `agent_approval_grants` schema with backward-compatible strict-match columns.
- Routed post-dispatch worker failures through idempotent prepared-intent terminalization.
- Preserved consumed approval history during cancel/recovery/failure cleanup.

Behavior:
- Post-approval runtime wait/attach failures now terminalize the prepared intent as `failed`, fail the run ref/tool call, stop the dispatched runtime once, and keep the approval `consumed`.
- Cleanup consumes the already-approved capability claim instead of releasing it for reuse.
- Approval terminal state updates only affect `pending`/`approved`; `consumed` approvals remain consumed.
- `allow_session` grants now match session, canonical tool, schema, args hash, artifact hash, risk, browser generation, binding, runtime generation, and target generation.
- Legacy grants with blank strict-match fields do not match new pending tickets after migration.

RED:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_approvals tests.test_browser_run_binding -v`
- Failed as expected on post-dispatch intent remaining `dispatched`, over-broad grant reuse, and missing strict grant columns.

GREEN:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_approvals tests.test_browser_run_binding -v`
- Result: 59 tests OK.

Idempotency/recovery check:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_repeated_stale_dispatched_terminalization_stops_runtime_once tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_startup_recovery_interrupts_old_generation_intents_and_is_idempotent tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_recovery_bridge_failure_leaves_retryable_cleanup_claim_then_retries_once tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_wait_terminal_failure_terminalizes_consumed_approval_once_and_seals_capability tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_attach_reserved_run_ref_failure_terminalizes_dispatched_intent_and_preserves_consumed -v`
- Result: 5 tests OK.

Concerns:
- No changes were needed in `core/agent/approvals.py` or `tests/test_browser_run_binding.py`; the affected semantics were covered at service/store and existing browser binding tests stayed green.
