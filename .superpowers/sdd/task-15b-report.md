# Task 15B Report: Authoritative Agent Approval Orchestration

## Status

DONE_WITH_CONCERNS

Implemented the first authoritative `scripts.run` prepared-approval orchestration path and Worker `callTool` timeout split. The live Adapter/background dispatch is now held behind an Agent-owned prepared approval when the runtime bridge exposes the prepared-run interface.

## Files Changed

- `core/agent/store.py`
- `core/agent/service.py`
- `core/agent/capabilities/scripts.py`
- `core/api_server.py`
- `app/agent-worker/src/gatewayClient.mjs`
- `tests/test_agent_approval_orchestration.py`
- `app/agent-worker/test/qualityFixes.test.mjs`

## RED Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration -v
```

Result before implementation:

```text
FAILED (failures=2)
AssertionError: timed out waiting for prepared approval
RuntimeError: agent runtime bridge is not configured
```

Command:

```bash
cd app && node --test agent-worker/test/qualityFixes.test.mjs
```

Result before implementation:

```text
not ok 6 - gateway callTool uses an extended timeout while bootstrap keeps the short timeout
Expected values to be strictly equal:
true !== false
```

## GREEN Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_approvals tests.test_agent_c1_tools tests.test_agent_api -v
```

Result:

```text
Ran 56 tests in 0.739s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v
```

Result:

```text
Ran 58 tests in 25.819s
OK
```

Command:

```bash
cd app && node --test agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result:

```text
1..20
# tests 20
# pass 20
# fail 0
```

Command:

```bash
cd app && npm test
```

Result:

```text
1..313
# tests 313
# pass 313
# fail 0
```

Command:

```bash
git diff --check
```

Result: passed with no output.

## Implementation Notes

- Added `agent_prepared_intents` as the durable Agent-side prepared intent table.
- Added `ScriptCapabilities.validate_and_claim_run()` so `scripts.run` still validates the one-time capability ref and exact parameter schema before preparation.
- Added `AgentService` orchestration for bridges exposing `prepare_run`, `capture_approval_evidence`, `dispatch_prepared_run`, `cancel_prepared_run`, and `wait_run_terminal`.
- Persisted approval ticket and prepared intent in one SQLite transaction after evidence capture.
- Transitioned turns to `awaiting_approval`, emitted one safe `approval_required` worker event, and kept Adapter dispatch at zero before allow.
- Delegated Agent-owned approval decisions through `AgentService`; generic approvals still use `ApprovalService`.
- Blocked raw `/consume` for Agent-owned prepared approvals.
- Split Worker Gateway timeouts so `callTool` defaults to 30 minutes while bootstrap/events keep the 30-second default and external abort still wins promptly.

## Self-Review

Covered by tests:

- `scripts.run` prepares exactly one run and approval while dispatch count remains zero before decision.
- Allow-once consumes once, dispatches once, waits for terminal success, and only then completes the tool call.
- Reject cancels the prepared run and fails the waiting Worker call without dispatch.
- Existing BrowserBinding, approval binding, C1 tools, Agent API, task lifecycle, and Worker tests remain compatible.
- Worker `callTool` no longer shares the short request timeout, and external abort remains prompt.

Public-data review:

- The `approval_required` payload only includes approval ID, canonical tool, safe adapter/task labels/IDs, binding ID, generations, evidence hash/URL, URL, capture timestamp, risk, and scope.
- The payload does not include target ID, CDP socket/session data, runtime PID/profile path, screenshot bytes, nonce, or absolute paths.

## Concerns

- This commit wires the live prepared approval path but does not fully implement every lifecycle item in the Task 15B brief. Active approval expiry, Gateway-startup recovery of old-generation prepared intents, cleanup-aware `cancel_turn`/`interrupt_turn`, Worker-crash convergence, and after-dispatch abort ownership still need a deeper follow-up.
- The route handler remains sync-compatible for existing direct unit tests by using `asyncio.run()` only for Agent-owned prepared approvals. That is acceptable for FastAPI's sync handler thread, but a future async-only API refactor should remove this compromise.
- Dispatch failure after ticket consumption is guarded by SQLite state but still needs a dedicated compensation test and cleanup path.

# Task 15B1 real bridge

## RED Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_scripts_run_fails_closed_when_runtime_bridge_lacks_prepared_interface -v
```

