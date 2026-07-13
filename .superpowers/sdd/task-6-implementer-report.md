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

## Review Fix

Status: complete.

Blocking gaps fixed:
- Dispatch failure after approval consumption now uses the same prepared-intent terminalization path as wait/attach failures. The consumed approval remains consumed and the claimed capability is consumed/sealed instead of released.
- Prepared `allow_session` grants now use stable identity columns: `adapter_id`, `task_id`, and `stable_invocation_hash`. The stable hash is based on adapter/task, validated params, artifact/evidence, risk, browser binding, runtime generation, and target generation; it does not include the random `capability_ref`.
- Cleanup failures during terminalization are best-effort for the caller path. The intent remains retryable in `terminal_cleanup`, cleanup failure details are attached to the original exception where supported, and the original wait/attach error or `CancelledError` is preserved.

Review RED:
- Focused new tests failed on dispatch-failure capability reclaim, fresh-ref session reuse timeout, and cleanup exceptions masking original wait/attach/cancel errors.

Review GREEN:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_approvals tests.test_browser_run_binding -v`
- Result: 63 tests OK.

Review idempotency/recovery:
- `PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_repeated_stale_dispatched_terminalization_stops_runtime_once tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_startup_recovery_interrupts_old_generation_intents_and_is_idempotent tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_recovery_bridge_failure_leaves_retryable_cleanup_claim_then_retries_once tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_allow_dispatch_failure_compensates_intent_waiter_and_reserved_run_ref tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_allow_session_reuses_fresh_capability_ref_only_for_same_stable_prepared_identity tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_cancelled_error_is_preserved_when_terminal_cleanup_fails_after_dispatch -v`
- Result: 6 tests OK.

Additional validation:
- `git diff --check`
- Result: OK.
