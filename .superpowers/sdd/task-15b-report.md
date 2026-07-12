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