Result before implementation:

```text
FAIL: RuntimeError not raised
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_agent_runtime_bridge_prepared_run_safe_evidence_and_cancel tests.test_browser_run_binding.BrowserRunBindingTests.test_agent_runtime_bridge_dispatches_once_and_waits_for_terminal_done -v
```

Result before implementation:

```text
AttributeError: 'AgentRuntimeBridge' object has no attribute 'prepare_run'
```

## GREEN Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_browser_binding tests.test_agent_approval_screenshot tests.test_agent_c1_tools -v
```

Result:

```text
Ran 36 tests in 0.677s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v
```

Result:

```text
Ran 61 tests in 26.011s
OK
```

Command:

```bash
cd app && node --test agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result:

```text
1..20
# tests 20
# pass 20
# fail 0
```

Command:

```bash
git diff --check
```

Result: passed with no output.

## Implementation Notes

- Added real `AgentRuntimeBridge` prepared methods backed by an in-memory opaque prepared-run registry.
- Safe prepared descriptors and evidence responses exclude target/runtime IDs, PID/profile/CDP/socket data, params, nonce, and artifact paths.
- `dispatch_prepared_run()` claims registry authority once, delegates to Task 15A dispatch/cleanup, and returns a safe runtime handle.
- `cancel_prepared_run()` joins Task 15A cancellation and is idempotent after cleanup.
- `wait_run_terminal()` polls durable task state with a bounded interval and normalizes `done` to `completed`.
- `AgentService` now fails closed when a prepared runtime bridge is unavailable and compensates dispatch failures after approval consumption.

## Concerns

- Task 15B2 lifecycle items remain out of scope: active expiry, startup recovery, turn cleanup, and after-dispatch abort ownership.

# Task 15B2 lifecycle recovery

Status: DONE

## RED Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_active_approval_expiry_cleans_prepared_resources_and_fails_worker_call tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_cancel_and_interrupt_awaiting_approval_share_one_cleanup_winner tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_cancel_after_dispatch_stops_runtime_once_without_prepared_cancel -v
```

Result before implementation:

```text
FAILED (errors=3)
TimeoutError waiting for active expiry cleanup
TypeError because cancel_turn/interrupt_turn were synchronous dict-returning methods
KeyError: 'runtime_handle' for dispatched prepared intent
```

Command:

```bash
cd app && node --test src/agentWorkerSupervisor.test.js
```

Result before implementation:

```text
worker crash waits for gateway interruption cleanup before restart failed because restart scheduling did not await Gateway interruption cleanup
```

## GREEN Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_api tests.test_agent_approvals tests.test_agent_c1_tools tests.test_agent_store -v
```

Result:

```text
Ran 70 tests in 1.444s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v
```

Result:

```text
Ran 62 tests in 26.026s
OK
```

Command:

```bash
cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result:

```text
1..33
# tests 33
# pass 33
# fail 0
```

Command:

```bash
cd app && npm test
```

Result:

```text
1..314
# tests 314
# pass 314
# fail 0
```

Command:

```bash
git diff --check
```

Result: passed with no output.

## Implementation Notes

- Added SQLite-backed prepared intent lifecycle transitions for active expiry, cancellation, interruption, old-generation recovery, shutdown, and private runtime-handle persistence.
- Converted Agent turn cancel/interrupt and approval decision routes to async cleanup-aware paths.
- Active approval expiry now claims terminal ownership, fails run refs/tool calls, rejects the Worker waiter, and cancels the exact prepared resource without adapter/background dispatch.
- Awaiting, dispatching, and dispatched cancellation paths now converge on one owner; dispatched runs use `stop_dispatched_run()` and wait for background terminal cleanup instead of prepared binding release.
- Worker HTTP cancellation handles `CancelledError` without stranding the waiter, capability claim, run ref, tool call, or prepared intent.
- Gateway startup recovery claims old-generation prepared intents, fails stale run refs/tool calls, interrupts turns, revokes tokens, and uses the real bridge recovery seam to release only verified owned BrowserBindings.
- Gateway shutdown stops local prepared intents, fails waiters, and closes the service idempotently.
- Worker Supervisor crash/drain now awaits Gateway interruption cleanup before terminalizing/restart progression.
- Persisted runtime handles and public approval/event payloads avoid raw target IDs, runtime IDs/PIDs/profile paths, CDP/socket data, nonce, secrets, and absolute paths.

## Concerns

- None known after the validation above.

# Task 15 final recovery quality fix

Status: DONE

## RED Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_terminalize_sqlite_claim_error_propagates_without_false_terminal_transition tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_terminalize_expected_state_conflict_is_idempotent_noop tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_recovery_bridge_failure_leaves_retryable_cleanup_claim_then_retries_once tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_recovery_operational_claim_error_propagates -v
```

Result before fix:

```text
Ran 4 tests in 0.119s
FAILED (failures=3)
AssertionError: OperationalError not raised
AssertionError: 'interrupted' != 'terminal_cleanup'
AssertionError: OperationalError not raised
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_lifespan_fails_closed_when_prepared_intent_recovery_fails -v
```

Result before fix:

```text
agent prepared intent recovery failed; continuing startup
FAILED (failures=1)
AssertionError: startup must fail before orphan cleanup
```

## GREEN Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_terminalize_sqlite_claim_error_propagates_without_false_terminal_transition tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_terminalize_expected_state_conflict_is_idempotent_noop tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_recovery_bridge_failure_leaves_retryable_cleanup_claim_then_retries_once tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_recovery_operational_claim_error_propagates -v
```

Result:

```text
Ran 4 tests in 0.128s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_api_task_lifecycle.ApiTaskLifecycleTests.test_lifespan_fails_closed_when_prepared_intent_recovery_fails -v
```

Result:

```text
Ran 1 test in 0.002s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration -v
```

Result:

```text
Ran 16 tests in 0.514s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_api tests.test_agent_approvals tests.test_agent_c1_tools tests.test_agent_store -v
```

Result:

```text
Ran 75 tests in 1.653s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v
```

Result:

```text
Ran 65 tests in 26.081s
OK
```

Command:

```bash
cd app && node --test src/agentWorkerSupervisor.test.js src/renderer/utils/agentWorkbenchState.test.js agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result:

```text
1..40
# tests 40
# pass 40
# fail 0
```

Command:

```bash
cd app && npm test
```

Result:

```text
1..315
# tests 315
# pass 315
# fail 0
```

Command:

```bash
git diff --check
```

Result: passed with no output.

## Implementation Notes

- Prepared intent terminalization now claims `terminal_cleanup` with durable cleanup target, reason, and previous state before touching bridge/run-ref/tool-call resources.
- The final terminal prepared-intent state is written only after bridge cleanup and local cleanup succeed; failures leave the intent visibly retryable for later recovery.
- Terminal and recovery claim paths now catch only `ApprovalStateConflict` as an expected race/no-op. SQLite and other operational failures propagate.
- `_finish_claimed_terminal_cleanup()` continues independent cleanup steps but aggregates failures and re-raises instead of hiding stranded resource risk.
- FastAPI lifespan now fails closed when prepared-intent recovery fails and releases the backend instance lock before raising.

## Concerns

- None known after the validation above.

# Task 15 quality review fixes

## RED Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_scripts_run_waits_for_exact_approval_before_dispatch_and_terminal_success -v
```

Initial result: failed because the approval decision response still exposed raw approval fields, including `nonce`.

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_agent_runtime_bridge_stops_dispatched_run_through_run_control -v
```

Initial result: failed because the dispatched runtime handle did not expose the task-control JID required to stop the live background task.

Command:

```bash
cd app && node --test src/renderer/utils/agentWorkbenchState.test.js
```

Initial result: failed because real backend `approval_required` events with top-level evidence fields did not populate `pendingApproval.evidence`.

## GREEN Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_scripts_run_waits_for_exact_approval_before_dispatch_and_terminal_success -v
```

Result:

```text
Ran 1 test in 0.014s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_agent_runtime_bridge_stops_dispatched_run_through_run_control -v
```

Result:

```text
Ran 1 test in 0.027s
OK
```

Command:

```bash
cd app && node --test src/renderer/utils/agentWorkbenchState.test.js
```

Result:

```text
1..7
# tests 7
# pass 7
# fail 0
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_api tests.test_agent_approvals tests.test_agent_c1_tools tests.test_agent_store -v
```

Result:

```text
Ran 71 tests in 1.531s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v
```

Result:

```text
Ran 64 tests in 26.091s
OK
```

Command:

```bash
cd app && node --test src/agentWorkerSupervisor.test.js src/renderer/utils/agentWorkbenchState.test.js agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result:

```text
1..40
# tests 40
# pass 40
# fail 0
```

Command:

```bash
cd app && npm test
```

Result:

```text
1..315
# tests 315
# pass 315
# fail 0
```

Command:

```bash
git diff --check
```

Result: passed with no output.

## Implementation Notes

- Agent approval decision endpoints now return a public DTO only, keeping nonce, hashes, canonical arguments, and runtime handles out of allow/reject responses.
- Dispatched agent runtime handles now carry the control JID separately from the run UID, and cancellation waits for the live background task to finish cleanup before reporting terminal state.
- The agent workbench reducer now normalizes real backend top-level approval evidence fields into the nested evidence object expected by the approval card, while still only accepting local artifact URLs under `/agent/approval-evidence/`.

## Concerns

- None known after the validation above.

# Task 15 spec review fixes

Status: DONE

## RED Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding.BrowserRunBindingTests.test_agent_runtime_bridge_recovery_releases_and_closes_verified_owned_target_once tests.test_browser_run_binding.BrowserRunBindingTests.test_agent_runtime_bridge_recovery_does_not_close_mismatched_generation_target -v
```

Result before fix:

```text
FAILED (failures=1)
test_agent_runtime_bridge_recovery_releases_and_closes_verified_owned_target_once: [] != ['target-recover-owned']
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration.AgentApprovalOrchestrationTests.test_repeated_stale_dispatched_terminalization_stops_runtime_once -v
```

Result before fix:

```text
FAILED (failures=1)
AssertionError: 2 != 1
```

## GREEN Evidence

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_agent_approval_orchestration tests.test_agent_api tests.test_agent_approvals tests.test_agent_c1_tools tests.test_agent_store -v
```

Result:

```text
Ran 71 tests in 1.510s
OK
```

Command:

```bash
PYTHONPATH=. python3 -m unittest tests.test_browser_run_binding tests.test_api_task_lifecycle -v
```

Result:

```text
Ran 64 tests in 26.075s
OK
```

Command:

```bash
cd app && node --test src/agentWorkerSupervisor.test.js agent-worker/test/runtimeAdapter.test.mjs agent-worker/test/qualityFixes.test.mjs
```

Result:

```text
1..33
# tests 33
# pass 33
# fail 0
```

Command:

```bash
cd app && npm test
```

Result:

```text
1..314
# tests 314
# pass 314
# fail 0
```

Command:

```bash
git diff --check
```

Result: passed with no output.

## Implementation Notes

- Production `AgentRuntimeBridge.recover_prepared_intent()` now resolves the persisted binding, verifies binding ID, run UID, runtime generation, and target generation, releases under the exact run owner, closes exactly that verified active target, and marks the task run terminal.
- Mismatched or unrelated recovery input fails closed for browser cleanup: no binding release and no target close.
- Repeated recovery is idempotent because released/non-active bindings are not closed again.
- Prepared-intent terminal cleanup now claims from the actual SQLite row state under `BEGIN IMMEDIATE`; terminal-to-same-terminal is no longer a cleanup claim, and stale caller-supplied state no longer drives dispatched stop ownership.

## Concerns

- None known after the validation above.
